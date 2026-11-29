#!/usr/bin/env python3
"""K201 unit: a REPORT's claimed size never covers a byte this client accepted, has not published, and no published
size covers yet (rule a2, D70); the records past that byte wait.

Runs the production claim, hold, cut walk and discard from write.c and the published-size table from ops.c over a
small cache (2 shards, so a cut more than 2 chunks up takes the table walk). The listed checks: a chunk dirty, in
flight, landed but not in the REPORT, or rewritten behind a landed object; overwrites below the published size; a
unit held whole; this client's truncate; the forced unmount's discard; the epoch rule of the published size; a claim
raising nothing after a cut; an owed O_APPEND end clamped to the cut; the ends a snapshot and its landing keep; the
table, the walk and the discard from three threads at once (checked under EFS_TEST_TSAN=1). Not covered here: a file
written by several clients, a partly applied REPORT, and anything mounted.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K201_WRITE_SOURCE', root / 'src/client/write.c')).read_text()
ops = (root / 'src/client/ops.c').read_text()


def fn(name, text=src):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


a = ops.index('#define EPOCH_BUCKETS')
table = ops[a:ops.index('static void epoch_seen_raise', a)].replace('static int g_epoch_seen_lost;', 'static int g_epoch_seen_lost __attribute__((unused));')
table += '\n'.join(fn(n, ops) for n in (
    'efs_client_published_note', 'efs_client_published_round', 'efs_client_published_raise', 'efs_client_published_cut',
    'efs_client_lost_note',
    'efs_client_published'))
a = src.index('struct size_owed {')
product = src[a:src.index('static struct size_owed **report_owed_find', a)]
a = src.index('struct cut_carried {')
product += src[a:src.index('};', a) + 3] + fn('cut_carried_cmp')
product += '\n'.join(fn(n) for n in (
    'report_owed_find', 'report_owed_unlink', 'efs_client_append_reserved', 'efs_client_append_closed',
    'report_owed_keep', 'report_owed_claim', 'dcache_written_end', 'report_written_end', 'report_hold_file', 'dcache_unpublished_at',
    'dcache_unpublished_from', 'report_cut_files', 'report_size_hash', 'report_claim_sizes', 'efs_dcache_discard_dirty'))
# The ends the cut reads are kept by the snapshot and by its landing, a statement inside dcache_put_now_budgeted.
product += '\nstatic uint64_t g_dcache_seq;\n' + fn('dcache_seq_next')
a = src.index('de->object_seq = snap_seq;\n') + len('de->object_seq = snap_seq;\n')
product += '\nstatic void landed_end(struct dcache_ent *de, uint64_t snap_seq)\n{\n' + src[a:src.index('de->object_span_base_gen', a)] + '}\n'
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS 131072ull
#define DCACHE_SLOTS 128u
#define DCACHE_SHARDS 2u
struct report_held {efs_ino_t ino; uint32_t ci;};
struct unit_sent {efs_ino_t ino; uint32_t lo, hi; uint64_t version;};
struct dcache_ent {efs_ino_t ino; uint32_t ci, len, wend, stored_end, snap_end, snapshots; int dirty; void *writer;
 uint64_t object_gen, object_seq, snap_seq, committed_object, committed_seq; struct dcache_ent *next;};
static struct {struct dcache_ent e[DCACHE_SLOTS]; pthread_mutex_t shard[DCACHE_SHARDS];
 uint64_t pressure_slots[DCACHE_SHARDS][DCACHE_SLOTS/DCACHE_SHARDS/64];} g_dcache;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci){(void)ino;return ci%DCACHE_SLOTS;}
static pthread_mutex_t *dcache_mu(uint32_t s){return &g_dcache.shard[s%DCACHE_SHARDS];}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci){
 for(struct dcache_ent *e=&g_dcache.e[s];e;e=e->next)if(e->ino==ino&&e->ci==ci)return e;
 return NULL;}
static uint64_t data_chunk_size(void){return CS;}
static int efs_writer_state_owned(const void *w){return w!=NULL;}
static void dcache_ensure(void){}
static void dcache_log_discard(const struct dcache_ent *e,const char *c){(void)e;(void)c;}
static void dcache_note_dirty_bytes(int64_t d){(void)d;}
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)e;(void)s;}
static void dcache_pin_release(struct dcache_ent *e){(void)e;}
static pthread_mutex_t g_epoch_mu[64];
''' + table + product + r'''
static const char *what;static unsigned failures;
#define CHECK(x) do{if(!(x)){printf("K201 FAIL %s: %s\n",what,#x);failures++;}}while(0)
static struct dcache_ent *entry(efs_ino_t ino,uint32_t ci){return dcache_find_meta(dcache_slot(ino,ci),ino,ci);}
static struct dcache_ent *add(efs_ino_t ino,uint32_t ci,uint32_t wend){
 uint32_t s=dcache_slot(ino,ci);struct dcache_ent *e=&g_dcache.e[s];
 if(e->ino){struct dcache_ent *n=calloc(1,sizeof(*n));assert(n);n->next=e->next;e->next=n;e=n;}
 e->ino=ino;e->ci=ci;e->wend=wend;
 g_dcache.pressure_slots[s%DCACHE_SHARDS][s/DCACHE_SHARDS/64]|=1ull<<(s/DCACHE_SHARDS%64);
 return e;}
/* The chunk states. Written, never put; its first PUT in flight; landed, not yet reported; applied. */
static void dirty(efs_ino_t ino,uint32_t ci,uint32_t n){add(ino,ci,n)->dirty=1;}
static void flying(efs_ino_t ino,uint32_t ci,uint32_t n){struct dcache_ent *e=add(ino,ci,n);e->snapshots=1;e->snap_seq=1;}
static struct dcache_ent *landed(efs_ino_t ino,uint32_t ci,uint32_t n){struct dcache_ent *e=add(ino,ci,n);
 e->object_gen=100+ci;e->object_seq=e->snap_seq=1;e->stored_end=n;return e;}
struct round {struct efs_chunk_rec c[8];uint64_t seq[8],cap[2];uint32_t n,nsent,nheld;struct efs_ino_size_rec ir[2];
 struct unit_sent sent[8];struct report_held *held;};
static void begin(const char *name){what=name;
 for(uint32_t s=0;s<DCACHE_SLOTS;s++)for(struct dcache_ent *e=g_dcache.e[s].next,*n;e;e=n){n=e->next;free(e);}
 memset(g_dcache.e,0,sizeof(g_dcache.e));memset(g_dcache.pressure_slots,0,sizeof(g_dcache.pressure_slots));
 efs_client_published_cut(7,0);efs_client_published_cut(9,0);efs_client_append_closed(7);}
/* A REPORT carrying the landed chunks `ci` of file 7 (each its own unit, or one unit `joined`) and chunk 0 of file 9. */
static int joined;
static void report(struct round *r,const uint32_t *ci,uint32_t n){
 free(r->held);memset(r,0,sizeof(*r));
 if(!entry(9,0))landed(9,0,4096);
 for(uint32_t i=0;i<n;i++){r->c[i].ino=7;r->c[i].chunk_index=ci[i];r->c[i].chunk_generation=entry(7,ci[i])->object_gen;
  r->sent[i]=(struct unit_sent){7,ci[i],ci[i],i+1};}
 r->c[n].ino=9;r->c[n].chunk_generation=entry(9,0)->object_gen;r->sent[n]=(struct unit_sent){9,0,0,99};
 r->n=r->nsent=n+1;
 if(joined){r->sent[0]=(struct unit_sent){7,ci[0],ci[n-1],1};r->sent[1]=r->sent[n];r->nsent=2;}
 r->ir[0].ino=7;r->ir[1].ino=9;if(!r->cap[0])r->cap[0]=r->cap[1]=1ull<<30;
 uint32_t files=report_claim_sizes(r->c,r->seq,&r->n,r->ir,r->cap,2,r->sent,&r->nsent,&r->held,&r->nheld);
 CHECK(files==2&&r->ir[1].ino==9&&r->ir[1].size==4096); /* the other file is never touched */
}
static int carries(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->n;i++)if(r->c[i].ino==7&&r->c[i].chunk_index==ci)return 1;
 return 0;}
static int unit(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->nsent;i++)if(r->sent[i].ino==7&&r->sent[i].lo==ci)return 1;
 return 0;}
static uint64_t pub(void){uint64_t lost;return efs_client_published(7,&lost);}
/* Beside report(): server replies, this mount's truncates and discards, for ThreadSanitizer. */
static void *replies(void *arg){
 for(uint64_t k=1;k<=4000;k++){uint64_t lost;efs_client_published_round();efs_client_published_note(7,k/500,k*64);
  efs_client_published_raise(7,k*32);if(!(k%97))efs_client_published_cut(7,k);efs_client_lost_note(8,k,k+1);
  (void)efs_client_published(7,&lost);}
 return arg;}
static void *discards(void *arg){
 for(int k=0;k<2000;k++){uint32_t s=dcache_slot(7,1);pthread_mutex_lock(dcache_mu(s));
  dcache_find_meta(s,7,1)->dirty=1;pthread_mutex_unlock(dcache_mu(s));efs_dcache_discard_dirty("unit");}
 return arg;}
int main(void){
 for(int i=0;i<64;i++)pthread_mutex_init(&g_epoch_mu[i],NULL);
 for(uint32_t i=0;i<DCACHE_SHARDS;i++)pthread_mutex_init(&g_dcache.shard[i],NULL);
 struct round r={0};const uint32_t high[2]={1,2},one[1]={1},ends[2]={0,2},both[2]={0,1};
 /* A new file: chunk 0 not stored, chunks 1 and 2 landed. A second mount, or any reader after a killed writer,
  * must never see a size past byte 0. Dirty, first PUT in flight, or landed but not in this REPORT: the same. */
 for(int state=0;state<3;state++){
  begin(state==0?"extension-dirty":state==1?"extension-in-flight":"extension-not-carried");
  if(state==0)dirty(7,0,CS);else if(state==1)flying(7,0,CS);else landed(7,0,CS);
  landed(7,1,CS);landed(7,2,CS);report(&r,high,2);
  CHECK(r.ir[0].size==0&&!carries(&r,1)&&!carries(&r,2)&&!unit(&r,1)&&!unit(&r,2)&&r.nheld==2);
  CHECK(r.n==1&&r.c[0].ino==9&&r.nsent==1&&r.sent[0].ino==9); /* only the other file's go */
 }
 /* The shape of the ior runs: a stored chunk, a lost one, a stored one. */
 begin("middle");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);report(&r,ends,2);
 CHECK(r.ir[0].size==CS&&carries(&r,0)&&unit(&r,0)&&!carries(&r,2)&&!unit(&r,2)&&r.nheld==1&&r.held[0].ci==2);
 /* A cut beyond the first probed chunks is found by the table walk. */
 const uint32_t far[2]={3,40};
 begin("walk");efs_client_published_note(7,0,3*CS);landed(7,3,CS);dirty(7,20,CS);landed(7,40,CS);report(&r,far,2);
 CHECK(r.ir[0].size==4*CS&&carries(&r,3)&&!carries(&r,40));
 /* Chunk 1 landed with 100 bytes and 4096 were written: the landed object goes and the size stops at its end,
  * whether the rest is still dirty or its PUT is in flight. */
 for(int fly=0;fly<2;fly++){
  begin(fly?"short-landing-in-flight":"short-landing");landed(7,0,CS);
  {struct dcache_ent *e=landed(7,1,100);e->wend=4096;if(fly){e->snapshots=1;e->snap_seq=2;}else e->dirty=1;}
  report(&r,both,2);CHECK(r.ir[0].size==CS+100&&carries(&r,0)&&carries(&r,1)&&!r.nheld);
 }
 /* An applied chunk is no cut, whatever lies above it. */
 begin("applied");{struct dcache_ent *e=landed(7,0,CS);e->committed_object=e->object_gen;e->committed_seq=e->object_seq;
  e->wend=0;}landed(7,1,CS);efs_client_published_round();efs_client_published_raise(7,CS);report(&r,one,1);CHECK(r.ir[0].size==2*CS&&!r.nheld);
 /* Below the published size (an overwrite, or a hole): nothing is held. */
 begin("below-published");efs_client_published_note(7,0,4*CS);dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 report(&r,high,2);CHECK(carries(&r,1)&&carries(&r,2)&&!r.nheld&&r.ir[0].size==3*CS);
 /* A unit is held whole: chunks 0..2 are one, the cut is in chunk 2's span. */
 const uint32_t three[2]={0,2};
 begin("unit");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);joined=1;report(&r,three,2);joined=0;
 CHECK(r.nheld==2&&!carries(&r,0)&&r.ir[0].size==0);
 /* This client's own truncate still lowers the claim. */
 begin("truncate");landed(7,0,CS);landed(7,1,CS);memset(&r.cap,0,sizeof(r.cap));
 {const uint32_t two[2]={0,1};report(&r,two,2);CHECK(r.ir[0].size==2*CS);
  r.cap[0]=50;uint32_t files=report_claim_sizes(r.c,r.seq,&r.n,r.ir,r.cap,2,r.sent,&r.nsent,&r.held,&r.nheld);
  CHECK(files==2&&r.ir[0].size==50);}
 /* The forced unmount gives chunk 0 up, then reports once more: still nothing past byte 0. */
 begin("discard");dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 efs_dcache_discard_dirty("unit");CHECK(!entry(7,0)->dirty);memset(&r.cap,0,sizeof(r.cap));
 report(&r,high,2);CHECK(r.ir[0].size==0&&r.nheld==2);
 report(&r,high,2);CHECK(r.ir[0].size==0); /* and it stays so */
 efs_client_published_cut(7,0);report(&r,high,2);CHECK(r.ir[0].size==3*CS); /* truncated away: no longer lost */
 /* The part of a chunk that landed before the lost rewrite still counts. */
 begin("discard-short");{struct dcache_ent *e=landed(7,0,100);e->wend=4096;e->dirty=1;}landed(7,1,CS);
 efs_dcache_discard_dirty("unit");report(&r,both,2);CHECK(r.ir[0].size==100&&carries(&r,0)&&!carries(&r,1));
 /* A given-up overwrite below the published size changes nothing. */
 begin("discard-below");efs_client_published_note(7,0,4*CS);dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 efs_dcache_discard_dirty("unit");report(&r,high,2);CHECK(r.ir[0].size==3*CS&&!r.nheld);
 /* More records than the stack holds, out of order, another file's between them: each landed chunk still counts as
  * carried, found by chunk, and the one the REPORT does not carry is the cut. */
 begin("many");{static struct efs_chunk_rec many[200];static uint64_t seqs[200];uint32_t nsent=0;
  struct efs_ino_size_rec two[2];uint64_t cap[2];struct report_held *held=NULL;
  for(uint32_t ci=0;ci<100;ci++)landed(7,ci,CS);
  for(int gone=0;gone<2;gone++){uint32_t n=0,nheld=0;
   for(uint32_t i=100;i--;){many[n].ino=9;many[n++].chunk_index=i;
    many[n].ino=7;many[n].chunk_index=i;many[n++].chunk_generation=100+i;}
   if(gone)many[2*(99-90)+1].chunk_generation=0;
   two[0].ino=9;two[1].ino=7;cap[0]=cap[1]=100*CS;
   CHECK(report_cut_files(many,seqs,&n,two,cap,2,NULL,&nsent,&held,&nheld)==2);
   CHECK(two[0].size==UINT64_MAX&&two[1].size==(gone?90*CS:UINT64_MAX)); /* each file's cut, for its claim */
   CHECK(nheld==(gone?10u:0u)&&n==200-nheld);}
  free(held);}
 /* The published size: an applied claim raises it, a newer content epoch replaces it, an older reply is ignored. */
 begin("published");efs_client_published_note(8,1,500);efs_client_published_note(8,1,200);
 {uint64_t lost;CHECK(efs_client_published(8,&lost)==500&&lost==UINT64_MAX);
  efs_client_published_note(8,2,100);CHECK(efs_client_published(8,&lost)==100);
  efs_client_published_note(8,1,900);CHECK(efs_client_published(8,&lost)==100);
  efs_client_published_round();efs_client_published_raise(8,300);CHECK(efs_client_published(8,&lost)==300&&pub()==0);}
 /* A claim chosen before the file was cut (this mount's truncate, or a newer epoch seen) raises nothing; the cut of
  * another file does not matter. */
 begin("raise-after-truncate");efs_client_published_round();efs_client_published_cut(7,10);
 efs_client_published_raise(7,5*CS);CHECK(pub()==10);
 efs_client_published_round();efs_client_published_note(7,1,20);efs_client_published_raise(7,5*CS);CHECK(pub()==20);
 efs_client_published_round();efs_client_published_cut(9,0);efs_client_published_raise(7,CS);CHECK(pub()==CS);
 /* An owed O_APPEND end passes the cut no more than the claim does, and is still owed afterwards. */
 begin("owed-past-cut");efs_client_append_reserved(7,1);
 {uint64_t ep;report_owed_claim(7,5*CS,&ep);report_owed_keep(7);}
 landed(7,0,CS);dirty(7,1,CS);{const uint32_t zero[1]={0};report(&r,zero,1);}
 CHECK(r.ir[0].size==CS&&r.ir[0].owed_end==CS&&r.ir[0].owed_epoch==1);
 begin("owed-cut-at-0");efs_client_append_reserved(7,2);
 {uint64_t ep;report_owed_claim(7,5*CS,&ep);report_owed_keep(7);}
 dirty(7,0,CS);landed(7,1,CS);report(&r,one,1);
 CHECK(r.ir[0].size==0&&r.ir[0].owed_end==0&&r.ir[0].owed_epoch==0);
 entry(7,0)->dirty=0;entry(7,0)->wend=0;report(&r,one,1);CHECK(r.ir[0].owed_end==5*CS&&r.ir[0].owed_epoch==2);
 /* An older snapshot's landing leaves the stored end; the newest sets it to what that snapshot copied. */
 begin("stored-end");{struct dcache_ent *e=add(7,0,100);uint64_t first=dcache_seq_next(e);CHECK(e->snap_end==100);
  landed_end(e,first);CHECK(e->stored_end==100);
  e->wend=4096;uint64_t second=dcache_seq_next(e);CHECK(e->snap_end==4096&&e->stored_end==100);
  landed_end(e,first);CHECK(e->stored_end==100);landed_end(e,second);CHECK(e->stored_end==4096);}
 begin("threads");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);landed(9,0,4096); /* every chunk exists first */
 {pthread_t other[2];CHECK(!pthread_create(&other[0],NULL,replies,NULL));CHECK(!pthread_create(&other[1],NULL,discards,NULL));
  for(int k=0;k<2000;k++)report(&r,ends,2);
  CHECK(!pthread_join(other[0],NULL));CHECK(!pthread_join(other[1],NULL));}
 free(r.held);begin("end");
 if(failures){printf("K201 ordered size FAIL: %u checks\n",failures);return 1;}
 puts("K201 ordered size PASS: no claim past an accepted byte that is neither stored nor published");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k201-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   '-I' + str(root / 'include'), str(c), '-o', str(exe)] + cflags(), check=True)
    sys.exit(subprocess.run(wrap() + [str(exe)]).returncode)
