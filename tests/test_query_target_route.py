#!/usr/bin/env python3
"""Actual query redirect prefers a proven dual leader; fresh proofs stay intact."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host')
refresh=(root/'src/server/query_refresh.h').read_text()
unsettled=refresh[refresh.index('static inline int efs_query_refresh_unsettled('):]
unsettled=unsettled[:unsettled.index('\n}')+2]
def fn(name):
    starts=['static int '+name+'(', 'int '+name+'(', 'static struct efs_raft *'+name+'(']
    a=next(s.index(x) for x in starts if x in s)
    return s[a:s.index('\n}',a)+2]
code=r"""
#include <stdint.h>
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#define HOST_NGROUPS 2
#define EFS_OK 0
#define EFS_ERR_INVAL -1
#define EFS_ERR_NOT_FOUND -3
#define EFS_ERR_IO -6
#define EFS_ERR_BUSY -13
#define EFS_ERR_NOT_PRIMARY -15
#define EFS_ERR_NODATA -21
#define EFS_ERR_UNFORMED -29
struct efs_raft {int leader;uint32_t voters;};
struct host_group {struct efs_raft *r;uint32_t voters;int retired;int hosted;};
struct efs_server_query_view {void *catalog;};
/* the owner is stubbed; its struct is the host's first member so a stub can find the host */
struct group_views {int unused;};
struct efs_raft_host {struct group_views gv;pthread_mutex_t mu;pthread_rwlock_t query_lock;
 int n,raft_id,query_error,capable;struct host_group groups[2];struct efs_server_query_view query_view;};
