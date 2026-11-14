#include "server_internal.h"
#include "efs/rdma.h"
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <stdlib.h>
#include <errno.h>
#include <pthread.h>

/* Always-on data-plane I/O stats, same diagnostic style as the raft-obs
 * counters: __ATOMIC_RELAXED __atomic ops on plain u64s, torn reads
 * acceptable, no locks or allocation on the hot path — two
 * clock_gettime(CLOCK_MONOTONIC) calls and a few fetch_adds per op
 * (read_prof_add in raft_host.c is the template). */

#define IOSTAT_RING 64

struct iostat_class {
    uint64_t ops;
    uint64_t bytes;
    uint64_t errors;
    uint64_t us_sum;
    uint64_t us_max;
    /* Last-64 latency ring (us); ring_n counts total samples. */
    uint64_t ring[IOSTAT_RING];
    uint64_t ring_n;
};

static struct iostat_class g_cls[EFS_IO_STATS_CLASSES];
static uint64_t g_start_us;
static uint64_t g_last_dump_us; /* pump thread only */

uint64_t efs_iostats_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ull + (uint64_t)ts.tv_nsec / 1000ull;
}

/* One local batch per worker. Global atomics are updated at most once per64
 * completions, or on worker exit; no allocation or metric lock per operation.
 * Snapshot of another live worker may lag by at most63 completions. */
struct io_batch { struct iostat_class local[EFS_IO_STATS_CLASSES]; unsigned pending; };
static __thread struct io_batch *batch;
static __thread int stats_mode = -1;
static pthread_key_t stats_key;
static pthread_once_t stats_once = PTHREAD_ONCE_INIT;
static int stats_key_ok;
static int mode_get(void)
{
    if (stats_mode < 0) {
        const char *e=getenv("EFS_IO_STATS");
        stats_mode=e && !strcmp(e,"off")?0:e && !strcmp(e,"counters")?1:2;
    }
    return stats_mode;
}
/* Do not change now_us: GC scheduling and benchmark deadlines also use it. */
uint64_t efs_iostats_measure_us(void)
{
    return mode_get()==2 ? efs_iostats_now_us() : 0;
}
static void flush_local(struct io_batch *b)
{
    if (!b || !b->pending) return;
    for (unsigned i=0;i<EFS_IO_STATS_CLASSES;i++) {
        struct iostat_class *l=&b->local[i], *c=&g_cls[i];
        if (!l->ops) continue;
        __atomic_fetch_add(&c->ops,l->ops,__ATOMIC_RELAXED);
        __atomic_fetch_add(&c->bytes,l->bytes,__ATOMIC_RELAXED);
        __atomic_fetch_add(&c->errors,l->errors,__ATOMIC_RELAXED);
        __atomic_fetch_add(&c->us_sum,l->us_sum,__ATOMIC_RELAXED);
        uint64_t m=__atomic_load_n(&c->us_max,__ATOMIC_RELAXED);
        while (l->us_max>m && !__atomic_compare_exchange_n(&c->us_max,&m,l->us_max,1,
                __ATOMIC_RELAXED,__ATOMIC_RELAXED)) {}
        uint64_t n=__atomic_fetch_add(&c->ring_n,l->ring_n,__ATOMIC_RELAXED);
        unsigned count=l->ring_n<IOSTAT_RING?l->ring_n:IOSTAT_RING;
        for(unsigned j=0;j<count;j++)
            __atomic_store_n(&c->ring[(n+j)%IOSTAT_RING],l->ring[j],__ATOMIC_RELAXED);
        memset(l,0,sizeof(*l));
    }
    b->pending=0;
}
static void stats_exit(void *ptr) { flush_local(ptr); free(ptr); }
static void stats_key_init(void) { stats_key_ok=pthread_key_create(&stats_key,stats_exit)==0; }
void efs_iostats_add(int cls, uint64_t bytes, uint64_t us, int err)
{
    if (cls<0 || cls>=EFS_IO_STATS_CLASSES || !mode_get()) return;
    int saved_errno=errno;
    struct io_batch fallback, *b=batch;
    if (!b) {
        pthread_once(&stats_once,stats_key_init);
        if (stats_key_ok) {
            b=calloc(1,sizeof(*b));
            if (b && pthread_setspecific(stats_key,b)) { free(b); b=NULL; }
        }
        batch=b;
        uint64_t z=0;
        __atomic_compare_exchange_n(&g_start_us,&z,efs_iostats_now_us(),1,
                                    __ATOMIC_RELAXED,__ATOMIC_RELAXED);
        if (!b) { memset(&fallback,0,sizeof(fallback)); b=&fallback; }
    }
    struct iostat_class *l=&b->local[cls];
    l->ops++; l->bytes+=bytes; l->errors+=err!=0;
    if (mode_get()==2) {
        l->us_sum+=us; if(us>l->us_max)l->us_max=us;
        l->ring[l->ring_n++%IOSTAT_RING]=us;
    }
    if (++b->pending==64 || !batch) flush_local(b);
    errno=saved_errno;
}

/* Median of the last IOSTAT_RING samples (insertion sort, as in
 * host_obs_dump). 0 when nothing was recorded. */
