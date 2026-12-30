#!/usr/bin/env python3
"""K114 fix 2: the read-only receive sites that call the reply-wait hook (unit part; the live part is test_k114_read_sites_live.py).

The production text of efs_client_rpc_getchunks_fileid and query_snapshot_rpc (src/client/inode_rpc.c) is compiled with
stubbed transport: the member is silent (every receive fails, as after a cut), and the stub records each call.
Usage: test_k114_read_sites.py getchunks|query|pinned|report|mkdir|bounded (one scenario each):
 getchunks  the hook runs once per attempt, on the connection just sent to and before its receive;
 query      an unpinned query snapshot calls the hook before its receive, then repeats on another voter (skip = failed node);
 pinned     a query pinned to a token's node is not cut (its failed receive is returned, not repeated);
 report     K106: a REPORT with a publication id through rpc_send_recv_dual_once, with the bound the real caller sets (the default
            or more) or none, calls the hook once per attempt and after the cut repeats the same bytes on the other dual voter
            (the late copy is refused at apply, K122); without a publication id, or with a shorter bound, it never calls the
            hook; and the hook is called from exactly ten places in
            the whole file (rpc_send_recv_shard_once, efs_client_rpc_getchunks_fileid, query_snapshot_rpc, rpc_send_recv_dual_once, rpc_mkfs_exchange, efs_client_rpc_readdir_cur, and since K106 efs_client_rpc_writer_view, efs_client_rpc_lane_writer_view and efs_client_rpc_publication,
            and since K263 efs_client_rpc_getattr_recv, whose failed receive makes the read run its serial sequence):
            any other receive (lane bootstrap, publication retire, revoke ladder, mutations) that gains a call fails here;
 mkdir      K114 fix 3: an identified INODE_CREATE (a directory) through rpc_send_recv_dual_once calls the hook once per attempt,
            and after the cut repeats on the other dual voter with the same op-id bytes;
 view, lane_view, publication  K106: the writer view, the lane writer view and the publication submit/status call the hook once per
            attempt before the receive, then repeat on another voter (the cut member is down for the next pick) instead of waiting
            out the transport timeout or returning the error; a publication retire (query_only=2) is not cut;
 bounded    K114 fix 3: the same request with a bound of its own (recv_ms > 0) is not cut (the probe must not outlast it)."""
from pathlib import Path
import os,re,shlex,subprocess,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent));from sanitize_env import cflags,wrap
case=sys.argv[1];assert case in('getchunks','query','pinned','report','mkdir','bounded','view','lane_view','publication'),case
root=Path(__file__).resolve().parents[1];r=(root/'src/client/inode_rpc.c').read_text()
def cut(t,x,y):
 """text from the definition of x (not a prototype or a call) to the next y"""
 i=t.index(x)
 while t.index('{',i)>t.index(';',i)or t[t.rindex('\n',0,i)+1:i].strip():i=t.index(x,i+1)
 return t[i:t.index(y,i)]
