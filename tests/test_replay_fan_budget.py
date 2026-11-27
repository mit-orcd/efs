#!/usr/bin/env python3
"""Production STALE replay fan-out: stops claiming work once its budget expires, runs its threads
in the submitter's pressure scope and for its waiter, and a real error is not hidden by a budget cut."""
from pathlib import Path
import re,subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/write.c').read_text()
def fn(name):
 m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M);return s[m.start():s.index('\n}',m.end())+2]
def block(name):
 a=s.index('struct '+name+' {');return s[a:s.index('\n};',a)+3]
code=r'''
#include "efs/common.h"
#include <pthread.h>
#include <assert.h>
#define REPLAY_THREADS 16
static __thread uint64_t deadline;
static unsigned calls;static int expired,expire_first;
#define EFS_ERR_DRAIN_BUDGET (-1000)
struct efs_buf_pressure_waiter {int unused;};
static __thread int alloc_scope;static __thread struct efs_buf_pressure_waiter *self,*owner;
static struct efs_buf_pressure_waiter me;static int want_scope;static struct efs_buf_pressure_waiter *want_owner;static int script[2];
static int efs_buf_pressure_alloc_active(void) {return alloc_scope;}
static int efs_buf_pressure_alloc_scope(int v) {int prev=alloc_scope;alloc_scope=v;return prev;}
static struct efs_buf_pressure_waiter *efs_buf_pressure_self(void) {return self;}
static struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w) {struct efs_buf_pressure_waiter *prev=owner;owner=w;return prev;}
static uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
static int efs_client_rpc_past_deadline(void) {return __atomic_load_n(&expired,__ATOMIC_RELAXED);}
static int dcache_replay_stale_ex(efs_ino_t i,uint32_t ci,int absent) {(void)i;(void)absent;assert(deadline==12345&&alloc_scope==want_scope&&owner==want_owner);__sync_fetch_and_add(&calls,1);if(expire_first)__atomic_store_n(&expired,1,__ATOMIC_RELAXED);return ci?script[ci-1]:EFS_OK;}
'''+block('stale_pair')+block('replay_fan')+fn('replay_fan_thread')+fn('replay_fan_run')+r'''
int main(void) {
 struct stale_pair p[64]={{0}};deadline=12345;assert(!replay_fan_run(p,64)&&calls==64&&deadline==12345);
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
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-replay-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('STALE replay fanout: inherited deadline, expired admission, mid-run stop, prior-error retention, pressure scope, owner and error precedence PASS')
