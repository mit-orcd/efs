#!/usr/bin/env python3
"""Execute the production XATTR handler's framing checks with a stub host."""
from pathlib import Path
import subprocess
import tempfile
root = Path(__file__).resolve().parents[1]
s = (root / 'src/server/handler.c').read_text()
a = s.index('        case EFS_MSG_XATTR: {')
b = s.index('        case EFS_MSG_BENCH_PUT:', a)
case = s[a:b]
code = r'''
#define stop_cut_reply(t,i,s,p,c) ((void)0) /* K589: its own test */
#define stamped_send(c,t,p,n,s,r,b,l) (efs_conn_send_msg(c,r,b,l), 0) /* K664: its own test */
static int close_conn;
#define import_replaces(ok, r) 0
#include "efs/protocol.h"
#include "efs/opid.h"
#include <assert.h>
#include <stddef.h>
#include <string.h>
static int calls, expect_identity;
static uint8_t status;
static void server_raft_host_xattr(efs_ino_t ino,uint8_t op,uint32_t flags,
 const uint8_t *name,uint16_t nlen,const uint8_t *val,uint32_t vlen,
 const struct efs_opid_req *q,struct efs_msg_xattr_reply *out,uint32_t *len){
 (void)ino;(void)op;(void)flags;(void)val;(void)vlen;(void)len;
 calls++;assert(nlen==6&&!memcmp(name,"user.x",6));
 assert(!!q==expect_identity);
 if(q)assert(q->id.client_uuid[0]==7&&q->id.session_epoch==4&&q->id.seq==9&&q->ack==8);
 out->status=EFS_INODE_RPC_OK;
}
int efs_conn_send_msg(struct efs_conn *conn,uint8_t type,const void *buf,uint32_t len){
 (void)conn;assert(type==EFS_MSG_XATTR_REPLY&&len>=offsetof(struct efs_msg_xattr_reply,data));
 status=((const struct efs_msg_xattr_reply *)buf)->status;return 0;
}
static void handle(void *payload,uint32_t payload_len){void *conn=NULL;switch(EFS_MSG_XATTR){
'''+case+r'''
}}
int main(void){
 uint8_t buf[sizeof(struct efs_msg_xattr)+6+EFS_OPID_WIRE_LEN+1]={0};
 struct efs_msg_xattr *r=(void *)buf;r->ino=42;r->op=EFS_XATTR_REMOVE;r->nlen=6;
 memcpy(buf+sizeof(*r),"user.x",6);
 struct efs_opid_req q={.id={.client_uuid={7},.session_epoch=4,.seq=9},.ack=8};
 uint32_t base=sizeof(*r)+6;
 efs_opid_req_pack(&q,buf+base);expect_identity=1;
 handle(buf,base+EFS_OPID_WIRE_LEN);assert(calls==1&&status==EFS_INODE_RPC_OK);
 for(uint32_t n=0;n<base+EFS_OPID_WIRE_LEN;n++){
  handle(buf,n);assert(calls==1&&status!=EFS_INODE_RPC_OK);
 }
 handle(buf,base+EFS_OPID_WIRE_LEN+1);assert(calls==1&&status!=EFS_INODE_RPC_OK);
 r->vlen=UINT32_MAX;handle(buf,sizeof(buf));assert(calls==1&&status!=EFS_INODE_RPC_OK);
 r->vlen=0;r->nlen=EFS_XATTR_NAME_MAX+1;handle(buf,sizeof(buf));assert(calls==1);
 r->nlen=6;r->op=EFS_XATTR_GET;expect_identity=0;handle(buf,base);
 assert(calls==2&&status==EFS_INODE_RPC_OK);
 handle(buf,base+EFS_OPID_WIRE_LEN);assert(calls==2&&status!=EFS_INODE_RPC_OK);
 return 0;
}
'''
host = (root / 'src/server/raft_host.c').read_text()
def extract(name):
    import re
    m = re.search(r'^static [^\n]+ ' + name + r'\(', host, re.M)
    assert m, name
    a = m.start()
    return host[a:host.index('\n}', a)+2]
logcode = r'''
#include "efs/meta_apply.h"
#include "efs/protocol.h"
#include "efs/byteorder.h"
#include <assert.h>
#include <string.h>
#define HOST_XATTR_HDR 64
#define HOST_OPID_TRAILER 36
#define rd32be efs_load_be32
#define rd64be efs_load_be64
#define wr32be efs_store_be32
#define wr64be efs_store_be64
#define efs_telemetry_log(...) ((void)0)
struct efs_raft_host {struct efs_kv *kv;};
static int applied;
int efs_meta_apply_xattr_op(struct efs_kv *kv,efs_ino_t ino,uint64_t now,uint8_t op,uint32_t flags,const uint8_t *name,uint16_t nl,const uint8_t *val,uint32_t vl,const struct efs_opid_req *q){
 (void)kv;(void)now;(void)op;(void)flags;(void)val;assert(ino==42&&nl==6&&vl==0&&!memcmp(name,"user.x",6));
 assert(q->id.client_uuid[0]==7&&q->id.session_epoch==4&&q->id.seq==9&&q->ack==8);applied++;return EFS_OK;
}
''' + extract('pack_opid_trailer') + '\n' + extract('apply_xattr_cmd') + r'''
int main(void){
 struct efs_raft_host h={0};uint8_t cmd[71]={0};cmd[1]=EFS_XATTR_REMOVE;
 wr64be(cmd+2,42);cmd[23]=6;memcpy(cmd+64,"user.x",6);
 struct efs_opid_req q={.id={.client_uuid={7},.session_epoch=4,.seq=9},.ack=8};
 assert(pack_opid_trailer(cmd+28,&q)==36);
 for(unsigned n=0;n<70;n++)assert(apply_xattr_cmd(&h,cmd,n,1)==EFS_ERR_UNSUPPORTED);
 assert(!applied);assert(apply_xattr_cmd(&h,cmd,71,1)==EFS_ERR_UNSUPPORTED);
 assert(apply_xattr_cmd(&h,cmd,70,1)==EFS_OK&&applied==1);
 wr32be(cmd+24,UINT32_MAX);assert(apply_xattr_cmd(&h,cmd,70,1)==EFS_ERR_UNSUPPORTED&&applied==1);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-xattr-wire-') as tmp:
    p=Path(tmp)/'wire.c';p.write_text(code)
    subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
    p.write_text(logcode)
    subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('xattr production handler and log framing PASS (stubbed host/metadata)')
