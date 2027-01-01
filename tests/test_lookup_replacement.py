#!/usr/bin/env python3
"""A captured dentry followed by a missing inode must not become name absence."""
from pathlib import Path
import subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host');ha=s.index('static inline int host_accepting');ACCEPT=s[ha:s.index('\n}\n',ha)+3]
a=s.index('static void host_lookup_once(');b=s.index('\n}',a)+2;w=s.index('void server_raft_host_lookup(');wb=s.index('\n}',w)+2
code=r'''
static int host_namespace_leader_hint(void *h,unsigned g){(void)h;(void)g;return -1;}

#include <efs/meta_apply.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <efs/protocol.h>
#include <efs/raft.h>
#include <assert.h>
#include <string.h>
#include <stdio.h>
struct lookup_server {efs_node_id_t id;};
struct host_view {int has;uint64_t applied;};
struct efs_raft_host {int running,stopping;int raft_id;struct efs_kv *kv;struct lookup_server *s;int gv;};
static __thread int g_coord_hint=-1;static int coord_hint_val=-1,last_hint=-2,read_hint=-1,waits,stop_in_wait;
static __thread int t_lookup_replaced;static __thread uint8_t t_lookup_group;static __thread uint64_t t_lookup_applied;
static void host_view_get(int*gv,uint8_t g,struct host_view*v){(void)gv;(void)g;v->has=1;v->applied=5;}
#define HOST_READ_TRIES 4
#define HOST_TICK_US 100
static struct efs_raft_host h={.running=1},*g_host=&h;
static struct {uint64_t lk_fwd,lk_total,lk_ri_parent,lk_kv,lk_lanes,lk_getattr;} g_read_prof;
static int hashed,in_hashed,hashed_error,lanes_error,parent_error,parent_reads,dentry_reads,fences,child_forward_error;
static int missing_name,missing_inode,forward,read_error,pending_phase,coord_error,forwarded_lookups,pair_error,plan_other;
static int read_prof_on(void){return 0;}
static uint64_t now_us_(void){return 0;}
static void read_prof_add(uint64_t*p,uint64_t n){*p+=n;}
static void read_prof_tick(void){}
static int host_hosts(struct efs_raft_host*p,uint8_t g){(void)p;return !forward||g==efs_raft_shard_group(efs_kv_inode_shard(1));}
static int host_read_index(struct efs_raft_host*p,uint8_t g,int*i){(void)p;(void)g;if(read_hint>=0)*i=read_hint;fences++;return in_hashed?hashed_error:read_error;}
static uint8_t host_lookup_plan_group(struct efs_raft_host*p,efs_ino_t i,const char*n,uint8_t pg){(void)p;(void)i;(void)n;return plan_other?(pg==0?2:0):pg;}
static int host_read_index_pair(struct efs_raft_host*p,uint8_t first,uint8_t second,int*i){if(first!=second && pair_error)return pair_error;int rc=host_read_index(p,first,i);return !rc && first!=second?host_read_index(p,second,i):rc;}

static void host_fwd_lookup(struct efs_raft_host*p,efs_ino_t i,const char*n,struct efs_msg_inode_lookup_reply*reply,const uint8_t*g,int c){struct efs_msg_inode_reply*r=&reply->rpc;(void)p;(void)g;(void)c;reply->parent_state=EFS_LOOKUP_PARENT_PRESENT;reply->parent.ino=i;reply->parent.mode=S_IFDIR|0755;forwarded_lookups++;r->status=EFS_INODE_RPC_OK;r->inode.ino=2;r->inode.parent=i;strcpy(r->inode.name,n);}
static void host_fwd_getattr(struct efs_raft_host*p,efs_ino_t i,struct efs_msg_inode_reply*r,const uint8_t*g,int c){(void)p;(void)g;(void)c;r->status=child_forward_error?EFS_INODE_RPC_ERROR:missing_inode?EFS_INODE_RPC_NOT_FOUND:EFS_INODE_RPC_OK;r->inode.ino=i;}
static int host_txn_coord(void*u,const struct efs_txid*t,uint32_t sh,int*d){(void)t;if(!host_hosts(u,efs_raft_shard_group(sh)))return EFS_ERR_IO;*d=EFS_TXN_COMMIT;if(coord_error==EFS_ERR_NOT_PRIMARY)g_coord_hint=coord_hint_val;return coord_error;}
int efs_txn_decision_get(struct efs_kv*k,uint32_t sh,const struct efs_txid*t,int*d){(void)k;(void)sh;(void)t;*d=EFS_TXN_COMMIT;return coord_error;}
int efs_meta_apply_get_inode_tx(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_row*r){(void)k;(void)i;parent_reads++;assert(fences);if(pending_phase==3){struct efs_txid t={{0}};int d;int rc=f(u,&t,2,&d);if(rc)return rc;}if(parent_error)return parent_error;memset(r,0,sizeof(*r));r->layout=hashed?EFS_META_LAYOUT_HASHED:EFS_META_LAYOUT_LOCAL;in_hashed=hashed;r->mode=S_IFDIR|0755;r->uid=123;r->gid=456;return 0;}
int efs_meta_apply_lookup_tx(struct efs_kv*k,efs_ino_t i,const char*n,efs_txn_coord_fn f,void*u,struct efs_meta_dentry*r){(void)k;(void)i;(void)n;dentry_reads++;r->ino=pending_phase==2?3:2;if(pending_phase==1){struct efs_txid t={{0}};int d;int rc=f(u,&t,2,&d);if(rc)return rc;}return missing_name?EFS_ERR_NOT_FOUND:0;}
static uint64_t host_uncached(struct efs_raft_host*p,efs_ino_t i,uint64_t*g){(void)p;(void)i;*g=0;return 0;}
static int host_uncached_same(struct efs_raft_host*p,efs_ino_t i,uint64_t g,uint64_t w){(void)p;(void)i;(void)g;(void)w;return 0;}
static int host_read_inode_lanes_covered(struct efs_raft_host*p,efs_ino_t i,int*h,uint8_t covered){(void)p;(void)i;(void)h;assert(covered);return lanes_error?lanes_error:missing_inode?EFS_ERR_NOT_FOUND:0;}
static void host_need_both(uint8_t g[2]){g[0]=0;g[1]=1;}
int efs_meta_apply_getattr(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_stat*r){(void)k;memset(r,0,sizeof(*r));r->ino=i;if(pending_phase==2){struct efs_txid t={{0}};int d;return f(u,&t,2,&d);}return 0;}
int efs_meta_apply_getattr_rev(struct efs_kv*k,efs_ino_t i,efs_txn_coord_fn f,void*u,struct efs_meta_stat*r,uint64_t*rev,uint64_t*epoch){*rev=1;if(epoch)*epoch=3;return efs_meta_apply_getattr(k,i,f,u,r);}
uint64_t efs_kv_lsm_ino_revision(struct efs_kv *kv, efs_ino_t ino) { (void)kv; (void)ino; return 0; }
int efs_meta_apply_getattr_cached(struct efs_kv *kv, efs_ino_t ino,
    uint64_t (*revision)(struct efs_kv *, efs_ino_t), efs_txn_coord_fn f, void *u,
    struct efs_meta_stat *st, uint64_t *rev, uint64_t *epoch)
{
    assert(revision == efs_kv_lsm_ino_revision);
    return efs_meta_apply_getattr_rev(kv, ino, f, u, st, rev, epoch);
}
static int host_wait_applied(struct efs_raft_host*p,uint8_t g,uint64_t i,int*hint){(void)g;(void)i;(void)hint;waits++;if(stop_in_wait)p->stopping=1;else missing_inode=0;return stop_in_wait?EFS_ERR_BUSY:EFS_OK;}
static void set_inode_rc(struct efs_msg_inode_reply*r,int rc,int h){last_hint=h;r->status=rc==0?EFS_INODE_RPC_OK:rc==EFS_ERR_BUSY?EFS_INODE_RPC_BUSY:rc==EFS_ERR_NOT_PRIMARY?EFS_INODE_RPC_NOT_PRIMARY:rc==EFS_ERR_NOT_FOUND?EFS_INODE_RPC_NOT_FOUND:rc==EFS_ERR_INVAL?EFS_INODE_RPC_INVAL:EFS_INODE_RPC_ERROR;}
static void stat_to_inode(const struct efs_meta_stat*s,struct efs_inode*i){i->ino=s->ino;}
/* No store revision in this fixture. The parent must be read again. */
#define efs_kv_lsm_ino_revision(k,i) 0
#define efs_txn_key_exclusive(k,key,n) ((void)(key),(void)(n),EFS_ERR_BUSY)
#define efs_meta_apply_lookup_row_tx(k,p,n,c,u,d) efs_meta_apply_lookup_tx(k,(p)->ino,n,c,u,d)
'''.replace('static struct efs_raft_host h=',ACCEPT+'static struct efs_raft_host h=',1).replace('int efs_meta_apply_get_inode_tx(',s[s.index('struct host_txn_read_context {'):s.index('static void stat_to_inode(')]+'int efs_meta_apply_get_inode_tx(',1)+s[a:b]+'\n'+s[w:wb]+r'''
int main(void){struct efs_msg_inode_lookup_reply r;
 parent_error=EFS_ERR_NOT_FOUND;host_lookup_once(1,"absent-parent",&r);
 assert(r.rpc.status==EFS_INODE_RPC_NOT_FOUND&&r.parent_state==EFS_LOOKUP_PARENT_ABSENT&&r.parent.ino==1&&!dentry_reads);
 parent_error=EFS_ERR_IO;host_lookup_once(1,"bad-parent",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_NONE&&!dentry_reads);
 parent_error=0;read_error=EFS_ERR_IO;int reads=parent_reads;host_lookup_once(1,"unfenced",&r);
 assert(r.parent_state==EFS_LOOKUP_PARENT_NONE&&parent_reads==reads&&!dentry_reads);read_error=0;
 forward=1;child_forward_error=1;host_lookup_once(1,"child-error",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_PRESENT&&r.parent.uid==123);child_forward_error=0;
 for(forward=0;forward<2;forward++){
  missing_name=0;missing_inode=1;t_lookup_replaced=0;host_lookup_once(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_BUSY&&t_lookup_replaced);t_lookup_replaced=0;
  missing_inode=0;host_lookup_once(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.inode.ino==2);
  missing_name=1;host_lookup_once(1,"absent",&r);assert(r.rpc.status==EFS_INODE_RPC_NOT_FOUND&&r.parent_state==EFS_LOOKUP_PARENT_PRESENT&&r.parent.uid==123);
  read_error=EFS_ERR_IO;host_lookup_once(1,"replacement",&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR&&r.parent_state==EFS_LOOKUP_PARENT_NONE);read_error=0;
 }
 forward=0;missing_name=missing_inode=0;
 host_lookup_once(1,"identity",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.read_node_id==0);
 /* K185: the reply names the epoch the size collect validated. */
 assert(r.rpc.inode.content_epoch==3);
 struct lookup_server server={.id=3};h.s=&server;
 host_lookup_once(1,"identity",&r);assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.read_node_id==3);h.s=0;
 forward=1;missing_name=missing_inode=0;
 for(pending_phase=1;pending_phase<=3;pending_phase++){
  int old=forwarded_lookups;host_lookup_once(1,"pending",&r);
  assert(r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.inode.ino==2&&forwarded_lookups==old+1);
 }
 forward=0;pending_phase=0;plan_other=1;pair_error=EFS_ERR_BUSY;
 host_lookup_once(1,"stale-hint",&r);assert(r.rpc.status==EFS_INODE_RPC_OK);
 pair_error=EFS_ERR_NOT_PRIMARY;host_lookup_once(1,"stale-hint",&r);assert(r.rpc.status==EFS_INODE_RPC_OK);
 pair_error=EFS_ERR_IO;host_lookup_once(1,"hint-io",&r);assert(r.rpc.status==EFS_INODE_RPC_ERROR);
 plan_other=pair_error=0;
 forward=0;pending_phase=1;coord_error=EFS_ERR_IO;
 int old=forwarded_lookups;host_lookup_once(1,"corrupt",&r);
 assert(r.rpc.status==EFS_INODE_RPC_ERROR&&forwarded_lookups==old);
 /* The wrapper the dispatcher calls: a replaced name waits for the apply and re-reads; a member that begins to
  * stop during the wait answers NOT_PRIMARY without a hint, not BUSY. */
 forward=0;pending_phase=0;missing_name=0;missing_inode=1;waits=0;
 server_raft_host_lookup(1,"wrapped",&r);assert(waits==1&&r.rpc.status==EFS_INODE_RPC_OK&&r.rpc.inode.ino==2);
 missing_inode=1;stop_in_wait=1;waits=0;last_hint=-2;server_raft_host_lookup(1,"wrapped-stop",&r);
 assert(waits==1&&r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==-1);stop_in_wait=0;h.stopping=0;missing_inode=0;
 /* The coordinator group's leader reaches the reply on the real LOOKUP path, also after the
  * read-proof loop left the hint at this member (it led the parent's group). */
 forward=0;pending_phase=1;coord_error=EFS_ERR_NOT_PRIMARY;coord_hint_val=2;
 for(read_hint=-1;read_hint<=0;read_hint++){last_hint=-2;server_raft_host_lookup(1,"coord-leader",&r);
  assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==2);}
 read_hint=-1;coord_hint_val=-1;last_hint=-2;server_raft_host_lookup(1,"no-coord-hint",&r);
 assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==-1);
 /* A stopping member answers NOT_PRIMARY without a hint (never INVAL, never a hint naming it); a bad
  * request is INVAL at once. Every read of the LOOKUP passes a peer's NOT_PRIMARY/BUSY on as a retry and
  * INVAL as the failure it is: the parent pair, the parent-only recheck, the hashed group, the lanes. */
 h.running=0;last_hint=-2;server_raft_host_lookup(1,"stopping",&r);
 assert(r.rpc.status==EFS_INODE_RPC_NOT_PRIMARY&&last_hint==-1);h.running=1;
 server_raft_host_lookup(0,"zero-parent",&r);assert(r.rpc.status==EFS_INODE_RPC_INVAL);
 server_raft_host_lookup(1,0,&r);assert(r.rpc.status==EFS_INODE_RPC_INVAL);
 forward=0;pending_phase=0;
 char hname[16];for(int n=0;;n++){snprintf(hname,sizeof hname,"h%d",n);
  if(efs_raft_shard_group(efs_kv_dentry_shard(1,hname,EFS_META_LAYOUT_HASHED))!=efs_raft_shard_group(efs_kv_inode_shard(1)))break;
  assert(n<1000);}
 static const struct {int rc;uint8_t status;} rd[]={{EFS_ERR_NOT_PRIMARY,EFS_INODE_RPC_NOT_PRIMARY},{EFS_ERR_BUSY,EFS_INODE_RPC_BUSY},{EFS_ERR_INVAL,EFS_INODE_RPC_INVAL}};
 for(unsigned i=0;i<3;i++) {
  read_error=rd[i].rc;server_raft_host_lookup(1,"parent-read",&r);assert(r.rpc.status==rd[i].status);read_error=0;
  plan_other=1;pair_error=rd[i].rc;read_error=rd[i].rc;server_raft_host_lookup(1,"pair-then-recheck",&r);assert(r.rpc.status==rd[i].status);
  plan_other=pair_error=read_error=0;
  hashed=1;hashed_error=rd[i].rc;server_raft_host_lookup(1,hname,&r);assert(r.rpc.status==rd[i].status);hashed=in_hashed=hashed_error=0;
  lanes_error=rd[i].rc;server_raft_host_lookup(1,"lanes-read",&r);
  assert(r.rpc.status==(rd[i].rc==EFS_ERR_NOT_PRIMARY?EFS_INODE_RPC_OK:rd[i].status));lanes_error=0;
 }
 return 0;}
'''
MUTS={'stop during the wait answers BUSY':('            if (!host_accepting(g_host))\n                set_inode_rc(&reply->rpc, EFS_ERR_NOT_PRIMARY, -1);\n',''),
 'LOOKUP hint':('hint = txn.coord_leader - 1;','(void)txn;'),
 'stopping member answers INVAL':('set_inode_rc(out, EFS_ERR_NOT_PRIMARY, -1); /* stopping: not this member, no hint */','set_inode_rc(out, EFS_ERR_INVAL, -1);'),
 'stopping member names a hint':('set_inode_rc(out, EFS_ERR_NOT_PRIMARY, -1); /* stopping','set_inode_rc(out, EFS_ERR_NOT_PRIMARY, 1); /* stopping')}
def build(src,d,name):
 p=Path(d)/name;p.write_text(src)
 subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-D_GNU_SOURCE','-I'+str(root/'include'),str(p),str(root/'src/kv/kv_key.c'),'-pthread','-lm','-ldl','-o',str(p.with_suffix(''))],check=True)
 return subprocess.run([str(p.with_suffix(''))],timeout=10)
with tempfile.TemporaryDirectory(prefix='efs-lookup-replacement-') as d:
 assert build(code,d,'test.c').returncode==0
 for n,m in MUTS.items():
  assert code.count(m[0])==1,n
  assert build(code.replace(*m),d,'mutant.c').returncode!=0,n+' mutant not refused'
print('LOOKUP replacement: missing captured inode retryable locally and forwarded; true absence and IO preserved PASS')
