#!/usr/bin/env python3
"""Production LOOKUP decoder and forwarder retain only explicit parent proof."""
from pathlib import Path
import os, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
client=Path(os.environ.get('EFS_INODE_RPC_SOURCE',root/'src/client/inode_rpc.c')).read_text()
server=Path(os.environ.get('EFS_RAFT_HOST_SOURCE',root/'src/server/raft_host.c')).read_text()
def fn(source, signature):
    a=source.index(signature)
    return source[a:source.index('\n}',a)+2]
code=r'''
#include <efs/protocol.h>
#include <assert.h>
#include <string.h>
#include <sys/stat.h>
static struct efs_msg_inode_lookup_reply wire;
static int transport, requests, notes, learned;
static void efs_client_session_fence(int rc){(void)rc;}
static int rpc_send_recv_owner(efs_ino_t ino,uint8_t type,const void *req,uint32_t len,uint8_t expect,void *out,uint32_t cap){
 const struct efs_msg_inode_lookup*q=req;
 assert(ino==7&&type==EFS_MSG_INODE_LOOKUP&&len==sizeof(*q)&&q->parent==7&&!strcmp(q->name,"child"));
 assert(expect==EFS_MSG_INODE_LOOKUP_REPLY&&cap==sizeof(wire));requests++;memcpy(out,&wire,sizeof(wire));return transport;
}
static int efs_client_row_uncached;
static void rpc_learn_leader(const struct efs_msg_inode_reply*r){(void)r;learned++;}
static void vic_note(const struct efs_inode*r){(void)r;notes++;}
'''+fn(client,'static int rpc_status_to_efs(')+fn(client,'int efs_client_rpc_lookup_parent(')+fn(client,'void efs_client_lookup_note(')+fn(client,'int efs_client_rpc_lookup(')+r'''
struct efs_raft_host {int n;};
#define host_no_second_hop(h) 0 /* K583: these requests come from a client */
static int peers, peer_failure, peer_calls, leader_notes;
static int host_pick_peer(struct efs_raft_host*h,const uint8_t*g,int n,int skip){(void)h;(void)g;(void)n;return peers?skip==0?1:0:-1;}
static void host_fwd_leader_note(uint8_t g,int n){(void)g;(void)n;leader_notes++;}
static int host_inode_rpc_peer(struct efs_raft_host*h,int rid,uint8_t type,const void*req,uint32_t len,uint8_t expect,void*out,uint32_t cap){
 (void)h;(void)rid;const struct efs_msg_inode_lookup*q=req;
 assert(type==EFS_MSG_INODE_LOOKUP&&len==sizeof(*q)&&q->parent==7&&!strcmp(q->name,"child"));
 assert(expect==EFS_MSG_INODE_LOOKUP_REPLY&&cap==sizeof(wire));peer_calls++;
 memcpy(out,&wire,sizeof(wire));return peer_failure;
}
'''+fn(server,'static void host_fwd_lookup(')+r'''
static void valid(void){memset(&wire,0,sizeof(wire));wire.rpc.status=EFS_INODE_RPC_OK;wire.rpc.inode.ino=8;wire.rpc.inode.parent=7;strcpy(wire.rpc.inode.name,"child");wire.parent_state=EFS_LOOKUP_PARENT_PRESENT;wire.parent.ino=7;wire.parent.mode=S_IFDIR|0700;wire.parent.uid=123;wire.parent.gid=456;transport=0;}
static int read_reply(struct efs_inode*p){struct efs_inode child={.ino=999};int rc=efs_client_rpc_lookup_parent(1,7,"child",&child,p);if(rc)assert(child.ino==999);return rc;}
int main(void){
 struct efs_inode p;valid();assert(!read_reply(&p)&&p.ino==7&&p.uid==123&&p.gid==456&&requests==1&&!notes&&learned==1);
 wire.parent.mode=S_IFDIR|0000;wire.rpc.status=EFS_INODE_RPC_NOT_FOUND;assert(read_reply(&p)==EFS_ERR_NOT_FOUND&&p.ino==7&&p.mode==(S_IFDIR|0000)&&!notes);
 wire.rpc.status=EFS_INODE_RPC_ERROR;assert(read_reply(&p)==EFS_ERR_IO&&p.ino==7);
 transport=EFS_ERR_BUSY;assert(read_reply(&p)==EFS_ERR_BUSY&&p.ino==7); /* exhausted after proof */
 valid();wire.parent_state=EFS_LOOKUP_PARENT_NONE;wire.parent.ino=0;
 assert(read_reply(&p)==EFS_ERR_PROTO&&!p.ino);wire.rpc.status=EFS_INODE_RPC_NOT_FOUND;assert(read_reply(&p)==EFS_ERR_PROTO&&!p.ino);
 wire.rpc.status=EFS_INODE_RPC_ERROR;assert(read_reply(&p)==EFS_ERR_IO&&!p.ino);
 transport=EFS_ERR_NET;assert(read_reply(&p)==EFS_ERR_NET&&!p.ino);
 valid();wire.parent_state=EFS_LOOKUP_PARENT_ABSENT;wire.rpc.status=EFS_INODE_RPC_NOT_FOUND;assert(read_reply(&p)==EFS_ERR_NOT_FOUND&&!p.ino);
 wire.rpc.status=EFS_INODE_RPC_OK;assert(read_reply(&p)==EFS_ERR_PROTO&&!p.ino);
 valid();wire.parent.ino=9;assert(read_reply(&p)==EFS_ERR_PROTO&&!p.ino);
 valid();wire.parent_state=99;assert(read_reply(&p)==EFS_ERR_PROTO&&!p.ino);
 valid();wire.rpc.inode.parent=9;assert(read_reply(&p)==EFS_ERR_PROTO&&p.ino==7);
 valid();memset(wire.rpc.inode.name,'x',sizeof(wire.rpc.inode.name));assert(read_reply(&p)==EFS_ERR_PROTO);
 valid();strcpy(wire.rpc.inode.name,"wrong");assert(read_reply(&p)==EFS_ERR_PROTO);
 valid();wire.rpc.inode.ino=0;assert(read_reply(&p)==EFS_ERR_PROTO);
 valid();assert(!efs_client_rpc_lookup(1,7,"child",NULL)&&notes==1);
 struct efs_raft_host h={.n=3};uint8_t group=0;struct efs_msg_inode_lookup_reply out;
 /* No parent proof exists before routing/parent quorum; errors cannot invent it. */
 memset(&out,0,sizeof(out));peers=0;host_fwd_lookup(&h,7,"child",&out,&group,1);
 assert(out.parent_state==EFS_LOOKUP_PARENT_NONE&&out.rpc.status==EFS_INODE_RPC_NOT_PRIMARY);
 /* A same-request local proof survives missing peers, corrupt replies and refusals. */
 valid();out=wire;host_fwd_lookup(&h,7,"child",&out,&group,1);assert(out.parent_state==EFS_LOOKUP_PARENT_PRESENT&&out.parent.uid==123);
 peers=1;peer_failure=1;memset(&wire,0xa5,sizeof(wire));host_fwd_lookup(&h,7,"child",&out,&group,1);
 assert(peer_calls==3&&out.parent_state==EFS_LOOKUP_PARENT_PRESENT&&out.parent.uid==123&&out.rpc.status==EFS_INODE_RPC_NOT_PRIMARY);
 peer_failure=0;memset(&wire,0,sizeof(wire));wire.rpc.status=EFS_INODE_RPC_ERROR;
 host_fwd_lookup(&h,7,"child",&out,&group,1);assert(out.parent_state==EFS_LOOKUP_PARENT_PRESENT&&out.parent.uid==123&&out.rpc.status==EFS_INODE_RPC_ERROR);
 wire.rpc.status=EFS_INODE_RPC_NOT_PRIMARY;wire.rpc.primary_id=2;peer_calls=0;
 host_fwd_lookup(&h,7,"child",&out,&group,1);assert(peer_calls==3&&leader_notes==3&&out.parent.uid==123);
 /* Complete remote proof replaces local evidence. Child success alone never does. */
 valid();wire.parent.uid=789;host_fwd_lookup(&h,7,"child",&out,&group,1);assert(out.parent.uid==789&&out.rpc.inode.ino==8);
 wire.parent_state=EFS_LOOKUP_PARENT_NONE;wire.parent.ino=0;host_fwd_lookup(&h,7,"child",&out,&group,1);assert(out.parent_state==EFS_LOOKUP_PARENT_NONE);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-lookup-parent-wire-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
print('LOOKUP parent wire: explicit authority, identity validation, negative/error proof, bounded full-frame forwarding PASS')
