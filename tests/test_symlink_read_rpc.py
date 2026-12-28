#!/usr/bin/env python3
"""Execute metadata READLINK authority/forwarding and client bounds with stubbed I/O."""
from pathlib import Path
import re, subprocess, tempfile
root=Path(__file__).resolve().parents[1]
def function(path,name):
    s=(root/path).read_text()
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    assert m,name
    return s[m.start():s.index('\n}',m.end())+2]
code=r'''
#include "efs/protocol.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
struct server { unsigned id; };
struct efs_raft_host { int running,n; struct efs_kv *kv; struct server *s; };
#define host_no_second_hop(h) 0 /* K583: these requests come from a client */
struct host_txn_read_context { struct efs_raft_host *host; uint8_t covered; int unhosted_coordinator; };
static struct efs_raft_host *g_host;
#define host_accepting(h) ((h)->running)
static int hint=-1,hosted=1,proof_rc,read_rc,unhosted,proofs,reads,forwards,forward_ng,peer_fail;
static int host_namespace_leader_hint(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hint;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_read_inode_lanes_mask(struct efs_raft_host*h,efs_ino_t ino,int *out,uint8_t *covered){
 (void)h;assert(ino==7);proofs++;*out=-1;*covered=5;return proof_rc;
}
static int host_txn_read_coord(void *ctx,const struct efs_txid *id,uint32_t group,int *d){(void)ctx;(void)id;(void)group;(void)d;return 0;}
int efs_meta_apply_readlink_tx(struct efs_kv *kv,efs_ino_t ino,efs_txn_coord_fn fn,void *ctx,uint8_t *target,uint32_t *len){
 (void)kv;assert(ino==7&&proofs&&proof_rc==EFS_OK&&fn==host_txn_read_coord);
 struct host_txn_read_context *tx=ctx;assert(tx->covered==5);tx->unhosted_coordinator=unhosted;
 reads++;assert(*len>=4095);memset(target,'x',4095);*len=4095;return read_rc;
}
static void set_inode_rc(struct efs_msg_inode_reply *out,int rc,int leader){
 out->status=rc==EFS_OK?EFS_INODE_RPC_OK:rc==EFS_ERR_NOT_PRIMARY?EFS_INODE_RPC_NOT_PRIMARY:EFS_INODE_RPC_ERROR;
 out->primary_id=leader<0?0:leader+1;
}
static void host_need_both(uint8_t *g){g[0]=0;g[1]=2;}
static int host_pick_peer(struct efs_raft_host*h,const uint8_t*g,int ng,int skip){(void)h;assert(g);forward_ng=ng;return skip<0?1:-1;}
static void host_fwd_leader_note(uint8_t g,int id){(void)g;(void)id;}
static int host_inode_rpc_peer(struct efs_raft_host*h,int rid,uint8_t type,const void *req,uint32_t len,uint8_t expect,void *out,uint32_t outlen){
 (void)h;assert(rid==1&&type==EFS_MSG_INODE_READLINK&&expect==EFS_MSG_INODE_READLINK_REPLY);
 assert(len==sizeof(struct efs_msg_inode_getattr)&&((const struct efs_msg_inode_getattr*)req)->ino==7);
 assert(outlen==sizeof(struct efs_msg_inode_readlink_reply));forwards++;
 struct efs_msg_inode_readlink_reply *r=out;memset(r,0,sizeof(*r));
 r->target_len=4095;memset(r->target,'y',4095);return peer_fail?-1:0;
}
'''
code+=function('src/server/raft_host.c','host_fwd_readlink')+'\n'+function('src/server/raft_host.c','server_raft_host_readlink')
code+=r'''
static struct efs_msg_inode_readlink_reply wire;
static int transport_rc,calls;
static int rpc_send_recv_owner(efs_ino_t ino,uint8_t type,const void *req,uint32_t len,uint8_t expect,void *out,uint32_t outlen){
 assert(ino==7&&type==EFS_MSG_INODE_READLINK&&expect==EFS_MSG_INODE_READLINK_REPLY);
 assert(len==sizeof(struct efs_msg_inode_getattr)&&((const struct efs_msg_inode_getattr*)req)->export_id==1);
 assert(outlen==sizeof(wire));calls++;memcpy(out,&wire,sizeof(wire));return transport_rc;
}
static int rpc_status_to_efs(uint8_t status){return status==EFS_INODE_RPC_INVAL?EFS_ERR_INVAL:EFS_ERR_IO;}
'''+function('src/client/inode_rpc.c','efs_client_rpc_readlink')+r'''
static void reset(void){hint=-1;hosted=1;proof_rc=read_rc=unhosted=proofs=reads=forwards=peer_fail=0;}
int main(void){
 struct server srv={.id=3};struct efs_raft_host h={.running=1,.n=3,.s=&srv};g_host=&h;
 struct efs_msg_inode_readlink_reply r;
 reset();server_raft_host_readlink(7,&r);assert(r.rpc.status==0&&r.target_len==4095&&reads==1&&r.rpc.read_node_id==3);
 for(unsigned i=0;i<4095;i++)assert(r.target[i]=='x');
 reset();hint=1;server_raft_host_readlink(7,&r);assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&!proofs&&!reads&&!forwards&&!r.target_len);
 reset();hosted=0;server_raft_host_readlink(7,&r);assert(forwards==1&&forward_ng==1&&!proofs&&!reads&&r.target_len==4095&&r.target[4094]=='y');
 reset();proof_rc=EFS_ERR_NOT_PRIMARY;server_raft_host_readlink(7,&r);assert(forwards==1&&forward_ng==2&&!reads);
 reset();proof_rc=EFS_ERR_IO;server_raft_host_readlink(7,&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR&&!reads&&!forwards&&!r.target_len);
 reset();read_rc=EFS_ERR_IO;unhosted=1;server_raft_host_readlink(7,&r);assert(reads==1&&forwards==1&&forward_ng==2&&r.target[4094]=='y');
 reset();read_rc=EFS_ERR_IO;server_raft_host_readlink(7,&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR&&!r.target_len&&!r.target[4094]);
 reset();hosted=0;peer_fail=1;server_raft_host_readlink(7,&r);assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&!r.target_len&&!r.target[4094]);
 reset();server_raft_host_readlink(0,&r);assert(r.rpc.status==EFS_INODE_RPC_INVAL&&!proofs);
 h.running=0;server_raft_host_readlink(7,&r);assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&!proofs);h.running=1;
 reset();server_raft_host_readlink(7,&wire);
 uint8_t target[4096];uint32_t n=sizeof(target);memset(target,'z',sizeof(target));
 assert(efs_client_rpc_readlink(1,7,target,&n)==EFS_OK&&n==4095&&target[4094]=='x'&&target[4095]=='z');
 memset(target,'z',sizeof(target));n=2;assert(efs_client_rpc_readlink(1,7,target,&n)==EFS_ERR_OVERFLOW&&n==4095&&target[0]=='z');
 for(unsigned bad=0;bad<3;bad++){
  wire.target_len=bad==0?0:bad==1?4096:4095;wire.target[1]=bad==2?0:'x';n=4096;
  assert(efs_client_rpc_readlink(1,7,target,&n)==EFS_ERR_PROTO&&n==4096&&target[0]=='z');
 }
 wire.rpc.status=EFS_INODE_RPC_INVAL;assert(efs_client_rpc_readlink(1,7,target,&n)==EFS_ERR_INVAL);
 transport_rc=EFS_ERR_NET;assert(efs_client_rpc_readlink(1,7,target,&n)==EFS_ERR_NET);
 int before=calls;assert(efs_client_rpc_readlink(1,0,target,&n)==EFS_ERR_INVAL&&calls==before);
 puts("READLINK: fresh authority, coordinator forwarding, failure byte clearing, maximum target and client bounds PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-readlink-rpc-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
