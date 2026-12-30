#!/usr/bin/env python3
"""K106 (a): the DATA_COMMIT receive of commit_one (src/client/data_commit.c) runs the node-waiter hook.

The production text of commit_one is compiled with stubbed transport: a member that halted with the COMMIT in flight (the
hook, a real exchange after EFS_NODE_PROBE_MS, finds it silent, marks it down and shuts the conn, so the receive fails).
Scenarios: `silent`: send, hook, receive (fails), drop, then the member is down: no second conn, one reprobe, rc NET (the
stripe is not proven on this member, the quorum rule degrades it) and the hook ran once; `sendfail`: a failed send never
reaches the hook or the receive; `answered` and `refused`: only a COMMIT answered OK is stamped as progress (K171). COMMIT is idempotent (the barrier is a read of the member's state), so a cut needs no receipt.
Usage: test_k106_commit_cut.py"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
t = (root / 'src/client/data_commit.c').read_text()
fn = t[t.index('struct commit_group {'):t.index('static char frag_letter')]
code = r'''
#include "client_internal.h"
#include "efs/protocol.h"
#include "progress.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int order_n, hook_calls, reprobes, down, sendfail, answers;
static char order[16];
static struct efs_conn c1;
uint64_t efs_client_rpc_deadline_ms(void){return 1;}
uint64_t efs_net_deadline_ms(void){return 0;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d){(void)d;}
struct efs_conn *efs_client_conn_get(efs_node_id_t n){(void)n;return down?NULL:&c1;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;order[order_n++]='s';return sendfail;}
void efs_client_conn_await_commit(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;order[order_n++]='h';hook_calls++;down=1;}
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;order[order_n++]='r';if(!answers)return -1;
 struct efs_msg_data_commit_reply *r=calloc(1,sizeof(*r));r->rc=answers>0?EFS_OK:EFS_ERR_IO;r->boot_epoch=1;
 *t=EFS_MSG_DATA_COMMIT_REPLY;*p=r;*l=sizeof(*r);return 0;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;order[order_n++]='d';}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_node_note_reply(efs_node_id_t n){(void)n;}
int efs_client_node_reprobe(efs_node_id_t n){(void)n;reprobes++;return 0;}
''' + fn + r'''
int main(int argc,char **argv){
 (void)argc;struct commit_group g={.mu=PTHREAD_MUTEX_INITIALIZER,.cv=EFS_CV_INIT};
 struct commit_job j={.node=1,.group=&g};
 if(!strcmp(argv[1],"silent")){
  commit_one(&j);order[order_n]=0;
  assert(!strcmp(order,"shrd")&&hook_calls==1&&reprobes==1&&j.rc==EFS_ERR_NET&&j.done&&g.completed==1&&!g.answered_ms);
 } else if(!strcmp(argv[1],"answered")||!strcmp(argv[1],"refused")){
  /* only a COMMIT answered OK counts as progress of the proof's wait (K171) */
  answers=argv[1][0]=='a'?1:-1;commit_one(&j);order[order_n]=0;
  assert(!strcmp(order,"shr")&&j.done&&g.completed==1&&j.rc==(answers>0?EFS_OK:EFS_ERR_IO)&&!g.answered_ms==(answers<0));
 } else {
  sendfail=1;commit_one(&j);order[order_n]=0;
  /* a failed send is dropped and retried once on a new conn; the hook never runs */
  assert(!strcmp(order,"sdsd")&&hook_calls==0&&j.rc==EFS_ERR_NET);
 }
 puts("commit cut: scenario PASS");return 0;}
'''
CC = shlex.split(os.environ.get('CC', 'cc'))
with tempfile.TemporaryDirectory(prefix='efs-k106-commit-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(CC + ['-std=gnu11', '-pthread'] + cflags() + ['-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), str(root / 'src/client/progress.c'), '-o', str(p.with_suffix(''))], check=True)
    for sc in ('silent', 'sendfail', 'answered', 'refused'):
        q = subprocess.run(wrap() + [str(p.with_suffix('')), sc], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=90)
        print(q.stdout, end=''); assert q.returncode == 0, (sc, q.returncode, q.stderr)
