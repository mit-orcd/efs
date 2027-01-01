#!/usr/bin/env python3
"""Execute LOOKUP handler and peer receive boundaries with exact new frames."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
peer=csrc.inode_peer()
handler=(root/'src/server/handler.c').read_text()
a=handler.index('        case EFS_MSG_INODE_LOOKUP: {');case=handler[a:handler.index('        case EFS_MSG_INODE_CREATE:',a)]
code=r'''
#include <efs/protocol.h>
#include <efs/compact_inode.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
struct group_views {int unused;};
struct efs_raft_host {int raft_id;struct group_views gv;};
struct efs_conn {int fd;};static struct efs_conn connection;
static int delta,bad_type,drops,releases,sends,host_calls;
static int peer_addr(struct efs_raft_host*h,int id,char*name,size_t cap,uint16_t*port){(void)h;(void)id;strncpy(name,"127.0.0.1",cap);*port=19001;return 0;}
static struct efs_conn *server_peer_conn_get(const char*h,uint16_t p){(void)h;(void)p;return &connection;}
static void server_peer_conn_drop(const char*h,uint16_t p,struct efs_conn*c){(void)h;(void)p;(void)c;drops++;}
static void server_peer_conn_release(const char*h,uint16_t p,struct efs_conn*c){(void)h;(void)p;(void)c;releases++;}
static struct efs_msg_inode_lookup_reply sent;
#define stamped_send(c,t,p,n,s,r,b,l) (efs_conn_send_msg(c,r,b,l), 0) /* K664: its own test */
static int close_conn;
int efs_conn_send_msg(struct efs_conn*c,uint8_t t,const void*p,uint32_t len){(void)c;sends++;
 if(t==EFS_MSG_INODE_LOOKUP_REPLY){assert(len==sizeof(sent));memcpy(&sent,p,len);}
 else { assert(t==EFS_MSG_INODE_LOOKUP&&len==sizeof(struct efs_msg_inode_lookup)); }
 return 0;
}
int efs_conn_recv_msg(struct efs_conn*c,uint8_t*t,void**buf,uint32_t*len){(void)c;
 struct efs_msg_inode_lookup_reply*r=calloc(1,sizeof(*r)+1);assert(r);r->rpc.status=EFS_INODE_RPC_NOT_FOUND;r->parent_state=EFS_LOOKUP_PARENT_PRESENT;r->parent.ino=7;r->parent.uid=123;
 *buf=r;*len=sizeof(*r)+delta;*t=bad_type?EFS_MSG_INODE_GETATTR_REPLY:EFS_MSG_INODE_LOOKUP_REPLY;return 0;}
static void server_raft_host_lookup(efs_ino_t parent,const char*name,struct efs_msg_inode_lookup_reply*out){assert(parent==7&&!strcmp(name,"child"));host_calls++;out->rpc.status=EFS_INODE_RPC_NOT_FOUND;out->parent_state=EFS_LOOKUP_PARENT_PRESENT;out->parent.ino=parent;}
'''+peer+r'''
static void handle(uint8_t type,void*payload,uint32_t payload_len){struct efs_conn*conn=&connection;switch(type){
'''+case+r'''
 default:assert(0);}}
int main(void){struct efs_raft_host h={0};struct efs_msg_inode_lookup q={.parent=7};strcpy(q.name,"child");
 struct efs_msg_inode_lookup_reply out,before;
 for(delta=-1;delta<=1;delta++){
  memset(&out,0x5a,sizeof(out));before=out;drops=releases=0;
  int rc=host_inode_rpc_peer(&h,1,EFS_MSG_INODE_LOOKUP,&q,sizeof(q),EFS_MSG_INODE_LOOKUP_REPLY,&out,sizeof(out));
  if(delta)assert(rc==-1&&drops==1&&!releases&&!memcmp(&out,&before,sizeof(out)));
  else assert(!rc&&!drops&&releases==1&&out.parent.ino==7&&out.parent.uid==123);
 }
 delta=0;bad_type=1;assert(host_inode_rpc_peer(&h,1,EFS_MSG_INODE_LOOKUP,&q,sizeof(q),EFS_MSG_INODE_LOOKUP_REPLY,&out,sizeof(out))==-1);
 sends=0;handle(EFS_MSG_INODE_LOOKUP,&q,sizeof(q));assert(host_calls==1&&sends==1&&sent.parent_state==EFS_LOOKUP_PARENT_PRESENT);
 for(int change=-1;change<=1;change+=2){handle(EFS_MSG_INODE_LOOKUP,&q,sizeof(q)+change);assert(host_calls==1&&sent.rpc.status==EFS_INODE_RPC_INVAL&&sent.parent_state==EFS_LOOKUP_PARENT_NONE);}
 /* Protocol 35: a frame reaches the handler only through efs_inode_unpack(), so termination is the wire layer's:
  * an unterminated name cannot be packed, and the longest counted name unpacks terminated. */
 {uint8_t wire[EFS_INODE_WIRE_MAX];uint32_t n,full;struct efs_msg_inode_lookup in;
  memset(q.name,'x',sizeof(q.name));assert(efs_inode_pack(EFS_MSG_INODE_LOOKUP,&q,sizeof(q),wire,&n)==EFS_ERR_PROTO);
  q.name[255]=0;assert(!efs_inode_pack(EFS_MSG_INODE_LOOKUP,&q,sizeof(q),wire,&n));
  memset(&in,0x5a,sizeof(in));assert(!efs_inode_unpack(EFS_MSG_INODE_LOOKUP,wire,n,&in,&full)&&full==sizeof(in)&&!in.name[255]&&strlen(in.name)==255);}
 strcpy(q.name,"a/b");handle(EFS_MSG_INODE_LOOKUP,&q,sizeof(q));assert(host_calls==1&&sent.rpc.status==EFS_INODE_RPC_INVAL);
 q.name[0]=0;handle(EFS_MSG_INODE_LOOKUP,&q,sizeof(q));assert(host_calls==1);
 strcpy(q.name,"child");q.parent=0;handle(EFS_MSG_INODE_LOOKUP,&q,sizeof(q));assert(host_calls==1);
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-lookup-boundary-') as d:
    p=Path(d)/'t.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('LOOKUP boundaries: exact handler request/response, malformed name refusal, exact peer frame before copy PASS')
