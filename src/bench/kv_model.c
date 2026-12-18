/* One efsd member's use of its metadata store, as src/server/raft_host.c does it: one applier that takes
 * what is committed, one atomic apply scope per entry, the cycle's WAL barrier handed to a worker, a
 * GC thread exporting whole groups, and many reader threads. No Raft, no network. */
#include "kv_model.h"
#include "kv_scale.h"
#include <pthread.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/syscall.h>
#endif

#define BUCKETS 2048
#define CLIENT_FILES 1000000u
enum { R_APPLY, R_SYNC, R_READ, R_OTHER, ROLES };
static const char *const ROLE[] = {"applier", "sync", "reader", "other"};

/* ---- lock waits, by the function that asked (linked with -Wl,--wrap) ------ */

#define SITES 256
static struct site { void *pc; int role; uint64_t ns, n; } sites[SITES * ROLES];
static __thread int role = R_OTHER;
static uint64_t mono_ns(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}

static void waited(void *pc, uint64_t ns)
{
    for (unsigned i = 0, h = (unsigned)(((uintptr_t)pc >> 2) % SITES); i < SITES; i++) {
        struct site *s = &sites[(size_t)role * SITES + (h + i) % SITES];
        void *have = __atomic_load_n(&s->pc, __ATOMIC_RELAXED), *none = NULL;
        if (!have && __atomic_compare_exchange_n(&s->pc, &none, pc, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
            have = pc;
        else if (!have)
            have = none;
        if (have != pc) continue;
        __atomic_fetch_add(&s->ns, ns, __ATOMIC_RELAXED);
        __atomic_fetch_add(&s->n, 1, __ATOMIC_RELAXED);
        return;
    }
}

#define WRAP(fn, type, trylock) \
    int __real_##fn(type *); \
    int __wrap_##fn(type *l); \
    int __wrap_##fn(type *l) \
    { \
        if (trylock(l) == 0) return 0; \
        uint64_t t = mono_ns(); \
        int rc = __real_##fn(l); \
        waited(__builtin_return_address(0), mono_ns() - t); \
        return rc; \
    }
WRAP(pthread_mutex_lock, pthread_mutex_t, pthread_mutex_trylock)
WRAP(pthread_rwlock_rdlock, pthread_rwlock_t, pthread_rwlock_tryrdlock)
WRAP(pthread_rwlock_wrlock, pthread_rwlock_t, pthread_rwlock_trywrlock)

/* ---- shared state ------------------------------------------------------- */

static struct efs_kv *KV;
static const struct model_cfg *C;
static const struct model_files *F;
static const char *PATH;
static int stop;
static uint64_t applied, apply_errors, cycles, room_ns, exports, export_ns;
static double apply_cpu, sync_cpu, read_cpu, export_cpu;

static struct { pthread_mutex_t mu; pthread_cond_t cv; uint64_t prefix, done; int quit; } SY =
    {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0, 0, 0};
static struct { pthread_mutex_t mu; pthread_cond_t cv; struct efs_kv_lsm_view *v; int group, quit; } GC =
    {PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, NULL, 0, 0};

static double thread_cpu(void)
{
    struct timespec t;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static int stopped(void) { return __atomic_load_n(&stop, __ATOMIC_RELAXED); }

/* host_kv_worker: fsync the latest detached prefix; newer ones replace a pending one. */
static void *sync_main(void *arg)
{
    (void)arg;
    role = R_SYNC;
    pthread_mutex_lock(&SY.mu);
    for (;;) {
        while (SY.prefix == SY.done && !SY.quit) pthread_cond_wait(&SY.cv, &SY.mu);
        if (SY.prefix == SY.done) break;
        uint64_t p = SY.prefix;
        pthread_mutex_unlock(&SY.mu);
        OK(efs_kv_lsm_sync_prefix(KV, p));
        pthread_mutex_lock(&SY.mu);
        SY.done = p;
    }
    pthread_mutex_unlock(&SY.mu);
    sync_cpu = thread_cpu();
    return NULL;
}

static pthread_t sync_thread;
static uint64_t applied_index;
static const uint8_t CURSOR[7] = {0xff, 0xff, 'r', 'a', 'f', 't', 0};

void efsd_start(struct efs_kv *kv)
{
    KV = kv;
    SY.quit = 0;
    SY.prefix = SY.done = 0;
    if (pthread_create(&sync_thread, NULL, sync_main, NULL)) { perror("pthread_create"); exit(1); }
}

uint64_t efsd_room(struct efs_kv *kv, const int *stop_flag)
{
    int rc = efs_kv_lsm_apply_room(kv, 0);
    if (rc == EFS_OK) return 0;
    uint64_t t = mono_ns();
    while (rc == EFS_ERR_BUSY && !(stop_flag && __atomic_load_n(stop_flag, __ATOMIC_RELAXED))) {
        usleep(1000);
        rc = efs_kv_lsm_apply_room(kv, 0);
    }
    if (rc != EFS_ERR_BUSY) OK(rc);
    return mono_ns() - t;
}

void efsd_begin(struct efs_kv *kv) { OK(efs_kv_lsm_apply_begin(kv)); }

void efsd_end(struct efs_kv *kv, int ok)
{
    uint8_t value[16] = {0};
    efs_store_be64(value, ++applied_index);
    efs_store_be64(value + 8, ~applied_index);
    struct efs_kv_item cursor = {EFS_KV_PUT, CURSOR, sizeof(CURSOR), value, sizeof(value)};
    OK(efs_kv_lsm_apply_end(kv, ok ? &cursor : NULL));
}

/* host_kv_dispatch: the cycle's hold goes to the worker; a refusal releases it here. */
void efsd_cycle(struct efs_kv *kv)
{
    uint64_t prefix = 0;
    if (efs_kv_lsm_sync_detach(kv, &prefix) != EFS_OK) {
        OK(efs_kv_lsm_sync_release(kv));
        return;
    }
    pthread_mutex_lock(&SY.mu);
    if (prefix > SY.prefix) SY.prefix = prefix;
    pthread_cond_signal(&SY.cv);
    pthread_mutex_unlock(&SY.mu);
}

void efsd_stop(struct efs_kv *kv)
{
    pthread_mutex_lock(&SY.mu);
    SY.quit = 1;
    pthread_cond_signal(&SY.cv);
    pthread_mutex_unlock(&SY.mu);
    pthread_join(sync_thread, NULL);
    int rc = efs_kv_del(kv, CURSOR, sizeof(CURSOR));
    if (rc != EFS_ERR_NOT_FOUND) OK(rc); /* --apply-rate 0 never wrote it */
}

/* host_snap_export_pass: one pinned view of one group, written out whole. */
static void *gc_main(void *arg)
{
    (void)arg;
    char out[2100];
    pthread_mutex_lock(&GC.mu);
    for (;;) {
        struct efs_kv_lsm_view *v = GC.v;
        if (!v && (C->export_every != 1 || GC.quit)) {
            if (GC.quit) break;
            pthread_cond_wait(&GC.cv, &GC.mu);
            continue;
        }
        int group = GC.group;
        pthread_mutex_unlock(&GC.mu);
        uint64_t t = mono_ns();
        if (!v) { /* back to back: pin here */
            int prc = efs_kv_lsm_view_pin(KV, &v);
            if (prc == EFS_ERR_BUSY) { /* the last memtable is still being written (as host_maybe_snapshot): pin on the next turn, no sleep */
                v = NULL;
                pthread_mutex_lock(&GC.mu);
                continue;
            }
            OK(prc);
            group = (int)(exports % 2) * 2;
        }
        snprintf(out, sizeof(out), "%s.model.g%d", PATH, group);
        OK(efs_kv_lsm_view_export(v, (uint8_t)group, out));
        efs_kv_lsm_view_unpin(v);
        unlink(out);
        export_ns += mono_ns() - t;
        exports++;
        pthread_mutex_lock(&GC.mu);
        GC.v = NULL;
    }
    pthread_mutex_unlock(&GC.mu);
    export_cpu = thread_cpu();
    return NULL;
}

/* ---- the applier -------------------------------------------------------- */

static uint64_t *client_dir; /* interleaved: the directory each client fills */
/* K369: how long one call on the applier keeps the pump. apply = apply_begin..apply_end, pin = the snapshot
 * prepare (flush_nowait and view_pin), room = apply_room's first answer; busy = entries it deferred. */
static long applier_tid;
static uint64_t apply_hist[BUCKETS], apply_calls, apply_max_ns, room_max_ns, room_busy, pin_max_ns, pins, mt_max;

static uint64_t pick_dir(uint64_t k)
{
    if (C->order == 0) return F->ino[F->nbig + mix64(C->seed + k) % (F->ndirs - F->nbig)];
    if (C->order == 1) return client_dir[0];
    return client_dir[k % C->order];
}

static void *apply_main(void *arg)
{
#ifdef __linux__
    applier_tid = (long)syscall(SYS_gettid); /* applier.sh traces this thread */
#endif
    (void)arg;
    role = R_APPLY;
    uint64_t t0 = mono_ns(), k = 0, last_export = 0;
    while (!stopped()) {
        uint64_t due = C->batch;
        if (C->rate >= 0) { /* what a client load of this rate has committed by now */
            double should = C->rate * (double)(mono_ns() - t0) / 1e9;
            due = should > (double)k ? (uint64_t)(should - (double)k) : 0;
            if (due > C->batch) due = C->batch;
        }
        if (!due) { usleep(100); continue; }
        OK(efs_kv_lsm_sync_hold(KV));
        for (uint64_t i = 0; i < due && !stopped(); i++, k++) {
            uint64_t hold_t = mono_ns(), waited_ns = efsd_room(KV, &stop);
            room_ns += waited_ns;
            if (waited_ns) room_busy++;
            else if (mono_ns() - hold_t > room_max_ns) room_max_ns = mono_ns() - hold_t;
            if (stopped()) break;
            char name[24];
            uint64_t dir = pick_dir(k), ino;
            struct efs_meta_attrs at = {0, 0, T0 + C->seed + k};
            /* above the mkdirs' numbers, and below the next run's (its seed is 2^30 higher) */
            struct efs_opid_req q = opid_of(C->seed + 65536 + k + 1);
            snprintf(name, sizeof(name), "n%x-%" PRIu64, (unsigned)(C->seed >> 30), k);
            hold_t = mono_ns();
            efsd_begin(KV);
            int rc = efs_meta_apply_create_file_log_op(KV, &at, dir, S_IFREG | 0644, name, 0, -1, &q, &ino);
            if (rc != EFS_OK && !apply_errors++)
                fprintf(stderr, "FAIL model create rc=%d k=%" PRIu64 " dir=%" PRIu64 "\n", rc, k, dir);
            efsd_end(KV, rc == EFS_OK);
            uint64_t ns = mono_ns() - hold_t;
            double us = (double)ns / 1e3;
            int bk = us > 1 ? (int)(log(us) / log(1.01)) : 0;
            apply_hist[bk < BUCKETS ? bk : BUCKETS - 1]++;
            apply_calls++;
            if (ns > apply_max_ns) apply_max_ns = ns;
        }
        efsd_cycle(KV);
        if (!(cycles & 255)) {
            struct efs_kv_lsm_stats st;
            if (efs_kv_lsm_stats(KV, &st) == EFS_OK) {
                if (st.mt_bytes > mt_max) mt_max = st.mt_bytes;
                static uint64_t next_ns;
                if (mono_ns() >= next_ns) { /* is the flush slow, or skipped with L0 at its cap? */
                    next_ns = mono_ns() + 5000000000ull;
                    printf("MTS t=%.0f applied=%" PRIu64 " mt_bytes=%" PRIu64 " l0_bytes=%" PRIu64 " l0_cap=%" PRIu64
                           " n_l0=%u flushes=%" PRIu64 " compactions=%" PRIu64 "\n", mono_ns() / 1e9, k,
                           st.mt_bytes, st.l0_bytes, st.l0_cap, st.n_l0, st.flushes, st.compactions);
                }
            }
        }
        cycles++;
        __atomic_store_n(&applied, k, __ATOMIC_RELAXED);
        /* host_maybe_snapshot: the pump flushes and pins, the GC thread writes. */
        if (C->export_every > 1 && k - last_export >= C->export_every) {
            pthread_mutex_lock(&GC.mu);
            if (!GC.v) {
                static int group;
                uint64_t pin_t = mono_ns();
                /* host_maybe_snapshot: BUSY from either call retries on a later cycle. */
                int prc = efs_kv_lsm_flush_nowait(KV);
                if (prc == EFS_OK) prc = efs_kv_lsm_view_pin(KV, &GC.v);
                if (mono_ns() - pin_t > pin_max_ns) pin_max_ns = mono_ns() - pin_t;
                if (prc == EFS_OK) {
                    pins++;
                    GC.group = group ^= 2;
                    last_export = k;
                    pthread_cond_signal(&GC.cv);
                } else if (prc != EFS_ERR_BUSY) OK(prc);
            }
            pthread_mutex_unlock(&GC.mu);
        }
    }
    apply_cpu = thread_cpu();
    return NULL;
}

/* ---- readers ------------------------------------------------------------ */

enum { OP_LOOKUP, OP_GETATTR, OP_READDIR, OP_MISS, OPS };
static const char *const OPN[] = {"lookup", "getattr", "readdir", "miss"};
struct reader { pthread_t th; uint32_t id; uint64_t n[OPS], errors, hist[OPS][BUCKETS]; double cpu; };

static int no_txn(void *ctx, const struct efs_txid *t, uint32_t shard, int *decision)
{
    (void)ctx; (void)t; (void)shard; (void)decision;
    return EFS_ERR_NOT_FOUND;
}

static void timed(struct reader *r, int op, uint64_t t0, int rc)
{
    double us = (double)(mono_ns() - t0) / 1e3;
    int b = us > 1 ? (int)(log(us) / log(1.01)) : 0;
    r->hist[op][b < BUCKETS ? b : BUCKETS - 1]++;
    r->n[op]++;
    if (rc != EFS_OK && !r->errors++) fprintf(stderr, "FAIL model %s rc=%d\n", OPN[op], rc);
}

static void *read_main(void *arg)
{
    struct reader *r = arg;
    role = R_READ;
    struct efs_meta_dir_ent *ents = xmalloc(256 * sizeof(*ents));
    for (uint64_t i = 0; !stopped(); i++) {
        uint64_t x = mix64(((uint64_t)r->id << 40) + C->seed + i), g = x % F->entries;
        if (F->gone[g / 8] & (1u << (g % 8))) continue;
        uint32_t lo = 0, hi = F->ndirs;
        while (hi - lo > 1) {
            uint32_t mid = lo + (hi - lo) / 2;
            if (F->base[mid] <= g) lo = mid; else hi = mid;
        }
        if (i % 64 == 63 && lo >= F->nbig) { /* ls of one directory */
            struct efs_meta_dir_cursor cur;
            memset(&cur, 0, sizeof(cur));
            uint64_t t = mono_ns();
            int rc = EFS_OK;
            while (rc == EFS_OK && !cur.done) {
                uint32_t n = 0, remaining = UINT32_MAX;
                rc = efs_meta_apply_readdir_tx_bounded(KV, F->ino[lo], &cur, ents, 256, &n, &remaining,
                                                       no_txn, NULL);
            }
            timed(r, OP_READDIR, t, rc);
            continue;
        }
        char name[24];
        file_name(g, name);
        struct efs_meta_dentry de = {0};
        uint64_t t = mono_ns();
        if (i % 4 == 1) { /* a name that is not there, as a create looks it up */
            size_t len = strlen(name);
            memcpy(name + len, "-", 2);
            int gone = efs_meta_apply_lookup_tx(KV, F->ino[lo], name, no_txn, NULL, &de);
            timed(r, OP_MISS, t, gone == EFS_ERR_NOT_FOUND ? EFS_OK : EFS_ERR_EXIST);
            continue;
        }
        int rc = efs_meta_apply_lookup_tx(KV, F->ino[lo], name, no_txn, NULL, &de);
        timed(r, OP_LOOKUP, t, rc);
        if (rc != EFS_OK) continue;
        struct efs_meta_stat st;
        uint64_t rev = 0, epoch = 0;
        t = mono_ns();
        rc = efs_meta_apply_getattr_cached(KV, de.ino, efs_kv_lsm_ino_revision, no_txn, NULL, &st, &rev, &epoch);
        timed(r, OP_GETATTR, t, rc);
    }
    free(ents);
    r->cpu = thread_cpu();
    return NULL;
}

/* ---- the run ------------------------------------------------------------ */

static double pct(const uint64_t *h, uint64_t total, double p)
{
    uint64_t want = (uint64_t)((double)total * p), seen = 0;
    for (int i = 0; i < BUCKETS; i++)
        if ((seen += h[i]) > want) return pow(1.01, i + 0.5);
    return 0;
}

static double process_cpu(void)
{
    struct timespec t;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static void print_locks(double secs)
{
    for (int k = 0; k < 8; k++) {
        struct site *top = NULL;
        for (int i = 0; i < SITES * ROLES; i++)
            if (sites[i].ns && (!top || sites[i].ns > top->ns)) top = &sites[i];
        if (!top || (double)top->ns < secs * 1e7) break; /* under 1 % of one thread */
        char cmd[2200], fn[256] = "?";
        ssize_t n = readlink("/proc/self/exe", cmd + 1100, 1000);
        if (n > 0) {
            cmd[1100 + n] = 0;
            snprintf(cmd, 1100, "addr2line -f -s -e '%s' %p", cmd + 1100, (char *)top->pc - 1);
            FILE *p = popen(cmd, "r");
            if (p && fgets(fn, sizeof(fn), p)) fn[strcspn(fn, "\n")] = 0;
            if (p) pclose(p);
        }
        printf("LOCK role=%s at=%s wait_s=%.2f waits=%" PRIu64 "\n", ROLE[top - sites >= 0 ? (top - sites) / SITES : 0],
               fn, (double)top->ns / 1e9, top->n);
        top->ns = 0;
    }
}

void model_run(struct efs_kv *kv, const char *path, const struct model_cfg *c, const struct model_files *f)
{
    KV = kv, C = c, F = f, PATH = path;
    stop = 0;
    applied = apply_errors = cycles = room_ns = exports = export_ns = 0;
    apply_calls = apply_max_ns = room_max_ns = room_busy = pin_max_ns = pins = mt_max = 0;
    memset(apply_hist, 0, sizeof(apply_hist));
    apply_cpu = sync_cpu = read_cpu = export_cpu = 0;
    GC.quit = 0;

    /* The clients' directories, made before the clock starts. */
    uint32_t nclients = c->order ? c->order : 1;
    client_dir = xmalloc(nclients * 8ull);
    for (uint32_t i = 0; c->rate != 0 && i < nclients; i++) {
        char name[32];
        efs_ino_t ino = 0;
        struct efs_meta_attrs at = {0, 0, T0 + c->seed};
        struct efs_opid_req q = opid_of(c->seed + i + 1);
        snprintf(name, sizeof(name), "c%x-%u", (unsigned)(c->seed >> 30), i);
        OK(efs_meta_apply_mkdir_log_op(kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, name, 0, -1, &q, &ino));
        if (!ino) { printf("FAIL model mkdir gave no inode (request number already used?)\n"); exit(1); }
        client_dir[i] = ino;
    }
    memset(sites, 0, sizeof(sites));

    pthread_t at, gt;
    struct reader *r = calloc((size_t)c->readers + 1, sizeof(*r));
    if (!r) { perror("calloc"); exit(1); }
    double cpu0 = process_cpu(), t0 = now_s();
    efsd_start(kv);
    pthread_create(&gt, NULL, gc_main, NULL);
    if (c->rate != 0) pthread_create(&at, NULL, apply_main, NULL);
    for (int i = 0; i < c->readers; i++) {
        r[i].id = (uint32_t)i;
        if (pthread_create(&r[i].th, NULL, read_main, &r[i])) { perror("pthread_create"); exit(1); }
    }
    usleep((useconds_t)(c->seconds * 1e6));
    __atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
    for (int i = 0; i < c->readers; i++) pthread_join(r[i].th, NULL);
    if (c->rate != 0) pthread_join(at, NULL);
    double secs = now_s() - t0;
    efsd_stop(kv);
    pthread_mutex_lock(&GC.mu); GC.quit = 1; pthread_cond_signal(&GC.cv); pthread_mutex_unlock(&GC.mu);
    pthread_join(gt, NULL);
    double cpu = process_cpu() - cpu0;

    static uint64_t h[OPS][BUCKETS];
    uint64_t n[OPS] = {0}, errors = 0;
    memset(h, 0, sizeof(h));
    for (int i = 0; i < c->readers; i++) {
        errors += r[i].errors;
        read_cpu += r[i].cpu;
        for (int op = 0; op < OPS; op++) {
            n[op] += r[i].n[op];
            for (int b = 0; b < BUCKETS; b++) h[op][b] += r[i].hist[op][b];
        }
    }
    free(r);
    printf("MODEL efsd readers=%d offered=%.0f applied_per_s=%.0f mean_batch=%.1f order=%u s=%.1f room_wait_s=%.2f "
           "exports=%" PRIu64 " export_s=%.1f errors=%" PRIu64 "\n",
           c->readers, c->rate, (double)applied / secs, cycles ? (double)applied / cycles : 0, c->order, secs,
           room_ns / 1e9, exports, export_ns / 1e9, errors + apply_errors);
    for (int op = 0; op < OPS; op++)
        if (n[op])
            printf("MREAD op=%s rate=%.0f p50_us=%.1f p99_us=%.1f p999_us=%.1f\n", OPN[op], (double)n[op] / secs,
                   pct(h[op], n[op], 0.5), pct(h[op], n[op], 0.99), pct(h[op], n[op], 0.999));
    if (apply_calls)
        printf("MHOLD applies=%" PRIu64 " apply_p999_us=%.1f apply_max_ms=%.1f room_max_ms=%.1f busy=%" PRIu64
               " pins=%" PRIu64 " pin_max_ms=%.1f mt_max_bytes=%" PRIu64 " applier_tid=%ld\n",
               apply_calls, pct(apply_hist, apply_calls, 0.999), apply_max_ns / 1e6, room_max_ns / 1e6, room_busy,
               pins, pin_max_ns / 1e6, mt_max, applier_tid);
    printf("MCPU cores applier=%.2f sync=%.2f readers=%.2f export=%.2f rest_flush_compaction=%.2f\n",
           apply_cpu / secs, sync_cpu / secs, read_cpu / secs, export_cpu / secs,
           (cpu - apply_cpu - sync_cpu - read_cpu - export_cpu) / secs);
    print_locks(secs);
    free(client_dir);
    fflush(stdout);
    if (errors + apply_errors) exit(1);
}
