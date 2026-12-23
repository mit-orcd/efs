#!/usr/bin/env python3
"""Production WB worker must inherit budgets and finish ownership on expiry."""
import dcache_own
from pathlib import Path
import re,subprocess,tempfile
import csrc
import linehooks
root=Path(__file__).resolve().parents[1]
s=csrc.module('efs_fuse')
def fn(name):
 m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
 return s[m.start():s.index('\n}',m.end())+2]
a=s.index('struct efs_wb_job {');job=s[a:s.index('\n};',a)+3]
code=dcache_own.CREDIT + r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <errno.h>
#include <time.h>
#include <unistd.h>
#define EFS_WB_DEPTH 2
'''+linehooks.C+job+r'''
static struct {
 pthread_mutex_t mu;pthread_cond_t not_empty,idle;struct efs_line room;struct efs_watch work[2];
 struct efs_wb_job q[2];int count,head,shutdown,inflight,nworkers,err;
 efs_ino_t busy_ino[2],err_ino;uint64_t busy_off[2],queued_bytes,inflight_bytes;
 size_t busy_len[2];
 struct efs_cv left;struct efs_watch queued[2],running[2];uint64_t busy_seq[2];
} g_wb={.mu=PTHREAD_MUTEX_INITIALIZER,.not_empty=PTHREAD_COND_INITIALIZER,
.room=EFS_LINE_INIT(g_wb.work,2),.idle=PTHREAD_COND_INITIALIZER,.left=EFS_CV_INIT};
static struct efs_qlock stripe;
static __thread uint64_t deadline;
static unsigned freed,writes,begins,ends;
static uint64_t stats_now_ms(void) {return efs_wait_now_ms();}
uint64_t efs_client_rpc_deadline_ms(void) {return deadline;}
uint64_t efs_net_deadline_ms(void) {return deadline;} /* progress.c */
void efs_client_rpc_set_deadline_ms(uint64_t d) {deadline=d;}
int efs_client_rpc_past_deadline(void) {return deadline&&stats_now_ms()>=deadline;}
static uint32_t fuse_chunk_size(void) {return 131072;}
static struct efs_qlock *efs_wb_ino_lock(efs_ino_t i) {(void)i;return &stripe;}
static void lookup_memo_mutation_begin(void) {begins++;}
static void lookup_memo_mutation_end(void) {ends++;}
static void wb_job_release_buf(char *p,char *base,size_t n) {(void)base;(void)n;free(p);freed++;}
static struct efs_progress *submitter; /* the job's record */
static int write_rc,kill_in_write; /* what the stored job answers, its call killed meanwhile */
int efs_client_write_no_replicate(efs_ino_t i,uint64_t o,size_t n,const char *p) {(void)i;(void)o;(void)n;assert(*p=='X'&&deadline&&!efs_client_rpc_past_deadline());writes++;
 /* An unaligned job holds the inode stripe, and its waiters follow it. */
 assert(stripe.held&&stripe.holder==submitter);
 /* The job's I/O is the submitter's, and the line follows it. */
 assert(efs_wait_record()==submitter&&g_wb.work[0].rec==submitter);
 /* Watched for a drain of the inode, no longer as a queued job. */
 assert(g_wb.running[0].rec==submitter&&!g_wb.queued[0].rec&&g_wb.busy_seq[0]==5);
 efs_wait_event();if(kill_in_write)efs_wait_cancel(submitter);return write_rc;}
