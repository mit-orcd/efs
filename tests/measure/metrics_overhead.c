/* Collector overhead microbenchmark, not filesystem throughput acceptance. */
#include "efs/metrics.h"
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static unsigned iterations=1000000;
static uint64_t ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000000+t.tv_nsec; }
static void *run(void *arg)
{
    uintptr_t sum=(uintptr_t)arg;
    for(unsigned i=0;i<iterations;i++) {
        EFS_METRIC_SCOPE(EM_WRITE);
        sum += i;
        __asm__ volatile("" : "+r"(sum));
    }
    return (void *)sum;
}
int main(int argc,char **argv)
{
    unsigned n=argc>1?(unsigned)atoi(argv[1]):1;
    if(n<1 || n>32 || efs_metrics_start()) return 2;
    pthread_t threads[32]; uint64_t start=ns();
    for(unsigned i=0;i<n;i++) if(pthread_create(&threads[i],NULL,run,(void *)(uintptr_t)i)) return 2;
    for(unsigned i=0;i<n;i++) pthread_join(threads[i],NULL);
    uint64_t elapsed=ns()-start;
    struct efs_metric_snapshot s; efs_metrics_snapshot(&s);
    printf("{\"threads\":%u,\"operations\":%u,\"wall_ns_per_operation\":%.3f,\"recorded_calls\":%llu}\n",n,n*iterations,(double)elapsed/(n*iterations),(unsigned long long)s.value[EM_WRITE].calls);
    efs_metrics_stop();
    return 0;
}
