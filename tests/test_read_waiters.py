#!/usr/bin/env python3
"""Fresh-read wake predicates and one notification per registered sleeper."""
from pathlib import Path
import os, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('group_view')
impl = s[s.index('#define V_LOAD'):]  # group_view_impl.h: the inline bodies (the .h holds their prototypes)
def section(start, end):
    a=impl.index(start); return impl[a:impl.index(end,a)]
def structure(name):
    a=s.index('struct '+name+' {'); return s[a:s.index('\n};',a)+3]
code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
#define EFS_RAFT_LEADER 2
#define HOST_WAITERS 512
#define GROUP_VIEW_NGROUPS 2
#define V_LOAD(x) (x)
''' + structure('host_view') + s[s.index('struct host_read_floor {'):s.index('\n', s.index('struct host_read_floor {'))+1] + structure('host_waiter') + structure('group_view_slot') + r'''
struct group_views {pthread_mutex_t cv_mu;struct host_waiter wait_slot[HOST_WAITERS];uint64_t waiter_active[HOST_WAITERS/64];
 struct group_view_slot slot[GROUP_VIEW_NGROUPS];struct host_view view,other_view;uint32_t waiter_hint;uint32_t cv_overflow;pthread_cond_t applied_cv;};
''' + section('static inline struct group_view_slot *group_view_slot(', 'static inline int host_view_covers(') + r'''
static unsigned view_calls;
static pthread_mutex_t publisher=PTHREAD_MUTEX_INITIALIZER;
static int check_publisher;
/* The mock replaces the header's host_view_get: it counts calls and returns the test's two views. */
static void host_view_get(struct group_views *h,uint8_t group,struct host_view *v){if(check_publisher)assert(pthread_mutex_trylock(&publisher)!=0);view_calls++;*v=group? h->other_view:h->view;}
static unsigned signals,broadcasts;
static struct group_views *registration;
static int wait_mock(pthread_cond_t *cv,pthread_mutex_t *mu,const struct timespec *end){(void)end;assert(mu==&registration->cv_mu && cv==&registration->wait_slot[0].cv);struct host_waiter *w=&registration->wait_slot[0];assert(registration->waiter_active[0]==1);assert(w->active && !w->notified && w->any==3 && w->idx==50 && w->round==11 && w->term==9 && w->proof_only);return 0;}
#define pthread_cond_timedwait wait_mock
/* Signals go out after cv_mu is released (no wait morphing in glibc). */
static struct group_views *waker;
static pthread_cond_t *signalled[HOST_WAITERS+8];
static void assert_unlocked(void){
 if(check_publisher){assert(!pthread_mutex_trylock(&publisher));pthread_mutex_unlock(&publisher);}
 if(waker){assert(pthread_mutex_trylock(&waker->cv_mu)==0);pthread_mutex_unlock(&waker->cv_mu);}}
