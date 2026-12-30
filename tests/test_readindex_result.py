#!/usr/bin/env python3
"""Actual admitted reader returns its exact proof floor, not later apply."""
from pathlib import Path
import os,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('read_proof');hs=csrc.module('raft_host');gv=csrc.module('group_view')
def fn(name):
 a=s.index('static int '+name+'(');return s[a:s.index('\n}',a)+2]
def hfn(head):
 a=hs.index(head);return hs[a:hs.index('\n}',a)+2]
impl=gv[gv.index('#define V_LOAD'):]  # group_view_impl.h: the inline bodies
def gfn(name):
 a=impl.index('int '+name+'(');return 'static '+impl[a:impl.index('\n}',a)+2]
a=gv.index('struct host_view {');view=gv[a:gv.index('\n};',a)+3]
a=gv.index('struct host_read_floor {');floor=gv[a:gv.index('\n',a)]
code=r'''
#include "efs/raft.h"
#include "efs/condclock.h"
#include <pthread.h>
#include <stdint.h>
#include <time.h>
#include <stdio.h>
#include <stdarg.h>
void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <assert.h>
#define HOST_READ_TRIES 1
#define HOST_TICK_US 5000
struct server {int unused;};
/* The owner is stubbed: this test runs the caller's text, with the wait lock a plain mutex. */
struct group_views {pthread_mutex_t lock;};
static void group_view_wait_lock(struct group_views *gv){pthread_mutex_lock(&gv->lock);}
static void group_view_wait_unlock(struct group_views *gv){pthread_mutex_unlock(&gv->lock);}
struct efs_raft_host {void *telemetry;struct server *s;pthread_mutex_t mu;struct group_views gv;int raft_id,n;struct host_group *g;};
struct efs_telemetry;
struct read_proof {struct efs_raft_host *rp_host;struct group_views *rp_gv;struct efs_telemetry *rp_telemetry;const int *rp_raft_id;const int *rp_members;};
struct host_read_admission {uint64_t want,round,term;};
struct read_prof_acc {int unused;};
static struct {struct read_prof_acc ri_remote,ri_remote_wait,ri_leader_covered,ri_leader,ri_sleep_apply,ri_sleep_quorum;} g_read_proof_prof;
'''+view+r'''
'''+floor+r'''
static uint64_t efs_batch_obs_now_us(void){return 0;}
static int delayed_floor;
static struct host_view current;
static int remote_rc,apply_rc,admissions,deadline=1,cv_progress,views;
static int requests;
static int host_read_admit_view(struct read_proof *h,uint8_t g,const struct host_view *v,struct host_read_admission *a){(void)h;(void)g;(void)v;admissions++;*a=(struct host_read_admission){101,11,2};current.proven_round=11;return EFS_OK;}
static void host_read_request(struct read_proof *h,uint8_t g,uint64_t round){(void)h;(void)g;assert(round==11);requests++;}
static void efs_telemetry_printf(void *p,const char *fmt,...){(void)p;(void)fmt;}
static int read_prof_on(void){return 0;}
static uint64_t now_us_(void){return 0;}
static void read_prof_add(struct read_prof_acc*a,uint64_t n){(void)a;(void)n;}
static void host_deadline_us(struct timespec*t,long us){(void)us;*t=(struct timespec){0};}
static int host_past_deadline(const struct timespec*t){(void)t;return deadline;}
static void host_view_get(struct group_views*h,uint8_t g,struct host_view*v){(void)h;(void)g;if(cv_progress&&++views==2){current.read_done=1;current.proven_done=1;}*v=current;}
static int host_remote_read_index(struct read_proof*h,uint8_t g,int l,const struct timespec*t,uint64_t*i,int*hint){(void)h;(void)g;(void)l;(void)t;*i=222;*hint=1;return remote_rc;}
static void __attribute__((unused)) read_proof_host_start(struct efs_raft_host*h){(void)h;}
static int read_proof_host_wait_applied(struct efs_raft_host*h,uint8_t g,uint64_t i,int*hint){(void)h;(void)g;(void)hint;assert(i==222);return apply_rc;}
static int host_follower_read_result(int rc,int id,int n,int hint,int*out){(void)id;(void)n;(void)hint;(void)out;return rc;}
static void host_waiter_sleep(struct group_views*h,uint8_t g,int any,uint64_t i,uint64_t seen,const struct timespec*t,uint64_t r,uint64_t term,int proof_only,struct host_read_floor *floor){(void)floor;(void)h;(void)g;(void)any;(void)i;(void)seen;(void)t;(void)r;(void)term;(void)proof_only;
 if(delayed_floor){deadline=1;assert(any==3&&r==11&&term==2);*floor=(struct host_read_floor){110,7};
 current.read_done=1;current.read_round=12;current.read_index=900;
 current.proven_done=1;current.proven_round=10;current.proven_index=100;
 current.applied=110;current.read_context=delayed_floor==2?8:delayed_floor==3?0:7;
 return;}assert(0);}
'''+'static int halted; struct host_group{int import_dirty;}; static unsigned host_request_read_groups; static struct host_group stub_g; static struct host_group *group_slot(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return &stub_g;}\nstatic int host_group_incompatible(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return halted;}\nstatic int host_group_retired(struct efs_raft_host *h,uint8_t g){(void)h;(void)g;return 0;}\n'+gfn('host_view_covers')+gfn('host_view_wait_apply')+gfn('host_view_quorum_index')+gfn('host_read_wait_ready')+gfn('host_read_floor_ready')+hfn('static int host_halted_hint(')+hfn('int read_proof_host_gate(')+fn('host_read_index_admitted')+r'''
int main(void){
 struct server server={0};struct efs_raft_host h={.s=&server,.mu=PTHREAD_MUTEX_INITIALIZER,.gv={.lock=PTHREAD_MUTEX_INITIALIZER},.n=4};
 h.g=&stub_g; struct read_proof rp={.rp_host=&h,.rp_gv=&h.gv,.rp_raft_id=&h.raft_id,.rp_members=&h.n};
 struct host_read_admission a={101,11,2};int hint;uint64_t proof=9999;
 halted=1;current.leader=0;
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_NOT_PRIMARY && hint==-1 && proof==0);
 current.leader=2;
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_NOT_PRIMARY && hint==2 && proof==0);
 halted=0;
 stub_g.import_dirty=1; /* K119: import-dirty replica refuses like a damaged one */
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_NOT_PRIMARY && hint==2 && proof==0);
 stub_g.import_dirty=0;

 current=(struct host_view){.has=1,.role=EFS_RAFT_LEADER,.leader=0,.term=2,.commit=1000,.applied=900,.proven_done=1,.proven_index=110,.proven_round=11,.read_pending=1};
 assert(host_read_wait_ready(&current,101,11,2,0));
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_OK&&proof==110); /* concurrent suffix never extends this proof target */
 current.proven_round=10;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_BUSY&&proof==0);
 current.proven_round=11;current.proven_done=0;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_BUSY&&proof==0);assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_ERR_BUSY&&proof==0);
 a.want=111;current.proven_done=1;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_ERR_BUSY&&proof==0);a.want=101;
 current.proven_done=1;current.applied=109;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_BUSY&&proof==0);
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_OK&&proof==110); /* certificate is not a KV read */
 current.proven_round=10;current.read_done=1;current.read_round=11;current.read_index=111;
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_OK&&proof==111);
 current.read_done=0;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_ERR_BUSY&&proof==0);
 current.proven_round=11;
 current.applied=900;current.term=3;assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,0)==EFS_ERR_NOT_PRIMARY&&proof==0);assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_ERR_NOT_PRIMARY&&proof==0);
 requests=0;current.term=2;current.proven_round=10;assert(host_read_index_admitted(&rp,0,&hint,NULL,&proof,0)==EFS_OK&&proof==110&&admissions==1&&requests==1);
 current.role=EFS_RAFT_FOLLOWER;current.leader=1;assert(host_read_index_admitted(&rp,0,&hint,NULL,&proof,0)==EFS_OK&&proof==222);
 assert(host_read_index_admitted(&rp,0,&hint,NULL,&proof,1)==EFS_ERR_NOT_PRIMARY&&proof==0); /* proof server never forwards during role change */
 apply_rc=EFS_ERR_BUSY;assert(host_read_index_admitted(&rp,0,&hint,NULL,&proof,0)==EFS_ERR_BUSY&&proof==0);
 apply_rc=0;remote_rc=EFS_ERR_IO;assert(host_read_index_admitted(&rp,0,&hint,NULL,&proof,0)==EFS_ERR_IO&&proof==0);
 /* Proof becomes ready in the wait-bracket recheck after the outer test. This
  * must skip sleep; the sleep stub asserts if registration parks it. */
 deadline=0;cv_progress=1;views=0;remote_rc=apply_rc=0;
 current=(struct host_view){.has=1,.role=EFS_RAFT_LEADER,.leader=0,.term=2,.commit=110,.applied=109,.proven_done=0,.proven_index=110,.proven_round=11,.read_pending=1,.read_done=0,.read_round=11,.read_index=110};
 assert(host_read_index_admitted(&rp,0,&hint,&a,&proof,1)==EFS_OK&&proof==110&&views>=2);
 for(delayed_floor=1;delayed_floor<=3;delayed_floor++) {
  deadline=0;cv_progress=0;
  current=(struct host_view){.has=1,.role=EFS_RAFT_LEADER,.leader=0,.term=2,.commit=110,.applied=109,
    .read_context=7,.read_pending=1,.read_round=11,.read_index=110};
  int rc=host_read_index_admitted(&rp,0,&hint,&a,&proof,0);
  assert(rc==(delayed_floor==1?EFS_OK:EFS_ERR_NOT_PRIMARY));
  assert(proof==(delayed_floor==1?110u:0u));
 }
 pthread_mutex_destroy(&h.mu);pthread_mutex_destroy(&h.gv.lock);return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-result-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('ReadIndex result: exact certificate floor, fresh admission, quorum/term refusal, local/requester apply barriers and proof endpoint role refusal PASS')
