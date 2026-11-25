#!/usr/bin/env python3
"""Compile production stream admission/lifetime; exercise independent caller pins."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.index('#define HOST_QUERY_PAGE_SESSIONS ')
b = s.index('static int host_query_cancel', a)
prod = s[a:b]
head = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
struct efs_query_catalog {int refs;};
struct efs_server_query_view {struct efs_query_catalog *catalog;};
struct {int raft_id;uint64_t boot_id;} host={1,987},*g_host=&host;
static uint64_t clock_ms=1000;
static uint64_t query_mono_ms(void){return clock_ms;}
static uint64_t now_ns(void){return 567890;}
static int query_export_expired(uint64_t now,uint64_t touched,uint64_t born){return now-touched>60000||now-born>3600000;}
static void efs_query_catalog_free(struct efs_query_catalog *c);
static unsigned trace_evicted,trace_expired;
static volatile int race_mode; /* another thread may legitimately hold the lock while this one frees */
static void efs_query_stage_trace(const char *stage,int rc,uint64_t elapsed,uint64_t before,uint64_t after){
 (void)rc;(void)elapsed;(void)before;(void)after;
 if(!strcmp(stage,"page-evicted"))trace_evicted++;else if(!strcmp(stage,"page-lease-expired"))trace_expired+=(unsigned)before;
}
'''
tail = r'''
static void efs_query_catalog_free(struct efs_query_catalog *c){
 /* Last-reference destruction must never hold stream admission/lifetime lock. */
 if(!race_mode){assert(!pthread_mutex_trylock(&query_page_mu));pthread_mutex_unlock(&query_page_mu);}
 if(c)assert(c->refs-->0);
}
static struct efs_msg_query_snapshot_v4 req={.base={.uid=100,.gid=100,.root=1},.limit=1};
static void *independent(void *unused){(void)unused;struct efs_msg_query_snapshot_v4 r=req;r.nonce=2;struct query_page_session *p;int created;assert(!query_page_acquire(&r,&p,&created)&&created);query_page_release(p,1);return NULL;}
static struct efs_query_catalog ecat[HOST_QUERY_PAGE_SESSIONS+2];
static struct efs_msg_query_snapshot_v4 ereq;
/* Fill the table with 16 idle streams, stream i touched at tick 1000+10*i (or all alike when flat). */
static void fill(struct query_page_session **s,uint64_t *tok,int flat){
 query_page_sweep(1);memset(ecat,0,sizeof(ecat));ereq=req;ereq.token=0;ereq.limit=1;ereq.base.uid=100;
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){
  if(!flat){clock_ms=1000+10*i;}
  ereq.nonce=500+i;int c;
  assert(!query_page_acquire(&ereq,&s[i],&c)&&c);tok[i]=s[i]->token;ecat[i].refs=1;s[i]->view.catalog=&ecat[i];
  query_page_release(s[i],0);
 }
 if(!flat){clock_ms=2000;}
}
static int live(uint64_t t){for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){if(query_page_sessions[i].token==t){return 1;}}
 return 0;}
static uint64_t g_victim;
static void *closer(void *unused){(void)unused;struct efs_msg_query_snapshot_v4 r=ereq;r.token=g_victim;r.limit=0;r.nonce=500;struct query_page_session *p;int c;
 assert(!query_page_acquire(&r,&p,&c));if(p){query_page_release(p,1);}
 return NULL;}
static void *evictor(void *unused){(void)unused;struct efs_msg_query_snapshot_v4 r=ereq;r.token=0;r.limit=1;r.nonce=900;struct query_page_session *p;int c;
 assert(!query_page_acquire(&r,&p,&c)&&c);query_page_release(p,1);return NULL;}
static void evict_cases(void){
 struct query_page_session *s[HOST_QUERY_PAGE_SESSIONS],*p;uint64_t tok[HOST_QUERY_PAGE_SESSIONS];int c;
 /* Oldest touched idle stream goes; the catalog is freed once; later pages of it are STALE, its close is OK. */
 fill(s,tok,0);ereq.nonce=900;trace_evicted=0;
 assert(!query_page_acquire(&ereq,&p,&c)&&c);assert(trace_evicted==1);
 assert(!live(tok[0])&&!ecat[0].refs);for(unsigned i=1;i<HOST_QUERY_PAGE_SESSIONS;i++)assert(live(tok[i])&&ecat[i].refs==1);
 query_page_release(p,0);
 ereq.token=tok[0];ereq.nonce=500;assert(query_page_acquire(&ereq,&p,&c)==EFS_ERR_STALE);
 ereq.limit=0;assert(!query_page_acquire(&ereq,&p,&c)&&!p&&!ecat[0].refs);
 /* Re-touching a stream protects it: stream 1 becomes the oldest after stream 0 is touched again. */
 fill(s,tok,0);ereq.token=tok[0];ereq.limit=1;ereq.nonce=500;clock_ms=3000;
 assert(!query_page_acquire(&ereq,&p,&c)&&!c);query_page_release(p,0);
 ereq.token=0;ereq.nonce=900;assert(!query_page_acquire(&ereq,&p,&c)&&c);query_page_release(p,0);
 assert(live(tok[0])&&!live(tok[1])&&!ecat[1].refs);
 /* Ties go to the lowest slot. */
 fill(s,tok,1);ereq.nonce=900;assert(!query_page_acquire(&ereq,&p,&c)&&c);query_page_release(p,0);
 assert(!live(tok[0])&&live(tok[1])&&!ecat[0].refs);
 /* A busy stream is never chosen, even when it is the oldest. */
 fill(s,tok,0);ereq.nonce=500;assert(!query_page_acquire(&ereq,&p,&c)&&!c);struct query_page_session *busy=p;busy->touched=1;
 ereq.token=0;ereq.nonce=900;assert(!query_page_acquire(&ereq,&p,&c)&&c);query_page_release(p,0);
 assert(live(tok[0])&&busy->busy&&!live(tok[1])&&!ecat[1].refs&&ecat[0].refs==1);query_page_release(busy,0);
 /* All busy: BUSY and nothing is evicted. */
 fill(s,tok,0);for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){ereq.token=tok[i];ereq.nonce=500+i;assert(!query_page_acquire(&ereq,&p,&c));}
 ereq.token=0;ereq.nonce=900;trace_evicted=0;assert(query_page_acquire(&ereq,&p,&c)==EFS_ERR_BUSY&&!trace_evicted);
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++)assert(ecat[i].refs==1);
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++)query_page_release(s[i],0);
 /* Only a fresh first page with a limit evicts: not a zero-limit open, a close or a continuation of a missing token. */
 fill(s,tok,0);ereq.nonce=900;
 ereq.limit=0;ereq.token=0x7700000000000001ull;assert(!query_page_acquire(&ereq,&p,&c)&&!p);
 ereq.limit=1;assert(query_page_acquire(&ereq,&p,&c)==EFS_ERR_STALE);
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++)assert(live(tok[i])&&ecat[i].refs==1);
 /* A refused reply admission: a close drops its stream, a first page too, a continuation keeps it. */
 fill(s,tok,0);ereq.token=tok[2];ereq.limit=0;ereq.nonce=502;assert(!query_page_acquire(&ereq,&p,&c)&&p&&!c);
 query_page_release(p,query_refused_clear(&ereq,c));assert(!live(tok[2])&&!ecat[2].refs);
 ereq.token=tok[3];ereq.limit=1;ereq.nonce=503;assert(!query_page_acquire(&ereq,&p,&c)&&p&&!c);
 query_page_release(p,query_refused_clear(&ereq,c));assert(live(tok[3])&&ecat[3].refs==1);
 ereq.token=0;ereq.nonce=901;assert(!query_page_acquire(&ereq,&p,&c)&&c);uint64_t ft=p->token;
 query_page_release(p,query_refused_clear(&ereq,c));assert(!live(ft));
 /* A full table with one expired stream: one expiry counted inside acquire, room made without eviction. */
 fill(s,tok,0);for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){if(i!=5){s[i]->touched=61100;}}
 clock_ms=61100;trace_expired=0;trace_evicted=0;ereq.token=0;ereq.limit=1;ereq.nonce=900;
 assert(!query_page_acquire(&ereq,&p,&c)&&c);query_page_release(p,0);
 assert(trace_expired==1&&!trace_evicted&&!live(tok[5])&&!ecat[5].refs);
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){if(i!=5){assert(live(tok[i])&&ecat[i].refs==1);}}
 /* Lease expiry is counted. */
 trace_expired=0;clock_ms+=70000;query_page_sweep(0);assert(trace_expired==HOST_QUERY_PAGE_SESSIONS);
 /* Evicting acquire racing a late close of the evicted token: the catalog is freed exactly once
  * (the free stub asserts refs>0, so a second free aborts), whichever of the two wins. */
 race_mode=1;
 for(int round=0;round<300;round++){
  fill(s,tok,0);g_victim=tok[0];pthread_t a,b;
  assert(!pthread_create(&a,NULL,evictor,NULL));assert(!pthread_create(&b,NULL,closer,NULL));
  assert(!pthread_join(a,NULL));assert(!pthread_join(b,NULL));
  /* Either order frees the victim's catalog once; if the close held it busy, the next oldest idle one went instead. */
  assert(!live(tok[0])&&!ecat[0].refs);unsigned gone=0;
  for(unsigned i=1;i<HOST_QUERY_PAGE_SESSIONS;i++){assert(live(tok[i])==(ecat[i].refs==1));gone+=!live(tok[i]);}
  assert(gone<=1);
 }
 race_mode=0;query_page_sweep(1);
}
int main(void){
 struct query_page_session *slots[HOST_QUERY_PAGE_SESSIONS],*p;int created;
 uint64_t tokens[HOST_QUERY_PAGE_SESSIONS];struct efs_query_catalog catalog={0};
 assert(!query_page_acquire(&req,&p,&created)&&created);uint64_t first=p->token;
 /* A reserved slot holds no global lock: a different stream can progress. */
 pthread_t t;assert(!pthread_create(&t,NULL,independent,NULL));assert(!pthread_join(t,NULL));
 assert(query_page_acquire(&req,&slots[0],&created)==EFS_ERR_BUSY);
 req.token=first;req.limit=0;assert(query_page_acquire(&req,&slots[0],&created)==EFS_ERR_BUSY);
 req.token=0;req.limit=1;
 p->view.catalog=&catalog;catalog.refs++;query_page_release(p,0);
 assert(!query_page_acquire(&req,&p,&created)&&!created&&p->token==first);query_page_release(p,0);
 for(unsigned i=0;i<HOST_QUERY_PAGE_SESSIONS;i++){
  req.nonce=i;assert(!query_page_acquire(&req,&slots[i],&created));
  tokens[i]=slots[i]->token;
  for(unsigned j=0;j<i;j++)assert(tokens[j]!=tokens[i]);
  if(created){slots[i]->view.catalog=&catalog;catalog.refs++;}
  query_page_release(slots[i],0);
 }
  req.nonce=0;req.token=tokens[0];req.base.uid=101;
 assert(query_page_acquire(&req,&p,&created)==EFS_ERR_ACCES);
 req.limit=0;assert(query_page_acquire(&req,&p,&created)==EFS_ERR_ACCES);
 req.limit=1;req.base.uid=100;
 assert(!query_page_acquire(&req,&p,&created)&&!created);
 clock_ms+=60001;query_page_sweep(0);assert(p->token==tokens[0]); /* busy pin cannot expire */
 assert(catalog.refs==1);query_page_release(p,0);
 req.token=tokens[1];req.nonce=1;assert(query_page_acquire(&req,&p,&created)==EFS_ERR_STALE);
 req.token=tokens[0];req.nonce=0;assert(!query_page_acquire(&req,&p,&created));query_page_release(p,1);
 assert(!catalog.refs);assert(query_page_acquire(&req,&p,&created)==EFS_ERR_STALE);
 req.limit=0;
 for(unsigned callback=0;callback<4;callback++){
  p=(void*)1;created=1;assert(!query_page_acquire(&req,&p,&created) && !p && !created);
  query_page_release(p,1);assert(!catalog.refs);
 }
 req.limit=1;assert(query_page_acquire(&req,&p,&created)==EFS_ERR_STALE);
 req.token=0;assert(!query_page_acquire(&req,&p,&created)&&created&&p->token!=first);
 query_page_release(p,0);query_page_sweep(1);
 evict_cases();
 puts("query streams: independent progress, 16-slot bound, identity/token isolation, same-open reuse, busy/idle expiry and balanced catalog release PASS");
}
'''
cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'), '-pthread']
def run(production, td, name):
    p = Path(td) / (name + '.c'); p.write_text(head + production + tail); exe = p.with_suffix('')
    subprocess.run(cc + [str(p), '-o', str(exe)], check=True)
    return subprocess.run([str(exe)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode
MUTANTS = [  # (name, production text, replacement): each must make the test abort
    ('evict-busy', '!p->busy && (!victim || p->touched<victim->touched)', '(!victim || p->touched<victim->touched)'),
    ('evict-newest', 'p->touched<victim->touched', 'p->touched>victim->touched'),
    ('tie-highest', 'p->touched<victim->touched', 'p->touched<=victim->touched'),
    ('evict-any-request', '!session && !empty && !req->token && req->limit', '!session && !empty'),
    ('evict-continuation', '!session && !empty && !req->token && req->limit', '!session && !empty && req->limit'),
    ('evict-before-room', '!session && !empty && !req->token && req->limit', '!session && !req->token && req->limit'),
    ('no-empty-assign', 'retired[count++]=query_page_clear(victim);empty=victim;', 'retired[count++]=query_page_clear(victim);'),
    ('refused-close-kept', 'return created || (!req->limit && req->token);', 'return created || (0 && req->token);'),
    ('evict-never', '!session && !empty && !req->token && req->limit', '0'),
]
with tempfile.TemporaryDirectory(prefix='efs-query-streams-') as td:
    assert run(prod, td, 'test') == 0
    for name, old, new in MUTANTS:
        assert prod.count(old) == 1, name
        assert run(prod.replace(old, new), td, 'mutant') != 0, 'mutant survived: ' + name
# The clock is read under the lock (a release stamping `touched` between an earlier read and the lock would wrap
# the unsigned idle time): the fake clock has no seam between the two, so the order is asserted on the source.
body = prod[prod.index('static int query_page_acquire'):prod.index('static void query_page_release')]
assert body.index('pthread_mutex_lock(&query_page_mu)') < body.index('query_mono_ms()')
# The reply-admission refusal of a close lives in the handler, outside the compiled slice.
assert 'query_page_release(session,query_refused_clear(req,created));return EFS_ERR_BUSY;' in s
print('query streams: evicts the least recently touched idle stream for a fresh first page only; mutants killed')
