#!/usr/bin/env python3
"""Execute FUSE abandoned CREATE cleanup with ambiguous proof and lease edges."""
from pathlib import Path
import os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
a=s.index('#define EFS_PENDING_CREATES_MAX');b=s.index('/* A lost last-close reply must not pin',a)
structs=csrc.hblock('efs_fuse','struct efs_pending_create {','\n};\n')
code=r'''
#include "client_internal.h"
#include "efs/session.h"
#include "efs/busy_pace.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
static pthread_mutex_t stripe=PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *open_edge_mu(efs_ino_t ino){assert(ino==42);return &stripe;}
static int lock_rc;
static int wb_lock_budget(pthread_mutex_t *mu){if(lock_rc)return lock_rc;return pthread_mutex_lock(mu);}
static int release_rc,create_known,create_rc,lease_rc,begins,submits,cancels;
static int efs_open_release_pending(efs_ino_t ino){assert(ino==42);return release_rc;}
static int recorded;static uint64_t now_ms,rpc_deadline;static unsigned waits,busy_left,net_left;static int net_rc;
/* The slot wait runs on the real monotonic clock; each wait announces itself on a pipe while it holds the mutex. */
static int waiting[2];static unsigned slot_waits;
/* vclock: the K372 pacing unit runs on a virtual clock; every other unit reads the real monotonic one. */
static int vclock;static uint64_t vnow;
uint64_t stats_now_ms(void);
uint64_t stats_now_ms(void){if(vclock)return vnow;struct timespec ts;clock_gettime(CLOCK_MONOTONIC,&ts);return (uint64_t)ts.tv_sec*1000+(uint64_t)ts.tv_nsec/1000000;}
static void announce(void){slot_waits++;assert(write(waiting[1],"w",1)==1);}
#ifdef __APPLE__
static int test_wait(pthread_cond_t *c,pthread_mutex_t *m,const struct timespec *t){announce();return pthread_cond_timedwait_relative_np(c,m,t);}
#define pthread_cond_timedwait_relative_np test_wait
#else
static int test_wait(pthread_cond_t *c,pthread_mutex_t *m,const struct timespec *t){announce();return pthread_cond_timedwait(c,m,t);}
#define pthread_cond_timedwait test_wait
#endif
uint64_t efs_client_rpc_deadline_ms(void);void efs_client_rpc_set_deadline_ms(uint64_t);
int efs_client_rpc_past_deadline(void);
uint64_t efs_client_rpc_deadline_ms(void){return rpc_deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d){rpc_deadline=d;}
int efs_client_rpc_past_deadline(void){return rpc_deadline&&now_ms>=rpc_deadline;}
static uint64_t changes; /* identities ended; each attempt below ends one */
uint64_t efs_client_opid_sig(void){return changes;}
/* read before the attempt: one that ended during it is not slept through */
void efs_client_opid_wait_changed(uint64_t sig,unsigned ms){assert(ms==1&&sig+1==changes);waits++;now_ms+=ms;}
'''
# Forward declarations from the production header suffice for mock RPCs below.
code+=structs+s[a:b]+r'''
int efs_client_create_cancel(struct efs_client_create_request *r){assert(!r->attempted);cancels++;memset(r,0,sizeof(*r));return EFS_OK;}
int efs_client_create_reset(struct efs_client_create_request *r){assert(r->complete);memset(r,0,sizeof(*r));return EFS_OK;}
static int abandons; /* K372 (b): every abandon the drain sends; the stub has no verdict */
static uint64_t answer_seq; static int answer_all; /* which identity a seal answers (0: none) */
static uint64_t window_max; /* the longest window an attempt was given (end minus its start) */
int efs_client_create_abandon(struct efs_client_create_request *r,uint64_t end_ms){
 abandons++;
 if(answer_all||(answer_seq&&r->wire.q.id.seq==answer_seq)){r->complete=1;r->result=EFS_ERR_IO;r->revoked=1;return EFS_ERR_IO;} /* a seal */
 if(create_known){r->complete=1;r->result=create_rc;r->inode.ino=42;r->generation=99;return create_rc;} /* the seal reads the same verdict */
 if(vclock){uint64_t t=stats_now_ms();if(end_ms>t&&end_ms-t>window_max)window_max=end_ms-t;vnow+=50;} /* an error answer costs 50 ms */
 return EFS_ERR_IO;
}
static int drops; /* identities dropped with their opid slot ended */
void efs_client_create_drop(struct efs_client_create_request *r){drops++;memset(r,0,sizeof(*r));}
static int g_fenced;
int efs_client_session_fenced(void){return g_fenced;}
static int resumes; /* K372 (b) claim 2: CREATE sends (resume with probe 0) the drain makes */
int efs_client_create_resume(struct efs_client_create_request *r,int probe) {
 resumes+=!probe;
 assert(!probe&&r->wire.q.id.seq==3);
 assert(!pthread_mutex_trylock(&g_pending_create_mu));pthread_mutex_unlock(&g_pending_create_mu);
 if(r->complete)return r->result;
 if(create_known){r->complete=1;r->result=create_rc;r->inode.ino=42;r->generation=99;}
 return create_rc;
}
int efs_client_lease_begin(struct efs_client_lease_request *r,efs_ino_t ino,uint64_t gen,unsigned flags,uint64_t token) {
 assert(!r->active&&ino==42&&gen==99&&flags==EFS_LEASE_EDGE_CLEAR_PENDING&&token==3);
 begins++;*r=(struct efs_client_lease_request){.ino=ino,.generation=gen,.flags=flags,.pending_token=token,.active=1};r->q.id.seq=88;return EFS_OK;
}
int efs_client_lease_resume(struct efs_client_lease_request *r,int probe) {
 assert(!probe&&r->active&&r->q.id.seq==88&&r->pending_token==3);submits++;changes++;
 assert(!pthread_mutex_trylock(&g_pending_create_mu));pthread_mutex_unlock(&g_pending_create_mu);
 if(busy_left){busy_left--;return EFS_ERR_BUSY;}
 if(net_left){net_left--;return net_rc;}
 if(!lease_rc||recorded){r->complete=1;r->result=lease_rc;}return lease_rc;
}
int efs_client_lease_reset(struct efs_client_lease_request *r){assert(!r->active || r->complete);memset(r,0,sizeof(*r));return EFS_OK;}
static struct efs_pending_create *take(void) { /* no budget: a full table answers at once */
 struct efs_pending_create *entry=NULL;int rc=efs_pending_create_alloc(stats_now_ms(),&entry);
 assert(rc==EFS_OK?entry!=NULL:rc==EFS_ERR_IO&&!entry);return entry;
}
struct waiter {uint64_t deadline;struct efs_pending_create *entry;int rc;};
static void *wait_for_slot(void *arg){struct waiter *w=arg;w->rc=efs_pending_create_alloc(w->deadline,&w->entry);
 assert(write(waiting[1],"d",1)==1);return NULL;} /* done: an alloc that never waited must not hang the reader */
static struct efs_pending_create *unknown(void) {
 struct efs_pending_create *entry=take();assert(entry);
 entry->request.active=1;entry->request.attempted=1;entry->request.wire.q.id.seq=3;
 efs_pending_create_queue(entry);return entry;
}
/* the standard pause on the virtual clock: it ends at the rpc deadline (the unmount drain's bound) */
int efs_client_retry_pause(unsigned attempt){
 if(stats_now_ms()>=efs_client_rpc_deadline_ms())return EFS_ERR_BUSY;
 vnow+=EFS_BUSY_PACE_MS(attempt);return EFS_OK;
}
int main(void) {
 struct efs_pending_create *all[EFS_PENDING_CREATES_MAX];
 assert(!pipe(waiting));
 for(unsigned i=0;i<EFS_PENDING_CREATES_MAX;i++){all[i]=take();assert(all[i]);}
 assert(!take()&&!slot_waits&&g_pending_create_count==EFS_PENDING_CREATES_MAX);
 /* K192: a full table makes the caller wait; the free that follows wakes it long before its deadline */
 struct waiter w={.deadline=stats_now_ms()+10000};pthread_t thread;char byte;
 assert(!pthread_create(&thread,NULL,wait_for_slot,&w));
 assert(read(waiting[0],&byte,1)==1&&byte=='w');
 efs_pending_create_free(all[0]);
 assert(!pthread_join(thread,NULL));
 assert(w.rc==EFS_OK&&w.entry&&stats_now_ms()<w.deadline-5000&&g_pending_create_count==EFS_PENDING_CREATES_MAX);
 all[0]=w.entry;
 /* and answers BUSY at its deadline, holding nothing */
 struct waiter late={.deadline=stats_now_ms()+20};
 wait_for_slot(&late);
 assert(late.rc==EFS_ERR_IO&&!late.entry&&stats_now_ms()>=late.deadline&&g_pending_create_count==EFS_PENDING_CREATES_MAX);
 assert(efs_pending_create_drain()==EFS_ERR_BUSY); /* local callers still own reserved entries */
 for(unsigned i=0;i<EFS_PENDING_CREATES_MAX;i++)efs_pending_create_queue(all[i]);
 for(unsigned i=0;i<EFS_PENDING_CREATES_MAX;i++)assert(efs_pending_create_drain()==EFS_ERR_BUSY);
 assert(!efs_pending_create_drain()&&cancels==EFS_PENDING_CREATES_MAX);
 struct efs_pending_create *entry=unknown();create_rc=EFS_ERR_NET;
 assert(efs_pending_create_drain()==EFS_ERR_IO&&g_pending_create_count==1&&!begins&&g_pending_creates==entry&&!resumes);
 create_known=1;create_rc=0;lock_rc=EFS_ERR_BUSY;
 assert(efs_pending_create_drain()==EFS_ERR_BUSY && g_pending_create_count==1 && !begins);
 lock_rc=0;release_rc=EFS_ERR_BUSY;
 assert(efs_pending_create_drain()==EFS_ERR_BUSY&&!begins&&entry->request.complete);
 release_rc=0;lock_rc=EFS_ERR_BUSY;
 assert(efs_pending_create_drain()==EFS_ERR_BUSY&&entry->request.complete&&!begins&&g_pending_creates==entry);
 lock_rc=0;lease_rc=EFS_ERR_NET;
 assert(efs_pending_create_drain()==EFS_ERR_NET&&begins==1&&entry->cleanup.active&&g_pending_create_count==1);
 lease_rc=0;assert(efs_pending_create_drain()==EFS_ERR_BUSY&&begins==1&&submits==2&&!g_pending_create_count);
 entry=unknown();create_rc=EFS_ERR_EXIST;
 assert(efs_pending_create_drain()==EFS_ERR_BUSY&&begins==1&&!g_pending_create_count);
 assert(!efs_pending_create_drain());
 /* K372 (b), claim 2: a CREATE sent and failed with IO (not BUSY, no verdict) is queued. The drain must not send
  * CREATE again: the file would appear after open() returned an error. The identity goes to the seal, never to resume. */
 create_known=0;create_rc=EFS_ERR_IO;resumes=0;
 {struct efs_pending_create *e=unknown();int drc=efs_pending_create_drain();
  assert(drc!=EFS_OK);
  assert(resumes==0);
  g_pending_creates=NULL;efs_pending_create_free(e);}
 create_rc=0;
 /* K192: mknod settles its own entry; a settled entry holds no slot and nothing is queued */
 create_known=0;create_rc=0;
 #define OWNED() ({struct efs_pending_create *e=take();assert(e);e->request=(struct efs_client_create_request){.active=1,.attempted=1,.complete=1,.generation=99};e->request.inode.ino=42;e->request.wire.q.id.seq=3;e;})
 begins=submits=0;efs_pending_create_settle(OWNED(),1000);
 assert(begins==1&&submits==1&&!waits&&!g_pending_create_count&&!g_pending_creates&&!rpc_deadline);
 busy_left=3;begins=submits=0;efs_pending_create_settle(OWNED(),1000); /* BUSY: the same edge again, on the caller's budget */
 assert(begins==1&&submits==4&&waits==3&&!g_pending_create_count&&!g_pending_creates);
 lease_rc=EFS_ERR_BUSY;rpc_deadline=now_ms+5;waits=0;begins=0;
 entry=OWNED();efs_pending_create_settle(entry,now_ms+1000); /* the caller's earlier deadline bounds it */
 assert(waits==5&&rpc_deadline==now_ms&&begins==1&&g_pending_creates==entry&&g_pending_create_count==1&&entry->cleanup.active);
 lease_rc=0;rpc_deadline=0;assert(efs_pending_create_drain()==EFS_ERR_BUSY&&begins==1&&!g_pending_create_count);
 for(int i=0;i<2;i++) { /* a lost exchange or an election: the same edge again, on the same budget */
  net_rc=i?EFS_ERR_NOT_PRIMARY:EFS_ERR_NET;net_left=3;waits=0;begins=submits=0;efs_pending_create_settle(OWNED(),now_ms+1000);
  assert(begins==1&&submits==4&&waits==3&&!g_pending_create_count&&!g_pending_creates);
  lease_rc=net_rc;rpc_deadline=0;waits=0;entry=OWNED();efs_pending_create_settle(entry,now_ms+5); /* until it ends */
  assert(waits==5&&g_pending_creates==entry);
  lease_rc=0;assert(efs_pending_create_drain()==EFS_ERR_BUSY&&!g_pending_create_count);
 }
 recorded=1;lease_rc=EFS_ERR_BUSY;waits=0;submits=0;entry=OWNED();efs_pending_create_settle(entry,now_ms+1000); /* recorded: asked once */
 assert(!waits&&submits==1&&g_pending_creates==entry&&entry->cleanup.complete);
 g_pending_creates=NULL;efs_pending_create_free(entry);recorded=0;
 lease_rc=EFS_ERR_STALE;waits=0;entry=OWNED();efs_pending_create_settle(entry,now_ms+1000); /* any other answer: queued at once */
 assert(!waits&&g_pending_creates==entry);
 lease_rc=0;assert(efs_pending_create_drain()==EFS_ERR_BUSY&&!g_pending_create_count);
 entry=OWNED();begins=0;efs_pending_create_settle(entry,now_ms); /* no budget left: owed to the retry pass */
 assert(!begins&&g_pending_creates==entry);
 assert(efs_pending_create_drain()==EFS_ERR_BUSY&&begins==1&&!g_pending_create_count);
 /* K372 (b): an unanswered abandon is paced (gap 1 ms doubling to 1 s), the drain skips it until its gap ends,
  * a fenced session drops it, and unmount drops every queued identity without resuming or sealing it. */
 {
  /* K372 (b) pacing: a member answers ERROR for five minutes. One attempt per step: the window is the pace gap (at most
   * 1 s), and the pace starts when the attempt ends. About 57 sends a minute once ramped, one log line a minute. */
  {
   vclock=1;vnow=10000000;window_max=0;int sent=abandons;uint64_t t0=vnow;
   struct efs_pending_create *p=unknown();p->request.abandon=1;
   uint64_t lastlog=p->log_ms;unsigned logs=0,minute[5]={0,0,0,0,0};int last=abandons;
   while(vnow<t0+300000) {
    int r=efs_pending_create_drain();assert(r==EFS_ERR_IO||r==EFS_ERR_BUSY);
    if(abandons!=last){unsigned i=(unsigned)((vnow-t0)/60000);if(i<5)minute[i]+=(unsigned)(abandons-last);last=abandons;}
    if(p->log_ms!=lastlog){logs++;lastlog=p->log_ms;}
    vnow+=1;
   }
   assert(window_max==EFS_PENDING_CREATE_BOUND_MS && abandons-sent>=200);
   for(unsigned i=1;i<5;i++)assert(minute[i]>=65&&minute[i]<=72); /* 50 ms an attempt plus the 800 ms pace, after the ramp */
   assert(logs==5&&p->tries==(unsigned)(abandons-sent));
   g_pending_creates=NULL;efs_pending_create_free(p);vclock=0;
  }
  /* K372 fix 4: with no caller deadline the drain's first abandon gets the ordinary 30 s create bound, not 60 s */
  {vclock=1;vnow=20000000;window_max=0;rpc_deadline=0;
   struct efs_pending_create *f=unknown();f->request.abandon=1;
   assert(efs_pending_create_drain()==EFS_ERR_IO&&window_max>0&&window_max<=30000);
   g_pending_creates=NULL;efs_pending_create_free(f);vclock=0;}
  struct efs_pending_create *e=unknown();e->request.abandon=1;int before=abandons;
  assert(efs_pending_create_drain()==EFS_ERR_IO&&abandons==before+1);
  assert(e->tries==1&&e->not_before_ms>0&&g_pending_creates==e);
  e->not_before_ms=stats_now_ms()+600000;
  assert(efs_pending_create_drain()==EFS_ERR_BUSY&&abandons==before+1&&g_pending_creates==e); /* paced: not sent */
  e->not_before_ms=0;e->tries=0;e->log_ms=0;
  static const uint32_t gaps[]={100,200,400,800,800,800,800,800,800,800,800,800,800}; /* EFS_BUSY_PACE_MS of tries 1..13 */
  for(unsigned i=0;i<sizeof gaps/sizeof gaps[0];i++){
   uint64_t now=(uint64_t)i*1000;efs_pending_abandon_pace(e,now);
   assert(e->not_before_ms==now+gaps[i]);
  }
  assert(e->tries==13&&e->log_ms==60000); /* one line for the first, none for the next minute's start until 60 s */
  efs_pending_abandon_pace(e,60000);assert(e->log_ms==120000);
  e->not_before_ms=0;
  g_fenced=1;int dropped=drops;assert(efs_pending_create_drain()==EFS_ERR_BUSY&&!g_pending_create_count&&!g_pending_creates);
  assert(drops==dropped+1); /* the fenced drop ends the identity's slot */
  g_fenced=0;
  unknown();unknown();assert(g_pending_create_count==2);
  /* K372 ruling: a session not fenced keeps its queued identities (unmount reports unclean); a fenced one drops them */
  assert(efs_pending_create_finish(0)==2&&g_pending_create_count==2&&g_pending_creates&&drops==dropped+1&&abandons==before+1);
  assert(efs_pending_create_finish(1)==0&&!g_pending_create_count&&!g_pending_creates&&drops==dropped+1+2);
  /* a late settle after the fence: its identity is dropped at the queue, never left on the list */
  unknown();assert(!g_pending_create_count&&!g_pending_creates&&drops==dropped+1+3);
  /* the drain never reached the queued identities again: no abandon after unmount */
  assert(!efs_pending_create_drain());
  /* K372 fix 7: the unmount latch is per mount; a retry worker started again in this process takes identities again */
  efs_pending_create_reopen();
  struct efs_pending_create *again=unknown();assert(g_pending_creates==again&&g_pending_create_count==1);
  g_pending_creates=NULL;efs_pending_create_free(again);
 }

 /* K372 ruling (fable): an identity is kept until a seal or the fence, never dropped for a slot. While the table is full a
  * new create answers EIO (not BUSY); one seal frees a slot, the next create succeeds, and nothing was dropped. */
 {
  struct efs_pending_create *q[EFS_PENDING_CREATES_MAX],*extra=NULL;
  int dropped0=drops;
  vclock=1;vnow=40000000;answer_seq=0;answer_all=0;
  for(unsigned i=0;i<EFS_PENDING_CREATES_MAX;i++) {
   q[i]=take();assert(q[i]);
   q[i]->request.active=1;q[i]->request.attempted=1;q[i]->request.abandon=1;q[i]->request.wire.q.id.seq=500+i;
   efs_pending_create_queue(q[i]);
  }
  /* one member never answers: every abandon ends with no verdict, for minutes */
  for(unsigned t=0;t<120;t++){vnow+=1000;(void)efs_pending_create_drain();}
  assert(g_pending_create_count==EFS_PENDING_CREATES_MAX&&drops==dropped0);
  assert(efs_pending_create_alloc(stats_now_ms(),&extra)==EFS_ERR_IO&&!extra); /* full: EIO, not BUSY */
  /* one seal lands: its identity frees its slot; the next create succeeds; no identity was dropped */
  answer_seq=500;
  for(unsigned t=0;t<400&&g_pending_create_count==EFS_PENDING_CREATES_MAX;t++){vnow+=1000;(void)efs_pending_create_drain();}
  assert(g_pending_create_count==EFS_PENDING_CREATES_MAX-1&&drops==dropped0);
  assert(efs_pending_create_alloc(stats_now_ms(),&extra)==EFS_OK&&extra);
  efs_pending_create_free(extra);
  /* the rest end by seal, so the table is empty again for the cases below */
  answer_all=1;
  for(unsigned t=0;t<2000&&g_pending_creates;t++){vnow+=1000;(void)efs_pending_create_drain();}
  assert(!g_pending_creates&&!g_pending_create_count&&drops==dropped0);
  /* unmount's drain: no identity is dropped; the drain runs to one bound and the identity stays queued for finish */
  {
   struct efs_pending_create *s=unknown();s->request.abandon=1;answer_all=0;
   vnow=60000000;window_max=0;rpc_deadline=0;int before=abandons;
   efs_pending_create_stop_drain();
   assert(vnow>=60000000+EFS_PENDING_CREATE_BOUND_MS&&vnow<60000000+EFS_PENDING_CREATE_BOUND_MS+EFS_BUSY_PACE_MS(4)*2);
   assert(abandons>before&&g_pending_create_count==1&&g_pending_creates==s&&drops==dropped0);
   g_pending_creates=NULL;efs_pending_create_free(s);
  }
  vclock=0;answer_all=0;answer_seq=0;
 }
 puts("FUSE pending CREATE cleanup: bounded admission, unattempted cancel, unknown proof retention, old-close barrier, immutable token retry and negative proof PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-pending-create-cleanup-') as directory:
 p=Path(directory)/'t.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
