#!/usr/bin/env python3
"""K497: a REPORT or mkdir() must not stay tied to a member that closes every time.

The real rpc_send_recv_dual_once and the real dual-voter pick, three voters, a modelled clock and 30 s of caller
time. "closed" and "mkdir": member 1 closes on every request (an unformed server), and it is left after two.
"one-lost" and "bound" (two receives that ran into their bound): the request stays at member 1. "loss-busy-loss":
the BUSY pin is released by the next loss, as before K497 (tests/test_metadata_retry_budget.py). "cut": two waits
cut by the client's own verdict are not closes. "dial": a refused dial in between does not reset the count.
"two-close": members 1 and 2 close; the call moves between them until the caller's time and never asks member 3
(with two of three members gone nothing commits). "all-close": every voter closes; the call ends at the caller's time, or after 16 tries without one.
"redirect-back": the others redirect to the closer; the call ends at the caller's time, pausing at every loss."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; r = (root / 'src/client/inode_rpc.c').read_text()
def cut(t, x, y):
    i = t.index(x)
    while t.index('{', i) > t.index(';', i) or t[t.rindex('\n', 0, i) + 1:i].strip(): i = t.index(x, i + 1)
    return t[i:t.index(y, i)]
dual = (r[r.index('#define RPC_BUSY_MOVE_N'):r.index('\n}', r.index('static void rpc_note_ok('))+3] +
        cut(r, 'static int rpc_identified(', '/* G1/G4') + cut(r, 'static int rpc_type_mutates(', 'static int rpc_send_recv_shard_once(') +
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
/* script[n] is what member n's next replies are, one letter each, the last one repeating: c closed, b no reply
 * within the receive bound, k cut by a wait verdict, d dial refused, B BUSY, h NOT_PRIMARY with a redirect to
 * member 1, o OK */
static const char *script[4];
static int npick, picked[4096], nok, npause;
static unsigned long long now_ms, end_ms = 30000;
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; static __thread unsigned rpc_tl_lost;static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
static struct efs_conn conns[4];
static uint8_t reply_type;
static int rpc_prof_enabled(void){return 0;}
static unsigned long long rpc_prof_now_us(void){return now_ms*1000;}
static void rpc_prof_add(int t,unsigned long long a,unsigned long long b,unsigned long long c,int d){(void)t;(void)a;(void)b;(void)c;(void)d;}
static void rpc_note_slow_ok(uint8_t t,int a,int b,int s,unsigned long long t0){(void)t;(void)a;(void)b;(void)s;(void)t0;}
static const char *rpc_req_ident(uint8_t t,const void *q,uint32_t l,char *b,size_t cap){(void)t;(void)q;(void)l;(void)cap;b[0]='-';b[1]=0;return b;}
static int rpc_writer_retry_pause(unsigned a){(void)a;npause++;now_ms+=100;return EFS_OK;}
static void opid_retry_ack(void *p,uint32_t l){(void)p;(void)l;}
static int stale_retryable(uint8_t t){(void)t;return 0;}
static int stale_to_caller(uint8_t t){(void)t;return 0;}
static int stale_names_other(efs_node_id_t h, efs_node_id_t n){(void)h;(void)n;return 0;}
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,int x){(void)g;(void)n;(void)x;}
static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 7;}
static struct efs_conn *raft_voter_conn(uint32_t s,efs_node_id_t *n){(void)s;(void)n;return NULL;}
static int rpc_past_deadline(void){return end_ms&&now_ms>=end_ms;}
int efs_client_rpc_past_deadline(void){return rpc_past_deadline();}
uint64_t efs_client_rpc_deadline_ms(void){return end_ms;}
int efs_client_session_check(void){return EFS_OK;}
int efs_client_node_is_down(efs_node_id_t n){(void)n;return 0;} /* the closer still accepts, so it is never marked down */
#define efs_client_node_avoid efs_client_node_is_down
struct efs_conn *efs_client_conn_get(efs_node_id_t n){if(*script[n]=='d'){if(script[n][1])script[n]++;return NULL;}return &conns[n];}
static int was_cut;
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return was_cut;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)t;(void)b;(void)l;assert(npick<4096);picked[npick++]=(int)(c-conns);return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_conn_set_recv_timeout(struct efs_conn *c,int ms){(void)c;(void)ms;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){
 const char **s=&script[c-conns];char what=**s;if((*s)[1])(*s)++;
 *p=NULL;now_ms+=what=='b'?EFS_IO_TIMEOUT_MS+1:1;was_cut=what=='k';
 if(what=='c'||what=='b'||what=='k')return -1;
 struct efs_msg_inode_reply *rep=calloc(1,sizeof(*rep));
 rep->status=what=='B'?EFS_INODE_RPC_BUSY:what=='h'?EFS_INODE_RPC_NOT_PRIMARY:EFS_INODE_RPC_OK;
 rep->primary_id=what=='h'?1:0;nok+=what=='o';
 *t=reply_type;*p=rep;*l=sizeof(*rep);return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
''' + dual + r'''
int main(int argc,char **argv){
 const char *arm=argc>1?argv[1]:"";
 static union { struct efs_msg_report_chunks report; uint8_t mk[sizeof(struct efs_msg_inode_create)+EFS_OPID_WIRE_LEN]; } req;
 struct efs_msg_inode_reply rep;memset(&rep,0,sizeof rep);
 uint8_t type=EFS_MSG_REPORT_CHUNKS;uint32_t len=sizeof req.report;reply_type=EFS_MSG_REPORT_CHUNKS_REPLY;
 script[1]="c";script[2]=script[3]="o";
 if(!strcmp(arm,"one-lost"))script[1]="co";
 else if(!strcmp(arm,"bound")){script[1]="bbo";end_ms=100000;}
 else if(!strcmp(arm,"cut"))script[1]="kko";
 else if(!strcmp(arm,"dial")){script[1]="cdco";script[2]=script[3]="do";}
 else if(!strcmp(arm,"two-close"))script[1]=script[2]="c"; /* member 3 answers, but skip holds one member */
 else if(!strncmp(arm,"all-close",9)){script[1]=script[2]=script[3]="c";if(arm[9])end_ms=0;}
 else if(!strcmp(arm,"loss-busy-loss"))script[1]="cBc";
 else if(!strcmp(arm,"redirect-back"))script[2]=script[3]="h";
 else if(!strcmp(arm,"mkdir")){type=EFS_MSG_INODE_CREATE;len=sizeof req.mk;reply_type=EFS_MSG_INODE_CREATE_REPLY;}
 int rc=rpc_send_recv_dual_once(type,&req,len,reply_type,&rep,sizeof rep,0);
 printf("%s: rc=%d tries=%d pauses=%d ms=%llu to=%d,%d,%d,%d\n",arm,rc,npick,npause,now_ms,picked[0],picked[1],picked[2],picked[3]);
 if(!strcmp(arm,"redirect-back")){ /* no other leader to find: it ends at the caller's time, paused at every loss */
  assert(rc!=EFS_OK&&now_ms<end_ms+1000&&npick<=2*npause+2);return 0;}
 if(!strcmp(arm,"two-close")){for(int i=0;i<npick;i++)assert(picked[i]!=3);assert(rc!=EFS_OK&&now_ms<end_ms+1000);return 0;}
 if(!strcmp(arm,"all-close")){assert(rc!=EFS_OK&&now_ms<end_ms+1000);return 0;}
 if(!strcmp(arm,"all-close-unbounded")){assert(rc!=EFS_OK&&npick==16);return 0;}
 assert(rc==EFS_OK&&rep.status==EFS_INODE_RPC_OK&&nok==1);
 if(!strcmp(arm,"one-lost")) assert(npick==2&&picked[1]==1); /* same member: its receipt answers */
 else if(!strcmp(arm,"bound")||!strcmp(arm,"cut")) assert(npick==3&&picked[1]==1&&picked[2]==1);
 else if(!strcmp(arm,"dial")) assert(npick==3&&picked[0]==1&&picked[1]==1&&picked[2]!=1);
 else if(!strcmp(arm,"loss-busy-loss")) assert(npick==4&&picked[1]==1&&picked[2]==1&&picked[3]!=1);
 else assert(npick==3&&picked[0]==1&&picked[1]==1&&picked[2]!=1);
 return 0;}
'''
failed = []
with tempfile.TemporaryDirectory(prefix='efs-k497-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    b = subprocess.run(['cc', '-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'), '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', *cflags(),
                        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    assert b.returncode == 0, b.stderr
    for arm in ('one-lost', 'closed', 'bound', 'loss-busy-loss', 'redirect-back', 'mkdir',
                'cut', 'dial', 'two-close', 'all-close', 'all-close-unbounded'):
        p = subprocess.run(wrap() + [str(c.with_suffix('')), arm], capture_output=True, text=True, timeout=20)
        print(p.stdout.strip(), 'PASS' if p.returncode == 0 else 'FAIL', flush=True)
        if p.returncode:
            failed.append(arm)
if failed:
    sys.exit(f'K497: FAIL ({", ".join(failed)})')
print('K497: two closes in a row move the request; one loss or a timeout keeps it PASS')
