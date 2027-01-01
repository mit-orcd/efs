"""For a *disposable source archive* only. Run after ../lab/instrument.py.

Server-only storage probe. PUT timing uses a CLOCK_MONOTONIC timeline and
a worker pointer carried with the normal synchronous job. No file I/O,
allocations or additional locks on the PUT path. Bounded arrays, no sampling,
no per-event output in the hot path. Report any loss at clean process exit.
"""
from pathlib import Path

header = r"""#ifndef STORE_PROBE_H
#define STORE_PROBE_H
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/types.h>

/* STORE = SETUP + QUEUE + SERVICE + RETURN.
 * QUEUE = SLOT + WAKE. SERVICE = OPEN + WRITE + FINISH + SYNC + OTHER.
 * SYNC = FILE_SYNC + DIR_SYNC + NOTE. THROTTLE is a subset of NOTE.
 * AUTHORITY and FENCE precede STORE and are never added to its time.
 * Physical barriers run separately; attach them by (root,seq), not time. */
enum {
    P25_STORE, P25_SETUP, P25_QUEUE, P25_SLOT, P25_WAKE, P25_SERVICE,
    P25_OPEN, P25_WRITE, P25_FINISH, P25_SYNC, P25_FILE_SYNC, P25_DIR_SYNC,
    P25_NOTE, P25_THROTTLE, P25_OTHER, P25_RETURN, P25_AUTHORITY, P25_FENCE,
    P25_PATH, P25_GC, P25_FRAG, P25_LOCK, P25_OPEN_CPU, P25_WRITE_CPU, P25_COUNT
};
struct p25_put {
    uint8_t uuid[16];
    uint32_t epoch, bytes;
    uint64_t start, handoff, queued, run, done, write_start, write_end;
    uint64_t ns[P25_COUNT];
    uint64_t seq, physical;
    unsigned root, fallback, bounced, opens, writes, writevs, waits, inline_job;
    unsigned missing, overlap, invalid, ready;
    int rc;
};
struct p25_barrier {
    uint64_t seq, frags, bytes, first, begin, end, syncfs_ns, record_ns, fdatasync_ns;
    uint64_t matched, matched_bytes;
    struct p25_put *first_put;
    unsigned root, ready, shared;
    int rc;
};
extern __thread struct p25_put *p25;
extern __thread struct p25_barrier *p25_async;
struct p25_put *p25_reserve(void);
struct p25_barrier *p25_reserve_barrier(void);
static inline uint64_t p25_time(void)
{
    int saved = errno;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    errno = saved;
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
/* CPU intervals bracket the monotonic timers and include timer overhead. */
static inline uint64_t p25_cpu(void)
{
    int saved = errno;
    struct timespec ts;
    int rc=clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    errno = saved;
    if (rc) { p25->invalid=1; return 0; }
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
#define P25_CPU_START(v) uint64_t v = p25 ? p25_cpu() : 0
#define P25_CPU_END(v,m) do { if (p25) p25->ns[m] += p25_cpu() - (v); } while (0)
#define P25_START(v) uint64_t v = p25 ? p25_time() : 0
#define P25_END(v,m) do { if (p25) p25->ns[m] += p25_time() - (v); } while (0)
static inline void p25_data(uint64_t t, ssize_t n, int vec)
{
    if (!p25) return;
    p25->write_end = p25_time();
    if (!p25->write_start) p25->write_start = t;
    p25->ns[P25_WRITE] += p25->write_end - t;
    p25->writes++;
    p25->writevs += vec;
    if (n > 0) p25->physical += n;
}

#ifdef STORE_PROBE_IMPLEMENTATION
#define P25_MAX 262144u
#define P25_BMAX 16384u
__thread struct p25_put *p25;
__thread struct p25_barrier *p25_async;
static struct p25_put p25_recs[P25_MAX];
static struct p25_barrier p25_bars[P25_BMAX];
static uint64_t p25_used, p25_bus;
struct p25_put *p25_reserve(void)
{
    uint64_t i = __atomic_fetch_add(&p25_used, 1, __ATOMIC_RELAXED);
    return i < P25_MAX ? &p25_recs[i] : NULL;
}
struct p25_barrier *p25_reserve_barrier(void)
{
    uint64_t i = __atomic_fetch_add(&p25_bus, 1, __ATOMIC_RELAXED);
    return i < P25_BMAX ? &p25_bars[i] : NULL;
}
static int p25_cmp_u64(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}
static int p25_session(const struct p25_put *p, const struct p25_put *q)
{
    int s = memcmp(p->uuid, q->uuid, 16);
    if (s) return s;
    return (p->epoch > q->epoch) - (p->epoch < q->epoch);
}
static int p25_order(const void *a, const void *b)
{
    struct p25_put *p = *(struct p25_put * const *)a;
    struct p25_put *q = *(struct p25_put * const *)b;
    int s = p25_session(p,q);
    return s ? s : p25_cmp_u64(&p->start,&q->start);
}
static int p25_border(const void *a, const void *b)
{
    struct p25_barrier *p = *(struct p25_barrier * const *)a;
    struct p25_barrier *q = *(struct p25_barrier * const *)b;
    if (p->root != q->root) return p->root < q->root ? -1 : 1;
    return p25_cmp_u64(&p->seq,&q->seq);
}
static void p25_attribute(struct p25_put *p, struct p25_barrier **b, size_t n)
{
    /* All barriers within one root are serial. An overlap is wall-time
     * intersection with the data syscall span, not proof of causality. */
    if (!p->seq) return;
    struct p25_barrier key = {.root=p->root, .seq=p->seq}, *k = &key;
    struct p25_barrier **found = bsearch(&k, b, n, sizeof(*b), p25_border);
    if (!found) { p->missing = 1; return; }
    struct p25_barrier *bar = *found;
    if (!bar->first_put) bar->first_put = p;
    if (p25_session(bar->first_put,p)) bar->shared = 1;
    bar->matched++;
    bar->matched_bytes += p->physical;
    while (found != b && p->write_start) {
        bar = *--found;
        if (bar->root != p->root || bar->end <= p->write_start) break;
        if (bar->begin < p->write_end) { p->overlap = 1; break; }
    }
}
static void p25_finish(struct p25_put *p)
{
    uint64_t *s = p->ns;
    if (!p->handoff && p->run) {
        p->handoff = p->queued = p->run;
        p->inline_job = 1;
    }
    if (!p->run || p->start > p->handoff || p->handoff > p->queued ||
        p->queued > p->run || p->run > p->done || p->done > p->start + s[P25_STORE]) {
        p->invalid = 1;
        return;
    }
    s[P25_SETUP] = p->handoff - p->start;
    s[P25_SLOT] = p->queued - p->handoff;
    s[P25_WAKE] = p->run - p->queued;
    s[P25_QUEUE] = p->run - p->handoff;
    s[P25_SERVICE] = p->done - p->run;
    s[P25_RETURN] = p->start + s[P25_STORE] - p->done;
    s[P25_SYNC] = s[P25_NOTE] + s[P25_FILE_SYNC] + s[P25_DIR_SYNC];
    uint64_t sub = s[P25_OPEN]+s[P25_WRITE]+s[P25_FINISH]+s[P25_SYNC];
    if (sub > s[P25_SERVICE] || s[P25_THROTTLE] > s[P25_NOTE]) {
        p->invalid = 1;
        return;
    }
    s[P25_OTHER] = s[P25_SERVICE] - sub;
}
static void p25_id(FILE *f, const struct p25_put *p)
{
    if (p) {
        for (unsigned j=0; j<16; j++) fprintf(f,"%02x",p->uuid[j]);
        fprintf(f,"\t%u",p->epoch);
    } else fputs("-\t0",f);
}
static void p25_field(FILE *f, uint64_t v) { fprintf(f,"\t%llu",(unsigned long long)v); }
static const char *const p25_names[P25_COUNT] = {
    "store","setup","queue","slot","wake","service","open","write","finish",
    "sync","file_sync","dir_sync","note","throttle","other","return","authority",
    "fence","path","gc","fragment","quota_lock","open_cpu","write_cpu"
};
static void p25_titles(FILE *f, int full)
{
    fputs("uuid\tepoch\tstart_ns\tend_ns\tputs\terrors\tinvalid\tinline\tfallback\tbounced"
          "\topens\twrites\twritevs\twaits\tasync\tunmatched\tbytes\tphysical"
          "\toverlap_n\toverlap_write_ns\tfallback_queue_ns",f);
    for (size_t j=0;j<P25_COUNT;j++) {
        const char *s = p25_names[j];
        fprintf(f,"\t%s_ns",s);
        if (full) fprintf(f,"\t%s_p50_ns\t%s_p95_ns\t%s_p99_ns\t%s_max_ns",s,s,s,s);
    }
    fputc('\n',f);
}
static void p25_group(FILE *f, struct p25_put **a, size_t n, uint64_t *values)
{
    uint64_t sums[P25_COUNT]={0}, counts[16]={0}, end=0;
    for (size_t i=0;i<n;i++) {
        struct p25_put *p = a[i];
        uint64_t v[] = {p->rc!=0,p->invalid,p->inline_job,p->fallback,p->bounced,p->opens,
            p->writes,p->writevs,p->waits,p->seq!=0,p->missing,p->bytes,p->physical,
            p->overlap,p->overlap?p->ns[P25_WRITE]:0,p->fallback?p->ns[P25_QUEUE]:0};
        for (unsigned j=0;j<sizeof(v)/sizeof(v[0]);j++) counts[j]+=v[j];
        for (size_t j=0;j<P25_COUNT;j++) sums[j]+=p->ns[j];
        if (p->start+p->ns[P25_STORE]>end) end=p->start+p->ns[P25_STORE];
    }
    p25_id(f,a[0]);
    p25_field(f,a[0]->start); p25_field(f,end); p25_field(f,n);
    for (size_t j=0;j<sizeof(counts)/sizeof(counts[0]);j++) p25_field(f,counts[j]);
    for (size_t j=0;j<P25_COUNT;j++) {
        p25_field(f,sums[j]);
        if (!values) continue;
        for (size_t i=0;i<n;i++) values[i]=a[i]->ns[j];
        if (sums[j]) qsort(values,n,sizeof(*values),p25_cmp_u64);
        p25_field(f,values[(n*50-1)/100]); p25_field(f,values[(n*95-1)/100]);
        p25_field(f,values[(n*99-1)/100]); p25_field(f,values[n-1]);
    }
    fputc('\n',f);
}
__attribute__((destructor)) static void p25_output(void)
{
    uint64_t wanted=__atomic_load_n(&p25_used,__ATOMIC_RELAXED);
    uint64_t bwanted=__atomic_load_n(&p25_bus,__ATOMIC_RELAXED);
    if (!wanted) return;
    static struct p25_put *a[P25_MAX];
    static struct p25_barrier *b[P25_BMAX];
    static uint64_t values[P25_MAX];
    size_t n=0, nb=0;
    for (size_t i=0;i<bwanted && i<P25_BMAX;i++)
        if (__atomic_load_n(&p25_bars[i].ready,__ATOMIC_ACQUIRE)) b[nb++]=p25_bars+i;
    qsort(b,nb,sizeof(*b),p25_border);
    for (size_t i=0;i<wanted && i<P25_MAX;i++) {
        struct p25_put *p = p25_recs+i;
        if (!__atomic_load_n(&p->ready,__ATOMIC_ACQUIRE)) continue;
        p25_finish(p);
        p25_attribute(p,b,nb);
        a[n++]=p;
    }
    qsort(a,n,sizeof(*a),p25_order);
    FILE *s=fopen("store-puts.tsv","wx");
    FILE *w=fopen("store-windows.tsv","wx");
    FILE *h=fopen("store-barriers.tsv","wx");
    FILE *c=fopen("store-counts.tsv","wx");
    if (!s || !w || !h || !c) {
        fprintf(stderr,"STORE_PROBE: output open failed\n");
        return;
    }
    p25_titles(s,1); p25_titles(w,0);
    size_t sessions=0;
    for (size_t i=0;i<n;) {
        size_t j=i+1;
        while (j<n && !p25_session(a[j],a[i])) j++;
        p25_group(s,a+i,j-i,values);
        sessions++;
        for (size_t k=i;k<j;) {
            size_t end=k+1;
            while (end<j && a[end]->start/100000000 == a[k]->start/100000000) end++;
            p25_group(w,a+k,end-k,NULL);
            k=end;
        }
        i=j;
    }
    fputs("uuid\tepoch\tshared\troot\tseq\tfrags\tbytes\tmatched\tmatched_bytes"
          "\tfirst_ns\tstart_ns\tend_ns\tsyncfs_ns\tpwrite_ns\tfdatasync_ns\trc\n",h);
    for (size_t i=0;i<nb;i++) {
        struct p25_barrier *r=b[i];
        p25_id(h,r->first_put);
        uint64_t v[]={r->shared,r->root,r->seq,r->frags,r->bytes,r->matched,r->matched_bytes,
                       r->first,r->begin,r->end,r->syncfs_ns,r->record_ns,r->fdatasync_ns};
        for (size_t j=0;j<sizeof(v)/sizeof(v[0]);j++) p25_field(h,v[j]);
        fprintf(h,"\t%d\n",r->rc);
    }
    int error=ferror(s) || ferror(w) || ferror(h);
    error |= fclose(s)!=0;
    error |= fclose(w)!=0;
    error |= fclose(h)!=0;
    fprintf(c,"puts\tdropped\tbarriers\tdropped_barriers\tsessions\tio_error\n"
            "%zu\t%llu\t%zu\t%llu\t%zu\t%d\n",n,(unsigned long long)(wanted-n),
            nb,(unsigned long long)(bwanted-nb),sessions,error);
    if (fclose(c) || error) fprintf(stderr,"STORE_PROBE: output write failed\n");
}
#endif
#endif
"""

