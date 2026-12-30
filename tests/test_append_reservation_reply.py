#!/usr/bin/env python3
"""A proved reservation reply must not depend on a later attribute collect."""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_APPEND_HOST_SOURCE')
a=s.index('static void host_append_owner(');b=s.index('\n}',a)+2
pa=s.index('static int host_append_probe(');pb=s.index('\n}',pa)+2
ga=s.index('/* K142: the ordered wait.');gb=s.index('/* K15/W64 cleanup-append')
code=r'''
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "append_queue.h"
#include "../src/server/append_queue.c"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
struct efs_raft_host {int running;struct efs_kv *kv;};
static int reserve_rc,abandon_rc,probe_rc,collects,transactions,probes;
static uint64_t durable_offset=123;
static int host_append_transaction(struct efs_raft_host *h,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,uint64_t *off,int *hint){(void)h;assert(ino==7&&len==6&&q->id.seq==1&&q->id.session_epoch==2&&q->ack==0);transactions++;*hint=2;if(!reserve_rc)*off=durable_offset;return reserve_rc;}
static int host_append_abandon(struct efs_raft_host *h,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,unsigned *retired,int keep,int *hint){(void)h;(void)q;(void)hint;assert(ino==7&&len==6);*retired=keep?2:1;return abandon_rc;}
static int stub_nopen=1;
int efs_meta_apply_append_state(struct efs_kv *kv,efs_ino_t ino,uint64_t *wm,uint64_t *fr,uint32_t *n){(void)kv;(void)ino;(void)wm;(void)fr;*n=stub_nopen;return EFS_OK;}
static int auth_rc,admit_rc;
static int host_append_authority(struct efs_raft_host *h,int *hint){(void)h;(void)hint;return auth_rc;}
static void host_need_both(uint8_t g[2]){g[0]=0;g[1]=2;}
static int host_append_session_admit_covered(struct efs_raft_host *h,efs_ino_t ino,const struct efs_opid_req *q,int *hint,uint8_t cov){(void)h;(void)ino;(void)q;(void)hint;assert(cov==5);return admit_rc;}
/* K137 round 3: the probe runs capture and frees its plan; the status is capture's. */
int efs_meta_capture_append(struct efs_kv *kv,efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,efs_txn_coord_fn co,void *ctx,struct efs_meta_append_plan *out){(void)kv;(void)q;(void)co;(void)ctx;(void)out;assert(ino==7&&len==6);probes++;return probe_rc;}
static int __attribute__((unused)) host_txn_coord(void *ctx,const struct efs_txid *id,uint32_t sh,int *d){(void)ctx;(void)id;(void)sh;(void)d;return EFS_OK;}
int efs_meta_apply_getattr(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn co,void *ctx,struct efs_meta_stat *st){(void)kv;(void)ino;(void)co;(void)ctx;(void)st;collects++;return EFS_ERR_IO;}
/* K194: the grant's content epoch comes from a local row read after the grant. */
static int row_rc;
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *row){(void)kv;assert(ino==7&&transactions);memset(row,0,sizeof(*row));row->content_epoch=9;return row_rc;}
static void __attribute__((unused)) stat_to_inode(const struct efs_meta_stat *st,struct efs_inode *ino){(void)st;(void)ino;assert(0);}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int hint){out->primary_id=hint<0?0:hint+1;out->status=rc==EFS_OK?EFS_INODE_RPC_OK:rc==EFS_ERR_UNREGISTERED?EFS_INODE_RPC_UNREGISTERED:rc==EFS_ERR_FOREIGN_OPEN?EFS_INODE_RPC_FOREIGN_OPEN:EFS_INODE_RPC_BUSY;}
''' + s[pa:pb] + s[ga:gb] + s[a:b] + r'''
int main(void){struct efs_raft_host h={.running=1};uint8_t uuid[16]={1};uint64_t ack=0;struct efs_msg_inode_reply out={0};
 host_append_owner(&h,7,6,uuid,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_OK&&out.inode.ino==7&&out.inode.atime==123&&out.inode.size==129&&out.inode.content_epoch==9&&transactions==1&&!collects);
 /* A row that cannot be read: the grant still answers, with the oldest epoch. */
 row_rc=EFS_ERR_IO;memset(&out,0,sizeof(out));host_append_owner(&h,7,6,uuid,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_OK&&out.inode.atime==123&&!out.inode.content_epoch);row_rc=EFS_OK;
 /* A repeated identity returns its proved range, regardless of a later
  * file size or failed unrelated storage reads. */
 memset(&out,0,sizeof(out));host_append_owner(&h,7,6,uuid,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_OK&&out.inode.atime==123&&out.inode.size==129&&!collects);
 reserve_rc=EFS_ERR_BUSY;memset(&out,0,sizeof(out));host_append_owner(&h,7,6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_BUSY&&!out.inode.size);
 int before=transactions;host_append_owner(&h,7,6,uuid,2,1,NULL,&out);assert(out.status==EFS_INODE_RPC_UNREGISTERED&&transactions==before);
 host_append_owner(&h,7,EFS_APPEND_ABANDON|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_OK&&out.inode.nlink==1&&transactions==before);
 host_append_owner(&h,7,EFS_APPEND_ABANDON|EFS_APPEND_KEEP|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_OK&&out.inode.nlink==2&&transactions==before);
 host_append_owner(&h,7,EFS_APPEND_KEEP|6,uuid,2,1,&ack,&out);assert(out.status!=EFS_INODE_RPC_OK&&transactions==before);
 /* K137: a probe is neither a reserve nor an abandon; the flags never combine. */
 int tx=transactions;probe_rc=EFS_ERR_FOREIGN_OPEN;memset(&out,0,sizeof(out));
 host_append_owner(&h,7,EFS_APPEND_PROBE|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_FOREIGN_OPEN&&probes==1&&transactions==tx);
 probe_rc=EFS_OK;host_append_owner(&h,7,EFS_APPEND_PROBE|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_OK&&probes==2&&transactions==tx&&!out.inode.size);
 host_append_owner(&h,7,EFS_APPEND_PROBE|EFS_APPEND_ABANDON|6,uuid,2,1,&ack,&out);assert(out.status!=EFS_INODE_RPC_OK&&probes==2&&transactions==tx);
 host_append_owner(&h,7,EFS_APPEND_PROBE|EFS_APPEND_KEEP|6,uuid,2,1,&ack,&out);assert(out.status!=EFS_INODE_RPC_OK&&probes==2&&transactions==tx);
 /* The real probe: an admission error passes through before capture runs. */
 probe_rc=EFS_ERR_FOREIGN_OPEN;admit_rc=EFS_ERR_UNREGISTERED;memset(&out,0,sizeof(out));
 host_append_owner(&h,7,EFS_APPEND_PROBE|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_UNREGISTERED&&probes==2);
 admit_rc=EFS_OK;host_append_owner(&h,7,EFS_APPEND_PROBE|6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_FOREIGN_OPEN&&probes==3);
 /* K142: the queued uuid is the head; its granted reserve takes it out of the queue. */
 assert(efs_aq_len(&host_append_queue,7)==1);
 reserve_rc=EFS_OK;memset(&out,0,sizeof(out));host_append_owner(&h,7,6,uuid,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_OK&&efs_aq_len(&host_append_queue,7)==0);
 /* K142: a full table queues nobody and refuses nobody: the request is served unordered. */
 uint8_t other[16]={9};probe_rc=EFS_OK;stub_nopen=0;
 assert(efs_aq_join(&host_append_queue,7,uuid)==0);
 memset(&out,0,sizeof(out));host_append_owner(&h,7,EFS_APPEND_PROBE|6,other,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_FOREIGN_OPEN&&efs_aq_len(&host_append_queue,7)==2);
 for(unsigned k=0;efs_aq_join(&host_append_queue,100+k,uuid)==0;k++);
 uint8_t third[16]={10};
 memset(&out,0,sizeof(out));host_append_owner(&h,7,EFS_APPEND_PROBE|6,third,2,1,&ack,&out);
 assert(out.status==EFS_INODE_RPC_OK&&efs_aq_len(&host_append_queue,7)==2);
 before=transactions;h.running=0;host_append_owner(&h,7,6,uuid,2,1,&ack,&out);assert(out.status==EFS_INODE_RPC_BUSY&&transactions==before);
 puts("append reply: exact durable range, replay, refused admission, abandon and no post-acceptance stat dependency PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-reply-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src'/'server'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
