#!/usr/bin/env python3
"""K171: an append identity that was not sent is held through no wait, and a
sent one is freed before the two long waits when a fence proves it unapplied.

The real reservation loop over the real identity admission (opid_take_locked and
its callers, sixteen identities). Sixteen appends, one per file, are parked in
one wait of the loop; a create on another file is admitted meanwhile. For one
append whose reservation answered BUSY: before the wait for the file's writers
and for a running publication it fences its identity, frees it and sends under a
new one (sent-writers, sent-publication); it keeps it when a copy had applied
(applied-*), when the fence was not delivered (lost-*), and in the stripe retake
and the queue for the publication slot (sent-stripe, sent-slot). The holder query of a foreign refusal, after an answered abandon,
runs with no identity held (foreign-end). The identity sleeps run on the monotonic clock (clocks).
With no identity free at the take, the append sleeps for one holding neither its
stripe nor its stage, and starts its round again. Those asleep take freed
identities in the order they first slept (order), one release wakes as many as
it made room for (room), a woken one that parks elsewhere holds no other
file's append back (parked), and one that is let go and fails before it takes
lets the next one go (gaveup).

usage: test_k171_append_identity.py [case ...]
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
import csrc
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
fuse = csrc.module('efs_fuse')
rpc = (root / 'src/client/inode_rpc.c').read_text()
CASES = ['stripe', 'writers', 'publication', 'slot',
         'sent-stripe', 'sent-writers', 'sent-publication', 'sent-slot',
         'applied-writers', 'applied-publication', 'lost-writers', 'lost-publication', 'foreign-end', 'clocks',
         'noslot', 'lostwake', 'rounds', 'deadline', 'nodeadline', 'exhausted',
         'order', 'room', 'parked', 'gaveup']


turn = re.search(r'^struct efs_append_turn \{.*$', (root / 'src/client/client_internal.h').read_text(), re.M)[0]


def fn(src, name, optional=False):
    m = re.search(r'^(?:static )?(?:int |void |uint64_t )' + name + r'\([^;]*?\)\s*\{', src, re.M)
    if not m and optional:
        return ''
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2] + '\n'


admission = (fn(rpc, 'opid_take_locked') + fn(rpc, 'opid_begin') + fn(rpc, 'opid_end') +
             fn(rpc, 'efs_client_opid_sig') + fn(rpc, 'efs_client_opid_notify') +
             fn(rpc, 'efs_client_opid_wait', True) + fn(rpc, 'efs_client_opid_wait_changed', True) +
             fn(rpc, 'opid_room_locked') + fn(rpc, 'efs_client_append_turn_wait').replace(
                 'int efs_client_append_turn_wait(', 'static int real_turn_wait(') +
             fn(rpc, 'efs_client_append_end') +
             fn(rpc, 'opid_try_begin') + fn(rpc, 'efs_client_append_try_begin', True))
def line(pattern):
    return ''.join(m + '\n' for m in re.findall(pattern, fuse, re.M))


# The optional names let the same harness run an older source as a control.
loop = (line(r'^struct append_sent \{.*$') + line(r'^static void append_release_sent\([^{]*;$') +
        fn(fuse, 'append_lock') + fn(fuse, 'append_retry_wait') +
        fn(fuse, 'append_publication_wait') + fn(fuse, 'append_identity_begin', True) +
        fn(fuse, 'append_identity_take', True) + fn(fuse, 'append_holder_query') +
        # K191: the real send gate; empty on an older source
        (re.search(r'^#define EFS_RPC_ANSWER_MS .*$', (root / 'src/client/client_internal.h').read_text(), re.M) or [''])[0] +
        '\n#define efs_wait_now_ms() stats_now_ms()\n' + fn(rpc, 'efs_client_rpc_too_late', True) +
        fn(fuse, 'append_release_sent', True) + fn(fuse, 'append_reserve_offset'))

# the sleepers' condition and the constructor that gives it its clock
turn_cv = rpc[rpc.index('static pthread_cond_t opid_turn_cv;'):]
turn_cv = turn_cv[:turn_cv.index('\n}\n') + 3]

code = r'''
#include "efs/opid.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/types.h>
#define EFS_OPID_INFLIGHT EFS_OPID_REPLY_CACHE
#define EFS_APPEND_HOLDER_MS 1000u
struct efs_inode {uint64_t size;};
struct test_export {uint32_t chunk_size;};
static struct {
 struct test_export export;uint32_t export_id,opid_epoch;pthread_mutex_t idx_mu;
 uint64_t opid_next,opid_changes,opid_inflight[EFS_OPID_INFLIGHT],wait_inflight[EFS_OPID_INFLIGHT];
 uint8_t opid_uuid[EFS_OPID_UUID_LEN];
} g_client={.idx_mu=PTHREAD_MUTEX_INITIALIZER,.opid_next=1,.opid_epoch=1,.opid_uuid={7}};
static pthread_mutex_t opid_mu=PTHREAD_MUTEX_INITIALIZER;
#ifdef __APPLE__
static pthread_cond_t opid_cv=PTHREAD_COND_INITIALIZER;
#else
static pthread_cond_t opid_cv; /* the product's constructor gives it its clock */
#endif
static void opid_seed_locked(void) {}
static void collect_idle_edge(void) {}
static uint64_t clock_step; /* time a case moves the clock on by, instead of sleeping */
static uint64_t stats_now_ms(void) {
 struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);
 return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000+__atomic_load_n(&clock_step,__ATOMIC_ACQUIRE);
}
static __thread uint64_t deadline;
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return deadline && stats_now_ms()>=deadline;}
static __attribute__((unused)) int efs_wait_cancelled(void) {return 0;} /* test_append_reserve_budget.py */
static __attribute__((unused)) void *efs_wait_record(void) {return NULL;} /* no scope here */

/* One appending thread: which file, what it holds, what it saw. */
struct appender {
 efs_ino_t ino;int stripe_held,staged,waited,publishing,stage_calls,reserves,rc;
 int slept,park_woken,hold_send; /* park_woken: parks in the publication wait once it has slept */
 uint64_t seq,deadline;
};
static __thread struct appender *me;
static enum {NONE,STRIPE,WRITERS,PUBLICATION,SLOT} wait_at;
static int after_send; /* the wait comes after a reservation that answered BUSY */
static int fence_says=1,fences,freed,foreign_end,asked; /* fence_says: 1 unapplied, 2 applied, 0 not delivered */
static pthread_mutex_t gate_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static int parked,released,sleeps,nsent;
static efs_ino_t sent_order[64]; /* the files, in the order of their sends */
static efs_ino_t fail_woken; /* this file's append fails its first stage after a sleep */
static int armed(void) {return me && !me->waited && me->reserves>=after_send;}
static void park(void) {
 me->waited=1;
 pthread_mutex_lock(&gate_mu);parked++;pthread_cond_broadcast(&gate_cv);
 while(!released)pthread_cond_wait(&gate_cv,&gate_mu);
 pthread_mutex_unlock(&gate_mu);
}

struct efs_qlock {pthread_mutex_t m;};
static struct efs_qlock stripes[64];
static struct efs_qlock *append_mu(efs_ino_t ino) {return &stripes[ino%64];}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static void efs_buf_pressure_unlock(struct efs_qlock *l) {
 assert(me->stripe_held);me->stripe_held=0;int rc=pthread_mutex_unlock(&l->m);assert(!rc);
}
static int efs_qlock_lock(struct efs_qlock *l,uint64_t ino,const char *op) {
 (void)ino;(void)op;assert(!me->staged); /* no holder of a stage takes a stripe */
 if(wait_at==STRIPE && armed())park();
 int rc=pthread_mutex_lock(&l->m);assert(!rc);me->stripe_held=1;return EFS_OK;
}

''' + turn + r'''
static struct efs_append_turn *opid_turns;
static uint64_t opid_turn_order,opid_turn_used;
static unsigned turn_waits; /* entries into the identity sleep's wait, counted under opid_mu */
#ifdef __APPLE__ /* no condition clock there: a monotonic deadline is made relative */
static pthread_cond_t opid_turn_cv=PTHREAD_COND_INITIALIZER;
#else
''' + turn_cv + r'''
#endif
static int counted_timedwait(pthread_cond_t *c,pthread_mutex_t *m,const struct timespec *until) {
 if(c==&opid_turn_cv)__atomic_add_fetch(&turn_waits,1,__ATOMIC_RELEASE);
#ifdef __APPLE__
 if(c==&opid_turn_cv || c==&opid_cv) {
  struct timespec now,left;clock_gettime(CLOCK_MONOTONIC,&now);
  long long ns=(until->tv_sec-now.tv_sec)*1000000000ll+until->tv_nsec-now.tv_nsec;if(ns<0)ns=0;
  left.tv_sec=ns/1000000000;left.tv_nsec=ns%1000000000;
  return pthread_cond_timedwait_relative_np(c,m,&left);
 }
#endif
 return pthread_cond_timedwait(c,m,until);
}
#define pthread_cond_timedwait counted_timedwait
static int real_turn_wait(struct efs_append_turn *t,unsigned max_ms);
static int (*on_sleep)(void); /* nonzero: this sleep ends at once */
static void (*on_stage_leave)(void);
int efs_client_append_turn_wait(struct efs_append_turn *t,unsigned max_ms);
''' + admission + r'''
int efs_client_append_turn_wait(struct efs_append_turn *t,unsigned max_ms) {
 /* The sleep for an identity holds nothing. */
 assert(!me->stripe_held && !me->staged);me->slept=1;
 pthread_mutex_lock(&gate_mu);sleeps++;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
 if(on_sleep && on_sleep())return 0;
 return real_turn_wait(t,max_ms);
}

static int efs_wb_pending(efs_ino_t ino){(void)ino;return 0;} /* K272: no write-back job is queued here */
struct efs_append_stage {int unused;};
static int efs_client_append_stage_enter(struct efs_append_stage *p) {
 (void)p;assert(me->stripe_held && !me->staged);me->stage_calls++;
 if(me->ino==fail_woken && me->slept)return EFS_ERR_IO;
 if(wait_at==SLOT && armed())park();
 if((wait_at==STRIPE || wait_at==WRITERS) && armed()) {
  if(wait_at==STRIPE)me->publishing=0;
  return EFS_ERR_AGAIN; /* old units: let go, wait, publish, relock */
 }
 me->staged=1;return EFS_OK;
}
static void efs_client_append_stage_leave(struct efs_append_stage *p) {
 (void)p;assert(me->staged);me->staged=0;
 if(on_stage_leave){void (*f)(void)=on_stage_leave;on_stage_leave=NULL;f();}
}
static int efs_client_unit_wait_writers(efs_ino_t ino) {
 (void)ino;assert(!me->stripe_held && !me->staged);
 if(wait_at==WRITERS && armed())park();
 else if(wait_at==STRIPE)me->publishing=1; /* only to leave the park to the relock */
 return EFS_OK;
}
static int efs_append_flush_report(const char *c,efs_ino_t ino) {(void)c;(void)ino;return EFS_OK;}
static uint64_t efs_open_append_handoff(efs_ino_t ino,int *publishing) {
 (void)ino;*publishing=(wait_at==PUBLICATION && armed()) || (me->park_woken && me->slept && !me->waited);return 0;
}
static int efs_open_append_published_wait(efs_ino_t ino, struct efs_wait *w) {
  (void)w;
 (void)ino;assert(!me->stripe_held && !me->staged);park();return EFS_OK;
}
static int efs_client_rpc_append_reserve(uint32_t export,efs_ino_t ino,uint64_t len,
                                         const struct efs_opid_req *q,uint64_t *end,uint64_t *start,uint64_t *epoch) {
 (void)export;assert(me->stripe_held && me->staged && q->id.seq);
 /* A sent identity is replayed, unless it was freed. */
 if(me->reserves++ && !foreign_end)assert(freed ? q->id.seq!=me->seq : q->id.seq==me->seq);
 me->seq=q->id.seq;
 if(foreign_end)return EFS_ERR_FOREIGN_OPEN;
 if(after_send && me->reserves==1)return EFS_ERR_BUSY;
 pthread_mutex_lock(&gate_mu);
 sent_order[nsent++]=ino;pthread_cond_broadcast(&gate_cv);
 while(me->hold_send && !released)pthread_cond_wait(&gate_cv,&gate_mu);
 pthread_mutex_unlock(&gate_mu);
 *start=0;*end=len;*epoch=1;return EFS_OK;
}
static int efs_client_rpc_append_probe(uint32_t e,efs_ino_t i,uint64_t l,const struct efs_opid_req *q) {
 (void)e;(void)i;(void)l;(void)q;return EFS_OK;
}
/* K191: no file here is owed an abandon; a final one ends its identity when
 * the abandon was answered (test_k191_owed_abandon.py holds the table). */
struct append_owed {int slot;};
static __thread int t_shared_keep;static __thread struct append_owed *t_shared_kept;static __thread uint64_t t_shared_off;
static int append_abandon_owed_wait(efs_ino_t ino) {(void)ino;return EFS_OK;}
static int append_file_taken(efs_ino_t ino) {(void)ino;return 0;}
void efs_client_append_end(int slot);
static __thread struct append_owed owe_rec;
static struct append_owed *append_hold(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int slot) {
 (void)ino;(void)len;(void)q;owe_rec.slot=slot;return &owe_rec;
}
static void append_owe(struct append_owed *o) {(void)o;}
static void append_owed_settle(struct append_owed *o,int answered) {if(answered)efs_client_append_end(o->slot);}
static int append_abandon_identity(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int bounded) {
 (void)ino;(void)len;(void)q;
 if(bounded){assert(!me->stripe_held && !me->staged);fences++;}
 return bounded ? fence_says : 1; /* K191: the final abandon is answered here */
}
struct efs_msg_append_holders_reply {uint32_t n,shard;uint8_t more;struct efs_append_holder h[4];};
static unsigned held(void);
static int efs_client_rpc_append_holders(uint32_t e,efs_ino_t i,struct efs_msg_append_holders_reply *o) {
 (void)e;(void)i;(void)o;if(foreign_end){assert(held()==0);asked++;}return EFS_ERR_BUSY;
}
static int efs_client_session_fenced(void) {return 0;}
static int efs_dcache_trace_on(void) {return 0;}
static void efs_open_append_burst_begin(efs_ino_t i,uint64_t n) {(void)i;(void)n;}
static int efs_write_extent_valid(uint64_t o,uint64_t l,uint32_t c) {(void)o;(void)l;(void)c;return 0;}
static void efs_client_stage_pin(efs_ino_t i) {(void)i;}
static void efs_client_append_reserved(efs_ino_t i,uint64_t e) {(void)i;(void)e;}
static void efs_rdcache_invalidate(efs_ino_t i,uint32_t c) {(void)i;(void)c;}
static void efs_client_lock_dir(efs_ino_t i) {(void)i;}
static void efs_client_unlock_dir(efs_ino_t i) {(void)i;}
static int efs_export_get_inode(struct test_export *e,efs_ino_t i,struct efs_inode *r) {(void)e;(void)i;r->size=0;return 0;}
static void efs_export_set_size(struct test_export *e,efs_ino_t i,uint64_t s) {(void)e;(void)i;(void)s;}
''' + loop + r'''
static unsigned held(void) {
 unsigned n=0;pthread_mutex_lock(&opid_mu);
 for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++)n+=g_client.opid_inflight[i]!=0;
 pthread_mutex_unlock(&opid_mu);return n;
}
static void *append(void *arg) {
 struct efs_append_stage stage={0};off_t off=-1;
 me=arg;deadline=me->deadline;
 int rc=pthread_mutex_lock(&append_mu(me->ino)->m);assert(!rc);me->stripe_held=1; /* the caller's */
 me->rc=append_reserve_offset(me->ino,8,&off,&stage);
 if(!me->rc) {
  assert(me->stripe_held && me->staged && off==0);
  efs_client_append_stage_leave(&stage);efs_buf_pressure_unlock(append_mu(me->ino));
 }
 assert(!me->stripe_held && !me->staged);
 return NULL;
}
/* What a create does: the waiting admission, then the end of its identity. */
static void create_other_file(void) {
 struct efs_opid_req q;deadline=stats_now_ms()+1000;
 int slot=opid_begin(&q);
 if(slot<0) {fprintf(stderr,"a create on another file was not admitted: %u identities held by parked appends\n",held());exit(1);}
 opid_end(slot);deadline=0;
}
static const char *waiting;
static void held_wait(unsigned n) {
 pthread_t t[EFS_OPID_INFLIGHT];static struct appender a[EFS_OPID_INFLIGHT];
 for(unsigned i=0;i<n;i++) {
  a[i]=(struct appender){.ino=i+1,.deadline=stats_now_ms()+60000};
  assert(!pthread_create(&t[i],NULL,append,&a[i]));
 }
 pthread_mutex_lock(&gate_mu);while(parked<(int)n)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
 if(after_send && !freed) {
  assert(n==1 && held()==1 && g_client.opid_inflight[0]==a[0].seq); /* kept for the replay */
 } else {
  /* More creates than the window: it moves while they are parked. */
  for(unsigned i=0;i<3*EFS_OPID_REPLY_CACHE;i++)create_other_file();
  assert(held()==0);
 }
 pthread_mutex_lock(&gate_mu);released=1;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
 for(unsigned i=0;i<n;i++) {
  assert(!pthread_join(t[i],NULL));
  assert(a[i].rc==0 && a[i].reserves==1+after_send);
 }
 assert(held()==0);
 /* Fenced once before each of the two long waits, never in the others. */
 if(after_send)assert(fences==(!strcmp(waiting,"writers") || !strcmp(waiting,"publication")));
}

/* A foreign refusal whose fence is not delivered ends the write with the identity held up to its abandon. Answered
 * (as scripted here) it ends there, so the holder query that follows runs without it; unanswered it stays owed
 * through the query (K191). */
static void foreign_held(void) {
 static struct appender a={.ino=1};
 foreign_end=1;fence_says=0;a.deadline=stats_now_ms()+EFS_RPC_ANSWER_MS+200;
 append(&a);
 assert(a.rc==-EIO && a.reserves>=1 && fences>=1 && asked==1 && held()==0);
}

/* The window held by operations that have not ended. */
static int others[EFS_OPID_INFLIGHT];
static void fill(void) {
 struct efs_opid_req q;
 for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++)assert((others[i]=opid_try_begin(&q))>=0);
}
static void end_oldest(void) {opid_end(others[0]);}
static unsigned round_wakes;
static int wake_often(void) {
 if(++round_wakes<1000)return 1; /* a round that finds no identity */
 end_oldest();return 0;
}
/* Each such sleep ends at once and moves the clock on: no real second passes. */
static int wake_soon(void) {__atomic_add_fetch(&clock_step,10,__ATOMIC_ACQ_REL);return 1;}

static void no_slot(const char *c) {
 static struct appender a={.ino=1};
 uint64_t start=stats_now_ms();
 a.deadline=start+60000;
 fill();
 if(!strcmp(c,"exhausted"))g_client.opid_next=UINT64_MAX;
 if(!strcmp(c,"deadline"))a.deadline=start+EFS_RPC_ANSWER_MS+200; /* K191: enough to sleep 200 ms and still send */
 if(!strcmp(c,"nodeadline")) {a.deadline=0;on_sleep=wake_soon;}
 if(!strcmp(c,"rounds"))on_sleep=wake_often;
 if(!strcmp(c,"lostwake"))on_stage_leave=end_oldest; /* between the refused take and the sleep */
 if(!strcmp(c,"noslot")) {
  pthread_t t;assert(!pthread_create(&t,NULL,append,&a));
  pthread_mutex_lock(&gate_mu);while(!sleeps)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
  /* Asleep: the stripe is free and nothing was sent. */
  assert(!pthread_mutex_trylock(&append_mu(1)->m));pthread_mutex_unlock(&append_mu(1)->m);
  assert(!a.reserves && held()==EFS_OPID_INFLIGHT);
  end_oldest();
  assert(!pthread_join(t,NULL));
 } else append(&a);
 uint64_t took=stats_now_ms()-start;
 if(!strcmp(c,"noslot")) assert(a.rc==0 && a.reserves==1 && a.stage_calls==2);
 else if(!strcmp(c,"lostwake")) assert(a.rc==0 && a.reserves==1 && took<10000);
 else if(!strcmp(c,"rounds")) {
  /* More wakes than the 400 attempts: a sleep for an identity is none. */
  assert(a.rc==0 && round_wakes==1000 && a.stage_calls==1001);
 } else {
  assert(a.rc==-EAGAIN && !a.reserves && held()==EFS_OPID_INFLIGHT);
  if(!strcmp(c,"exhausted")) assert(!sleeps);
  else if(!strcmp(c,"deadline")) assert(sleeps==1 && took>=EFS_RPC_ANSWER_MS+199);
  else assert(sleeps>1 && took>=999);
 }
}

/* Appends that each fell asleep before the next one started, so their places are in file order. */
#define SLEEPERS 12
static pthread_t sleeper_t[SLEEPERS];static struct appender sleeper_a[SLEEPERS];
static uint64_t sleeper_ms=5000;
static void start_sleeper(unsigned i,int park_woken,int hold_send) {
 pthread_mutex_lock(&gate_mu);int before=sleeps;pthread_mutex_unlock(&gate_mu);
 sleeper_a[i]=(struct appender){.ino=i+1,.deadline=stats_now_ms()+sleeper_ms,.park_woken=park_woken,.hold_send=hold_send};
 assert(!pthread_create(&sleeper_t[i],NULL,append,&sleeper_a[i]));
 pthread_mutex_lock(&gate_mu);while(sleeps==before)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
 /* It counts before it links: wait for the link. */
 for(;;) {
  unsigned n=0;pthread_mutex_lock(&opid_mu);for(struct efs_append_turn *t=opid_turns;t;t=t->next)n++;pthread_mutex_unlock(&opid_mu);
  if(n==i+1)break;
  sched_yield();
 }
}
static void sent_at_least(int n) {
 pthread_mutex_lock(&gate_mu);while(nsent<n)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
}
static void join_sleepers(unsigned n) {
 for(unsigned i=0;i<n;i++) {assert(!pthread_join(sleeper_t[i],NULL));assert(!sleeper_a[i].rc && sleeper_a[i].reserves==1);}
}
/* Every sleeper still asleep looks at the present state and sleeps again. Without this the next end can overtake
 * one of them: a sleeper that left under a shut window would find room by the time it asks. */
static void all_look(unsigned asleep) {
 pthread_mutex_lock(&opid_mu);unsigned before=__atomic_load_n(&turn_waits,__ATOMIC_ACQUIRE);
 pthread_cond_broadcast(&opid_turn_cv);pthread_mutex_unlock(&opid_mu);
 while(__atomic_load_n(&turn_waits,__ATOMIC_ACQUIRE)-before<asleep)sched_yield();
}
static void in_order(void) {
 fill();
 for(unsigned i=0;i<SLEEPERS;i++)start_sleeper(i,0,0);
 /* Each end of the then oldest identity makes room for exactly one. */
 for(unsigned i=0;i<SLEEPERS;i++) {
  opid_end(others[i]);sent_at_least(i+1);
  while(held()!=EFS_OPID_INFLIGHT-i-1)sched_yield(); /* that sender has ended its identity */
  all_look(SLEEPERS-i-1);
 }
 join_sleepers(SLEEPERS);
 /* Nobody left a sleep to find no identity: not on a take, nor on an end under a shut window. */
 if(sleeps!=SLEEPERS) {fprintf(stderr,"%d sleeps for %d appends\n",sleeps,SLEEPERS);exit(1);}
 for(unsigned i=0;i<SLEEPERS;i++)
  if(sent_order[i]!=i+1) {fprintf(stderr,"send %u was the append of file %llu\n",i,(unsigned long long)sent_order[i]);exit(1);}
}
/* The oldest identity holds the window shut over fifteen free slots: its one end lets every sleeper send. */
static void room(void) {
 fill();
 for(unsigned i=1;i<EFS_OPID_INFLIGHT;i++)opid_end(others[i]);
 for(unsigned i=0;i<SLEEPERS;i++)start_sleeper(i,0,1); /* they keep their identities: no later end */
 end_oldest();
 sent_at_least(SLEEPERS);
 pthread_mutex_lock(&gate_mu);released=1;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
 join_sleepers(SLEEPERS);
}
/* The first sleeper leaves and parks: another file's append takes the free identity, and the next end lets the
 * second sleeper go. */
static void parked_head(void) {
 static struct appender other={.ino=40};
 fill();
 start_sleeper(0,1,0);start_sleeper(1,0,0);
 end_oldest();
 pthread_mutex_lock(&gate_mu);while(!parked)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
 /* One change lets one sleeper go: a wake without another change leaves the second asleep beside the free identity. */
 /* The second one wakes and either sleeps again or sends. */
 pthread_mutex_lock(&opid_mu);unsigned before=__atomic_load_n(&turn_waits,__ATOMIC_ACQUIRE);
 pthread_cond_broadcast(&opid_turn_cv);pthread_mutex_unlock(&opid_mu);
 for(;;) {
  pthread_mutex_lock(&gate_mu);int gone=nsent;pthread_mutex_unlock(&gate_mu);
  if(gone || __atomic_load_n(&turn_waits,__ATOMIC_ACQUIRE)!=before)break;
  sched_yield();
 }
 assert(!nsent);
 other.deadline=stats_now_ms()+5000;
 struct appender *was=me;append(&other);me=was;
 assert(!other.rc && other.reserves==1);
 opid_end(others[1]);
 assert(!pthread_join(sleeper_t[1],NULL));assert(!sleeper_a[1].rc && nsent==2);
 opid_end(others[2]); /* room for the first again, whether it asks now or after a sleep */
 pthread_mutex_lock(&gate_mu);released=1;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
 assert(!pthread_join(sleeper_t[0],NULL));assert(!sleeper_a[0].rc && nsent==3);
}

/* The sleeps on the identity set's own condition last as long as asked: on a realtime condition the monotonic
 * deadline reads as past, and the reverse as years away. Nothing ends an identity here. */
static void clocks(void) {
 uint64_t t=stats_now_ms();
 efs_client_opid_wait(100);
 assert(stats_now_ms()-t>=99);
 efs_client_opid_wait_changed(efs_client_opid_sig(),100);
 assert(stats_now_ms()-t>=199);
}

/* The first sleeper is let go by the one end and fails before it takes: it says so as it gives up, and the second
 * takes the identity it left. Without that it sleeps to its deadline, past this case's limit. */
static void gave_up(void) {
 fill();sleeper_ms=60000;fail_woken=1;
 start_sleeper(0,0,0);start_sleeper(1,0,0);
 end_oldest();
 assert(!pthread_join(sleeper_t[0],NULL));assert(sleeper_a[0].rc && !sleeper_a[0].reserves);
 assert(!pthread_join(sleeper_t[1],NULL));assert(!sleeper_a[1].rc && sleeper_a[1].reserves==1);
}

int main(int argc,char **argv) {
 assert(argc==2);
 pthread_mutexattr_t at;pthread_mutexattr_init(&at);pthread_mutexattr_settype(&at,PTHREAD_MUTEX_ERRORCHECK);
 for(unsigned i=0;i<64;i++)pthread_mutex_init(&stripes[i].m,&at);
 const char *c=argv[1];
 const char *w=c;
 if(!strncmp(c,"sent-",5)) {w=c+5;after_send=1;}
 else if(!strncmp(c,"applied-",8)) {w=c+8;after_send=1;fence_says=2;}
 else if(!strncmp(c,"lost-",5)) {w=c+5;after_send=1;fence_says=0;}
 freed=after_send && fence_says==1 && (!strcmp(w,"writers") || !strcmp(w,"publication"));
 waiting=w;
 wait_at=!strcmp(w,"stripe")?STRIPE:!strcmp(w,"writers")?WRITERS:
         !strcmp(w,"publication")?PUBLICATION:!strcmp(w,"slot")?SLOT:NONE;
 if(!strcmp(c,"order"))in_order();
 else if(!strcmp(c,"room"))room();
 else if(!strcmp(c,"parked"))parked_head();
 else if(!strcmp(c,"gaveup"))gave_up();
 else if(!strcmp(c,"foreign-end"))foreign_held();
 else if(!strcmp(c,"clocks"))clocks();
 else if(wait_at!=NONE)held_wait(after_send?1:EFS_OPID_INFLIGHT);
 else no_slot(c);
 return 0;
}
'''

want = sys.argv[1:] or CASES
with tempfile.TemporaryDirectory(prefix='efs-k171-identity-') as tmp:
    p = Path(tmp) / 't.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() +
                   shlex.split(os.environ.get('EXTRA_CFLAGS', '')) +
                   ['-g', '-std=gnu11', '-include', str(root/'tests/k171_wait_stubs.h'), '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
                    f'-I{root}/include', str(p), '-o', str(p.with_suffix(''))], check=True, timeout=60)
    failed = []
    for case in want:
        try:
            rc = subprocess.run(wrap() + [str(p.with_suffix('')), case], timeout=timeout(20)).returncode
        except subprocess.TimeoutExpired:
            rc = 'timeout'
        if rc:
            failed.append(f'{case} ({rc})')
if failed:
    sys.exit('append identity FAIL in ' + ', '.join(failed))
print(f'append identity: {len(want)} cases: no unsent identity through a wait, a sent one freed only when unapplied, '
      'a full window slept out with nothing held PASS')
