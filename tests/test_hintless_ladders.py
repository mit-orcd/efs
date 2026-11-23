#!/usr/bin/env python3
"""K156 round 4: the real efs_client_rpc_writer_view ladder on a NOT_PRIMARY answer without a hint (a
member that is stopping). It used to return that status to the caller; it now pauses and asks another
voter, skipping the member that refused, and ends in the other voter's answer. Mutant: the new branch
removed (the status is returned)."""
from pathlib import Path
import subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent)); from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]; r = (root / 'src/client/inode_rpc.c').read_text()
a = r.index('int efs_client_rpc_writer_view(')
fn = r[a:r.index('\n}\n', a) + 3]
BRANCH = 'if (reply.status == EFS_INODE_RPC_NOT_PRIMARY) {'
assert fn.count(BRANCH) == 1
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int past, nrecv, picked[8], skips[8], npick;
static struct efs_conn c1, c2;
static void vic_mut(efs_ino_t i){(void)i;}
static int rpc_status_to_efs(uint8_t st){return st==EFS_INODE_RPC_OK?EFS_OK:st==EFS_INODE_RPC_NOT_PRIMARY?EFS_ERR_NOT_PRIMARY:EFS_ERR_IO;}
int efs_client_rpc_past_deadline(void){return ++past>8;}
static int rpc_writer_retry_pause(unsigned a){(void)a;return EFS_OK;}
static void rpc_retry_peer(uint32_t s,efs_node_id_t n,efs_node_id_t *t,efs_node_id_t *k,int f){(void)s;(void)n;(void)t;(void)k;(void)f;}
/* two voters; the picker never returns the skipped one while another exists */
static struct efs_conn *rpc_hint_or_voter(uint32_t sh,efs_node_id_t *target,efs_node_id_t skip,efs_node_id_t *nid){(void)sh;(void)target;
 skips[npick]=(int)skip;*nid=skip==1?2:1;picked[npick++]=(int)*nid;return *nid==1?&c1:&c2;}
int efs_conn_send_msg(struct efs_conn *c,uint8_t t,const void *b,uint32_t l){(void)c;(void)t;(void)b;(void)l;return 0;}
void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_drop(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
void efs_client_conn_release(efs_node_id_t n,struct efs_conn *c){(void)n;(void)c;}
uint32_t efs_kv_inode_shard(efs_ino_t i){(void)i;return 0;}
/* the first answer is NOT_PRIMARY with no hint; the second is a valid view */
int efs_conn_recv_msg(struct efs_conn *c,uint8_t *t,void **p,uint32_t *l){(void)c;
 struct efs_msg_inode_writer_view_reply *v=calloc(1,sizeof(*v));
 if(nrecv++==0){v->status=EFS_INODE_RPC_NOT_PRIMARY;}
 else{v->status=EFS_INODE_RPC_OK;v->ino=7;v->generation=1;v->chunk_index=0;v->authority_epoch=1;v->oldest_complete_epoch=1;}
 *t=EFS_MSG_INODE_WRITER_VIEW_REPLY;*p=v;*l=sizeof(*v);return 0;}
''' + fn + r'''
int main(void){
 struct efs_msg_inode_writer_view_reply out;memset(&out,0,sizeof out);
 int rc=efs_client_rpc_writer_view(7,1,0,&out);
 assert(rc==EFS_OK);
 assert(npick==2&&picked[0]==1&&skips[1]==1&&picked[1]==2);   /* the re-pick skips the refuser */
 puts("ok");return 0;}
'''
def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-hintless-') as d:
        c = Path(d) / 't.c'; c.write_text(text)
        b = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', *cflags(),
                            '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(c), '-o', str(c.with_suffix(''))],
                           capture_output=True, text=True)
        assert b.returncode == 0, b.stderr
        return subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True).returncode
assert run(code) == 0
assert run(code.replace(BRANCH, 'if (0) {')) != 0, 'mutant survived: the hintless NOT_PRIMARY is returned'
print('writer view ladder: a hintless NOT_PRIMARY asks another voter, skipping the refuser, and ends in its answer; returning the status is refused PASS')
