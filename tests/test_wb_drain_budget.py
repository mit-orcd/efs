#!/usr/bin/env python3
"""Production global/per-inode drains retain errors and pending ownership on expiry.

K171: in a wait scope the per-inode drain waits for the jobs of the inode in the
pool at entry and gives up B (here 1 s) after the later of its start, one of
them leaving and their records' progress (stepped clock, real progress.c)."""
from pathlib import Path
import subprocess,tempfile
import csrc
import linehooks
root=Path(__file__).resolve().parents[1];s=csrc.module('efs_fuse')
def fn(prefix):
 a=s.index(prefix)
 while ';' in s[a:s.index('\n',a)]:a=s.index(prefix,a+len(prefix))
 return s[a:s.index('\n}',a)+2]
code=r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <errno.h>
#include <time.h>
#include <unistd.h>
#define EFS_WB_DEPTH 2
static struct {int ready,count,inflight,head,nworkers,err;efs_ino_t err_ino,busy_ino[2];
 struct {efs_ino_t ino;uint64_t seq;struct efs_progress *rec;}q[2];pthread_mutex_t mu;pthread_cond_t idle;
 struct efs_cv left;struct efs_watch queued[2],running[2];uint64_t seq,busy_seq[2];
}g_wb={.mu=PTHREAD_MUTEX_INITIALIZER,.idle=PTHREAD_COND_INITIALIZER,.left=EFS_CV_INIT};
static __thread uint64_t deadline;
static int fail_wait;
/* progress.c's clock and sleep, real until the scoped cases stop it. */
#define efs_wait_sleep clock_sleep
'''+linehooks.C+r'''
#undef efs_wait_sleep
int efs_wait_sleep(pthread_cond_t*c,pthread_mutex_t*m,uint64_t until){return fail_wait?EINVAL:clock_sleep(c,m,until);}
uint64_t efs_net_deadline_ms(void){return deadline;} /* progress.c */
static uint64_t stats_now_ms(void){return efs_wait_now_ms();}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
int efs_client_rpc_past_deadline(void){return deadline&&stats_now_ms()>=deadline;}
static int timed_wait(pthread_cond_t*c,pthread_mutex_t*m,const struct timespec*t){return fail_wait?EINVAL:pthread_cond_timedwait(c,m,t);}
#define pthread_cond_timedwait timed_wait
'''
for p in ['int wb_wait_idle_budget(', 'int wb_lock_budget_observed(', 'int wb_lock_budget(', 'int efs_wb_sync(void)', 'unsigned wb_ino_jobs_locked(', 'int efs_wb_sync_ino(']:code+=fn(p)
code+=r'''
static int drain(int per){return per?efs_wb_sync_ino(42):efs_wb_sync();}
/* The pool's side of a job, as writeback.c keeps it. */
static struct efs_progress holder[3]; /* the jobs' records */
static void queue(int at,efs_ino_t ino,int r){
 pthread_mutex_lock(&g_wb.mu);
 g_wb.q[at].ino=ino;g_wb.q[at].seq=++g_wb.seq;g_wb.q[at].rec=&holder[r];
 efs_watch_set(&g_wb.queued[at],&holder[r],&g_wb.left);
 if(g_wb.count<=at)g_wb.count=at+1;
 pthread_mutex_unlock(&g_wb.mu);
}
static void running(int w,efs_ino_t ino,int r){
 pthread_mutex_lock(&g_wb.mu);
 g_wb.busy_ino[w]=ino;g_wb.busy_seq[w]=++g_wb.seq;
 efs_watch_set(&g_wb.running[w],&holder[r],&g_wb.left);
 pthread_mutex_unlock(&g_wb.mu);
}
static void done(int w,unsigned stay){
 pthread_mutex_lock(&g_wb.mu);
 efs_watch_drop(&g_wb.running[w]);g_wb.busy_ino[w]=0;
 unsigned n=SLEPT();efs_cv_broadcast(&g_wb.left);
 pthread_mutex_unlock(&g_wb.mu);
 UNTIL(SLEPT()>=n+stay);
}
static void stamp(int r){struct efs_wait_scope s;efs_wait_scope_join(&s,&holder[r],0);efs_wait_event();efs_wait_scope_leave(&s);}
static void idle(void){
 for(int i=0;i<2;i++){efs_watch_drop(&g_wb.queued[i]);efs_watch_drop(&g_wb.running[i]);g_wb.busy_ino[i]=0;}
 g_wb.count=0;
}
struct drainer{pthread_t t;int rc,done;};
static void *scoped_drain(void *a){struct drainer *d=a;struct efs_wait_scope s;efs_wait_scope_enter(&s,0);
 d->rc=efs_wb_sync_ino(42);efs_wait_scope_leave(&s);__atomic_store_n(&d->done,1,__ATOMIC_RELEASE);return NULL;}
