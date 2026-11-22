#!/usr/bin/env python3
"""A captured dentry followed by a missing inode must not become name absence."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host');a=s.index('void server_raft_host_lookup(');b=s.index('\n}',a)+2
r=s.index('static int host_read_refusal(');refusal=s[r:s.index('\n}\n',r)+3]  # the real helper
code=r'''
static int host_namespace_leader_hint(void *h,unsigned g){(void)h;(void)g;return -1;}

#include <efs/meta_apply.h>
#include <efs/protocol.h>
#include <efs/raft.h>
#include <assert.h>
#include <string.h>
struct lookup_server {efs_node_id_t id;};
struct efs_raft_host {int running;int raft_id;struct efs_kv *kv;struct lookup_server *s;};
static __thread int g_coord_hint=-1;static int coord_hint_val=-1,last_hint=-2,read_hint=-1;
static struct efs_raft_host h={.running=1},*g_host=&h;
static struct {uint64_t lk_fwd,lk_total,lk_ri_parent,lk_kv,lk_lanes,lk_getattr;} g_read_prof;
static int parent_error,parent_reads,dentry_reads,fences,child_forward_error;
static int missing_name,missing_inode,forward,read_error,pending_phase,coord_error,forwarded_lookups,pair_error,plan_other;
static int read_prof_on(void){return 0;}
static uint64_t now_us_(void){return 0;}
static void read_prof_add(uint64_t*p,uint64_t n){*p+=n;}
static void read_prof_tick(void){}
static int host_hosts(struct efs_raft_host*p,uint8_t g){(void)p;return !forward||g==efs_raft_shard_group(efs_kv_inode_shard(1));}
static int host_read_index(struct efs_raft_host*p,uint8_t g,int*i){(void)p;(void)g;if(read_hint>=0)*i=read_hint;fences++;return read_error;}
static uint8_t host_lookup_plan_group(struct efs_raft_host*p,efs_ino_t i,const char*n,uint8_t pg){(void)p;(void)i;(void)n;return plan_other?(pg==0?2:0):pg;}
static int host_read_index_pair(struct efs_raft_host*p,uint8_t first,uint8_t second,int*i){if(first!=second && pair_error)return pair_error;int rc=host_read_index(p,first,i);return !rc && first!=second?host_read_index(p,second,i):rc;}

static void host_fwd_lookup(struct efs_raft_host*p,efs_ino_t i,const char*n,struct efs_msg_inode_lookup_reply*reply,const uint8_t*g,int c){struct efs_msg_inode_reply*r=&reply->rpc;(void)p;(void)g;(void)c;reply->parent_state=EFS_LOOKUP_PARENT_PRESENT;reply->parent.ino=i;reply->parent.mode=S_IFDIR|0755;forwarded_lookups++;r->status=EFS_INODE_RPC_OK;r->inode.ino=2;r->inode.parent=i;strcpy(r->inode.name,n);}
static void host_fwd_getattr(struct efs_raft_host*p,efs_ino_t i,struct efs_msg_inode_reply*r,const uint8_t*g,int c){(void)p;(void)g;(void)c;r->status=child_forward_error?EFS_INODE_RPC_ERROR:missing_inode?EFS_INODE_RPC_NOT_FOUND:EFS_INODE_RPC_OK;r->inode.ino=i;}
static int host_txn_coord(void*u,const struct efs_txid*t,uint32_t sh,int*d){(void)t;if(!host_hosts(u,efs_raft_shard_group(sh)))return EFS_ERR_IO;*d=EFS_TXN_COMMIT;if(coord_error==EFS_ERR_NOT_PRIMARY)g_coord_hint=coord_hint_val;return coord_error;}
int efs_txn_decision_get(struct efs_kv*k,uint32_t sh,const struct efs_txid*t,int*d){(void)k;(void)sh;(void)t;*d=EFS_TXN_COMMIT;return coord_error;}
int efs_meta_apply_get_inode_tx(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_row*r){(void)k;(void)i;parent_reads++;assert(fences);if(pending_phase==3){struct efs_txid t={{0}};int d;int rc=f(u,&t,2,&d);if(rc)return rc;}if(parent_error)return parent_error;memset(r,0,sizeof(*r));r->layout=EFS_META_LAYOUT_LOCAL;r->mode=S_IFDIR|0755;r->uid=123;r->gid=456;return 0;}
int efs_meta_apply_lookup_tx(struct efs_kv*k,efs_ino_t i,const char*n,efs_txn_coord_fn f,void*u,struct efs_meta_dentry*r){(void)k;(void)i;(void)n;dentry_reads++;r->ino=pending_phase==2?3:2;if(pending_phase==1){struct efs_txid t={{0}};int d;int rc=f(u,&t,2,&d);if(rc)return rc;}return missing_name?EFS_ERR_NOT_FOUND:0;}
static int host_read_inode_lanes_covered(struct efs_raft_host*p,efs_ino_t i,int*h,uint8_t covered){(void)p;(void)i;(void)h;assert(covered);return missing_inode?EFS_ERR_NOT_FOUND:0;}
static void host_need_both(uint8_t g[2]){g[0]=0;g[1]=1;}
int efs_meta_apply_getattr(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_stat*r){(void)k;memset(r,0,sizeof(*r));r->ino=i;if(pending_phase==2){struct efs_txid t={{0}};int d;return f(u,&t,2,&d);}return 0;}
int efs_meta_apply_getattr_rev(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_stat*r,uint64_t*rev){*rev=1;return efs_meta_apply_getattr(k,i,f,u,r);}
static void set_inode_rc(struct efs_msg_inode_reply*r,int rc,int h){last_hint=h;r->status=rc==0?EFS_INODE_RPC_OK:rc==EFS_ERR_BUSY?EFS_INODE_RPC_BUSY:rc==EFS_ERR_NOT_PRIMARY?EFS_INODE_RPC_NOT_PRIMARY:rc==EFS_ERR_NOT_FOUND?EFS_INODE_RPC_NOT_FOUND:EFS_INODE_RPC_ERROR;}
static void stat_to_inode(const struct efs_meta_stat*s,struct efs_inode*i){i->ino=s->ino;}
'''.replace('int efs_meta_apply_get_inode_tx(',refusal+s[s.index('struct host_txn_read_context {'):s.index('static void stat_to_inode(')]+'int efs_meta_apply_get_inode_tx(',1)+s[a:b]+r'''
int main(void){struct efs_msg_inode_lookup_reply r;
 parent_error=EFS_ERR_NOT_FOUND;server_raft_host_lookup(1,"absent-parent",&r);
 assert(r.rpc.status==EFS_INODE_RPC_NOT_FOUND&&r.parent_state==EFS_LOOKUP_PARENT_ABSENT&&r.parent.ino==1&&!dentry_reads);
 parent_error=EFS_ERR_IO;server_raft_host_lookup(1,"bad-parent",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_NONE&&!dentry_reads);
 parent_error=0;read_error=EFS_ERR_IO;int reads=parent_reads;server_raft_host_lookup(1,"unfenced",&r);
 assert(r.parent_state==EFS_LOOKUP_PARENT_NONE&&parent_reads==reads&&!dentry_reads);read_error=0;
 forward=1;child_forward_error=1;server_raft_host_lookup(1,"child-error",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_PRESENT&&r.parent.uid==123);child_forward_error=0;
 for(forward=0;forward<2;forward++){
  missing_name=0;missing_inode=1;server_raft_host_lookup(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_BUSY);
  missing_inode=0;server_raft_host_lookup(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.inode.ino==2);
  missing_name=1;server_raft_host_lookup(1,"absent",&r);assert(r.rpc.status==EFS_INODE_RPC_NOT_FOUND&&r.parent_state==EFS_LOOKUP_PARENT_PRESENT&&r.parent.uid==123);
  read_error=EFS_ERR_IO;server_raft_host_lookup(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_NONE);read_error=0;
 }
 forward=0;missing_name=missing_inode=0;
 server_raft_host_lookup(1,"identity",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.read_node_id==0);
 struct lookup_server server={.id=3};h.s=&server;
 server_raft_host_lookup(1,"identity",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.read_node_id==3);h.s=0;
 forward=1;missing_name=missing_inode=0;
 for(pending_phase=1;pending_phase<=3;pending_phase++){
  int old=forwarded_lookups;server_raft_host_lookup(1,"pending",&r);
  assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.inode.ino==2&&forwarded_lookups==old+1);
 }
 forward=0;pending_phase=0;plan_other=1;pair_error=EFS_ERR_BUSY;
 server_raft_host_lookup(1,"stale-hint",&r);assert(r.rpc.status==EFS_INODE_RPC_OK);
 pair_error=EFS_ERR_NOT_PRIMARY;server_raft_host_lookup(1,"stale-hint",&r);assert(r.rpc.status==EFS_INODE_RPC_OK);
 pair_error=EFS_ERR_IO;server_raft_host_lookup(1,"hint-io",&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR);
 plan_other=pair_error=0;
 forward=0;pending_phase=1;coord_error=EFS_ERR_IO;
 int old=forwarded_lookups;server_raft_host_lookup(1,"corrupt",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&forwarded_lookups==old);
 /* The coordinator group's leader reaches the reply on the real LOOKUP path, also after the
  * read-proof loop left the hint at this member (it led the parent's group). */
 forward=0;pending_phase=1;coord_error=EFS_ERR_NOT_PRIMARY;coord_hint_val=2;
 for(read_hint=-1;read_hint<=0;read_hint++){last_hint=-2;server_raft_host_lookup(1,"coord-leader",&r);
  assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==2);}
 read_hint=-1;coord_hint_val=-1;last_hint=-2;server_raft_host_lookup(1,"no-coord-hint",&r);
 assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==-1);
 return 0;}
'''
MUT=('hint = txn.coord_leader - 1;','(void)txn;')
def build(src,d,name):
 p=Path(d)/name;p.write_text(src)
 subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'include'),str(p),str(root/'src/kv/kv_key.c'),'-pthread','-lm','-ldl','-o',str(p.with_suffix(''))],check=True)
 return subprocess.run([str(p.with_suffix(''))],timeout=10)
with tempfile.TemporaryDirectory(prefix='efs-lookup-replacement-') as d:
 assert build(code,d,'test.c').returncode==0
 assert code.count(MUT[0])==1
 assert build(code.replace(*MUT),d,'mutant.c').returncode!=0,'LOOKUP hint mutant not refused'
print('LOOKUP replacement: missing captured inode retryable locally and forwarded; true absence and IO preserved PASS')