static struct efs_raft_host *g_host;
static int barriers,consumed,barrier_rc,lose_capability;
static struct host_group *group_slot(struct efs_raft_host*h,uint8_t g){assert(g==0||g==2);return &h->groups[g>>1];}
static struct efs_raft *group_raft(struct efs_raft_host*h,uint8_t g){return group_slot(h,g)->r;}
struct host_view {int has,leader;uint32_t voters;};
/* Published routing snapshot of a local replica. */
static void host_view_get(struct group_views*gv,uint8_t g,struct host_view*v){struct efs_raft*r=group_raft((struct efs_raft_host*)gv,g);v->has=r!=NULL;v->leader=r?r->leader:-1;v->voters=r?r->voters:0;}
static uint32_t efs_raft_voters(struct efs_raft*r){return r->voters;}
static uint32_t group_voters(uint8_t g,int n){return g==0||n<4?7:14;}
static int hosts_group(int id,uint32_t voters){return id>=0&&id<32&&(voters&(1u<<id));}
enum{WP_HOLD,WP_MU,WP_APPEND,WP_SPIN,WP_PERSIST,WP_MU_AFTER,WP_PROPOSE,WP_COMMIT_APPLY,WP_WAKE,WP_VERDICT,WP_APPLY,WP_COVER,WP_REPORT_MU};__attribute__((unused)) static inline int write_prof_on(void){return 0;}__attribute__((unused)) static inline uint64_t wprof_now(void){return 0;}__attribute__((unused)) static inline void wprof_add(int p,uint64_t us){(void)p;(void)us;}__attribute__((unused)) static inline void wprof_tick(void){}
static int g_fwd_leader[2]={-1,-1};
static int host_fwd_leader_pick(struct efs_raft_host*h,uint8_t g,int skip){(void)h;int r=g_fwd_leader[g>>1];return r==skip?-1:r;}
static uint32_t t_missed,t_marked;
static void host_peers_get(const struct group_views*gv,uint32_t*missed,uint32_t*marked){(void)gv;*missed=t_missed;*marked=t_marked;}
static void host_need_both(uint8_t *g){g[0]=0;g[1]=2;}
static int host_query_capable(struct efs_raft_host*h){return h->capable;}
static int host_read_index_pair(struct efs_raft_host*h,uint8_t a,uint8_t b,int *hint)
{assert(a==0&&b==2);(void)hint;barriers++;if(lose_capability)h->capable=0;return barrier_rc;}
static int consume(void *ctx,const struct efs_server_query_view*v,int error)
{assert(ctx==g_host&&v==&g_host->query_view&&!error);consumed++;return 0;}
"""+unsettled+fn('host_slot_raft')+fn('host_group_retired')+fn('host_peer_hosts')+fn('host_pick_peer_from')+fn('host_pick_peer')+'static int host_hint_peer(struct efs_raft_host*h,const uint8_t*g,int n){return host_pick_peer(h,g,n,-1);}\n'+s[s.index('static uint32_t host_route_voters('):s.index('\n}',s.index('static uint32_t host_route_voters('))+2]+fn('host_leader_cover_pick')+fn('server_raft_host_query_read')+r"""
int main(void){struct efs_raft r[2]={{2,7},{2,14}};
 struct efs_raft_host h={.mu=PTHREAD_MUTEX_INITIALIZER,.query_lock=PTHREAD_RWLOCK_INITIALIZER,.n=4,.raft_id=0,.groups={{.r=&r[0],.hosted=1},{.r=&r[1],.hosted=1}},.query_view={(void*)1}};
 g_host=&h;uint16_t target=0;uint8_t need[2]={0,2};
 assert(host_leader_cover_pick(&h,0,need,2)==2);
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==3&&!barriers&&!consumed);
 r[0].leader=0;r[1].leader=2;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==2); /* split leaders: healthy dual coordinator fallback */
 r[1].leader=3; /* Both known leaders are single-group; keep dual fallback. */
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==2);
 r[0].leader=r[1].leader=-1;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==2);
 r[0].leader=9;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==2);
 r[0].leader=2;r[0].voters=3; /* Removed/nonvoting leader cannot be preferred. */
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NOT_PRIMARY&&target==2);
 r[0].voters=7;
 /* K44: a frozen old g2 mask is not the current routing membership. */
 h.groups[1].retired=1;r[1].voters=7;
 assert(host_route_voters(&h,2)==14);
 assert(host_pick_peer(&h,need,2,-1)==1);
 assert(host_pick_peer(&h,need,2,1)==2);
 /* K205: with both groups on members 1,2,3 (this one is 0): answered, then missed, then marked; never none
  * because of a verdict. */
 h.groups[1].retired=0;r[0].voters=r[1].voters=15;
 t_missed=2;assert(host_pick_peer(&h,need,2,-1)==2);
 t_missed=2|4;assert(host_pick_peer(&h,need,2,-1)==3);
 t_missed=14;t_marked=2;assert(host_pick_peer(&h,need,2,-1)==2);
 t_marked=2|4;assert(host_pick_peer(&h,need,2,-1)==3);
 t_marked=14;assert(host_pick_peer(&h,need,2,-1)==1);
 assert(host_pick_peer(&h,need,2,1)==2);
 /* a remembered leader: kept while it answers; passed over on a first try when it missed or is marked, a
  * marked one forgotten; taken again when named after another member answered */
 t_missed=t_marked=0;g_fwd_leader[0]=3;assert(host_pick_peer(&h,need,1,-1)==3);
 t_missed=8;assert(host_pick_peer(&h,need,1,-1)==1 && g_fwd_leader[0]==3);
 assert(host_pick_peer(&h,need,1,1)==3);
 t_missed=14;assert(host_pick_peer(&h,need,1,-1)==3); /* nobody answered: the leader first among equals */
 t_missed=0;t_marked=8;assert(host_pick_peer(&h,need,1,1)==3 && g_fwd_leader[0]==3);
 assert(host_pick_peer(&h,need,1,-1)==1 && g_fwd_leader[0]==-1);
 g_fwd_leader[0]=3;t_marked=14;assert(host_pick_peer(&h,need,1,-1)==1 && g_fwd_leader[0]==-1);
 g_fwd_leader[0]=3;assert(host_pick_peer(&h,need,1,3)==1);
 t_missed=t_marked=0;g_fwd_leader[0]=-1;h.groups[1].retired=1;r[0].voters=7;r[1].voters=7;
 h.groups[1].retired=0;r[1].voters=14;
 h.capable=1;h.raft_id=1;
 assert(!server_raft_host_query_read(consume,&h,&target)&&!target&&barriers==1&&consumed==1);
 barrier_rc=EFS_ERR_BUSY;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_BUSY&&consumed==1);
 barrier_rc=EFS_ERR_IO;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_IO&&consumed==1);
 /* No catalog published yet: "not indexed yet", not BUSY; a refresh error wins. */
 barrier_rc=0;h.query_view.catalog=NULL;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NODATA&&consumed==1);
 h.query_error=EFS_ERR_IO;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_IO&&consumed==1);
 h.query_error=EFS_ERR_BUSY; /* transient refresh refusal: still not indexed yet */
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NODATA&&consumed==1);
 h.query_error=EFS_ERR_UNFORMED; /* D4: first capture before formation, same */
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_NODATA&&consumed==1);
 h.query_error=0;h.query_view.catalog=(void*)1;
 barrier_rc=0;lose_capability=1;
 assert(server_raft_host_query_read(consume,&h,&target)==EFS_ERR_BUSY&&consumed==1);
 pthread_rwlock_destroy(&h.query_lock);pthread_mutex_destroy(&h.mu);
 puts("query target: actual dual leader preference, single/unknown/removed fallback, capable local serve, unpublished catalog NODATA (BUSY/UNFORMED refresh too) and fresh refusal PASS");
}
"""
with tempfile.TemporaryDirectory(prefix='efs-query-route-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
