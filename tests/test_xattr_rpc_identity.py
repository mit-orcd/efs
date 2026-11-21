#!/usr/bin/env python3
"""Execute production xattr RPC construction; mutation identity and cleanup."""
from pathlib import Path
import subprocess,tempfile
root=Path(__file__).resolve().parents[1]
s=(root/'src/client/inode_rpc.c').read_text();a=s.index('int efs_client_rpc_xattr(');fn=s[a:s.index('\n}',a)+2]
a=s.index('static uint32_t opid_suffix(');suffix=s[a:s.index('\n}',a)+2]
code=r'''
#include "efs/protocol.h"
#include "efs/opid.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <string.h>
#include <stddef.h>
uint32_t efs_export_shard_of(efs_ino_t ino,uint32_t bits){(void)bits;return efs_kv_inode_shard(ino);}
static int active,ended,refuse,transport_rc,malformed,reads;
static uint64_t sequence;
static int opid_begin(struct efs_opid_req *q){if(refuse)return -1;assert(!active);active=1;memset(q,0,sizeof(*q));q->id.client_uuid[0]=7;q->id.session_epoch=1;q->id.seq=++sequence;q->ack=sequence-1;return 3;}
static void opid_refresh_ack(struct efs_opid_req *q){assert(active&&q->ack<q->id.seq);}
static void opid_end(int slot){assert(active&&slot==3);active=0;ended++;}
static int rpc_status_to_efs(uint8_t status){return status==EFS_INODE_RPC_OK?EFS_OK:EFS_ERR_NODATA;}
static int rpc_send_recv_admitted(uint32_t shard,const struct efs_opid *id,uint8_t type,const void *buf,uint32_t len,uint8_t expect,void *out,uint32_t hdr,uint32_t cap,uint32_t *got){
 (void)cap;assert(active&&shard==efs_kv_inode_shard(42)&&type==EFS_MSG_XATTR&&expect==EFS_MSG_XATTR_REPLY);
 const struct efs_msg_xattr *r=buf;assert(r->op==EFS_XATTR_REMOVE||r->op==EFS_XATTR_SET);
 assert(len==sizeof(*r)+r->nlen+r->vlen+EFS_OPID_WIRE_LEN);
 struct efs_opid_req q;efs_opid_req_unpack(&q,(const uint8_t *)buf+len-EFS_OPID_WIRE_LEN);
 assert(efs_opid_req_valid(&q)&&q.id.seq==id->seq&&q.ack<q.id.seq&&q.id.session_epoch==1);
 assert(!memcmp(q.id.client_uuid,id->client_uuid,16));
 struct efs_msg_xattr_reply *rep=out;memset(rep,0,hdr);rep->status=EFS_INODE_RPC_OK;*got=malformed?hdr-1:hdr;
 return transport_rc;
}
static int rpc_send_recv_shard(uint32_t shard,uint8_t type,const void *buf,uint32_t len,uint8_t expect,void *out,uint32_t hdr,uint32_t cap,uint32_t *got){
 (void)shard;(void)type;(void)expect;(void)cap;const struct efs_msg_xattr *r=buf;
 assert(!active&&len==sizeof(*r)+r->nlen+r->vlen);reads++;memset(out,0,hdr);*got=hdr;return EFS_OK;
}
'''+suffix+'\n'+fn+r'''
int main(void){
 assert(efs_client_rpc_xattr(1,42,EFS_XATTR_REMOVE,0,"user.x",6,NULL,0,NULL,NULL)==EFS_OK);assert(ended==1&&!active);
 transport_rc=EFS_ERR_NET;
 assert(efs_client_rpc_xattr(1,42,EFS_XATTR_REMOVE,0,"user.x",6,NULL,0,NULL,NULL)==EFS_ERR_NET);assert(ended==2&&!active);
 transport_rc=0;malformed=1;
 assert(efs_client_rpc_xattr(1,42,EFS_XATTR_SET,0,"user.x",6,"v",1,NULL,NULL)==EFS_ERR_PROTO);assert(ended==3&&!active);
 refuse=1;
 assert(efs_client_rpc_xattr(1,42,EFS_XATTR_REMOVE,0,"user.x",6,NULL,0,NULL,NULL)==EFS_ERR_BUSY);assert(ended==3);
 assert(efs_client_rpc_xattr(1,42,EFS_XATTR_GET,0,"user.x",6,NULL,0,NULL,NULL)==EFS_OK);assert(reads==1&&ended==3);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-xattr-rpc-') as tmp:
 p=Path(tmp)/'test.c';p.write_text(code)
 subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('xattr RPC identity/slot cleanup/read wire PASS (mocked transport, not live lost-reply validation)')
