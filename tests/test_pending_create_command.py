#!/usr/bin/env python3
"""Daemon pending CREATE encoding/apply preserves identity and rejects malformed input;
the expiry fence bit refuses (AGAIN, before any create) while the group's anchor
counts an enabled folder policy."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('raft_host')
def fn(name):
 a=s.index('static '+name);return s[a:s.index('\n}',a)+2]
o=(root/'src/sim/opid.c').read_text();a=o.index('int efs_opid_req_valid(');valid=o[a:o.index('\n}',a)+2]
tx=(root/'src/meta/txn.c').read_text();a=tx.index('int efs_txn_encode_excl_value(')
encode=tx[a:tx.index('\n}',a)+2]
code=r'''
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/opid.h"
#include "efs/expiry.h"
#include "efs/txn.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <sys/stat.h>
#define HOST_CREATE_NAME_OFF 31
#define HOST_CREATE_F_OPID 1
#define HOST_CREATE_F_PENDING 2
#define HOST_CREATE_F_FENCE 4
#define HOST_CREATE_F_PARENT 8
#define HOST_CREATE_F_SYMLINK 16
#define HOST_CREATE_F_MKDIR_ADMIT 32
#define HOST_SESS_REG_LEN 26
#define HOST_OPID_TRAILER 36
#define HOST_CMD_MAX 1024
#define APPLY_LOG(...) ((void)0)
struct efs_raft_host {struct efs_kv *kv;};
static int host_mkdir_admission_decode(const uint8_t *cmd,uint32_t len,uint8_t group,uint8_t *admission) {assert(0);return EFS_ERR_PROTO;}
static int host_mkdir_admission_apply(struct efs_raft_host *h,const uint8_t *admission,uint8_t group) {assert(0);return EFS_ERR_PROTO;}
static unsigned captured_calls,pending_calls,legacy_calls,fence_calls,fence_anchor;static int fence_rc;
int efs_expiry_folders_fence(struct efs_kv *kv,uint32_t anchor){(void)kv;fence_calls++;fence_anchor=anchor;return fence_rc;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(unsigned i=0;i<8;i++)v=v<<8|p[i];return v;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)rd64be((uint8_t[8]){0,0,0,0,p[0],p[1],p[2],p[3]});}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=v;v>>=8;}}
static void wr32be(uint8_t *p,uint32_t v){for(int i=3;i>=0;i--){p[i]=v;v>>=8;}}
uint32_t efs_kv_dentry_shard(efs_ino_t parent,const char *name,uint8_t layout) {(void)name;(void)layout;return efs_kv_inode_shard(parent);}
int efs_meta_apply_create_file_captured(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,uint32_t mode,const char *name,efs_ino_t ino,const struct efs_meta_create_parent *capture,const struct efs_opid_req *q,const uint8_t *uuid,uint32_t epoch,int pending,efs_ino_t *out) {
 (void)kv;(void)at;assert(parent==1&&mode==(S_IFREG|0600)&&!strcmp(name,"p")&&ino==4097);
 assert(capture->generation==17&&capture->mtime_gen==23&&capture->group==2);
 assert(q);if(pending)assert(uuid&&epoch==7);else assert(!uuid&&!epoch);captured_calls++;*out=ino;return EFS_OK;
}
int efs_meta_apply_create_file_log_pending(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,uint32_t mode,const char *name,efs_ino_t ino,int layout,const struct efs_opid_req *q,const uint8_t *uuid,uint32_t epoch,efs_ino_t *out) {
 (void)kv;(void)at;assert(parent==1&&mode==(S_IFREG|0600)&&!strcmp(name,"p")&&ino==4097&&layout==0);
 assert(epoch==7&&q&&q->id.seq==10&&q->ack==9&&uuid[0]==21&&uuid[15]==230);pending_calls++;*out=ino;return EFS_OK;
}
int efs_meta_apply_create_file_log_lease(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,uint32_t mode,const char *name,efs_ino_t ino,int layout,const struct efs_opid_req *q,const uint8_t *uuid,uint32_t epoch,efs_ino_t *out) {
 (void)kv;(void)at;(void)parent;(void)mode;(void)name;(void)layout;(void)q;
 /* K5: the CREATE-time open lease is the request's own session. */
 assert(uuid&&epoch==7&&uuid[0]==21&&uuid[15]==230);legacy_calls++;*out=ino;return EFS_OK;
}
static unsigned symlink_calls;
int efs_meta_apply_create_symlink(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,const char *name,const uint8_t *target,uint32_t length,const struct efs_opid_req *q,efs_ino_t ino,int layout,const struct efs_meta_create_parent *capture,efs_ino_t *out) {
 (void)kv;(void)at;assert(parent==1&&!strcmp(name,"p")&&ino==4097&&q&&q->id.seq==10);
 assert(length==3&&!memcmp(target,"abc",3));
 if(capture)assert(capture->generation==17&&capture->mtime_gen==23&&layout==EFS_META_LAYOUT_HASHED);
 else assert(layout==0);
 symlink_calls++;*out=ino;return EFS_OK;
}
int efs_meta_apply_mkdir_log_op(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,uint32_t mode,const char *name,efs_ino_t ino,int layout,const struct efs_opid_req *q,efs_ino_t *out) {assert(0);return EFS_ERR_IO;}
int efs_meta_apply_mkdir(struct efs_kv *kv,const struct efs_meta_attrs *at,efs_ino_t parent,uint32_t mode,const char *name,efs_ino_t *out) {assert(0);return EFS_ERR_IO;}
struct host_idx_ref;
static unsigned raw_calls;
static int host_prep_raw(struct efs_raft_host *h,uint32_t shard,int kind,const struct efs_txid *t,const struct efs_txn_parts *parts,const uint8_t *key,uint32_t kl,const uint8_t *pay,uint32_t pn,struct host_idx_ref *ref,int *hint) {
 (void)h;(void)shard;(void)t;(void)parts;(void)key;(void)kl;(void)ref;(void)hint;
 assert(kind==EFS_TXN_EXCL_VALUE && pn==9+EFS_META_SYMLINK_MAX);
 assert(pay[0]==EFS_TXN_PUT && efs_load_be32(pay+1)==EFS_TXN_ABSENT && efs_load_be32(pay+5)==EFS_META_SYMLINK_MAX);
 for(unsigned i=9;i<pn;i++){assert(pay[i]=='x');}
 raw_calls++;return EFS_OK;
}
static unsigned forwards;
static uint32_t host_fwd_opid(uint8_t *buf,uint32_t base,const struct efs_opid_req *q) {
 assert(q&&q->id.seq==10);memset(buf+base,0xa5,EFS_OPID_WIRE_LEN);return base+EFS_OPID_WIRE_LEN;
}
static void host_inode_forward(struct efs_raft_host *h,uint8_t type,const void *buf,uint32_t len,uint8_t reply,struct efs_msg_inode_reply *out,const uint8_t *groups,int ng) {
 (void)h;(void)out;assert(type==EFS_MSG_INODE_CREATE&&reply==EFS_MSG_INODE_CREATE_REPLY&&ng==1&&groups[0]==0);
 const struct efs_msg_inode_create *r=buf;assert(len==sizeof(*r)+EFS_OPID_WIRE_LEN);
 assert(r->parent==1&&!strcmp(r->name,"p")&&r->flags==EFS_CREATE_F_SYMLINK&&!r->owner&&r->target_len==EFS_META_SYMLINK_MAX);
 for(unsigned i=0;i<r->target_len;i++){assert(r->target[i]=='x');}
 for(unsigned i=sizeof(*r);i<len;i++){assert(((const uint8_t*)buf)[i]==0xa5);}
 forwards++;
}
'''+fn('void host_fwd_create')+encode+fn('int host_prep_value')+valid+fn('uint32_t pack_opid_trailer')+fn('void unpack_opid_trailer')+fn('int pack_create_cmd')+fn('int apply_create_cmd')+r'''
int main(void) {
 uint8_t bytes[1024],bad[1024];uint32_t n;struct efs_meta_attrs at={0};struct efs_raft_host host={0};
 struct efs_opid_req q={.id={.client_uuid={21,[15]=230},.session_epoch=7,.seq=10},.ack=9};
 assert(!pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,0,4097,0,&q,1));
 assert(!apply_create_cmd(&host,bytes,n,1,EFS_RAFT_GROUP_SHARD)&&pending_calls==1);
 assert(!apply_create_cmd(&host,bytes,n,2,EFS_RAFT_GROUP_SHARD)&&pending_calls==2);
 for(uint32_t length=2;length<n;length++){int rc=apply_create_cmd(&host,bytes,length,3,EFS_RAFT_GROUP_SHARD);assert(rc==EFS_ERR_PROTO||rc==EFS_ERR_UNSUPPORTED);}
 memcpy(bad,bytes,n);bad[1]|=128;assert(apply_create_cmd(&host,bad,n,3,EFS_RAFT_GROUP_SHARD)==EFS_ERR_UNSUPPORTED);
 memcpy(bad,bytes,n);bad[1]&=~HOST_CREATE_F_OPID;assert(apply_create_cmd(&host,bad,n,3,EFS_RAFT_GROUP_SHARD)==EFS_ERR_UNSUPPORTED);
 memcpy(bad,bytes,n);bad[32+19]=8;assert(apply_create_cmd(&host,bad,n,3,EFS_RAFT_GROUP_SHARD)==EFS_ERR_PROTO);
 memcpy(bad,bytes,n);bad[32+15]^=1;assert(apply_create_cmd(&host,bad,n,3,EFS_RAFT_GROUP_SHARD)==EFS_ERR_PROTO);
 assert(pending_calls==2 && !fence_calls);
 /* Fenced: refused in the group's apply before any create effect. */
 memcpy(bad,bytes,n);bad[1]|=HOST_CREATE_F_FENCE;fence_rc=EFS_ERR_AGAIN;
 assert(apply_create_cmd(&host,bad,n,5,EFS_RAFT_GROUP_SHARD2)==EFS_ERR_AGAIN&&fence_calls==1&&fence_anchor==2&&pending_calls==2);
 fence_rc=EFS_OK;
 assert(!apply_create_cmd(&host,bad,n,6,EFS_RAFT_GROUP_SHARD)&&fence_calls==2&&fence_anchor==1&&pending_calls==3);
 assert(pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,123,4097,0,&q,1)==EFS_ERR_INVAL);
 assert(pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,0,4097,0,NULL,1)==EFS_ERR_INVAL);
 assert(!pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,123,4097,0,&q,0));
 assert(!apply_create_cmd(&host,bytes,n,4,EFS_RAFT_GROUP_SHARD)&&legacy_calls==1&&fence_calls==2);
 assert(pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,123,4097,0,NULL,0)==EFS_ERR_INVAL); /* no stand-in owner */
 /* A captured command carries both generations in the log body before
  * the op-id trailer. All truncated/missing-capture variants fail closed. */
 assert(!pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,0,4097,EFS_META_LAYOUT_HASHED,&q,1));
 uint32_t body=n-HOST_OPID_TRAILER;
 memmove(bytes+body+16,bytes+body,HOST_OPID_TRAILER);
 wr64be(bytes+body,17);wr64be(bytes+body+8,23);n+=16;bytes[1]|=HOST_CREATE_F_PARENT;
 assert(!apply_create_cmd(&host,bytes,n,9,EFS_RAFT_GROUP_SHARD2)&&captured_calls==1);
 for(uint32_t length=2;length<n;length++) {
  int rc=apply_create_cmd(&host,bytes,length,10,EFS_RAFT_GROUP_SHARD2);
  assert(rc==EFS_ERR_PROTO||rc==EFS_ERR_UNSUPPORTED);
 }
 memcpy(bad,bytes,n);wr64be(bad+body,0);
 assert(apply_create_cmd(&host,bad,n,10,EFS_RAFT_GROUP_SHARD2)==EFS_ERR_PROTO);
 assert(captured_calls==1);
 assert(!pack_create_cmd(bytes,&n,1,S_IFREG|0600,"p",&at,0,4097,EFS_META_LAYOUT_HASHED,&q,0));
 body=n-HOST_OPID_TRAILER;memmove(bytes+body+16,bytes+body,HOST_OPID_TRAILER);
 wr64be(bytes+body,17);wr64be(bytes+body+8,23);n+=16;bytes[1]|=HOST_CREATE_F_PARENT;
 assert(!apply_create_cmd(&host,bytes,n,11,EFS_RAFT_GROUP_SHARD2)&&captured_calls==2);
 for(uint32_t length=2;length<n;length++) {
  int rc=apply_create_cmd(&host,bytes,length,12,EFS_RAFT_GROUP_SHARD2);
  assert(rc==EFS_ERR_PROTO||rc==EFS_ERR_UNSUPPORTED);
 }
 assert(captured_calls==2);
 /* Atomic symlink: explicit target body, no lease; local and captured. */
 for(int captured=0;captured<2;captured++) {
  assert(!pack_create_cmd(bytes,&n,1,S_IFLNK|0777,"p",&at,0,4097,captured?EFS_META_LAYOUT_HASHED:0,&q,0));
  body=n-HOST_OPID_TRAILER;
  uint32_t extra=captured?16:0;
  memmove(bytes+body+extra+7,bytes+body,HOST_OPID_TRAILER);
  if(captured){wr64be(bytes+body,17);wr64be(bytes+body+8,23);bytes[1]|=HOST_CREATE_F_PARENT;}
  uint32_t off=body+extra;wr32be(bytes+off,3);memcpy(bytes+off+4,"abc",3);
  n+=extra+7;bytes[1]|=HOST_CREATE_F_SYMLINK;
  assert(!apply_create_cmd(&host,bytes,n,20,EFS_RAFT_GROUP_SHARD));
  unsigned before=symlink_calls;
  for(uint32_t length=0;length<n;length++) {
   int rc=apply_create_cmd(&host,bytes,length,21,EFS_RAFT_GROUP_SHARD);
   assert(rc==EFS_ERR_PROTO||rc==EFS_ERR_UNSUPPORTED);
  }
  for(int badcase=0;badcase<9;badcase++) {
   memcpy(bad,bytes,n);
   switch(badcase) {
   case 0:wr32be(bad+off,0);break;
   case 1:wr32be(bad+off,EFS_META_SYMLINK_MAX+1);break;
   case 2:bad[off+4]=0;break;
   case 3:bad[1]|=HOST_CREATE_F_PENDING;break;
   case 4:bad[1]|=HOST_CREATE_F_FENCE;break;
   case 5:bad[1]&=~HOST_CREATE_F_OPID;break;
   case 6:wr32be(bad+10,S_IFREG|0777);break;
   case 7:bad[32]=1;break;
   case 8:wr64be(bad+52,0);break;
   }
   int rc=apply_create_cmd(&host,bad,n,22,EFS_RAFT_GROUP_SHARD);
   assert(rc==EFS_ERR_PROTO||rc==EFS_ERR_UNSUPPORTED);
  }
  assert(symlink_calls==before);
 }
 assert(symlink_calls==2);
 uint8_t target[EFS_META_SYMLINK_MAX+1];memset(target,'x',sizeof(target));
 assert(!host_prep_value(&host,1,NULL,NULL,NULL,0,NULL,EFS_TXN_ABSENT,EFS_TXN_PUT,target,EFS_META_SYMLINK_MAX,NULL,NULL));
 assert(host_prep_value(&host,1,NULL,NULL,NULL,0,NULL,EFS_TXN_ABSENT,EFS_TXN_PUT,target,sizeof(target),NULL,NULL)==EFS_ERR_INVAL);
 assert(raw_calls==1);
 struct efs_msg_inode_reply reply={0};uint8_t groups[]={0};
 host_fwd_create(&host,1,"p",S_IFLNK|0777,0,0,EFS_CREATE_F_SYMLINK,0,&q,&reply,groups,1,target,EFS_META_SYMLINK_MAX);
 assert(forwards==1);
 host_fwd_create(&host,1,"p",S_IFLNK|0777,0,0,EFS_CREATE_F_SYMLINK,0,&q,&reply,groups,1,target,EFS_META_SYMLINK_MAX+1);
 assert(forwards==1&&reply.status==EFS_INODE_RPC_INVAL);


 puts("pending CREATE command: full UUID/epoch/token, strict truncation/identity rejection, expiry fence refusal before effects and session-bound CREATE lease PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pending-command-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