if case=='report':
 # every call of the hook in the whole file, with its enclosing function: exactly the covered sites, no other
 body=re.sub(r'/\*.*?\*/','',r,flags=re.S);body=re.sub(r'//[^\n]*','',body)
 found=[]
 for m in re.finditer(r'efs_client_conn_await_reply\(',body):
  fns=re.findall(r'^[A-Za-z_][\w \*]*?\b(\w+)\([^;{]*?\)\s*\{',body[:m.start()],flags=re.M|re.S)
  found.append(fns[-1])
 want=['efs_client_rpc_readdir_cur','rpc_send_recv_shard_once','efs_client_rpc_getchunks_fileid','query_snapshot_rpc','rpc_send_recv_dual_once','rpc_mkfs_exchange',
       'efs_client_rpc_writer_view','efs_client_rpc_lane_writer_view','efs_client_rpc_publication','efs_client_rpc_getattr_recv']
 assert sorted(found)==sorted(want),(found,want)
 # who may send a raw-cut exchange (K106 round 4): the helper's callers, the callers of session_command_reply, the
 # session sub-commands, and the only two senders of RAFT_MKFS. session_revoke_submit cuts a DELEGATE only (K488: judged
 # by the revision it names); its BEGIN and the rest of the ladder stay RAW: a BEGIN must never be cut and repeated (a late BEGIN after FINISH raises the epoch again, src/meta/session.c).
 def callers(pat):
  return sorted({re.findall(r'^[A-Za-z_][\w \*]*?\b(\w+)\([^;{]*?\)\s*\{',body[:m.start()],flags=re.M|re.S)[-1] for m in re.finditer(pat,body)})
 got=callers(r'(?<!int )\brpc_mkfs_exchange\(')
 assert got==sorted(['rpc_put_ticket','session_command_reply','efs_client_rpc_degraded_mark','delegation_query',
                     'efs_client_delegation_unpark','session_revoke_submit']),('helper callers',got)   # K236 W2: ends this mount's own waits at a member; repeating it changes nothing
 got=callers(r'(?<!int )\bsession_command_reply\(')
 assert got==sorted(['session_owner_view','efs_client_rpc_identity_revoked','efs_client_rpc_lease_edge','publication_session_command']),('session_command_reply callers',got)
 got=callers(r'(?<!int )\bpublication_session_command\(')
 assert got==sorted(['session_start_once','efs_client_rpc_publication_session']),('publication_session_command callers',got)
 got=sorted(set(re.findall(r'EFS_MD_SESS_[A-Z_]+',body))-{'EFS_MD_SESS_LEASE_EDGE_LEN'})
 assert got==sorted(['EFS_MD_SESS_CREATE','EFS_MD_SESS_REGISTER','EFS_MD_SESS_ESTABLISH','EFS_MD_SESS_REGISTER_ESTABLISH',
                     'EFS_MD_SESS_LEASE_EDGE_DEFERRED','EFS_MD_SESS_LEASE_PROBE_DEFERRED','EFS_MD_SESS_DELEGATE']),('session sub-commands',got)
 got=callers(r'\bEFS_MSG_RAFT_MKFS\b')
 assert got==sorted(['rpc_mkfs_exchange','session_revoke_submit']),('RAFT_MKFS senders',got)
 sr=cut(body,'static int session_revoke_submit(','\n}\n')
 assert 'payload[2]==EFS_MD_SESS_DELEGATE ?\n            rpc_mkfs_exchange(' in sr and sr.count('rpc_mkfs_exchange')==1 and 'efs_client_conn_await_reply' not in sr and 'efs_conn_send_msg(conn,EFS_MSG_RAFT_MKFS' in sr,'only DELEGATE may be cut'
CC=shlex.split(os.environ.get('CC','cc'))

