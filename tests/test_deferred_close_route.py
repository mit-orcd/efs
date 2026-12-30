#!/usr/bin/env python3
"""Deferred-close routing regression (also retains K191 owner cases).

K191 unit: what the close step does with a file's OPEN append reservations.

Runs the real host_close_append_step of raft_host.c over a scripted session owner. The owner of the highest OPEN row
decides: revoked (ACTIVE at a later epoch), that row goes through the session-cleanup step, which releases an
unpublished tail; live, or unknown to the session group, the batched close makes a hole as before; a revoke in
progress, or an epoch older than the row's, answers BUSY and touches nothing. A failed owner read answers itself."""
import os, shlex, subprocess, tempfile
from pathlib import Path
import csrc
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
a = s.rindex('static int host_close_append_step(')  # the definition, after the forward declaration
step = s[a:s.index('\n}', a) + 2]

def function(name):
    start=s.index(name)
    return s[start:s.index('\n}',start)+2]

policy=function('static int host_submit_serves_forward(')+function('static int host_forward_refused(')
entry_start=s.index('void server_raft_host_submit(')
entry_end=s.index('#if EFS_FAULTS',entry_start)
handler_start=s.index('    if(clen && cmd[0]==EFS_MD_REQ_CLOSE_APPEND_NEXT)',entry_end)
handler_end=s.index('    if (clen >= HOST_CFG_LEN',handler_start)
submit=('static unsigned host_reads_enter(void){return 0;} static void host_reads_leave(const unsigned *h){(void)h;} static int host_request_proposed __attribute__((unused)); struct host_moved_guard { uint64_t seen; int proposed; uint8_t cmd; void *out; }; static void host_submit_moved(const struct host_moved_guard *g) { (void)g; }\n' 'static uint64_t server_raft_host_read_stamp(void) { return 0; } /* K664 */\n'+function('static void host_serving_forward_restore(')+s[entry_start:entry_end]+
        s[handler_start:handler_end]+'\n    out->rc=EFS_ERR_UNSUPPORTED;\n}\n')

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
#include "efs/meta_cmd.h"
#include "efs/protocol.h"
#define HOST_SESS_CREATE_LEN 22
#define HOST_SUBMIT_FORWARDED 0x80
static __thread int host_serving_forward;
static __thread int host_wait_progress_only;
static void host_wait_progress_restore(int *outer){host_wait_progress_only=*outer;}
/* D173: the stub member is zeroed, a normal member: the mode guards are compiled and never ask the predicate. */
#define EFS_MEMBER_MODE_METADATA 1
struct stub_member {uint32_t member_mode;};
static int metadata_only_command_refused(const uint8_t *c,uint32_t n){(void)c;(void)n;assert(!"a normal member asked the mode predicate");return 1;}
struct efs_raft_host {struct efs_kv *kv;int single;struct stub_member s[1];};
static int host_hint_leader(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 0;}

PLACE_POLICY

static int host_close_append_step(struct efs_raft_host *,efs_ino_t,const uint8_t [EFS_CLOSE_STEP_VALUE]);
static struct efs_raft_host *g_host;
static int host_accepting(struct efs_raft_host *h){return h!=NULL;}
static int host_group_retired(struct efs_raft_host *h,uint8_t group){(void)h;(void)group;return 0;}
static int host_hint_peer(struct efs_raft_host *h,const uint8_t *groups,int n){(void)h;(void)groups;(void)n;return 1;}
static uint64_t rd64be(const uint8_t *);
static void host_need_both(uint8_t *);
static int host_hosts(struct efs_raft_host *,uint8_t);
PLACE_SUBMIT
struct host_resize_ctx {struct efs_raft_host *h;int *hint;};
static const struct efs_meta_append_ops host_append_ops, host_retire_ops;
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=8;i;i--){p[i-1]=(uint8_t)v;v>>=8;}}
static void host_need_both(uint8_t *g){g[0]=0;g[1]=2;}
static int host_hosts(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return !h->single || !g;}
static int host_pick_peer(struct efs_raft_host *h,const uint8_t *g,int n,int p){(void)h;(void)g;(void)p;assert(n==2);return 1;}
static int host_remote_cmd(struct efs_raft_host *h,uint8_t g,const uint8_t *c,uint32_t n,
    struct efs_msg_raft_mkfs_reply *r,int p){(void)h;(void)r;assert(p==1 && n==45 && c[0]==EFS_MD_REQ_CLOSE_APPEND_NEXT);
 uint8_t packet[46]={g|HOST_SUBMIT_FORWARDED},received;memcpy(packet+1,c,n);
 (void)received;struct efs_raft_host dual={0};struct efs_raft_host *previous=g_host;g_host=&dual;
 server_raft_host_submit(packet,sizeof(packet),r);g_host=previous;return r->rc;}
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
static unsigned batched,fenced,retired;static int fenced_rc;
int efs_meta_finish_append_fenced(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off,
    const uint8_t uuid[16],uint32_t epoch,const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *wait)
{(void)kv;(void)t;(void)ops;(void)ctx;(void)wait;assert(ino==42 && gen==7 && off==216 && uuid[0]==9 && epoch==3);
 fenced++;return fenced_rc;}
