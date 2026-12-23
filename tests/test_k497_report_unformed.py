#!/usr/bin/env python3
"""K497: a REPORT without a redirect must not stay tied to a member that closes every time.

The real rpc_send_recv_dual_once and the real dual-voter pick, three voters, the caller's time modelled as 30
receives. Arm "closed": member 1 accepts and closes on every REPORT (an unformed server), 2 and 3 are healthy; the
REPORT must succeed at another member after a few tries. Arm "one-lost": member 1 loses one reply; the REPORT is
repeated there, where its receipt answers."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; r = (root / 'src/client/inode_rpc.c').read_text()
def cut(t, x, y):
    i = t.index(x)
    while t.index('{', i) > t.index(';', i) or t[t.rindex('\n', 0, i) + 1:i].strip(): i = t.index(x, i + 1)
    return t[i:t.index(y, i)]
dual = (cut(r, 'static int rpc_identified(', '/* G1/G4') + cut(r, 'static int rpc_type_mutates(', 'static int rpc_send_recv_shard_once(') +
        cut(r, 'static struct efs_conn *raft_dual_voter_conn(', 'static struct efs_conn *rpc_owner_conn_shard(') +
        cut(r, 'static int rpc_send_recv_dual_once(', 'static int rpc_send_recv_dual('))
code = r'''
#include "client_internal.h"
#include "efs/raft.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static struct efs_client_state_stub { uint32_t node_count; } g_stub = {3};
#define g_client g_stub
static int nrecv, npick, picked[64], closes_left;
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; static __thread unsigned rpc_tl_lost;
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
static struct efs_conn conns[4];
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
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,int x){(void)g;(void)n;(void)x;}
static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 7;}
static struct efs_conn *raft_voter_conn(uint32_t s,efs_node_id_t *n){(void)s;(void)n;return NULL;}
static int rpc_past_deadline(void){return nrecv>=30;}
int efs_client_rpc_past_deadline(void){return rpc_past_deadline();}
uint64_t efs_client_rpc_deadline_ms(void){return 1;}
int efs_client_session_check(void){return EFS_OK;}
int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;} /* the closer still accepts, so it is never marked down */
struct efs_conn *efs_client_conn_get(efs_node_id_t n){return &conns[n];}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)t;(void)b;(void)l;picked[npick++]=(int)(c-conns);return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_conn_set_recv_timeout(struct efs_conn *c,int ms){(void)c;(void)ms;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){
 nrecv++;*p=NULL;
 if(c==&conns[1]&&closes_left>0){closes_left--;return -1;}
 struct efs_msg_inode_reply *rep=calloc(1,sizeof(*rep));rep->status=EFS_INODE_RPC_OK;
 *t=EFS_MSG_REPORT_CHUNKS_REPLY;*p=rep;*l=sizeof(*rep);return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
''' + dual + r'''
int main(int argc,char **argv){
 struct efs_msg_report_chunks req;struct efs_msg_inode_reply rep;memset(&req,0,sizeof req);memset(&rep,0,sizeof rep);
 int closed=argc>1&&!strcmp(argv[1],"closed");closes_left=closed?1000:1;
 int rc=rpc_send_recv_dual_once(EFS_MSG_REPORT_CHUNKS,&req,sizeof req,EFS_MSG_REPORT_CHUNKS_REPLY,&rep,sizeof rep,0);
 printf("%s: rc=%d tries=%d last=%d\n",closed?"closed":"one-lost",rc,npick,picked[npick-1]);
 assert(rc==EFS_OK&&rep.status==EFS_INODE_RPC_OK);
 if(closed) assert(npick<=4&&picked[0]==1&&picked[npick-1]!=1);
 else assert(npick==2&&picked[0]==1&&picked[1]==1); /* same member: its receipt answers */
 return 0;}
'''
failed = []
with tempfile.TemporaryDirectory(prefix='efs-k497-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    b = subprocess.run(['cc', '-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'), '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', *cflags(),
                        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    assert b.returncode == 0, b.stderr
    for arm in ('one-lost', 'closed'):
        p = subprocess.run(wrap() + [str(c.with_suffix('')), arm], capture_output=True, text=True)
        print(p.stdout.strip(), 'PASS' if p.returncode == 0 else 'FAIL', flush=True)
        if p.returncode:
            failed.append(arm)
if failed:
    sys.exit(f'K497: FAIL ({", ".join(failed)})')
print('K497: a closing member loses the REPORT to another; one lost reply stays at its member PASS')
