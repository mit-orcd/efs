#include "efs/condclock.h"
#include "efs/metrics.h"
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* Writers own plain local counters. Only publication (once per64 completions)
 * touches shared memory: relaxed atomic stores, no global RMW or writer lock.
 * Registry lock is ONLY registration, exit and collection. Published fields are
 * individually atomic (no undefined seqlock data race); snapshots are approximate
 * during publication. Final thread-exit totals are exact. Fixed memory below1MiB. */
struct __attribute__((aligned(64))) slot {
    struct efs_metric_value local[EM_N], published[EM_N];
    uint64_t seen[EM_N];
    unsigned pending, dirty;
    int used;
};
static struct slot slots[EFS_METRIC_THREADS];
static struct efs_metric_value retired[EM_N];
static pthread_mutex_t registry = PTHREAD_MUTEX_INITIALIZER;
static pthread_key_t key;
static int key_ready;
static unsigned mode;
static uint64_t process_start_us;
static uint64_t unavailable;
static __thread struct slot *mine;
static __thread int refused;
static pthread_t reporter;
static int reporting, stopping, output_fd = -1;
static pthread_mutex_t report_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t report_cv;

/* K408: initialize before the first signal as well as the first wait. */
__attribute__((constructor)) static void report_clock(void)
{
    if (efs_cond_init(&report_cv))
        abort();
}
static uint64_t now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
static void merge(struct efs_metric_value *a, const struct efs_metric_value *b)
{
    a->calls += b->calls; a->samples += b->samples; a->us += b->us;
    if (b->max_us > a->max_us) a->max_us = b->max_us;
    for (unsigned j=0;j<EFS_METRIC_BUCKETS;j++) a->bucket[j] += b->bucket[j];
}
static void release(void *ptr)
{
    struct slot *s = ptr;
    pthread_mutex_lock(&registry);
    for (unsigned i=0;i<EM_N;i++) merge(&retired[i], &s->local[i]);
    memset(s, 0, sizeof(*s));
    pthread_mutex_unlock(&registry);
    mine = NULL;
}
static struct slot *get_slot(void)
{
    if (mine || refused) return mine;
    int saved = errno;
    pthread_mutex_lock(&registry);
    for (unsigned i=0;i<EFS_METRIC_THREADS;i++) if (!slots[i].used) {
        if (pthread_setspecific(key, &slots[i]) == 0) {
            mine = &slots[i]; mine->used = 1;
        }
        break;
    }
    if (!mine) { refused = 1; unavailable++; }
    pthread_mutex_unlock(&registry);
    errno = saved;
    return mine;
}
void efs_metrics_flush_thread(void)
{
    if (!mine) return;
    for (unsigned i=0;i<EM_N;i++) {
        if (!(mine->dirty & (1u << i))) continue;
        struct efs_metric_value *p=&mine->published[i], *v=&mine->local[i];
#define PUB(f) __atomic_store_n(&p->f, v->f, __ATOMIC_RELAXED)
        PUB(calls); PUB(samples); PUB(us); PUB(max_us);
        for (unsigned j=0;j<EFS_METRIC_BUCKETS;j++) PUB(bucket[j]);
#undef PUB
    }
    mine->pending = 0; mine->dirty = 0;
}
struct efs_metric_scope efs_metric_begin(enum efs_metric id)
{
    struct efs_metric_scope s = {(unsigned)id,0,0};
    /* Startup mode is immutable while workers run. Disabled path performs no
     * clock, allocation, registration, locking or atomic operation. */
    if (!mode || (unsigned)id >= EM_N) return s;
    struct slot *t = get_slot();
    if (!t) return s;
    int saved = errno;
    s.enabled = 1;
    uint64_t n = t->seen[id]++;
    if (mode == 3 || (mode == 2 && n % 64 == 0)) s.start = now_us();
    errno = saved;
    return s;
}
void efs_metric_end(struct efs_metric_scope *s)
{
    if (!s->enabled) return;
    int saved = errno;
    struct efs_metric_value *v=&mine->local[s->id];
    v->calls++; mine->dirty |= 1u << s->id;
    if (s->start) {
        uint64_t us=now_us()-s->start, n=us;
        unsigned bucket=0;
        while (n && bucket < EFS_METRIC_BUCKETS-1) { n >>= 1; bucket++; }
        v->samples++; v->us += us;
        if (us > v->max_us) v->max_us = us;
        v->bucket[bucket]++;
    }
    if (++mine->pending == EFS_METRIC_BATCH) efs_metrics_flush_thread();
    s->enabled=0;
    errno=saved;
}
void efs_metrics_snapshot(struct efs_metric_snapshot *out)
{
    memset(out,0,sizeof(*out));
    pthread_mutex_lock(&registry);
    out->mode=mode; out->unavailable_threads=unavailable;
    memcpy(out->value,retired,sizeof(retired));
    for (unsigned t=0;t<EFS_METRIC_THREADS;t++) if (slots[t].used) {
        out->active_threads++;
        for (unsigned i=0;i<EM_N;i++) {
            struct efs_metric_value v, *p=&slots[t].published[i];
#define GET(f) v.f=__atomic_load_n(&p->f,__ATOMIC_RELAXED)
            GET(calls); GET(samples); GET(us); GET(max_us);
            for (unsigned j=0;j<EFS_METRIC_BUCKETS;j++) GET(bucket[j]);
#undef GET
            merge(&out->value[i],&v);
        }
    }
    pthread_mutex_unlock(&registry);
}
void efs_metrics_render(FILE *out)
{
    static const char *names[EM_N]={"client.read","client.write","client.flush",
        "client.metadata_rpc","client.rpc_pool","client.rpc_send","client.rpc_reply_wait",
        "server.writer_submit","server.writer_run","raft.log_sync","server.apply","fuse.read","fuse.write","fuse.fsync","server.propose","server.verdict_wait"};
    struct efs_metric_snapshot s;
    efs_metrics_snapshot(&s);
    fprintf(out,"{\"schema\":1,\"pid\":%ld,\"process_start_us\":%llu,\"monotonic_us\":%llu,\"mode\":%u,"
        "\"sample_every\":%u,\"pending_per_thread_max\":63,\"active_threads\":%u,"
        "\"unavailable_threads\":%llu,\"stages\":[",(long)getpid(),
        (unsigned long long)process_start_us,(unsigned long long)now_us(),s.mode,s.mode==2?64:1,s.active_threads,
        (unsigned long long)s.unavailable_threads);
    for (unsigned i=0;i<EM_N;i++) {
        struct efs_metric_value *v=&s.value[i];
        fprintf(out,"%s{\"name\":\"%s\",\"calls\":%llu,\"samples\":%llu,"
            "\"sampled_us\":%llu,\"max_sampled_us\":%llu,\"log2_us\":[",i?",":"",names[i],
            (unsigned long long)v->calls,(unsigned long long)v->samples,
            (unsigned long long)v->us,(unsigned long long)v->max_us);
        for (unsigned j=0;j<EFS_METRIC_BUCKETS;j++)
            fprintf(out,"%s%llu",j?",":"",(unsigned long long)v->bucket[j]);
        fputs("]}",out);
    }
    fputs("]}\n",out);
}
static void *report_main(void *unused)
{
    (void)unused;
    pthread_mutex_lock(&report_mu);
    while (!stopping) {
        struct timespec t;
        efs_cond_deadline_us(&t, 1000000);
        pthread_cond_timedwait(&report_cv,&report_mu,&t);
        pthread_mutex_unlock(&report_mu);
        /* Formatting and sink I/O are never performed on application workers.
         * One fixed-size snapshot, no unbounded log growth. Readers retry a
         * partially rewritten JSON document; this file is not durable evidence. */
        char buf[16384];
        FILE *f=fmemopen(buf,sizeof(buf),"w");
        if (f) {
            efs_metrics_render(f); fflush(f); long n=ftell(f);
            int bad=ferror(f); fclose(f);
            if (!bad && n>0 && (size_t)n<sizeof(buf)) {
                ssize_t written=pwrite(output_fd,buf,(size_t)n,0);
                /* Sink failures are best effort: retry on the next report,
                 * just as for a failed or short pwrite. */
                if (written!=n || ftruncate(output_fd,n)<0) goto report_done;
            }
        }
report_done:
        pthread_mutex_lock(&report_mu);
    }
    pthread_mutex_unlock(&report_mu);
    return NULL;
}
int efs_metrics_start(void)
{
    if (key_ready) return -1; /* start once, before worker creation */
    const char *e=getenv("EFS_METRICS"), *path=getenv("EFS_METRICS_PATH");
    const char *io=getenv("EFS_IO_STATS");
    if (io && strcmp(io,"off") && strcmp(io,"counters") && strcmp(io,"full")) return -1;
    unsigned selected=0;
    if (!e || !strcmp(e,"off")) selected=0;
    else if (!strcmp(e,"counters")) selected=1;
    else if (!strcmp(e,"sampled")) selected=2;
    else if (!strcmp(e,"full")) selected=3;
    else return -1;
    if (!selected) return 0;
    if (path && *path) {
        output_fd=open(path,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC,0600);
        if (output_fd<0) return -1;
    }
    if (pthread_key_create(&key,release)) { if(output_fd>=0) close(output_fd); return -1; }
    key_ready=1; mode=selected; process_start_us=now_us();
    if (output_fd>=0) {
        if (pthread_create(&reporter,NULL,report_main,NULL)) {
            mode=0; close(output_fd); output_fd=-1; return -1;
        }
        reporting=1;
    }
    return 0;
}
void efs_metrics_stop(void)
{
    /* Caller must have joined application workers first. */
    efs_metrics_flush_thread();
    if (reporting) {
        pthread_mutex_lock(&report_mu); stopping=1;
        pthread_cond_signal(&report_cv); pthread_mutex_unlock(&report_mu);
        pthread_join(reporter,NULL); reporting=0;
        close(output_fd); output_fd=-1;
    }
}