def build2(code):
 with tempfile.TemporaryDirectory(prefix='efs-k106-views-') as d:
  p=Path(d)/'t.c';p.write_text(code)
  subprocess.run(CC+['-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'),'-pthread']+cflags()+['-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
  q=subprocess.run(wrap()+[str(p.with_suffix(''))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
  print(q.stdout,end='');assert q.returncode==0,(q.returncode,q.stderr)
if case in('view','lane_view','publication'):
 fnname={'view':'int efs_client_rpc_writer_view(','lane_view':'int efs_client_rpc_lane_writer_view(','publication':'int efs_client_rpc_publication('}[case]
 end={'view':'static int rpc_writer_retry_pause(unsigned attempt)\n{','lane_view':'int efs_client_rpc_lane_bootstrap(','publication':'\n}\n'}[case]
 full_stub='int efs_client_node_full_unheld(efs_node_id_t n){(void)n;return 0;}\n' # K387: no member is full here
 fn=full_stub+cut(r,'static struct efs_conn *rpc_hint_or_voter(','static int rpc_send_recv_dual(uint8_t type')+'\n'+cut(r,fnname,end)
 if case=='publication':fn+='\n}\n'
 call={'view':'struct efs_msg_inode_writer_view_reply o;int rc=efs_client_rpc_writer_view(5,1,0,&o);',
       'lane_view':'struct efs_msg_lane_writer_view_reply o;int rc=efs_client_rpc_lane_writer_view(5,1,0,1<<20,&o);',
       'publication':'struct efs_msg_publication rq;struct efs_msg_publication_reply o;memset(&rq,0,sizeof rq);int rc=efs_client_rpc_publication(&rq,QO,&o);'}[case]
 code=r"""
#include "client_internal.h"
#include "efs/kv_key.h"
#include "efs/publication.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int calls,past,order[64],on,picked[8],npick,down[3];
static struct efs_conn c1,c2;
static void vic_mut(efs_ino_t i){(void)i;}
uint32_t efs_kv_lane_shard(efs_ino_t i,uint8_t l){(void)i;(void)l;return 0;}
int efs_chunk_size_valid(uint32_t c){(void)c;return 1;}
static int rpc_status_to_efs(int s){return s;}
static int rpc_writer_retry_pause(unsigned a){(void)a;return EFS_OK;}
struct efs_client g_client;
static int forgets;
static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 3;}   /* two voters */
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;forgets++;}
int efs_client_rpc_past_deadline(void){return ++past>2;}   /* two attempts, then the deadline ends the loop */
int efs_client_session_check(void){return EFS_OK;}
uint32_t efs_client_degraded_flags(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;return 0;}
void efs_client_degraded_drop(efs_ino_t i,uint32_t c,uint64_t g){(void)i;(void)c;(void)g;}
void efs_client_session_fence(int rc){(void)rc;}
int efs_publication_from_request(const struct efs_msg_publication *q,struct efs_meta_pub *p){(void)q;(void)p;return EFS_OK;}
int efs_publication_digest(const struct efs_meta_pub *p,uint8_t d[EFS_HASH_SIZE]){(void)p;(void)d;return EFS_OK;}
/* like the real owner pick: the first voter not marked down; the hook marks a silent member down */
static struct efs_conn *raft_voter_conn_skip(uint32_t sh,efs_node_id_t *n,efs_node_id_t skip){(void)sh;(void)skip;*n=down[1]?2:1;picked[npick++]=(int)*n;return *n==1?&c1:&c2;}
int efs_client_node_is_down(efs_node_id_t n){return down[n];}
#define efs_client_node_avoid efs_client_node_is_down
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &c2;}
static void rpc_retry_peer(uint32_t sh,efs_node_id_t n,efs_node_id_t *t,efs_node_id_t *s,int f){(void)sh;(void)f;*t=0;*s=n;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;order[on++]='s';return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){assert(c==(n==1?&c1:&c2));order[on++]='h';calls++;down[n]=1;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;(void)t;(void)p;(void)l;order[on++]='r';return -1;}
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;order[on++]='d';}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
"""+fn+r"""
static void expect(const char *s){order[on]=0;char got[64];int i=0;for(;i<on;i++)got[i]=(char)order[i];got[i]=0;
 if(strcmp(got,s)){fprintf(stderr,"order %s want %s\n",got,s);exit(1);}}
int main(void){
 """+call+r"""
 if(QO==2){assert(rc==EFS_ERR_NET);expect("srd");assert(calls==0);}
 else{assert(rc==EFS_ERR_BUSY);expect("shrdshrd");assert(calls==2&&npick==2&&picked[0]==1&&picked[1]==2);}
 assert(forgets==0);   /* a silent member is a failed receive, not a hintless refusal: no noted leader is forgotten */
 puts("client read sites: scenario PASS");return 0;}
"""
 for qo in ((0,1,2) if case=='publication' else (0,)):
  build2(code.replace('QO',str(qo)))
 sys.exit(0)

DUAL=case in('report','mkdir','bounded')
if case == 'query':
 # Execute the real delegation query and exchange bodies. The watcher NEXT
 # must move off a stopped member without changing its exact cursor/opid.
 # These additional controls retain every original snapshot-query case below.
 exchange = cut(r, 'static int rpc_mkfs_exchange(', '\n}\n') + '\n}\n'
 raw_revoke = cut(r, 'static int session_revoke_submit(', '\n}\n') + '\n}\n'
 query = cut(r, 'static int park_at(', '\n}\n') + '\n}\n' + cut(r, 'static int delegation_query(', '\n}\n') + '\n}\n'
 query = 'static pthread_mutex_t parked_mu = PTHREAD_MUTEX_INITIALIZER;\nstatic efs_node_id_t parked[2];\nstatic int unparked;\nint efs_client_conn_park_take(efs_node_id_t n) { (void)n; return 1; }\nvoid efs_client_conn_park_give(efs_node_id_t n) { (void)n; }\n' + query
 query = cut(r, 'static uint32_t raft_group_voters(', '\n}\n') + '\n}\nstatic void rpc_note_leader(uint8_t g, efs_node_id_t n) { (void)g; (void)n; }\n' + query
 build2(r'''
#include "client_internal.h"
#include "efs/raft.h"
#include "efs/meta_cmd.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
static struct efs_conn connections[4];
static int scenario, sends, receives, hooks, drops, releases, pauses, past, last_node;
static int targeted, picked[16], npicked;
static uint8_t first[1 + EFS_MD_DELEGATION_QUERY_LEN];
static uint32_t expected_shard;
static char order[64];
static unsigned order_n;
static void event(char c) { assert(order_n < sizeof(order)-1); order[order_n++]=c; }
int efs_client_rpc_past_deadline(void) { return past; }
static int rpc_writer_retry_pause(unsigned attempt)
{
    assert(attempt < 8); pauses++;
    return scenario == 10 ? EFS_ERR_BUSY : EFS_OK;
}
static struct efs_conn *raft_voter_conn_skip(uint32_t sh, efs_node_id_t *n, efs_node_id_t skip)
{
    assert(sh == expected_shard);
    if (scenario == 11) return NULL;
    *n = skip ? (scenario == 12 ? 3 : 2) : 1;
    picked[npicked++] = *n;
    return &connections[*n];
}
struct efs_conn *efs_client_conn_get(efs_node_id_t n)
{
    assert(n == 2); targeted++;
    return scenario == 12 ? NULL : &connections[n];
}
static void rpc_retry_peer(uint32_t sh, efs_node_id_t n, efs_node_id_t *target,
                            efs_node_id_t *skip, int failed)
{
    assert(sh == expected_shard && n && n <= 3);
    assert(failed == 0 || failed == 1);
    *target=0; *skip=n;
}
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *body, uint32_t len)
{
    assert(type == EFS_MSG_RAFT_MKFS && len == sizeof(first));
    assert(((const uint8_t *)body)[0] == efs_raft_shard_group(expected_shard));
    last_node = (int)(c - connections);
    assert(last_node >= 1 && last_node <= 3);
    if (!sends) memcpy(first,body,len);
    else assert(!memcmp(first,body,len));
    sends++; event('s');
    return scenario == 1 && sends == 1 ? -1 : 0;
}
void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c)
{
    assert(n == (efs_node_id_t)last_node && c == &connections[n]);
    assert(order_n && order[order_n-1] == 's'); hooks++; event('h');
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **body, uint32_t *len)
{
    assert(c == &connections[last_node]);
    assert(order_n && order[order_n-1] == 'h'); receives++; event('r');
    if (scenario == 3 || scenario == 10 || ((scenario == 0 || scenario == 5) && sends == 1)) {
        if (scenario == 5) past=1;
        return -1;
    }
    struct efs_msg_raft_mkfs_reply rep = {.rc=EFS_OK, .leader_hint=-1, .index=91, .term=23, .salt=17};
    if ((scenario == 6 || scenario == 12) && sends == 1) {
        rep.rc=EFS_ERR_NOT_PRIMARY; rep.leader_hint=1;
    }
    if (scenario == 7 || scenario == 14) {
        rep.rc=EFS_ERR_NOT_PRIMARY; rep.leader_hint=scenario == 7 ? EFS_MAX_NODES : -2;
    }
    if (scenario == 8) rep.rc=EFS_ERR_BUSY;
    *body=malloc(sizeof(rep)); assert(*body); memcpy(*body,&rep,sizeof(rep));
    *len=sizeof(rep)-(scenario == 2); *type=scenario == 13 ? 0 : EFS_MSG_RAFT_MKFS_REPLY;
    return 0;
}
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c)
{ assert(c == &connections[n]); drops++; }
void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c)
{ assert(c == &connections[n]); releases++; }
''' + exchange + raw_revoke + query + r'''
int main(void)
{
    const uint8_t tags[] = {EFS_MD_REQ_DELEGATION, EFS_MD_REQ_DELEGATION_NEXT, EFS_MD_REQ_DELEGATION_ATTRS};
    struct efs_opid id={.session_epoch=7,.seq=19}; memset(id.client_uuid,0xa5,sizeof(id.client_uuid));
    for (unsigned t=0;t<sizeof(tags);t++) for (scenario=0;scenario<15;scenario++) {
        sends=receives=hooks=drops=releases=pauses=targeted=npicked=order_n=0;
        past=scenario == 4;
        expected_shard=t == 1 ? 2 : 1;
        struct efs_msg_raft_mkfs_reply rep;
        int rc=delegation_query(expected_shard,scenario == 9 ? EFS_MD_CMD_SESSION : tags[t],4097,3,&id,&rep,NULL);
        if (scenario == 9) { assert(rc == EFS_ERR_INVAL && !sends); continue; }
        if (scenario == 4) { assert(rc == EFS_ERR_BUSY && !sends); continue; }
        if (scenario == 11) { assert(rc == EFS_ERR_NET && !sends); continue; }
        assert(first[1] == tags[t] && !memcmp(first+2,id.client_uuid,16));
        assert(first[21] == 7 && first[29] == 19 && first[36] == 0x10 && first[37] == 1 && first[45] == 3);
        assert(hooks == receives && sends == hooks+(scenario == 1));
        assert(drops+releases == sends);
        if (scenario == 3) assert(rc == EFS_ERR_NET && sends == 8 && drops == 8 && pauses == 8);
        else if (scenario == 5) assert(rc == EFS_ERR_BUSY && sends == 1 && drops == 1);
        else if (scenario == 10) assert(rc == EFS_ERR_NET && sends == 1 && drops == 1);
        else if (scenario == 2 || scenario == 7 || scenario == 13 || scenario == 14)
            assert(rc == EFS_ERR_PROTO && sends == 1 && releases == 1);
        else if (scenario == 8) assert(rc == EFS_ERR_BUSY && sends == 1 && !pauses);
        else {
            assert(rc == EFS_OK && sends == 2 && rep.index == 91 && rep.term == 23 && rep.salt == 17);
            if (scenario == 6) assert(targeted == 1 && releases == 2);
            else if (scenario == 12) assert(targeted == 1 && last_node == 3 && pauses == 1);
            else assert(npicked == 2 && picked[0] == 1 && picked[1] == 2 && drops == 1);
        }
    }
    puts("delegation queries: three exact reads, silent/send retry, hints, errors, deadline and raw-mutation refusal PASS");
    return 0;
}
''')

def build(code):
 with tempfile.TemporaryDirectory(prefix='efs-k114-read-sites-') as d:
  p=Path(d)/'t.c';p.write_text(code)
  subprocess.run(CC+['-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'),'-pthread']+cflags()+['-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
  q=subprocess.run(wrap()+[str(p.with_suffix(''))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
  print(q.stdout,end='');assert q.returncode==0,(q.returncode,q.stderr)
if DUAL:
 # K395's skip record, from the source.
 dual=('struct efs_client g_client = {.node_count = 4};\nint efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;}\nvoid efs_client_node_note_reply(efs_node_id_t n){(void)n;}\n'
       'static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 3;}\n'+
       r[r.index('struct rpc_busy_skip {'):r.index('\n}',r.index('void rpc_busy_skip_ends('))+3]+
       cut(r,'static int rpc_identified(','/* G1/G4')+cut(r,'static int rpc_type_mutates(','static int rpc_send_recv_shard_once(')+
       cut(r,'static int rpc_send_recv_dual_once(','static int rpc_send_recv_dual('))
 # one send/receive attempt per voter, every receive fails (the member is silent); a call runs two attempts, then the deadline ends it
 calls={'report':'''
 /* REPORT as the caller sends it (recv_ms sized to the record count, never under the default) and with none */
 struct efs_msg_report_chunks *h=(struct efs_msg_report_chunks *)req;
 static const int cut_ms[]={0,EFS_IO_TIMEOUT_MS,EFS_IO_TIMEOUT_MS+15000};
 h->sync=EFS_REPORT_F_SESSION|EFS_REPORT_F_PUBID;
 for(unsigned i=0;i<3;i++){reset();
  int rc=rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,req,idlen,EFS_MSG_REPORT_CHUNKS_REPLY,&rep,sizeof rep,cut_ms[i]);
  assert(rc==EFS_ERR_BUSY);expect("shrdshrd");assert(hook_calls==2);
  assert(hook_bound==cut_ms[i]);   /* the hook ends an unbounded wait at the conn's bound: it must already be the call's */
  assert(npick==2&&picked[0]==1&&picked[1]==2);
  assert(nsent==2&&sent_len[0]==idlen&&sent_len[1]==idlen&&!memcmp(sent[0],sent[1],idlen));}  /* same publication id and records */
 /* a bound shorter than the default must not wait for the probe */
 reset();int rc=rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,req,idlen,EFS_MSG_REPORT_CHUNKS_REPLY,&rep,sizeof rep,2000);
 assert(rc==EFS_ERR_BUSY);expect("srdsrd");assert(hook_calls==0);
 /* no publication id: never cut */
 h->sync=EFS_REPORT_F_SESSION|EFS_REPORT_F_SYNC;
 reset();rc=rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,req,idlen,EFS_MSG_REPORT_CHUNKS_REPLY,&rep,sizeof rep,EFS_IO_TIMEOUT_MS);
 assert(rc==EFS_ERR_BUSY);expect("srdsrd");assert(hook_calls==0);''',
  'mkdir':'''
 reset();
 int rc=rpc_send_recv_dual_once(EFS_MSG_INODE_CREATE,req,idlen,EFS_MSG_INODE_CREATE_REPLY,&rep,sizeof rep,0);
 assert(rc==EFS_ERR_BUSY);expect("shrdshrd");assert(hook_calls==2);
 assert(npick==2&&picked[0]==1&&picked[1]==2);              /* the repeat goes to the other dual voter */
 assert(nsent==2&&sent_len[0]==idlen&&sent_len[1]==idlen&&!memcmp(sent[0],sent[1],idlen)); /* same op-id bytes */
 /* a create without an op-id suffix is not replay-safe: never cut */
 reset();rc=rpc_send_recv_dual_once(EFS_MSG_INODE_CREATE,req,idlen-EFS_OPID_WIRE_LEN,EFS_MSG_INODE_CREATE_REPLY,&rep,sizeof rep,0);
 assert(rc==EFS_ERR_BUSY);expect("srdsrd");assert(hook_calls==0);''',
  'bounded':'''
 reset();
 int rc=rpc_send_recv_dual_once(EFS_MSG_INODE_CREATE,req,idlen,EFS_MSG_INODE_CREATE_REPLY,&rep,sizeof rep,2000);
 assert(rc==EFS_ERR_BUSY);expect("srdsrd");assert(hook_calls==0);'''}[case]
 build(r'''
#include "client_internal.h"
static efs_node_id_t g_last_ok[2] __attribute__((unused)); static void __attribute__((unused)) rpc_note_ok(uint8_t g, efs_node_id_t n){(void)g;(void)n;} enum { RPC_BUSY_MOVE_N = 3 };
enum { EFS_RAFT_GROUP_SHARD = 0, EFS_RAFT_GROUP_SHARD2 = 2 };
#include "efs/kv_key.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int hook_calls, order[64], on, past, deadline_after=4, picked[8], npick, down[3], nsent;
static uint32_t sent_len[8];static uint8_t sent[8][sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN];
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; /* K237 */static __thread unsigned rpc_tl_lost;static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
static struct efs_conn c1, c2;
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return 0;}
static void rpc_prof_add(int t,unsigned long long a,unsigned long long b,unsigned long long c,int d){(void)t;(void)a;(void)b;(void)c;(void)d;}
static void rpc_note_slow_ok(uint8_t t,int a,int b,int s,unsigned long long t0){(void)t;(void)a;(void)b;(void)s;(void)t0;}
static const char *rpc_req_ident(uint8_t t,const void *q,uint32_t l,char *b,size_t cap){(void)t;(void)q;(void)l;(void)cap;b[0]='-';b[1]=0;return b;}
static int rpc_writer_retry_pause(unsigned a){(void)a;return EFS_OK;}
static void opid_retry_ack(void *p,uint32_t l){(void)p;(void)l;}
static int stale_retryable(uint8_t t){(void)t;return 0;}
static int stale_to_caller(uint8_t t){(void)t;return 0;}
static int stale_names_other(efs_node_id_t h, efs_node_id_t n){(void)h;(void)n;return 0;}
static int rpc_past_deadline(void){return ++past>deadline_after;}
int efs_client_rpc_past_deadline(void){return rpc_past_deadline();}
uint64_t efs_client_rpc_deadline_ms(void){return 1;}
int efs_client_session_check(void){return EFS_OK;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &c2;}
/* like the real picker: the first voter not marked down (the hook marks a silent member down); a plain failure marks nothing */
static struct efs_conn *raft_dual_voter_conn(efs_node_id_t *n,efs_node_id_t skip){(void)skip;*n=down[1]?2:1;picked[npick++]=(int)*n;return *n==1?&c1:&c2;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;order[on++]='s';
 if(nsent<8&&l<=sizeof sent[0]){memcpy(sent[nsent],b,l);sent_len[nsent]=l;}nsent++;return 0;}
static int hook_bound;
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){assert(c==(n==1?&c1:&c2));order[on++]='h';hook_calls++;down[n]=1;hook_bound=c->recv_timeout_ms;}
void efs_conn_set_recv_timeout(struct efs_conn *c,int ms){c->recv_timeout_ms=ms>0?ms:0;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;(void)t;(void)p;(void)l;order[on++]='r';return -1;}
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;order[on++]='d';}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
'''+dual+r'''
static void reset(void){hook_calls=on=past=npick=nsent=0;down[1]=down[2]=0;hook_bound=-1;c1.recv_timeout_ms=c2.recv_timeout_ms=0;}
static void expect(const char *s){order[on]=0;char got[64];int i=0;for(;i<on;i++)got[i]=(char)order[i];got[i]=0;
 if(strcmp(got,s)){fprintf(stderr,"order %s want %s\n",got,s);exit(1);}}
int main(void){
 uint8_t req[sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN];struct efs_msg_inode_reply rep;
 for(unsigned i=0;i<sizeof req;i++)req[i]=(uint8_t)(i*7+1);   /* distinct op-id bytes */
 uint32_t idlen=sizeof req;
 (void)idlen;'''+calls+r'''
 puts("client dual path: scenario PASS");return 0;}
''')
 sys.exit(0)
if case=='report':
 print('client read sites: scenario PASS');sys.exit(0)
fn=(cut(r,'static void rpc_unbind_request_end(','/* 1 for a directory mutation')+cut(r,'int efs_client_rpc_getchunks_fileid(','/* Rare durability cleanup')) if case=='getchunks' else cut(r,'static int query_snapshot_rpc(','int efs_client_rpc_query_snapshot(')
code=r'''
#include "client_internal.h"
#include "efs/kv_key.h"
#include "efs/session.h"
#include "efs/publication.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int calls, order[64], on, sent, deadline_after, past, skips[8], nskip;
static struct efs_conn c1, c2;
int efs_chunk_size_valid(uint32_t c){(void)c;return 1;}
uint32_t efs_export_shard_of(efs_ino_t i,uint32_t b){(void)i;(void)b;return 0;}
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return 0;}
static void rpc_prof_add(int t,unsigned long long a,unsigned long long b,unsigned long long c,int d){(void)t;(void)a;(void)b;(void)c;(void)d;}
static int rpc_writer_retry_pause(unsigned a){(void)a;return EFS_OK;}
static int rpc_status_to_efs(int s){return s;}
int efs_client_rpc_past_deadline(void){return ++past>deadline_after;}
uint64_t efs_wait_now_ms(void){return 0;} /* K465: the loop's own end; test_k465_read_cap.py drives the real one */
void efs_wait_scope_enter(struct efs_wait_scope *s,uint64_t end){(void)s;(void)end;}
void efs_wait_scope_leave(struct efs_wait_scope *s){(void)s;}
uint64_t efs_client_rpc_deadline_ms(void){return 1;} /* a thread deadline, as past_deadline() plays it */
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;} /* K465: no request end here */
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &c2;}
static efs_node_id_t getattr_route(efs_export_id_t e,efs_ino_t i){(void)e;(void)i;return 0;} /* K263: no note */
static struct efs_conn *raft_voter_conn_skip(uint32_t sh,efs_node_id_t *n,efs_node_id_t skip){(void)sh;skips[nskip++]=skip;*n=skip==1?2:1;return skip==1?&c2:&c1;}
static struct efs_conn *raft_dual_voter_conn(efs_node_id_t *n,efs_node_id_t skip){return raft_voter_conn_skip(0,n,skip);}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;order[on++]='s';sent++;return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){assert(c==(n==1?&c1:&c2));order[on++]='h';calls++;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;(void)t;(void)p;(void)l;order[on++]='r';return -1;}
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;order[on++]='d';}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_epoch_note(efs_ino_t i,uint64_t e){(void)i;(void)e;}
'''+fn+r'''
static void expect(const char *s){order[on]=0;char got[64];int i=0;for(;i<on;i++)got[i]=(char)order[i];got[i]=0;
 if(strcmp(got,s)){fprintf(stderr,"order %s want %s\n",got,s);exit(1);}}
int main(void){
'''+('''
 deadline_after=2;                                     /* two attempts, then the deadline ends the loop */
 struct efs_chunk_rec recs[1];uint32_t n=1;
 int rc=efs_client_rpc_getchunks_fileid(1,5,0,0,recs,&n,NULL);
 assert(rc==EFS_ERR_BUSY);
 expect("shrdshrd");                                   /* placeholder fixed below */
''' if case=='getchunks' else '''
 struct efs_msg_query_snapshot_v4 q;struct efs_msg_query_snapshot_reply rep;char *text=NULL;memset(&q,0,sizeof q);memset(&rep,0,sizeof rep);
 q.base.version=EFS_QUERY_PAGE_VERSION;
 deadline_after=2;
 ''' + ('''int rc=query_snapshot_rpc(&q.base,sizeof q,&rep,&text,0);assert(rc==EFS_ERR_BUSY);
 expect("shrdshrd");assert(nskip==2&&skips[0]==0&&skips[1]==1);''' if case=='query' else '''q.token=(uint64_t)1<<56;       /* pinned to node 1 */
 int rc=query_snapshot_rpc(&q.base,sizeof q,&rep,&text,0);assert(rc==EFS_ERR_NET);
 expect("srd");assert(calls==0);''')) + r'''
 puts("client read sites: scenario PASS");return 0;}
'''
if case=='getchunks':
 code=code.replace('expect("shrdshrd");                                   /* placeholder fixed below */','expect("shrdshrd");assert(calls==2&&nskip==2&&skips[0]==0&&skips[1]==1);')
if case=='query':code=code.replace('expect("shrdshrd");assert(nskip','expect("shrdshrd");assert(calls==2&&nskip')
with tempfile.TemporaryDirectory(prefix='efs-k114-read-sites-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(CC+['-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'),'-pthread']+cflags()+['-Wall','-Wextra','-Werror','-Wno-unused-function','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 q=subprocess.run(wrap()+[str(p.with_suffix(''))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
 print(q.stdout,end='');assert q.returncode==0,(q.returncode,q.stderr)