static int host_append_close_batched(struct efs_raft_host *h,efs_ino_t ino,uint64_t off,const uint8_t *id,
    struct efs_txid *t,int *hint,unsigned *removed)
{(void)h;(void)ino;(void)id;(void)t;(void)hint;if(removed){*removed=0;return EFS_OK;}assert(off==200);
 /* A newly generated exact-image PREPARE must be allowed one hop from the
  * coordinator. Its recipient must refuse any additional forwarding. */
 if(host_forward_refused(h,0,hint))return EFS_ERR_NOT_PRIMARY;
 uint8_t packet[2]={HOST_SUBMIT_FORWARDED,EFS_MD_CMD_PREPARE},group;
 assert(host_submit_serves_forward(packet,sizeof(packet),&group));
 int previous=host_serving_forward;host_serving_forward=1;
 assert(host_forward_refused(h,group,hint));host_serving_forward=previous;
 batched++;return EFS_OK;}
int efs_meta_retire_append_barriers(struct efs_kv *kv,efs_ino_t ino,const struct efs_opid *id,const struct efs_txid *t,
    const struct efs_meta_append_ops *ops,void *ctx)
{(void)kv;(void)ino;(void)id;(void)t;(void)ops;(void)ctx;retired++;return EFS_OK;}
'''.replace('PLACE_POLICY',policy).replace('PLACE_SUBMIT',submit) + step + r'''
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
 /* Single-group leader -> dual-host coordinator -> inode-group leader.
  * The original classifier caused the PREPARE to be refused forever. */
 struct efs_raft_host single={.single=1};uint8_t close_identity[EFS_CLOSE_STEP_VALUE]={0};
 view_rc=EFS_OK;view_state=EFS_SESSION_ACTIVE;view_epoch=3;
 assert(host_close_append_step(&single,42,close_identity)==EFS_ERR_BUSY);
 assert(batched==1 && fenced==0 && !host_serving_forward);
 /* Real submit entry/handler rejects framing, inode/group and host errors,
  * and restores an outer forwarded scope through every early return. */
 struct efs_raft_host dual={0};struct efs_msg_raft_mkfs_reply reply;
 uint8_t request[47]={HOST_SUBMIT_FORWARDED|efs_raft_shard_group(efs_kv_inode_shard(42)),EFS_MD_REQ_CLOSE_APPEND_NEXT};
 wr64be(request+2,42);g_host=&dual;host_serving_forward=1;
 server_raft_host_submit(NULL,46,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);
 server_raft_host_submit(request,0,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);
 server_raft_host_submit(request,47,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);
 server_raft_host_submit(request,45,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);
 request[0]^=2;server_raft_host_submit(request,46,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);request[0]^=2;
 wr64be(request+2,0);server_raft_host_submit(request,46,&reply);assert(reply.rc==EFS_ERR_INVAL && host_serving_forward==1);wr64be(request+2,42);
 g_host=&single;server_raft_host_submit(request,46,&reply);assert(reply.rc==EFS_ERR_NOT_PRIMARY && host_serving_forward==1);
 g_host=&dual;server_raft_host_submit(request,46,&reply);assert(reply.rc==EFS_ERR_BUSY && host_serving_forward==1);
 g_host=NULL;host_serving_forward=0;
 uint8_t malformed[1]={HOST_SUBMIT_FORWARDED},group;
 assert(host_submit_serves_forward(malformed,sizeof(malformed),&group));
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
 puts("Deferred coordinator route and K191 close step: a revoked owner's tail is released, a live owner's range stays a hole, a revoke in progress is BUSY PASS");
 return 0;
}
'''
from fixture_work import fixture_work
with fixture_work(prefix='efs-k191-close-') as td:
    p = Path(td) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-unused-variable',  # devel's step calls fewer stubs
                   '-D_GNU_SOURCE', '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run(wrap() + [str(p.with_suffix(''))], check=True, timeout=30)
