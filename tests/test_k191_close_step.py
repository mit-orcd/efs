#!/usr/bin/env python3
"""K191 unit: what the close step does with a file's OPEN append reservations.

Runs the real host_close_append_step of raft_host.c over a scripted session owner. The owner of the highest OPEN row
decides: revoked (ACTIVE at a later epoch), that row goes through the session-cleanup step, which releases an
unpublished tail; live, or unknown to the session group, the batched close makes a hole as before; a revoke in
progress, or an epoch older than the row's, answers BUSY and touches nothing. A failed owner read answers itself."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.rindex('static int host_close_append_step(')  # the definition, after the forward declaration
step = s[a:s.index('\n}', a) + 2]

code = r'''
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
#define EFS_MD_REQ_CLOSE_APPEND_NEXT 1
struct efs_msg_raft_mkfs_reply {int rc;};
struct efs_raft_host {struct efs_kv *kv;};
struct host_resize_ctx {struct efs_raft_host *h;int *hint;};
static const struct efs_meta_append_ops host_append_ops,host_retire_ops;
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=8;i;i--){p[i-1]=(uint8_t)v;v>>=8;}}
static void host_need_both(uint8_t *g){g[0]=0;g[1]=2;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 1;}
static int host_pick_peer(struct efs_raft_host *h,const uint8_t *g,int n,int p){(void)h;(void)g;(void)n;(void)p;return -1;}
static int host_remote_cmd(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,
    struct efs_msg_raft_mkfs_reply *r,int p){(void)h;(void)g;(void)c;(void)n;(void)r;(void)p;return EFS_ERR_IO;}
static int host_append_authority(struct efs_raft_host *h,int *hint){(void)h;(void)hint;return EFS_OK;}
static void fill_txid(struct efs_raft_host *h,struct efs_txid *t){(void)h;memset(t,0,sizeof(*t));}
int efs_lease_any(struct efs_kv *kv,efs_ino_t ino,uint64_t gen){(void)kv;(void)ino;(void)gen;return 0;}
static unsigned open_rows,found_row;
int efs_meta_apply_append_open(struct efs_kv *kv,efs_ino_t ino,uint64_t *off,uint64_t *len,uint32_t *n)
{(void)kv;(void)ino;*off=200;*len=8;*n=open_rows;return EFS_OK;}
int efs_meta_append_last_open(struct efs_kv *kv,efs_ino_t ino,uint64_t *gen,uint64_t *off,struct efs_opid *o,unsigned *found)
{(void)kv;assert(ino==42);*gen=7;*off=216;memset(o,0,sizeof(*o));o->client_uuid[0]=9;o->session_epoch=3;o->seq=5;
 *found=found_row;return EFS_OK;}
static int view_rc;static uint32_t view_epoch;static unsigned view_state;
static int host_session_owner_view(struct efs_raft_host *h,const uint8_t *uuid,uint32_t shard,int *hint,uint64_t *salt)
{(void)h;(void)hint;assert(uuid[0]==9 && shard==efs_kv_inode_shard(42));*salt=view_epoch|(uint64_t)view_state<<32|1ull<<40;
 return view_rc;}
static unsigned batched,fenced,retired,closed;static int fenced_rc,retire_rc;
int efs_meta_finish_append_fenced(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off,
    const uint8_t uuid[16],uint32_t epoch,const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *wait)
{(void)kv;(void)t;(void)ops;(void)ctx;(void)wait;assert(ino==42 && gen==7 && off==216 && uuid[0]==9 && epoch==3);
 fenced++;return fenced_rc;}
static int host_append_close_batched(struct efs_raft_host *h,efs_ino_t ino,uint64_t off,const uint8_t *id,
    struct efs_txid *t,int *hint,unsigned *removed)
{(void)h;(void)ino;(void)id;(void)t;(void)hint;if(removed){*removed=0;closed++;return EFS_OK;}assert(off==200);batched++;return EFS_OK;}
int efs_meta_retire_append_barriers(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid *id,const struct efs_txid *t,
    const struct efs_meta_append_ops *ops,void *ctx)
{(void)kv;(void)ino;(void)id;(void)t;(void)ctx;assert(ops==&host_retire_ops);retired++;return retire_rc;}
''' + step + r'''
static void run(int rc,unsigned state,uint32_t epoch,int want,unsigned want_batched,unsigned want_fenced)
{
 struct efs_raft_host h={0};uint8_t identity[EFS_CLOSE_STEP_VALUE]={0};
 view_rc=rc;view_state=state;view_epoch=epoch;batched=fenced=retired=0;
 int got=host_close_append_step(&h,42,identity);
 if(got!=want || batched!=want_batched || fenced!=want_fenced || retired) {
  fprintf(stderr,"owner rc=%d state=%u epoch=%u: got %d batched=%u fenced=%u, want %d %u %u\n",
          rc,state,epoch,got,batched,fenced,want,want_batched,want_fenced);
  assert(0);
 }
}
int main(void)
{
 open_rows=1;found_row=1;fenced_rc=EFS_OK;
 run(EFS_OK,EFS_SESSION_ACTIVE,4,EFS_ERR_BUSY,0,1);            /* revoked: released; another pass */
 fenced_rc=EFS_ERR_STALE;
 run(EFS_OK,EFS_SESSION_ACTIVE,4,EFS_ERR_STALE,0,1);
 fenced_rc=EFS_OK;
 run(EFS_OK,EFS_SESSION_ACTIVE,3,EFS_ERR_BUSY,1,0);            /* live: the hole */
 run(EFS_OK,EFS_SESSION_FENCING,4,EFS_ERR_BUSY,0,0);           /* revoke in progress */
 run(EFS_OK,EFS_SESSION_ACTIVE,2,EFS_ERR_BUSY,0,0);            /* older than the row */
 run(EFS_ERR_NOT_FOUND,0,0,EFS_ERR_BUSY,1,0);                  /* no session record: not proven revoked */
 run(EFS_ERR_NOT_PRIMARY,0,0,EFS_ERR_NOT_PRIMARY,0,0);
 found_row=0;
 run(EFS_OK,EFS_SESSION_ACTIVE,4,EFS_ERR_BUSY,1,0);
 /* K219: no OPEN row left, only barriers. A retirement to be run again (STALE) is the step's answer as it is, and the
  * close row is not touched: the periodic pass skips the file and comes back. */
 struct efs_raft_host h={0};uint8_t identity[EFS_CLOSE_STEP_VALUE]={0};open_rows=0;
 retire_rc=EFS_ERR_STALE;retired=closed=0;
 assert(host_close_append_step(&h,42,identity)==EFS_ERR_STALE && retired==1 && !closed);
 retire_rc=EFS_OK;retired=closed=0;
 assert(host_close_append_step(&h,42,identity)==EFS_OK && retired==1 && closed==1);
 puts("K191 close step: a revoked owner's tail is released, a live owner's range stays a hole, a revoke in progress is BUSY, a late barrier retirement is STALE PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k191-close-') as td:
    p = Path(td) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',  # devel's step calls fewer stubs
                   '-D_GNU_SOURCE', '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)
