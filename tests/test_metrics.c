#include "efs/metrics.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static unsigned long clock_reads;
static int counted_clock(clockid_t c, struct timespec *t)
{
    __atomic_fetch_add(&clock_reads,1,__ATOMIC_RELAXED);
    return clock_gettime(c,t);
}
#define clock_gettime counted_clock
#include "../src/common/metrics.c"
#undef clock_gettime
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
