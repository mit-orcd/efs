#!/usr/bin/env python3
"""K171: an append identity that was not sent is held through no wait.

The real reservation loop over the real identity admission (opid_take_locked and
its callers, sixteen identities). Sixteen appends, one per file, are parked in
one wait of the loop; a create on another file is admitted meanwhile. One parked
append whose reservation was already sent keeps its identity for the replay.
With no identity free at the take, the append sleeps for one holding neither its
stripe nor its stage, and starts its round again.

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
         'noslot', 'lostwake', 'rounds', 'deadline', 'nodeadline', 'exhausted']


def fn(src, name, optional=False):
    m = re.search(r'^(?:static )?(?:int |void |uint64_t )' + name + r'\([^;]*?\)\s*\{', src, re.M)
    if not m and optional:
        return ''
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2] + '\n'


admission = (fn(rpc, 'opid_take_locked') + fn(rpc, 'opid_begin') + fn(rpc, 'opid_end') +
             fn(rpc, 'efs_client_opid_sig') + fn(rpc, 'efs_client_opid_notify') +
             fn(rpc, 'efs_client_opid_wait_changed').replace(
                 'void efs_client_opid_wait_changed(', 'static void real_wait_changed(') +
             fn(rpc, 'efs_client_append_begin') + fn(rpc, 'efs_client_append_end') +
             fn(rpc, 'opid_try_begin') + fn(rpc, 'efs_client_append_try_begin', True))
# The two optional names let the same harness run an older source as a control.
loop = (fn(fuse, 'append_lock') + fn(fuse, 'append_retry_wait') +
        fn(fuse, 'append_publication_wait') + fn(fuse, 'append_identity_begin', True) +
        fn(fuse, 'append_identity_take', True) + fn(fuse, 'append_holder_query') +
        fn(fuse, 'append_reserve_offset'))

code = r'''
#include "efs/opid.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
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
static pthread_cond_t opid_cv=PTHREAD_COND_INITIALIZER;
static void opid_seed_locked(void) {}
static void collect_idle_edge(void) {}
static uint64_t stats_now_ms(void) {
 struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000+t.tv_nsec/1000000;
}
static __thread uint64_t deadline;
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return deadline && stats_now_ms()>=deadline;}

/* One appending thread: which file, what it holds, what it saw. */
struct appender {
 efs_ino_t ino;int stripe_held,staged,waited,publishing,stage_calls,reserves,rc;
 uint64_t seq,deadline;
};
static __thread struct appender *me;
static enum {NONE,STRIPE,WRITERS,PUBLICATION,SLOT} wait_at;
static int after_send; /* the wait comes after a reservation that answered BUSY */
static pthread_mutex_t gate_mu=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv=PTHREAD_COND_INITIALIZER;
static int parked,released,sleeps;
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
static void efs_buf_pressure_unlock(struct efs_qlock *l) {
 assert(me->stripe_held);me->stripe_held=0;int rc=pthread_mutex_unlock(&l->m);assert(!rc);
}
static int efs_qlock_lock(struct efs_qlock *l,uint64_t ino,const char *op) {
 (void)ino;(void)op;assert(!me->staged); /* no holder of a stage takes a stripe */
 if(wait_at==STRIPE && armed())park();
 int rc=pthread_mutex_lock(&l->m);assert(!rc);me->stripe_held=1;return EFS_OK;
}

static void real_wait_changed(uint64_t sig,unsigned max_ms);
static void (*on_sleep)(void);
static void (*on_stage_leave)(void);
void efs_client_opid_wait_changed(uint64_t sig,unsigned max_ms);
''' + admission + r'''
void efs_client_opid_wait_changed(uint64_t sig,unsigned max_ms) {
 /* The sleep for an identity holds nothing. */
 assert(!me->stripe_held && !me->staged);
 pthread_mutex_lock(&gate_mu);sleeps++;pthread_cond_broadcast(&gate_cv);pthread_mutex_unlock(&gate_mu);
 if(on_sleep)on_sleep();
 real_wait_changed(sig,max_ms);
}

struct efs_append_stage {int unused;};
static int efs_client_append_stage_enter(struct efs_append_stage *p) {
 (void)p;assert(me->stripe_held && !me->staged);me->stage_calls++;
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
static int efs_append_flush_report(void *fi,efs_ino_t ino) {(void)fi;(void)ino;return EFS_OK;}
static uint64_t efs_open_append_handoff(efs_ino_t ino,int *publishing) {
 (void)ino;*publishing=wait_at==PUBLICATION && armed();return 0;
}
static int efs_open_append_published_wait(efs_ino_t ino) {
 (void)ino;assert(!me->stripe_held && !me->staged);park();return EFS_OK;
}
static int efs_client_rpc_append_reserve(uint32_t export,efs_ino_t ino,uint64_t len,
                                         const struct efs_opid_req *q,uint64_t *end,uint64_t *start) {
 (void)export;(void)ino;assert(me->stripe_held && me->staged && q->id.seq);
 if(me->reserves++)assert(q->id.seq==me->seq); /* a sent identity is replayed */
 me->seq=q->id.seq;
 if(after_send && me->reserves==1)return EFS_ERR_BUSY;
 *start=0;*end=len;return EFS_OK;
}
static int efs_client_rpc_append_probe(uint32_t e,efs_ino_t i,uint64_t l,const struct efs_opid_req *q) {
 (void)e;(void)i;(void)l;(void)q;return EFS_OK;
}
static int append_abandon_identity(efs_ino_t ino,uint64_t len,const struct efs_opid_req *q,int bounded) {
 (void)ino;(void)len;(void)q;(void)bounded;return 1;
}
struct efs_msg_append_holders_reply {uint32_t n,shard;uint8_t more;struct efs_append_holder h[4];};
static int efs_client_rpc_append_holders(uint32_t e,efs_ino_t i,struct efs_msg_append_holders_reply *o) {
 (void)e;(void)i;(void)o;return EFS_ERR_BUSY;
}
static int efs_client_session_fenced(void) {return 0;}
static int efs_dcache_trace_on(void) {return 0;}
static void efs_open_append_burst_begin(efs_ino_t i,uint64_t n) {(void)i;(void)n;}
static int efs_write_extent_valid(uint64_t o,uint64_t l,uint32_t c) {(void)o;(void)l;(void)c;return 0;}
static void efs_client_stage_pin(efs_ino_t i) {(void)i;}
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
static void held_wait(unsigned n) {
 pthread_t t[EFS_OPID_INFLIGHT];static struct appender a[EFS_OPID_INFLIGHT];
 for(unsigned i=0;i<n;i++) {
  a[i]=(struct appender){.ino=i+1,.deadline=stats_now_ms()+60000};
  assert(!pthread_create(&t[i],NULL,append,&a[i]));
 }
 pthread_mutex_lock(&gate_mu);while(parked<(int)n)pthread_cond_wait(&gate_cv,&gate_mu);pthread_mutex_unlock(&gate_mu);
 if(after_send) {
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
}

/* The window held by operations that have not ended. */
static int others[EFS_OPID_INFLIGHT];
static void fill(void) {
 struct efs_opid_req q;
 for(unsigned i=0;i<EFS_OPID_INFLIGHT;i++)assert((others[i]=opid_try_begin(&q))>=0);
}
static void end_oldest(void) {opid_end(others[0]);}
static unsigned round_wakes;
static void wake_often(void) {
 if(++round_wakes<1000)efs_client_opid_notify(); /* something else ended */
 else end_oldest();
}

static void no_slot(const char *c) {
 static struct appender a={.ino=1};
 uint64_t start=stats_now_ms();
 a.deadline=start+60000;
 fill();
 if(!strcmp(c,"exhausted"))g_client.opid_next=UINT64_MAX;
 if(!strcmp(c,"deadline"))a.deadline=start+200;
 if(!strcmp(c,"nodeadline")) {a.deadline=0;on_sleep=efs_client_opid_notify;}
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
  else if(!strcmp(c,"deadline")) assert(sleeps==1 && took>=199);
  else assert(sleeps>1 && took>=999);
 }
}

int main(int argc,char **argv) {
 assert(argc==2);
 pthread_mutexattr_t at;pthread_mutexattr_init(&at);pthread_mutexattr_settype(&at,PTHREAD_MUTEX_ERRORCHECK);
 for(unsigned i=0;i<64;i++)pthread_mutex_init(&stripes[i].m,&at);
 const char *c=argv[1];
 after_send=!strncmp(c,"sent-",5);
 const char *w=after_send?c+5:c;
 wait_at=!strcmp(w,"stripe")?STRIPE:!strcmp(w,"writers")?WRITERS:
         !strcmp(w,"publication")?PUBLICATION:!strcmp(w,"slot")?SLOT:NONE;
 if(wait_at!=NONE)held_wait(after_send?1:EFS_OPID_INFLIGHT);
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
                   ['-g', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-pthread',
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
print(f'append identity: {len(want)} cases: no unsent identity through a wait, a sent one kept, '
      'a full window slept out with nothing held PASS')
