#!/usr/bin/env python3
"""K156 round 4: the real rpc_send_recv_dual_once ladder on a NOT_PRIMARY answer without a hint (a
member that is stopping). It pauses and re-picks, and the re-pick must skip that member, as the
single-group ladder does; otherwise it can land on the stopping member until the deadline (EBUSY).
Mutant: the skip is not set."""
from pathlib import Path
import re, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; r = (root / 'src/client/inode_rpc.c').read_text()
def cut(t, x, y):
    i = t.index(x)
    while t.index('{', i) > t.index(';', i) or t[t.rindex('\n', 0, i) + 1:i].strip(): i = t.index(x, i + 1)
    return t[i:t.index(y, i)]
# K395's skip rule, from the source, with its per-call record.
busy_skip = ('static uint32_t raft_group_voters(uint8_t g, int n) { (void)g; (void)n; return 7; }\n' +
             r[r.index('struct rpc_busy_skip {'):r.index('\n}', r.index('void rpc_busy_skip_ends('))+3])
busy_skip = 'struct efs_client g_client = { .node_count = 4 };\nint efs_client_node_is_down(efs_node_id_t n) { (void)n; return 0; }\n' + busy_skip
dual = busy_skip + (cut(r, 'static int rpc_identified(', '/* G1/G4') + cut(r, 'static int rpc_type_mutates(', 'static int rpc_send_recv_shard_once(') +
        cut(r, 'static int rpc_send_recv_dual_once(', 'static int rpc_send_recv_dual('))
SKIP = 'skip = nid; /* the re-pick must not land on the member that just refused */'
assert dual.count(SKIP) == 1
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int past, nrecv, picked[8], npick, skips[8];
static __thread uint64_t rpc_tl_sent;static __thread __attribute__((unused)) uint32_t rpc_tl_answer_nid, rpc_tl_answer_status; /* K237 */ static __thread unsigned rpc_tl_lost;static __thread __attribute__((unused)) unsigned rpc_tl_cut; /* K589 */
static __thread efs_node_id_t rpc_tl_avoid __attribute__((unused));
static efs_node_id_t g_last_ok[2] __attribute__((unused)); static void __attribute__((unused)) rpc_note_ok(uint8_t g, efs_node_id_t n){(void)g;(void)n;} enum { RPC_BUSY_MOVE_N = 3 };
enum { EFS_RAFT_GROUP_SHARD = 0, EFS_RAFT_GROUP_SHARD2 = 2 };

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
static void rpc_forget_leader(uint8_t g,efs_node_id_t n,int x){(void)g;(void)n;(void)x;}
static int rpc_past_deadline(void){return ++past>6;}
int efs_client_rpc_past_deadline(void){return rpc_past_deadline();}
uint64_t efs_client_rpc_deadline_ms(void){return 1;}
int efs_client_session_check(void){return EFS_OK;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return &c2;}
/* two voters; like the real picker it never returns the skipped one while another exists */
static struct efs_conn *raft_dual_voter_conn(efs_node_id_t *n,efs_node_id_t skip){skips[npick]=(int)skip;*n=skip==1?2:1;picked[npick++]=(int)*n;return *n==1?&c1:&c2;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_conn_set_recv_timeout(struct efs_conn *c,int ms){(void)c;(void)ms;}
/* the first answer is NOT_PRIMARY with no hint, from whichever voter was asked; then OK */
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;
 struct efs_msg_inode_reply *rep=calloc(1,sizeof(*rep));rep->status=nrecv++?EFS_INODE_RPC_OK:EFS_INODE_RPC_NOT_PRIMARY;rep->primary_id=0;
 *t=EFS_MSG_INODE_GETATTR_REPLY;*p=rep;*l=sizeof(*rep);return 0;}
int efs_client_conn_was_cut(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
''' + dual + r'''
int main(void){
 struct efs_msg_inode_getattr req;struct efs_msg_inode_reply rep;memset(&req,0,sizeof req);memset(&rep,0,sizeof rep);
 int rc=rpc_send_recv_dual_once(EFS_MSG_INODE_GETATTR,&req,sizeof req,EFS_MSG_INODE_GETATTR_REPLY,&rep,sizeof rep,0);
 assert(rc==EFS_OK&&rep.status==EFS_INODE_RPC_OK);
 assert(npick==2&&picked[0]==1);                 /* the first pick is voter 1, which answered NOT_PRIMARY */
 assert(skips[1]==1&&picked[1]==2);              /* the re-pick skips it and goes to voter 2 */
 puts("ok");return 0;}
'''
def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-dual-np-') as d:
        c = Path(d) / 't.c'; c.write_text(text)
        b = subprocess.run(['cc', '-std=gnu11', '-include', str(root/'src/client/progress.h'), '-include', str(root/'tests/k171_wait_stubs.h'), '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', *cflags(),
                            '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-o', str(c.with_suffix(''))],
                           capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        return subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True).returncode
assert run(code) == 0
assert run(code.replace(SKIP, '')) != 0, 'mutant survived: no skip after a hintless NOT_PRIMARY'
print('client dual ladder: a hintless NOT_PRIMARY re-picks another voter, never the member that refused; the missing skip is refused PASS')