static void efs_fuse_log_err(const char *op,int rc,efs_ino_t i,uint64_t off,size_t n,const char *p) {(void)op;(void)rc;(void)i;(void)off;(void)n;(void)p;}
const char *efs_strerror(int rc) {(void)rc;return "error";}
'''
for name in ['wb_ranges_overlap','wb_claim_span','wb_overlap_inflight','efs_wb_thread']: code+=fn(name)
code+=r'''
static void run(int overlap,int locked,int expired) {
 int done=0,rc=EFS_OK;pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
 g_wb.head=0;g_wb.count=1;g_wb.shutdown=1;g_wb.nworkers=2;g_wb.err=0;g_wb.err_ino=0;
 g_wb.busy_ino[1]=overlap?42:0;g_wb.busy_len[1]=overlap?131072:0;
 char *p=malloc(1);*p='X';
 g_wb.q[0]=(struct efs_wb_job){.ino=42,.size=1,.buf=p,.done=&done,.done_rc=&rc,.done_cv=&cv,.deadline=stats_now_ms()+(expired?0:20),.rec=submitter,.seq=5};
 if(submitter)efs_watch_set(&g_wb.queued[0],submitter,&g_wb.left);
 g_wb.queued_bytes=1;
 if(locked)assert(!efs_qlock_lock(&stripe,42,"test"));
 uint64_t wakes=g_wb.left.gen;
 deadline=777;uint64_t start=stats_now_ms();efs_wb_thread(NULL);
 assert(g_wb.left.gen>wakes); /* a drain of the inode looks again */
 if(locked)efs_qlock_unlock(&stripe);
 assert(!efs_qlock_trylock(&stripe,42,"test"));efs_qlock_unlock(&stripe); /* the worker let go */
 assert(!g_wb.work[0].rec&&!g_wb.running[0].rec&&!g_wb.queued[0].rec&&!efs_wait_current());
 assert(done&&deadline==777&&!g_wb.count&&!g_wb.inflight&&!g_wb.inflight_bytes&&!g_wb.queued_bytes&&!g_wb.busy_ino[0]);
 assert(stats_now_ms()-start<200);
 assert(rc==((overlap||locked||expired)?EFS_ERR_BUSY:write_rc));
 pthread_cond_destroy(&cv);
}
/* K171: a job that ends BUSY because its call was cancelled answers that call alone: no sticky error is left
 * for another call's fsync() of the inode. Any other failure, and BUSY without a cancel, stays sticky. */
static int dying(int tid) {return tid==7;}
static void *one_run(void *arg) {(void)arg;run(0,0,0);return NULL;}
static void cancelled_job(int result,int kill,int asked,int sticky) {
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);submitter=efs_wait_record();
 write_rc=result;kill_in_write=kill;
 if(asked)efs_wait_cancel_ask(submitter,dying,7); /* an interrupt not yet looked at */
 pthread_t t;assert(!pthread_create(&t,NULL,one_run,NULL)&&!pthread_join(t,NULL));
 assert(g_wb.err==sticky&&g_wb.err_ino==(sticky?42:0));
 efs_wait_scope_leave(&s);write_rc=EFS_OK;kill_in_write=0;
}
/* A producer standing in line while the worker pops. */
static int queue_empty(const void *a) {(void)a;return !g_wb.count;}
static void *in_line(void *a) {
 pthread_mutex_lock(&g_wb.mu);
 assert(!efs_line_wait(&g_wb.room,&g_wb.mu,queue_empty,NULL,0));
 pthread_mutex_unlock(&g_wb.mu);return a;
}
/* K171: a job with no deadline, behind an overlapping job that never ends: it ends BUSY B after that job's last
 * progress, never starting its I/O. An event of the job ahead renews it. The clock is stopped and moved. */
