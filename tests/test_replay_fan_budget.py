#!/usr/bin/env python3
"""Production STALE replay fan-out: stops claiming work once its budget expires, runs its threads
in the submitter's pressure scope, wait scope and for its waiter, and a real error is not hidden by a budget
cut. In a wait scope it claims nothing after B without a replay done, whatever else the operation's record heard,
and with no deadline either, nothing after a full store or a hard failure. The real progress.c with a stopped clock."""
from pathlib import Path
import re,subprocess,tempfile
import linehooks
from sanitize_env import cflags, timeout, wrap
root=Path(__file__).resolve().parents[1];s=(root/'src/client/write.c').read_text()
def fn(name):
 m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M);return s[m.start():s.index('\n}',m.end())+2]
def block(name):
 a=s.index('struct '+name+' {');return s[a:s.index('\n};',a)+3]
code=r'''
#include "client_internal.h"
__thread const struct efs_chunk_rec *efs_replay_source;
#include "progress.h"
static __thread struct efs_progress *t_bg_report;
#include <pthread.h>
#include <assert.h>
#include <time.h>
'''+linehooks.C+r'''
#define REPLAY_THREADS 16
static __thread uint64_t deadline;
static unsigned calls;static int expired,expire_first;
#define EFS_ERR_DRAIN_BUDGET (-1000)
static __thread int alloc_scope;static __thread struct efs_buf_pressure_waiter *self,*owner;
static struct efs_buf_pressure_waiter me;static int want_scope;static struct efs_buf_pressure_waiter *want_owner;static int script[2];
int efs_buf_pressure_alloc_active(void) {return alloc_scope;}
int efs_buf_pressure_alloc_scope(int v) {int prev=alloc_scope;alloc_scope=v;return prev;}
struct efs_buf_pressure_waiter *efs_buf_pressure_self(void) {return self;}
struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w) {struct efs_buf_pressure_waiter *prev=owner;owner=w;return prev;}
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
int efs_client_rpc_past_deadline(void) {return __atomic_load_n(&expired,__ATOMIC_RELAXED);}
/* The wait scope each replay must run in (NULL: not looked at), a meeting of two replays, the time one replay
 * takes, an event it stamps on the operation's record, and what it returns. */
static struct efs_progress *want_rec;static uint64_t want_end,silence;static unsigned meet;static int stamp,verdict;
static int dcache_replay_stale_ex(efs_ino_t i,uint32_t ci,int absent) {(void)i;(void)absent;__sync_fetch_and_add(&calls,1);
 if(want_rec){assert(efs_wait_record()==want_rec&&efs_wait_current()->absolute_ms==want_end);while(__atomic_load_n(&calls,__ATOMIC_ACQUIRE)<meet)sched_yield();return EFS_OK;}
 if(silence||verdict){if(silence)__atomic_add_fetch(&fake_now,silence,__ATOMIC_ACQ_REL);if(stamp)efs_wait_event();return verdict;}
 assert(deadline==12345&&alloc_scope==want_scope&&owner==want_owner);if(expire_first)__atomic_store_n(&expired,1,__ATOMIC_RELAXED);return ci?script[ci-1]:EFS_OK;}
'''+block('stale_pair')+block('replay_fan')+fn('own_wait_expired')+fn('replay_fan_thread')+fn('replay_fan_run')+r'''
int main(void) {
 fake_now=1000;
 struct stale_pair p[64]={{0}};
 { /* Both replays, the caller's and the thread's, run in the submitter's record and under its end. */
  struct efs_wait_scope scope;efs_wait_scope_enter(&scope,9000);want_rec=efs_wait_record();want_end=9000;meet=2;
  assert(!replay_fan_run(p,2)&&calls==2&&efs_wait_current()==&scope);efs_wait_scope_leave(&scope);want_rec=NULL; }
 calls=0;deadline=12345;assert(!replay_fan_run(p,64)&&calls==64&&deadline==12345);
 expired=1;assert(replay_fan_run(p,64)==EFS_ERR_BUSY&&calls==64);
 struct replay_fan f={.pp=p,.n=64,.deadline=12345,.mu=PTHREAD_MUTEX_INITIALIZER};
 deadline=999;replay_fan_thread(&f);assert(deadline==999&&!f.next&&f.error==EFS_ERR_BUSY);
 expired=0;expire_first=1;calls=0;f.error=0;
 replay_fan_thread(&f);assert(calls==1&&f.next==1&&f.error==EFS_ERR_BUSY&&deadline==999);
 f.error=EFS_ERR_IO;replay_fan_thread(&f);assert(f.error==EFS_ERR_IO&&calls==1);
 /* A thread of its own takes the scope and the owner from the fan, and gives both back. */
 expired=0;expire_first=0;want_scope=1;want_owner=&me;
 struct replay_fan g={.pp=p,.n=2,.deadline=12345,.pressure_alloc=1,.owner=&me,.mu=PTHREAD_MUTEX_INITIALIZER};
 pthread_t t;assert(!pthread_create(&t,NULL,replay_fan_thread,&g)&&!pthread_join(t,NULL)&&!g.error&&g.next==2);
 alloc_scope=7;owner=NULL;g.next=0;replay_fan_thread(&g);assert(alloc_scope==7&&!owner);
 /* ... which replay_fan_run reads from the submitting thread. */
 alloc_scope=1;self=&me;calls=0;deadline=12345;assert(!replay_fan_run(p,64)&&calls==64&&alloc_scope==1);
 /* Error precedence, in either order. */
 p[0].ci=1;p[1].ci=2;
 script[0]=EFS_ERR_DRAIN_BUDGET;script[1]=EFS_ERR_IO;g.next=0;g.error=0;replay_fan_thread(&g);assert(g.error==EFS_ERR_IO);
 script[0]=EFS_ERR_IO;script[1]=EFS_ERR_DRAIN_BUDGET;g.next=0;g.error=0;replay_fan_thread(&g);assert(g.error==EFS_ERR_IO);
 script[0]=EFS_ERR_NOMEM;script[1]=EFS_ERR_IO;g.next=0;g.error=0;replay_fan_thread(&g);assert(g.error==EFS_ERR_NOMEM);
 /* One order: real error > budget cut > BUSY, first of a rank stays. Between two replays ... */
 static const int order[][3]={{EFS_ERR_DRAIN_BUDGET,EFS_ERR_BUSY,EFS_ERR_DRAIN_BUDGET},{EFS_ERR_BUSY,EFS_ERR_DRAIN_BUDGET,EFS_ERR_DRAIN_BUDGET},
  {EFS_ERR_BUSY,EFS_ERR_IO,EFS_ERR_IO},{EFS_ERR_IO,EFS_ERR_BUSY,EFS_ERR_IO}};
 for(unsigned i=0;i<sizeof(order)/sizeof(order[0]);i++){script[0]=order[i][0];script[1]=order[i][1];g.next=0;g.error=0;replay_fan_thread(&g);assert(g.error==order[i][2]);}
 /* ... and against the claim loop's own BUSY, when the deadline passes after the first replay. */
 expire_first=1;
 static const int first[]={EFS_ERR_DRAIN_BUDGET,EFS_ERR_IO};
 for(unsigned i=0;i<2;i++){script[0]=first[i];expired=0;calls=0;g.next=0;g.error=0;replay_fan_thread(&g);assert(g.error==first[i]&&calls==1&&g.next==1);}
 /* K171: a caller without a deadline, as the background pressure drain (the clock moves on past 12345 here). */
 deadline=0;expired=0;expire_first=0;
 { struct efs_wait_scope scope;efs_wait_scope_enter(&scope,0);
  struct replay_fan h={.pp=p,.n=64,.mu=PTHREAD_MUTEX_INITIALIZER,.rec=efs_wait_record()};
#define RUN(v) (verdict=(v),calls=0,h.next=0,h.error=0,efs_wait_begin(&h.over),replay_fan_thread(&h),calls)
  /* A full store or a hard failure: no further pair. A retry verdict is neither. */
  static const int hard[]={EFS_ERR_QUOTA,EFS_ERR_IO,EFS_ERR_NOMEM},retry[]={EFS_ERR_BUSY,EFS_ERR_DRAIN_BUDGET,EFS_ERR_STALE};
  for(unsigned i=0;i<3;i++){assert(RUN(hard[i])==1&&h.error==hard[i]);assert(RUN(retry[i])==64&&h.error==retry[i]);}
  verdict=EFS_ERR_QUOTA;calls=0;assert(replay_fan_run(p,64)==EFS_ERR_QUOTA&&calls<=REPLAY_THREADS);
  /* B without a replay done: no further pair, also when each one stamped the record (room reclaimed, an ack). */
  silence=EFS_WAIT_B_MS;
  stamp=1;assert(RUN(EFS_ERR_BUSY)==1&&h.error==EFS_ERR_BUSY);
  stamp=0;assert(RUN(EFS_ERR_BUSY)==1&&h.error==EFS_ERR_BUSY);
  /* Replays done keep it claiming, however long each took. */
  assert(RUN(EFS_OK)==64&&h.error==EFS_OK);
  /* A caller with a deadline of its own goes on claiming after a refusal. */
  silence=0;h.deadline=UINT64_MAX;assert(RUN(EFS_ERR_QUOTA)==64&&h.error==EFS_ERR_QUOTA);
  efs_wait_scope_leave(&scope); }
 /* A cancelled operation (a killed process) claims nothing more: not on the caller's thread, nor on the fan's own
  * threads, which do not see the cancel in their own waits. */
 { struct efs_wait_scope scope;efs_wait_scope_enter(&scope,0);
  struct replay_fan c={.pp=p,.n=64,.mu=PTHREAD_MUTEX_INITIALIZER,.rec=efs_wait_record()};efs_wait_begin(&c.over);
  efs_wait_cancel(c.rec);verdict=EFS_ERR_BUSY;calls=0;
  pthread_t w;assert(!pthread_create(&w,NULL,replay_fan_thread,&c)&&!pthread_join(w,NULL));
  assert(!calls&&!c.next&&c.error==EFS_ERR_BUSY);
  c.error=0;replay_fan_thread(&c);assert(!calls&&!c.next&&c.error==EFS_ERR_BUSY);
  efs_wait_scope_leave(&scope); }
 /* ... and so does one outside any wait scope, deadline or not. */
 { struct replay_fan u={.pp=p,.n=64,.mu=PTHREAD_MUTEX_INITIALIZER};efs_wait_begin(&u.over);
  verdict=EFS_ERR_QUOTA;calls=0;assert(!efs_wait_current());replay_fan_thread(&u);assert(calls==64&&u.error==EFS_ERR_QUOTA); }
 /* B of silence. A caller in a scope whose end is far past B claims no further pair, before that end ... */
 { uint64_t far=fake_now+100*(uint64_t)EFS_WAIT_B_MS;struct efs_wait_scope scope;deadline=far;efs_wait_scope_enter(&scope,far);
  struct replay_fan v={.pp=p,.n=64,.deadline=far,.absolute_ms=far,.mu=PTHREAD_MUTEX_INITIALIZER,.rec=efs_wait_record()};efs_wait_begin(&v.over);
  silence=EFS_WAIT_B_MS;stamp=0;verdict=EFS_ERR_BUSY;calls=0;replay_fan_thread(&v);assert(calls==1&&v.next==1&&v.error==EFS_ERR_BUSY&&fake_now<far);
  efs_wait_scope_leave(&scope); }
 /* ... and one in no scope with no deadline claims every pair, however long each takes. */
 { struct replay_fan v={.pp=p,.n=64,.mu=PTHREAD_MUTEX_INITIALIZER};deadline=0;efs_wait_begin(&v.over);
  silence=EFS_WAIT_B_MS;verdict=EFS_ERR_BUSY;calls=0;assert(!efs_wait_current());replay_fan_thread(&v);assert(calls==64&&v.error==EFS_ERR_BUSY);silence=0; }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-replay-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-D_GNU_SOURCE','-pthread','-Wall','-Wextra','-Werror','-Wno-unused-function','-DEFS_WAIT_HOOKS','-DEFS_WAIT_B_MS=1000u',
  '-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-o',str(p.with_suffix(''))]+cflags(),check=True)
 subprocess.run(wrap()+[str(p.with_suffix(''))],check=True,timeout=timeout(5))
print('STALE replay fanout: inherited deadline, expired admission, mid-run stop, prior-error retention, pressure scope, owner and error precedence PASS')