def apply():
    here = Path.cwd()
    folder = here / "src/server"
    target = folder / "store_probe.h"
    files = {name:folder / (name + ".c") for name in ("put_upload","writer","store")}
    if (here/".git").exists() or target.exists() or target.is_symlink():
        raise SystemExit("Use a fresh disposable archive after instrument.py")
    if any(not f.is_file() or f.resolve() != f for f in files.values()):
        raise SystemExit("Bad source paths")
    changed = {}
    def edit(old, new, count=1):
        nonlocal src
        if src.count(old) != count:
            raise SystemExit("Expected %d matches for %s, got %d" % (count, old, src.count(old)))
        src = src.replace(old, new)

    src = files["put_upload"].read_text()
    edit('#include "efs/telemetry.h"','#include "efs/telemetry.h"\n#include "store_probe.h"')
    edit('        uint64_t ts=trial_now();','''        p25=p25_reserve();
        if (p25) {
            memcpy(p25->uuid,ticket.id.client_uuid,16);
            p25->epoch=ticket.id.session_epoch;
            p25->bytes=ticket.fragment_len;
            p25->ns[P25_AUTHORITY]=tb-ta;
            p25->ns[P25_FENCE]=ready-tq;
        }
        uint64_t ts=trial_now();''')
    edit('        store_ns=trial_now()-ts;','''        store_ns=trial_now()-ts;
        if (p25) {
            p25->start=ts;
            p25->ns[P25_STORE]=store_ns;
            p25->rc=rc;
            __atomic_store_n(&p25->ready,1,__ATOMIC_RELEASE);
            p25=NULL;
        }''')
    changed["put_upload"]=src

    src = files["writer"].read_text()
    edit('#define EFS_WRITER_QUEUE_CAP 1024','''#define STORE_PROBE_IMPLEMENTATION
#include "store_probe.h"
#define EFS_WRITER_QUEUE_CAP 1024''')
    edit('struct writer_job {','''struct writer_job {
    struct p25_put *sample;''')
    edit('static int run_job(struct writer_job *job)\n{','''static int p25_inner(struct writer_job *job);
static int run_job(struct writer_job *job)
{
    struct p25_put *saved = p25;
    p25=job->sample;
    if (p25) p25->run=p25_time();
    int rc=p25_inner(job);
    if (p25) p25->done=p25_time();
    p25=saved;
    return rc;
}

static int p25_inner(struct writer_job *job)
{''')
    edit('    sl->job = job;', '''    if (p25) p25->queued=p25_time();
    sl->job = job;''')
    edit('        uint64_t lock_start = job->measure', '''        if (p25) p25->fallback=1;
        uint64_t lock_start = job->measure''')
    edit('        rc = slot_handoff(job, nw, &queued);','''        if (p25) p25->handoff=p25_time();
        rc = slot_handoff(job, nw, &queued);''')
    edit('    job->measure = g_stats_enabled;','''    job->sample = p25;
    job->measure = g_stats_enabled;''')
    changed["writer"]=src

    src = files["store"].read_text()
    edit('#include "efs/telemetry.h"','#include "efs/telemetry.h"\n#include "store_probe.h"')
    edit('        ssize_t w = writev(fd, iov, n);','''        P25_CPU_START(p25_cpu_wv);
        P25_START(p25_wv);
        ssize_t w = writev(fd, iov, n);
        p25_data(p25_wv,w,1);
        P25_CPU_END(p25_cpu_wv,P25_WRITE_CPU);''')
    edit('            ssize_t n = write(fd, wbuf + written, alloc - written);','''            P25_CPU_START(p25_cpu_wr);
            P25_START(p25_wr);
            ssize_t n = write(fd, wbuf + written, alloc - written);
            p25_data(p25_wr,n,0);
            P25_CPU_END(p25_cpu_wr,P25_WRITE_CPU);''')
    edit('            K598_COUNT(g_frag_bounced);','''            K598_COUNT(g_frag_bounced);
            if (p25) p25->bounced++;''')
    edit('        int fd = server_frag_open(a->path, flags, 0644);','''        P25_CPU_START(p25_cpu_open);
        P25_START(p25_open);
        int fd = server_frag_open(a->path, flags, 0644);
        P25_END(p25_open,P25_OPEN);
        P25_CPU_END(p25_cpu_open,P25_OPEN_CPU);
        if (p25) p25->opens++;''')
    edit('            fd = server_frag_open(a->path, flags, 0644);','''            P25_CPU_START(p25_cpu_reopen);
            P25_START(p25_reopen);
            fd = server_frag_open(a->path, flags, 0644);
            P25_END(p25_reopen,P25_OPEN);
            P25_CPU_END(p25_cpu_reopen,P25_OPEN_CPU);
            if (p25) p25->opens++;''')

    edit('static int finish_shard_write(int fd, size_t bytes, int sync_write, int osync)\n{','''static int finish_shard_write(int fd, size_t bytes, int sync_write, int osync)
{
    P25_START(p25_finish_start);''')
    edit('    if (rc == 0 && sync_write && (!osync || resized)) {\n        do { rc = fsync(fd); } while (rc < 0 && errno == EINTR);','''    P25_END(p25_finish_start,P25_FINISH);
    if (rc == 0 && sync_write && (!osync || resized)) {
        P25_START(p25_file);
        do { rc = fsync(fd); } while (rc < 0 && errno == EINTR);
        P25_END(p25_file,P25_FILE_SYNC);''')
    edit('    int close_rc = close(fd);\n    if (rc == 0)','''    P25_START(p25_close);
    int close_rc = close(fd);
    P25_END(p25_close,P25_FINISH);
    if (rc == 0)''')
    edit('        return put_sync_note(a->sync_root, bytes);','''        P25_START(p25_note);
        int p25_rc=put_sync_note(a->sync_root, bytes);
        P25_END(p25_note,P25_NOTE);
        return p25_rc;''')
    edit('    return rc == EFS_OK ? sync_fragment_parents(a->s, a->path) : rc;','''    if (rc != EFS_OK) return rc;
    P25_START(p25_dir);
    int p25_rc=sync_fragment_parents(a->s, a->path);
    P25_END(p25_dir,P25_DIR_SYNC);
    return p25_rc;''')
    edit('    r->acked_bytes += bytes;', '''    r->acked_bytes += bytes;
    if (p25) { p25->root=r->index; p25->seq=r->seq; }''')
    edit('''           !r->stop && !(r->error && !r->inflight_frags))
        pthread_cond_wait(&r->cv, &r->mu);''','''           !r->stop && !(r->error && !r->inflight_frags)) {
        P25_START(p25_wait);
        if (p25) p25->waits++;
        pthread_cond_wait(&r->cv, &r->mu);
        P25_END(p25_wait,P25_THROTTLE);
    }''')
    edit('    do { w = pwrite(r->record_fd, rec, sizeof(rec), 0); } while (w < 0 && errno == EINTR);','''    uint64_t p25_t = p25_async ? p25_time() : 0;
    do { w = pwrite(r->record_fd, rec, sizeof(rec), 0); } while (w < 0 && errno == EINTR);
    if (p25_async) p25_async->record_ns+=p25_time()-p25_t;''')
    edit('''    if (!rc && sync)
        do { rc = fdatasync(r->record_fd); } while (rc < 0 && errno == EINTR);''','''    if (!rc && sync) {
        if (p25_async) p25_t=p25_time();
        do { rc = fdatasync(r->record_fd); } while (rc < 0 && errno == EINTR);
        if (p25_async) p25_async->fdatasync_ns+=p25_time()-p25_t;
    }''')
    edit('''    uint64_t t0 = put_sync_now_ns();
    int rc = syncfs(r->fd) == 0 ? EFS_OK : EFS_ERR_IO;''','''    p25_async=p25_reserve_barrier();
    uint64_t t0 = put_sync_now_ns();
    int rc = syncfs(r->fd) == 0 ? EFS_OK : EFS_ERR_IO;
    if (p25_async) p25_async->syncfs_ns=p25_time()-t0;''')
    edit('''    uint64_t t1 = put_sync_now_ns();
    pthread_mutex_lock(&r->mu);
    r->barriers++;''','''    uint64_t t1 = put_sync_now_ns();
    pthread_mutex_lock(&r->mu);
    if (p25_async) {
        p25_async->root=r->index;
        p25_async->seq=target;
        p25_async->frags=r->inflight_frags;
        p25_async->bytes=r->inflight_bytes;
        p25_async->first=r->inflight_first_ns;
        p25_async->begin=t0;
        p25_async->end=t1;
        p25_async->rc=rc;
        __atomic_store_n(&p25_async->ready,1,__ATOMIC_RELEASE);
        p25_async=NULL;
    }
    r->barriers++;''')

    split=src.index('/* path must be the server_fragment_path() result')
    prefix,src=src[:split],src[split:]
    lock='pthread_mutex_lock(&s->lock);'
    edit(lock, '{ P25_START(p25_q); '+lock+' P25_END(p25_q,P25_LOCK); }',4)
    part=src.index('/* Combined fragment+checksum write.')
    prefix,src=prefix+src[:part],src[part:]
    edit('    int prc = server_fragment_path(','    P25_START(p25_path);\n    int prc = server_fragment_path(')
    edit('    if (prc != EFS_OK)','    P25_END(p25_path,P25_PATH);\n    if (prc != EFS_OK)')
    edit('    pthread_rwlock_rdlock(im);','''    P25_START(p25_gc);
    pthread_rwlock_rdlock(im);
    P25_END(p25_gc,P25_GC);''')
    edit('    pthread_mutex_lock(mu);','''    P25_START(p25_frag);
    pthread_mutex_lock(mu);
    P25_END(p25_frag,P25_FRAG);''')
    changed["store"]=prefix+src

    with target.open("x") as f:
        f.write(header)
    for name, text in changed.items():
        files[name].write_text(text)

if __name__=="__main__":
    apply()