static int behind_rc,behind_done;
static void *behind(void *arg) {
 pthread_cond_t cv=PTHREAD_COND_INITIALIZER;char *p=malloc(1);*p='X';
 pthread_mutex_lock(&g_wb.mu);
 g_wb.head=0;g_wb.count=1;g_wb.shutdown=1;g_wb.nworkers=2;g_wb.err=0;g_wb.err_ino=0;
 g_wb.q[0]=(struct efs_wb_job){.ino=42,.size=1,.buf=p,.done=&behind_done,.done_rc=&behind_rc,.done_cv=&cv,.rec=submitter,.seq=5};
 efs_watch_set(&g_wb.queued[0],submitter,&g_wb.left);g_wb.queued_bytes=1;
 pthread_mutex_unlock(&g_wb.mu);
 efs_wb_thread(NULL);pthread_cond_destroy(&cv);return arg;
}
static struct efs_progress other; /* the record of the job ahead */
static void *advances(void *arg) {struct efs_wait_scope j;efs_wait_scope_join(&j,&other,0);efs_wait_event();efs_wait_scope_leave(&j);return arg;}
static void job_ahead(void) {
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);submitter=efs_wait_record();
 __atomic_store_n(&fake_now,1000,__ATOMIC_RELEASE);
 efs_watch_set(&g_wb.running[1],&other,&g_wb.left);
 g_wb.busy_ino[1]=42;g_wb.busy_off[1]=0;g_wb.busy_len[1]=131072;behind_done=0;
 unsigned before=writes,sleeps=SLEPT();pthread_t t;assert(!pthread_create(&t,NULL,behind,NULL));
 UNTIL(SLEPT()>sleeps);
 /* The job ahead advances at B-1: the waiter stays another B. */
 advance_line(&g_wb.mu,&g_wb.left,EFS_WAIT_B_MS-1,1);
 pthread_t e;assert(!pthread_create(&e,NULL,advances,NULL)&&!pthread_join(e,NULL));
 advance_line(&g_wb.mu,&g_wb.left,EFS_WAIT_B_MS-1,1);
 assert(!__atomic_load_n(&behind_done,__ATOMIC_ACQUIRE));
 pthread_mutex_lock(&g_wb.mu);__atomic_add_fetch(&fake_now,2,__ATOMIC_ACQ_REL);efs_cv_broadcast(&g_wb.left);pthread_mutex_unlock(&g_wb.mu);
 assert(!pthread_join(t,NULL));
 assert(behind_done&&behind_rc==EFS_ERR_BUSY&&writes==before&&g_wb.err==EFS_ERR_BUSY);
 efs_watch_drop(&g_wb.running[1]);g_wb.busy_ino[1]=0;g_wb.busy_len[1]=0;
 efs_wait_scope_leave(&s);__atomic_store_n(&fake_now,0,__ATOMIC_RELEASE);
}
/* A job whose call was killed while it was queued is not started, and leaves no sticky error. */
static void killed_before_start(void) {
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);submitter=efs_wait_record();efs_wait_cancel(submitter);
 unsigned before=writes;behind_done=0;pthread_t t;assert(!pthread_create(&t,NULL,behind,NULL)&&!pthread_join(t,NULL));
 assert(behind_done&&behind_rc==EFS_ERR_BUSY&&writes==before&&g_wb.err==EFS_OK);
 efs_wait_scope_leave(&s);
}
static void *scoped_run(void *arg) {(void)arg;run(1,0,0);run(0,1,0);run(0,0,1);run(0,0,0);return NULL;}
int main(void) {assert(!efs_qlock_init(&stripe));run(1,0,0);run(0,1,0);run(0,0,1);run(0,0,0);assert(freed==4&&writes==1&&begins==1&&ends==1);
 /* A job of an operation in a scope, on a worker's own thread. Leaving the
  * scope aborts if the worker kept the record. */
 struct efs_wait_scope s;efs_wait_scope_enter(&s,0);submitter=efs_wait_record();
 pthread_t t;assert(!pthread_create(&t,NULL,scoped_run,NULL)&&!pthread_join(t,NULL));
 assert(freed==8&&writes==2&&submitter->event_ms);
 efs_wait_scope_leave(&s);
 cancelled_job(EFS_ERR_BUSY,1,0,EFS_OK);
 cancelled_job(EFS_ERR_BUSY,0,1,EFS_OK);
 cancelled_job(EFS_ERR_BUSY,0,0,EFS_ERR_BUSY);
 cancelled_job(EFS_ERR_IO,1,0,EFS_ERR_IO);
 job_ahead();killed_before_start();
 pthread_t waiter;g_wb.count=1;unsigned sleeps=SLEPT();
 assert(!pthread_create(&waiter,NULL,in_line,NULL));
 UNTIL(SLEPT()>sleeps); /* asleep in line */
 submitter=NULL;g_wb.work[0].rec=NULL;run(1,0,0); /* the pop wakes it */
 assert(!pthread_join(waiter,NULL));return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-wb-budget-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),str(root/'src/client/progress.c'),'-DEFS_WAIT_HOOKS','-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('WB worker: overlap/stripe/expired budgets, inherited TLS, exact completion cleanup, a job behind a silent one ending for lack of its progress, and a cancelled job without a sticky error PASS')