static int signal_mock(pthread_cond_t *cv){assert_unlocked();if(signals<HOST_WAITERS+8)signalled[signals]=cv;signals++;return 0;}
static int broadcast_mock(pthread_cond_t *cv){(void)cv;assert_unlocked();broadcasts++;return 0;}
#define pthread_cond_signal signal_mock
#define pthread_cond_broadcast broadcast_mock
''' + section('static inline int host_view_covers(', 'static inline void host_view_get(') + csrc.group_view_func('host_waiter_sleep') + csrc.group_view_func('host_waiters_wake_release') + csrc.group_view_func('host_waiters_wake') + r'''
static void reset(struct group_views *h){
 h->waiter_active[0]=1;
 h->wait_slot[0]=(struct host_waiter){.active=1,.any=3,.idx=50,.round=11,.term=9};
 h->view=(struct host_view){.has=1,.role=2,.term=9,.read_pending=1,.read_round=10,.applied=50,.commit=50};
 signals=0;view_calls=0;
}
int main(void){
 (void)host_view_wait_apply;
 static struct group_views h={.cv_mu=PTHREAD_MUTEX_INITIALIZER,.slot={{.v_has=1},{.group=2}}};
 waker=&h;reset(&h);
 /* The publication lock covers proof capture, including a scan that
  * selects nobody. Neither lock is held across signal or broadcast. */
 check_publisher=1;
 pthread_mutex_lock(&publisher);host_waiters_wake_release(&h,&publisher);
 assert(!signals);assert_unlocked();
 h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=50;
 h.cv_overflow=1;
 pthread_mutex_lock(&publisher);host_waiters_wake_release(&h,&publisher);
 assert(signals==1 && broadcasts==1);assert_unlocked();
 check_publisher=0;h.cv_overflow=broadcasts=0;reset(&h);
 for(unsigned i=0;i<1000;i++){h.view.commit++;h.slot[0].v_stamp++;host_waiters_wake(&h);}
 assert(signals==0); /* unrelated commits cannot complete a pending fresh proof */
 h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=50;
 for(unsigned i=0;i<1000;i++)host_waiters_wake(&h);
 assert(signals==1); /* no repeated signals before the waiter reacquires cv_mu */
 reset(&h);h.view.read_pending=0;host_waiters_wake(&h);assert(signals==0); /* old round done: the pump starts the next */
 /* Mode-3 readers: the pump starts rounds, so an idle or
  * completed older round is no reason to wake; proof, apply and term or
  * role changes still are. */
 reset(&h);h.view.read_context=7;h.view.read_pending=0;
 host_waiters_wake(&h);assert(signals==0);
 h.view.read_done=1;h.view.read_round=10;h.view.read_index=60;h.view.applied=40;
 host_waiters_wake(&h);assert(signals==0 && !h.wait_slot[0].floor.index); /* older round */
 h.view.read_round=11;host_waiters_wake(&h);assert(signals==0 && h.wait_slot[0].floor.index==60);
 h.view.applied=60;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.term++;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.role=1;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=50;
 host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.read_context=7;h.view.read_pending=0;h.view.read_done=1;h.view.read_round=11;h.view.read_index=60;
 host_waiters_wake(&h);assert(signals==0); /* fresh quorum still owes apply */
 h.view.applied=60;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=60;
 h.view.read_pending=0;host_waiters_wake(&h);assert(signals==0);
 h.view.applied=60;host_waiters_wake(&h);assert(signals==1);
 /* The earlier experiment missed this: raw quorum complete but pending
  * own apply does not wake a NEXT-round admission: the pump starts that round. */
 reset(&h);h.view.read_done=1;h.view.read_round=10;h.view.read_index=60;h.view.applied=40;
 host_waiters_wake(&h);assert(signals==0);
 /* Same-round normal data remains apply-fenced, certificate replies do not. */
 reset(&h);h.view.read_done=1;h.view.read_round=11;h.view.read_index=60;
 host_waiters_wake(&h);assert(signals==0);
 h.wait_slot[0].proof_only=1;host_waiters_wake(&h);assert(signals==1);
 /* A proof for this reader is observed before own apply catches up.
  * An older retained proof and a newer raw proof must not replace its floor. */
 reset(&h);h.view.read_context=7;h.view.read_done=1;
 h.view.read_round=11;h.view.read_index=60;
 host_waiters_wake(&h);assert(!signals && h.wait_slot[0].floor.index==60);
 h.view.read_round=12;h.view.read_index=900;
 h.view.proven_done=1;h.view.proven_round=10;h.view.proven_index=55;h.view.applied=60;
 host_waiters_wake(&h);assert(signals==1 && h.wait_slot[0].floor.index==60);
 assert(host_read_floor_ready(&h.view,&h.wait_slot[0].floor,50,11,9,0));
 reset(&h);h.view.read_context=7;h.view.read_done=1;h.view.read_round=11;h.view.read_index=60;
 host_waiters_wake(&h);assert(!signals && h.wait_slot[0].floor.context==7);
 h.view.read_context=8;host_waiters_wake(&h);assert(signals==1); /* refuse changed cfg */
 reset(&h);h.view.read_context=7;h.view.read_done=1;h.view.read_round=11;h.view.read_index=60;
 host_waiters_wake(&h);h.view.read_context=0;host_waiters_wake(&h);assert(signals==1); /* storage failure */
 /* A notified mode-3 sleeper is scanned again only while its floor has a
  * context and no index: that scan may still capture the index (no new signal);
  * with an index, or with no context captured yet, it is skipped. */
 reset(&h);h.wait_slot[0].notified=1;h.wait_slot[0].floor=(struct host_read_floor){0,7};
 h.view.read_context=7;h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=60;h.view.applied=40;
 host_waiters_wake(&h);assert(signals==0 && h.wait_slot[0].floor.index==60);
 reset(&h);h.wait_slot[0].notified=1;h.wait_slot[0].floor=(struct host_read_floor){55,7};
 h.view.read_context=7;h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=60;h.view.applied=40;
 host_waiters_wake(&h);assert(signals==0 && h.wait_slot[0].floor.index==55);
 reset(&h);h.wait_slot[0].notified=1;h.view.read_context=7;
 host_waiters_wake(&h);assert(signals==0 && !h.wait_slot[0].floor.context);
 reset(&h);h.wait_slot[0].any=1;h.wait_slot[0].notified=1;h.wait_slot[0].seen=h.slot[0].v_stamp;h.slot[0].v_stamp++;
 host_waiters_wake(&h);assert(signals==0); /* modes 0 and 1: notified is final */
 reset(&h);h.view.term++;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.role=1;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.view.has=0;host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.slot[0].v_has=0;host_waiters_wake(&h);assert(signals==1);h.slot[0].v_has=1;
 reset(&h);h.wait_slot[0].any=0;h.wait_slot[0].idx=60;h.slot[0].v_applied=59;
 host_waiters_wake(&h);assert(signals==0);h.slot[0].v_applied=60;
 host_waiters_wake(&h);host_waiters_wake(&h);assert(signals==1);
 reset(&h);h.wait_slot[0].any=1;h.wait_slot[0].seen=h.slot[0].v_stamp;
 host_waiters_wake(&h);assert(signals==0);h.slot[0].v_stamp++;
 host_waiters_wake(&h);host_waiters_wake(&h);assert(signals==1);
 h.cv_overflow=1;host_waiters_wake(&h);assert(broadcasts==1);
 /* Cache one coherent view per group instead of 512 separate snapshots. */
 reset(&h);h.cv_overflow=0;
 for(unsigned i=0;i<HOST_WAITERS;i++)h.wait_slot[i]=h.wait_slot[0];
 for(unsigned i=0;i<HOST_WAITERS/64;i++)h.waiter_active[i]=UINT64_MAX;
 for(unsigned i=0;i<1000;i++){h.view.commit++;h.slot[0].v_stamp++;host_waiters_wake(&h);}
 assert(!signals && view_calls==1000);
 h.view.proven_done=1;h.view.proven_round=11;h.view.proven_index=50;
 host_waiters_wake(&h);assert(signals==HOST_WAITERS && view_calls==1001);
 for(unsigned i=0;i<1000;i++)host_waiters_wake(&h);
 assert(signals==HOST_WAITERS && view_calls==1001);
 h.wait_slot[0].notified=0;h.wait_slot[1].notified=0;h.wait_slot[1].group=2;
 h.slot[1].v_has=1;h.other_view=(struct host_view){.has=1,.role=2,.term=9,.read_pending=1,.read_round=10,.applied=50};
 unsigned before=view_calls;host_waiters_wake(&h);
 assert(signals==HOST_WAITERS+1 && view_calls==before+2 && !h.wait_slot[1].notified);
 /* Reused notified slots must reset registration before entering wait. */
 for(unsigned i=0;i<HOST_WAITERS;i++)h.wait_slot[i].active=0;
 for(unsigned i=0;i<HOST_WAITERS/64;i++)h.waiter_active[i]=0;
 h.waiter_hint=0;h.wait_slot[0].notified=1;registration=&h;
 struct timespec end={0};pthread_mutex_lock(&h.cv_mu);
 host_waiter_sleep(&h,0,3,50,0,&end,11,9,1,NULL);
 pthread_mutex_unlock(&h.cv_mu);assert(!h.waiter_active[0]);assert(!h.wait_slot[0].active && !h.wait_slot[0].notified);
 /* Sparse high slots and empty words must not lose wakeups. */
 for(unsigned i=0;i<HOST_WAITERS/64;i++)h.waiter_active[i]=0;
 for(unsigned i=0;i<HOST_WAITERS;i++)h.wait_slot[i].active=0;
 unsigned slots[]={63,64,255,511}; signals=0;
 for(unsigned i=0;i<4;i++){
  unsigned k=slots[i];h.wait_slot[k]=(struct host_waiter){.active=1,.any=0,.idx=60};
  h.waiter_active[k/64]|=UINT64_C(1)<<(k%64);
 }
 h.slot[0].v_applied=60;host_waiters_wake(&h);assert(signals==4);
 for(unsigned i=0;i<4;i++)assert(signalled[i]==&h.wait_slot[slots[i]].cv); /* each its own slot */
 host_waiters_wake(&h);assert(signals==4);
 puts("read waiters: fresh proof, pending apply, old round, pump-started rounds, invalidation, single signal and signal after unlock PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-waiters-') as d:
    p=Path(d)/'test.c';p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread',str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