static void start(struct drainer *d){unsigned n=SLEPT();d->done=0;assert(!pthread_create(&d->t,NULL,scoped_drain,d));UNTIL(SLEPT()>n);}
#define B EFS_WAIT_B_MS
#define WAITING(d) (!__atomic_load_n(&(d).done,__ATOMIC_ACQUIRE))
static void end(struct drainer *d,int rc){UNTIL(!WAITING(*d));assert(!pthread_join(d->t,NULL)&&d->rc==rc);idle();}
static void advance(uint64_t ms,unsigned stay){advance_line(&g_wb.mu,&g_wb.left,ms,stay);}
static void scoped_cases(void){
 struct drainer d;
 __atomic_store_n(&fake_now,1000000,__ATOMIC_RELEASE);
 g_wb.nworkers=2;g_wb.err=0;
 /* A job that enters afterwards does not keep it waiting. */
 running(0,42,0);start(&d);queue(0,42,1);running(1,42,2);done(0,0);end(&d,EFS_OK);
 /* Nothing moves: given up B after the start, whatever other inodes do. */
 running(0,42,0);running(1,7,1);start(&d);advance(B-1,1);stamp(1);done(1,0);assert(WAITING(d));
 advance(1,0);end(&d,EFS_ERR_BUSY);
 /* A queued job's record advancing keeps it, B from that event. */
 queue(0,42,0);start(&d);advance(4*B/5,1);stamp(0);advance(4*B/5,1);assert(WAITING(d));
 advance(B/5-1,1);assert(WAITING(d));advance(1,0);end(&d,EFS_ERR_BUSY);
 /* So does a running one's. */
 running(0,42,0);start(&d);advance(4*B/5,1);stamp(0);advance(4*B/5,1);assert(WAITING(d));
 advance(B/5-1,1);assert(WAITING(d));advance(1,0);end(&d,EFS_ERR_BUSY);
 /* So does one of them leaving. */
 running(0,42,0);running(1,42,1);start(&d);advance(4*B/5,1);done(0,1);advance(4*B/5,1);assert(WAITING(d));
 advance(B/5,0);end(&d,EFS_ERR_BUSY);
 __atomic_store_n(&fake_now,0,__ATOMIC_RELEASE);
 /* Without a scope a later job keeps it waiting, to the thread's deadline. */
 running(0,42,0);deadline=stats_now_ms()+20;assert(efs_wb_sync_ino(42)==EFS_ERR_BUSY);deadline=0;idle();
}
int main(void){g_wb.ready=1;g_wb.count=1;g_wb.q[0].ino=42;g_wb.err=EFS_ERR_IO;g_wb.err_ino=42;
 for(int per=0;per<2;per++){
 uint64_t start=stats_now_ms();deadline=start+10;assert(drain(per)==EFS_ERR_BUSY&&stats_now_ms()-start<75&&g_wb.count==1&&g_wb.err==EFS_ERR_IO);
 assert(!pthread_mutex_trylock(&g_wb.mu));pthread_mutex_unlock(&g_wb.mu);
 fail_wait=1;deadline=stats_now_ms()+100;assert(drain(per)==EFS_ERR_IO&&g_wb.count==1&&g_wb.err==EFS_ERR_IO);fail_wait=0;
 }
 g_wb.count=0;deadline=0;assert(efs_wb_sync_ino(7)==EFS_OK&&g_wb.err==EFS_ERR_IO);assert(efs_wb_sync_ino(42)==EFS_ERR_IO&&!g_wb.err);
 g_wb.err=EFS_ERR_IO;assert(efs_wb_sync()==EFS_ERR_IO&&!g_wb.err);
 scoped_cases();return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-wb-drain-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-D_GNU_SOURCE','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),
  '-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('WB drains: short deadline, wait errors, mutex release and pending/sticky-error retention PASS')
