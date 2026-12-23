#!/usr/bin/env python3
"""Exercise production WB enqueue: bounded admission and owned-buffer lifetime.

K171: a full queue is waited for in arrival order; in a wait scope the wait
ends B (here 1 s) after the caller's place in line last moved, not after 8 s.
The scoped cases run on a stopped clock and order themselves on the line.
"""
import dcache_own
from pathlib import Path
import os,re,shlex,subprocess,tempfile
import csrc
import linehooks
root=Path(__file__).resolve().parents[1]
f=csrc.module('efs_fuse')
def function(name):
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',f,re.M)
    return f[m.start():f.index('\n}',m.end())+2]
a=f.index('struct efs_wb_job {');job=f[a:f.index('\n};',a)+3]
source=dcache_own.CREDIT + r'''
#include "client_internal.h"
#include "progress.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#define EFS_WB_DEPTH 2
'''+linehooks.C+job+r'''
static struct {
    pthread_mutex_t mu;
    pthread_cond_t not_full,not_empty,idle;
    pthread_t workers[1];
    int nworkers;
    struct efs_line room;
    struct efs_watch work[1];
    struct efs_wb_job q[EFS_WB_DEPTH];
    struct efs_cv left;
    struct efs_watch queued[EFS_WB_DEPTH];
    uint64_t seq;
    int count,tail,head,ready,shutdown;
    uint64_t queued_bytes,inflight_bytes,admission_waits,admission_timeouts;
} g_wb={.left=EFS_CV_INIT,.mu=PTHREAD_MUTEX_INITIALIZER,.not_full=PTHREAD_COND_INITIALIZER,
        .not_empty=PTHREAD_COND_INITIALIZER,.idle=PTHREAD_COND_INITIALIZER,
        .room=EFS_LINE_INIT(g_wb.work,1)};
static uint64_t deadline;
static unsigned freed;
static uint64_t stats_now_ms(void) { return efs_wait_now_ms(); }
uint64_t efs_client_rpc_deadline_ms(void) { return deadline; }
uint64_t efs_net_deadline_ms(void) { return deadline; } /* progress.c */
static int wb_start_locked(void) { g_wb.ready=1; return 0; }
static void wb_job_release_buf(char *buf,char *base,size_t cap) {
    (void)base; (void)cap; __atomic_add_fetch(&freed,1,__ATOMIC_RELAXED); free(buf);
}
'''+(function('wb_has_room') if 'wb_has_room(' in f else '')+function('efs_wb_enqueue_owned')+function('wb_join_locked')+r'''
/* A slot was freed: the old producers' condition and the line's. */
static void room_made(void) {
    pthread_cond_broadcast(&g_wb.not_full);
    efs_line_wake(&g_wb.room);
}
struct producer { uint64_t ino, waited_ms; int rc, done; unsigned slept; pthread_t t; };
static void *produce(void *arg) {
    struct producer *p=arg;
    slept_own=&p->slept;
    struct efs_wait_scope s; efs_wait_scope_enter(&s,0);
    uint64_t start=stats_now_ms();
    p->rc=efs_wb_enqueue_owned(p->ino,0,1,malloc(1),NULL,0);
    p->waited_ms=stats_now_ms()-start;
    efs_wait_scope_leave(&s);
    __atomic_store_n(&p->done,1,__ATOMIC_RELEASE);
    return NULL;
}
static void *line_tail(void) {
    pthread_mutex_lock(&g_wb.mu);
    void *tail=g_wb.room.tail;
    pthread_mutex_unlock(&g_wb.mu);
    return tail;
}
/* Returns once p is in line and asleep: it looks for room again only after a
 * wake. Being in line is not enough, its first sleep returns at once. */
static void start(struct producer *p,uint64_t ino) {
    void *before=line_tail();
    p->ino=ino; p->done=0; p->slept=0;
    assert(!pthread_create(&p->t,NULL,produce,p));
    /* its own sleep: another producer's cannot stand in for it */
    UNTIL(line_tail()!=before && __atomic_load_n(&p->slept,__ATOMIC_ACQUIRE));
}
static void advance(uint64_t ms,unsigned stay) {
    advance_line(&g_wb.mu,&g_wb.room.cv,ms,stay);
}
/* Take the oldest job's slot; wake says whether the waiters are told. */
static void pop(int wake) {
    pthread_mutex_lock(&g_wb.mu);
    struct efs_wb_job *j=&g_wb.q[g_wb.head];
    efs_watch_drop(&g_wb.queued[g_wb.head]); /* before its submitter can leave */
    if (j->done) { *j->done_rc=EFS_OK; *j->done=1; pthread_cond_signal(j->done_cv);
                   wb_job_release_buf(j->buf,j->free_base,j->buf_cap); }
    g_wb.head=(g_wb.head+1)%EFS_WB_DEPTH; --g_wb.count;
    if (wake) room_made();
    pthread_mutex_unlock(&g_wb.mu);
}
/* Wait for the freed slot to be taken, by the caller whose job is `ino`. */
static void filled_by(uint64_t ino) {
    struct efs_wb_job newest;
    for (;;) {
        pthread_mutex_lock(&g_wb.mu);
        int full=g_wb.count==EFS_WB_DEPTH;
        newest=g_wb.q[(g_wb.tail+EFS_WB_DEPTH-1)%EFS_WB_DEPTH];
        pthread_mutex_unlock(&g_wb.mu);
        if (full) break;
        sched_yield();
    }
    /* with its submitter's record, watched, and numbered as it entered */
    assert(newest.ino==ino && newest.rec);
    assert(!newest.deadline && !newest.absolute_ms); /* a scope with no end: the job gets no total */
    pthread_mutex_lock(&g_wb.mu);
    unsigned at=(g_wb.tail+EFS_WB_DEPTH-1)%EFS_WB_DEPTH;
    assert(g_wb.queued[at].rec==newest.rec && g_wb.queued[at].cv==&g_wb.left);
    assert(newest.seq==g_wb.seq && newest.seq);
    pthread_mutex_unlock(&g_wb.mu);
}
static int release;
static void *held_worker(void *a) {
    UNTIL(__atomic_load_n(&release,__ATOMIC_ACQUIRE));
    return a;
}
static void *stop(void *a) {
    pthread_mutex_lock(&g_wb.mu);
    wb_join_locked(); /* returns unlocked */
    return a;
}
static void full(void) {
    memset(g_wb.q,0,sizeof(g_wb.q));
    g_wb.head=g_wb.tail=0; g_wb.count=EFS_WB_DEPTH; g_wb.queued_bytes=0; deadline=0;
}
/* K171: a cancelled operation puts nothing in the queue, room or not. */
static void *killed_produce(void *arg) {
    struct producer *p=arg;
    struct efs_wait_scope s; efs_wait_scope_enter(&s,0);
    efs_wait_cancel(efs_wait_record());
    p->rc=efs_wb_enqueue_owned(p->ino,0,1,malloc(1),NULL,0);
    efs_wait_scope_leave(&s);
    __atomic_store_n(&p->done,1,__ATOMIC_RELEASE);
    return NULL;
}
static int queued_now(void) {
    pthread_mutex_lock(&g_wb.mu);
    int n=g_wb.count;
    pthread_mutex_unlock(&g_wb.mu);
    return n;
}
static void scoped_cases(void) {
    __atomic_store_n(&fake_now,1000000,__ATOMIC_RELEASE);
    /* Nothing moves: given up B after the start, no sooner. */
    full();
    struct producer a,b,c;
    start(&a,1);
    advance(EFS_WAIT_B_MS-1,1);
    assert(!__atomic_load_n(&a.done,__ATOMIC_ACQUIRE));
    advance(1,0);
    assert(!pthread_join(a.t,NULL));
    assert(a.rc==EFS_ERR_BUSY && a.waited_ms==EFS_WAIT_B_MS);
    /* A later caller does not take a slot ahead of one in line. */
    full();
    start(&a,1);
    pop(0);
    start(&b,2);
    pthread_mutex_lock(&g_wb.mu);
    assert(g_wb.count==EFS_WB_DEPTH-1);
    room_made();
    pthread_mutex_unlock(&g_wb.mu);
    filled_by(1);
    pop(1); filled_by(2);
    pop(1); pop(1);
    assert(!pthread_join(a.t,NULL) && !pthread_join(b.t,NULL));
    assert(a.rc==EFS_OK && b.rc==EFS_OK);
    /* A moving line is waited in past B. */
    full();
    start(&a,1); start(&b,2); start(&c,3);
    for (unsigned i=1;i<=3;i++) {
        advance(3*EFS_WAIT_B_MS/5,4-i);
        pop(1); filled_by(i);
    }
    pop(1); pop(1); /* the jobs the three queued */
    assert(!pthread_join(a.t,NULL) && !pthread_join(b.t,NULL) && !pthread_join(c.t,NULL));
    assert(a.rc==EFS_OK && b.rc==EFS_OK && c.rc==EFS_OK && c.waited_ms>EFS_WAIT_B_MS);
    /* A stop begins while they stand in line: one wake, and each that leaves
     * wakes the next. Nothing is enqueued. */
    full();
    start(&a,1); start(&b,2); start(&c,3);
    pthread_t stopper;
    g_wb.nworkers=1;
    assert(!pthread_create(&g_wb.workers[0],NULL,held_worker,NULL));
    assert(!pthread_create(&stopper,NULL,stop,NULL));
    assert(!pthread_join(a.t,NULL) && !pthread_join(b.t,NULL) && !pthread_join(c.t,NULL));
    assert(a.rc==EFS_ERR_IO && b.rc==EFS_ERR_IO && c.rc==EFS_ERR_IO);
    assert(g_wb.count==EFS_WB_DEPTH);
    __atomic_store_n(&release,1,__ATOMIC_RELEASE);
    assert(!pthread_join(stopper,NULL));
    g_wb.nworkers=0; g_wb.ready=1;
    /* A stop that is over before the waiters run: nothing is enqueued. */
    full();
    start(&a,1); start(&b,2);
    pthread_mutex_lock(&g_wb.mu);
    g_wb.ready=0; g_wb.count=0; g_wb.shutdown=0; room_made();
    pthread_mutex_unlock(&g_wb.mu);
    assert(!pthread_join(a.t,NULL) && !pthread_join(b.t,NULL));
    assert(a.rc==EFS_ERR_IO && b.rc==EFS_ERR_IO && !g_wb.count);
    g_wb.ready=1;
    assert(!g_wb.room.head && !g_wb.room.tail);
    full(); g_wb.count=0;
    static struct producer k={.ino=9};
    assert(!pthread_create(&k.t,NULL,killed_produce,&k));
    UNTIL(__atomic_load_n(&k.done,__ATOMIC_ACQUIRE) || queued_now());
    assert(__atomic_load_n(&k.done,__ATOMIC_ACQUIRE) && !queued_now());
    assert(!pthread_join(k.t,NULL) && k.rc==EFS_ERR_BUSY);
}
static void *worker(void *arg) {
    (void)arg;
    pthread_mutex_lock(&g_wb.mu);
    while (!g_wb.count) pthread_cond_wait(&g_wb.not_empty,&g_wb.mu);
    struct efs_wb_job job=g_wb.q[g_wb.head];
    --g_wb.count; g_wb.queued_bytes-=job.size;
    room_made();
    pthread_mutex_unlock(&g_wb.mu);
    if (deadline) {
        UNTIL(stats_now_ms()>job.deadline); /* it outlives the admission deadline */
        assert(job.deadline==deadline);
    } else /* no deadline and no scope: the job's own 30 s */
        assert(job.deadline>stats_now_ms()+29000 && job.deadline<=stats_now_ms()+30000);
    assert(job.buf[0]=='X');
    wb_job_release_buf(job.buf,job.free_base,job.buf_cap);
    pthread_mutex_lock(&g_wb.mu);
    *job.done_rc=EFS_OK; *job.done=1;
    pthread_cond_signal(job.done_cv);
    pthread_mutex_unlock(&g_wb.mu);
    return NULL;
}
int main(void) {
    g_wb.count=EFS_WB_DEPTH; g_wb.queued_bytes=20;
    g_wb.q[0].queued_ms=stats_now_ms()-100;
    deadline=stats_now_ms()+10;
    uint64_t start=stats_now_ms();
    assert(efs_wb_enqueue_owned(1,0,1,malloc(1),NULL,0)==EFS_ERR_BUSY);
    assert(stats_now_ms()-start<200 && g_wb.count==2 &&
           g_wb.queued_bytes==20 && freed==1 && g_wb.admission_timeouts==1);
    g_wb.shutdown=1;
    assert(efs_wb_enqueue_owned(1,0,1,malloc(1),NULL,0)==EFS_ERR_IO);
    assert(freed==2 && g_wb.count==2);
    g_wb.shutdown=0; g_wb.count=0; g_wb.queued_bytes=0;
    deadline=stats_now_ms();
    assert(efs_wb_enqueue_owned(1,0,1,malloc(1),NULL,0)==EFS_ERR_BUSY);
    assert(freed==3&&!g_wb.count);
    char *copy=malloc(1); copy[0]='X';
    pthread_t t; assert(!pthread_create(&t,NULL,worker,NULL));
    deadline=stats_now_ms()+5;
    assert(efs_wb_enqueue_owned(1,0,1,copy,NULL,0)==EFS_OK);
    assert(!pthread_join(t,NULL));
    assert(!g_wb.count && !g_wb.queued_bytes && freed==4);
    copy=malloc(1); copy[0]='X'; deadline=0; g_wb.head=g_wb.tail;
    assert(!pthread_create(&t,NULL,worker,NULL));
    assert(efs_wb_enqueue_owned(1,0,1,copy,NULL,0)==EFS_OK);
    assert(!pthread_join(t,NULL));
    assert(!g_wb.count && !g_wb.queued_bytes && freed==5);
    freed=4;
    scoped_cases();
    puts("write queue: timeout/shutdown ownership, accepted-job completion and the scoped line PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-write-queue-') as directory:
    p=Path(directory)/'test.c';p.write_text(source)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),'-I'+str(root/'src/client')]
    cmd+=shlex.split(os.environ.get('WB_TEST_CFLAGS',''))
    cmd+=['-DEFS_WAIT_B_MS=1000u','-DEFS_WAIT_HOOKS',str(root/'src/client/progress.c')]
    subprocess.run(cmd+[str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=10)
