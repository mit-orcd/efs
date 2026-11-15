#include "efs/metrics.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static int sink_test, sink_writes, sink_truncates, sink_waits;
static int *sink_stop;
static int sink_wait(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *t)
{
    if (!sink_test) return pthread_cond_timedwait(c,m,t);
    /* report_main holds this mutex; drive two reports without elapsed time. */
    if (++sink_waits==2) *sink_stop=1;
    return 0;
}
static ssize_t sink_write(int fd, const void *buf, size_t n, off_t offset)
{
    if (!sink_test) return pwrite(fd,buf,n,offset);
    assert(fd==123 && offset==0 && n>0);
    sink_writes++;
    if (sink_test==2 && sink_writes==1) { errno=EIO; return -1; }
    if (sink_test==3 && sink_writes==1) return (ssize_t)n-1;
    return (ssize_t)n;
}
static int __attribute__((warn_unused_result)) sink_truncate(int fd, off_t n)
{
    if (!sink_test) return ftruncate(fd,n);
    assert(fd==123 && n>0);
    sink_truncates++;
    if (sink_test==1 && sink_truncates==1) { errno=ENOSPC; return -1; }
    return 0;
}
#define pthread_cond_timedwait sink_wait
#define pwrite sink_write
#define ftruncate sink_truncate
static unsigned long clock_reads;
static int counted_clock(clockid_t c, struct timespec *t)
{
    __atomic_fetch_add(&clock_reads,1,__ATOMIC_RELAXED);
    return clock_gettime(c,t);
}
#define clock_gettime counted_clock
#include "../src/common/metrics.c"
#undef clock_gettime
#undef pthread_cond_timedwait
#undef pwrite
#undef ftruncate
static void sink_errors(void)
{
    sink_stop=&stopping; output_fd=123;
    for (sink_test=1;sink_test<=3;sink_test++) {
        stopping=0; sink_writes=0; sink_truncates=0; sink_waits=0;
        report_main(NULL);
        assert(sink_waits==2 && sink_writes==2);
        assert(sink_truncates==(sink_test==1?2:1));
        assert(!pthread_mutex_trylock(&report_mu));
        pthread_mutex_unlock(&report_mu);
    }
    puts("sink failures retry; failed/short writes do not truncate");
}
static void event(void) { EFS_METRIC_SCOPE(EM_READ); errno=EDOM; }
static void *worker(void *unused)
{
    (void)unused;
    for (int i=0;i<1000;i++) { event(); assert(errno==EDOM); }
    return NULL;
}
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static unsigned arrived;
static int go;
static void *held_worker(void *unused)
{
    (void)unused;
    event();
    pthread_mutex_lock(&gate); arrived++; pthread_cond_broadcast(&cv);
    while (!go) pthread_cond_wait(&cv,&gate);
    pthread_mutex_unlock(&gate);
    return NULL;
}
static void capacity(void)
{
    pthread_t threads[EFS_METRIC_THREADS+1];
    for(unsigned i=0;i<EFS_METRIC_THREADS+1;i++) assert(!pthread_create(&threads[i],0,held_worker,0));
    pthread_mutex_lock(&gate);
    while(arrived != EFS_METRIC_THREADS+1) pthread_cond_wait(&cv,&gate);
    struct efs_metric_snapshot s; efs_metrics_snapshot(&s);
    assert(s.active_threads==EFS_METRIC_THREADS && s.unavailable_threads==1);
    go=1; pthread_cond_broadcast(&cv); pthread_mutex_unlock(&gate);
    for(unsigned i=0;i<EFS_METRIC_THREADS+1;i++) pthread_join(threads[i],0);
    efs_metrics_snapshot(&s);
    assert(s.active_threads==0 && s.value[EM_READ].calls==EFS_METRIC_THREADS);
}
int main(int argc,char **argv)
{
    assert(argc==2);
    if (!strcmp(argv[1],"sink-errors")) { sink_errors(); return 0; }
    int invalid=!strcmp(argv[1],"invalid");
    int rc=efs_metrics_start();
    if (invalid) { assert(rc==-1); puts("invalid configuration refused"); return 0; }
    assert(rc==0);
    if (!strcmp(argv[1],"capacity")) { capacity(); return 0; }
    unsigned long initial_clocks=__atomic_load_n(&clock_reads,__ATOMIC_RELAXED);
    /* 80 sequential threads exceeds the fixed pool: exit must retire totals
     * and safely reuse slots, not silently disable later worker generations. */
    for (int i=0;i<80;i++) { pthread_t t; assert(!pthread_create(&t,0,worker,0)); pthread_join(t,0); }
    pthread_t ts[8];
    for(int i=0;i<8;i++) assert(!pthread_create(&ts[i],0,worker,0));
    struct efs_metric_snapshot s;
    for(int i=0;i<200;i++) { efs_metrics_snapshot(&s); assert(s.active_threads<=8); }
    for(int i=0;i<8;i++) pthread_join(ts[i],0);
    efs_metrics_snapshot(&s);
    int on=strcmp(argv[1],"off")!=0;
    assert(s.value[EM_READ].calls==(on?88000:0));
    assert(s.active_threads==0 && s.unavailable_threads==0);
    uint64_t expected=!strcmp(argv[1],"full")?88000:!strcmp(argv[1],"sampled")?88*16:0;
    assert(s.value[EM_READ].samples==expected);
    uint64_t n=0;for(unsigned i=0;i<EFS_METRIC_BUCKETS;i++)n+=s.value[EM_READ].bucket[i];
    assert(n==expected);
    /* Quiet tails are intentionally not globally visible until flush/exit. */
    event(); efs_metrics_flush_thread(); efs_metrics_snapshot(&s);
    assert(s.value[EM_READ].calls==(on?88001:0));
    if (!getenv("EFS_METRICS_PATH") && (!on || !strcmp(argv[1],"counters")))
        assert(clock_reads==initial_clocks);
    efs_metrics_stop();
    efs_metrics_render(stdout);
    return 0;
}