static uint64_t class_p50(const struct iostat_class *c)
{
    uint64_t n = __atomic_load_n(&c->ring_n, __ATOMIC_RELAXED);
    uint64_t samp[IOSTAT_RING];
    uint32_t cnt, i, j;

    if (!n)
        return 0;
    cnt = n < IOSTAT_RING ? (uint32_t)n : IOSTAT_RING;
    for (i = 0; i < cnt; i++)
        samp[i] = __atomic_load_n(&c->ring[(n - cnt + i) % IOSTAT_RING],
                                  __ATOMIC_RELAXED);
    for (i = 1; i < cnt; i++) {
        uint64_t v = samp[i];

        j = i;
        while (j > 0 && samp[j - 1] > v) {
            samp[j] = samp[j - 1];
            j--;
        }
        samp[j] = v;
    }
    return samp[cnt / 2];
}

/* Routine diagnostics need only the lock-free I/O counters. Keep registry
 * aggregation on the explicit management snapshot path. */
static void snapshot_io(struct efs_msg_io_stats_reply *out)
{
    flush_local(batch); /* includes this caller; other live workers remain bounded-lag */
    uint64_t start = __atomic_load_n(&g_start_us, __ATOMIC_RELAXED);
    int i;

    memset(out, 0, sizeof(*out));
    out->uptime_us = start ? efs_iostats_now_us() - start : 0;
    for (i = 0; i < EFS_IO_STATS_CLASSES; i++) {
        const struct iostat_class *c = &g_cls[i];

        out->cls[i].ops = __atomic_load_n(&c->ops, __ATOMIC_RELAXED);
        out->cls[i].bytes = __atomic_load_n(&c->bytes, __ATOMIC_RELAXED);
        out->cls[i].errors = __atomic_load_n(&c->errors, __ATOMIC_RELAXED);
        out->cls[i].us_sum = __atomic_load_n(&c->us_sum, __ATOMIC_RELAXED);
        out->cls[i].us_max = __atomic_load_n(&c->us_max, __ATOMIC_RELAXED);
        out->cls[i].p50_us = class_p50(c);
    }
}

void efs_iostats_snapshot(struct efs_msg_io_stats_reply *out)
{
    struct efs_rdma_totals t;

    snapshot_io(out);
    efs_rdma_totals(&t);
    out->rdma = (struct efs_io_stats_rdma){t.live_conns, t.data_frames_tx, t.data_bytes_tx,
                                          t.data_frames_rx, t.data_bytes_rx, t.credit_stalls};
}

/* Called from the raft host pump; prints one line per ~5 s once any class
 * has seen an op. */
void efs_iostats_dump_to(FILE *out, int force)
{
    struct efs_msg_io_stats_reply r;
    uint64_t now = efs_iostats_now_us();
    int any = 0;
    int i;

    if (!force && now - g_last_dump_us < 5000000ull)
        return;
    snapshot_io(&r);
    for (i = 0; i < EFS_IO_STATS_CLASSES; i++)
        if (r.cls[i].ops)
            any = 1;
    if (!any && !force)
        return;
    g_last_dump_us = now;
    fprintf(out,
            "iostats: get ops=%llu bytes=%llu errors=%llu avg_us=%llu "
            "p50_us=%llu max_us=%llu "
            "put ops=%llu bytes=%llu errors=%llu avg_us=%llu "
            "p50_us=%llu max_us=%llu "
            "wdisk ops=%llu bytes=%llu errors=%llu avg_us=%llu "
            "p50_us=%llu max_us=%llu\n",
            (unsigned long long)r.cls[EFS_IOSTAT_GET].ops,
            (unsigned long long)r.cls[EFS_IOSTAT_GET].bytes,
            (unsigned long long)r.cls[EFS_IOSTAT_GET].errors,
            (unsigned long long)(r.cls[EFS_IOSTAT_GET].ops
                                     ? r.cls[EFS_IOSTAT_GET].us_sum /
                                           r.cls[EFS_IOSTAT_GET].ops
                                     : 0),
            (unsigned long long)r.cls[EFS_IOSTAT_GET].p50_us,
            (unsigned long long)r.cls[EFS_IOSTAT_GET].us_max,
            (unsigned long long)r.cls[EFS_IOSTAT_PUT].ops,
            (unsigned long long)r.cls[EFS_IOSTAT_PUT].bytes,
            (unsigned long long)r.cls[EFS_IOSTAT_PUT].errors,
            (unsigned long long)(r.cls[EFS_IOSTAT_PUT].ops
                                     ? r.cls[EFS_IOSTAT_PUT].us_sum /
                                           r.cls[EFS_IOSTAT_PUT].ops
                                     : 0),
            (unsigned long long)r.cls[EFS_IOSTAT_PUT].p50_us,
            (unsigned long long)r.cls[EFS_IOSTAT_PUT].us_max,
            (unsigned long long)r.cls[EFS_IOSTAT_DISK_WRITE].ops,
            (unsigned long long)r.cls[EFS_IOSTAT_DISK_WRITE].bytes,
            (unsigned long long)r.cls[EFS_IOSTAT_DISK_WRITE].errors,
            (unsigned long long)(r.cls[EFS_IOSTAT_DISK_WRITE].ops
                                     ? r.cls[EFS_IOSTAT_DISK_WRITE].us_sum /
                                           r.cls[EFS_IOSTAT_DISK_WRITE].ops
                                     : 0),
            (unsigned long long)r.cls[EFS_IOSTAT_DISK_WRITE].p50_us,
            (unsigned long long)r.cls[EFS_IOSTAT_DISK_WRITE].us_max);
}
