/* efs-kv-bench: the metadata KV store under EFS-shaped work, one process, no daemon, Raft or socket.
 * See usage[] below. An entry is a file as EFS creates it (dentry and inode rows, lane and allocator
 * rows) through the meta_apply functions; --raw uses plain put/get/del of synthetic keys instead. */
#include "kv_model.h"
#include "kv_scale.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

#define HOLD 256          /* mkdirs per fsync */
#define BUCKETS 2048      /* latency histogram: bucket i holds [1.01^i, 1.01^(i+1)) microseconds */
#define RAW_VALUE 128

static const char usage[] =
    "usage: efs-kv-bench --path DIR [options] PHASE...\n"
    "phases, run in the order given (N takes K, M or B):\n"
    "  --add-entries N            create N more files\n"
    "  --read-random-entries N    lookup and getattr of N random files\n"
    "  --edit-random-entries N    lookup and chmod of N random files\n"
    "  --delete-random-entries N  unlink N random files (a pick already deleted counts as a miss)\n"
    "  --ops LIST                 EFS-shaped operations (lookup,getattr,create,unlink,mkdir,rename,\n"
    "                             readdir_small,readdir_big,pub_new,pub_append,chunkmap,setattr,\n"
    "                             truncate,...), on a store built by one --add-entries\n"
    "  --export PREFIX            snapshot export of both groups to PREFIX.g0 and PREFIX.g2\n"
    "  --model efsd               the store as one member uses it, for --seconds: one applier (creates),\n"
    "                             its WAL fsync worker, the export thread and --readers reader threads\n"
    "  --adopt FILES --big-dirs N take over a store built by the old loader with those figures\n"
    "model options: --readers N (16), --seconds S (30), --apply-rate max|0|CREATES_PER_S (max),\n"
    "  --export-every N (5M creates; 0 none; 1 back to back)\n"
    "options (apply to the phases after them):\n"
    "  --threads N    default 1: one writer applying as an efsd member does (per entry apply_room,\n"
    "                 apply_begin, apply, apply_end; a batch per WAL fsync, done by a second thread).\n"
    "                 N > 1 is N writers through the store's own locks, each operation durable on\n"
    "                 return; efsd has no such mode. Apply-path writers split the directories by shard;\n"
    "                 the directories themselves and the 1,000,000-file ones are filled by one thread.\n"
    "  --apply-batch N  entries per batch (default 32)\n"
    "  --order load|random|interleaved=M  where --add-entries creates: new directories one after\n"
    "                 another (default); random existing ones; M new ones in turn, as M clients would.\n"
    "                 Files added in the last two orders are not picked by later phases. --model: the\n"
    "                 same, default interleaved=256, and load is one directory\n"
    "  --mode real|bulk  how --add-entries fills an empty --path: the apply functions (default) or\n"
    "                 sorted segments written directly (same rows)\n"
    "  --big-dirs N   directories of exactly 1,000,000 files wanted in all (default 0)\n"
    "  --raw          put/get/put/del of 128 B values on synthetic keys, no apply code\n"
    "  --nosync       no WAL fsync (control arm)\n"
    "  --settle S     after a writing phase, wait until merges are quiet for S seconds (3)\n"
    "  --seed N       pick the same random entries (and request numbers) again; default: the time\n"
    "  --profile[=S]  perf record S seconds (default 30) from the middle of each phase\n";

/* ---- what exists ------------------------------------------------------- */

/* <path>.state: the directories and the deleted entries, so later runs add, read and delete. */
static struct {
    uint64_t entries, raw;   /* files ever created; raw keys ever put */
    uint32_t ndirs, nbig;
    uint64_t *base, *ino;    /* dir i holds entries base[i] .. base[i+1]-1; base[ndirs] == entries */
    uint8_t *gone;           /* one bit per entry */
    uint64_t batches;        /* --add-entries runs that created entries */
} S;

static const char *path;
static int threads = 1, nosync, raw, bulk, profile_s, settle_s = 3;
static uint32_t big_dirs;
static uint64_t seed;
static struct model_cfg MC = {16, 30, -1, 32, 256, 5000000, 0};
static uint32_t add_order = 1; /* --add-entries: 1 the plan's directories in turn, 0 random existing, M clients */

static uint64_t run_base(void) { return (seed ? seed++ : (uint64_t)time(NULL)) << 30; }

static void state_path(char *out, size_t n) { snprintf(out, n, "%s.state", path); }

static void state_load(void)
{
    char p[2048];
    state_path(p, sizeof(p));
    FILE *f = fopen(p, "r");
    if (!f) return;
    uint64_t h[5];
    if (fread(h, 8, 5, f) != 5) goto bad;
    S.entries = h[0], S.raw = h[1], S.ndirs = (uint32_t)h[2], S.nbig = (uint32_t)h[3], S.batches = h[4];
    S.base = xmalloc((S.ndirs + 1ull) * 8);
    S.ino = xmalloc(S.ndirs * 8ull);
    S.gone = xmalloc(S.entries / 8 + 1);
    if (fread(S.base, 8, S.ndirs + 1ull, f) != S.ndirs + 1ull || fread(S.ino, 8, S.ndirs, f) != S.ndirs ||
        fread(S.gone, 1, S.entries / 8 + 1, f) != S.entries / 8 + 1) goto bad;
    fclose(f);
    return;
bad:
    fprintf(stderr, "FAIL %s is truncated\n", p);
    exit(1);
}

static void state_save(void)
{
    char p[2048], tmp[2100];
    state_path(p, sizeof(p));
    snprintf(tmp, sizeof(tmp), "%s.tmp", p);
    FILE *f = fopen(tmp, "w");
    uint64_t h[5] = {S.entries, S.raw, S.ndirs, S.nbig, S.batches}, zero = 0;
    if (!f || fwrite(h, 8, 5, f) != 5 || fwrite(S.base ? S.base : &zero, 8, S.ndirs + 1ull, f) != S.ndirs + 1ull ||
        fwrite(S.ino, 8, S.ndirs, f) != S.ndirs ||
        (S.gone && fwrite(S.gone, 1, S.entries / 8 + 1, f) != S.entries / 8 + 1) ||
        (!S.gone && fwrite(&zero, 1, 1, f) != 1) || fclose(f) || rename(tmp, p)) {
        perror(p);
        exit(1);
    }
}

static uint32_t dir_of(uint64_t g)
{
    uint32_t lo = 0, hi = S.ndirs;
    while (hi - lo > 1) {
        uint32_t mid = lo + (hi - lo) / 2;
        if (S.base[mid] <= g) lo = mid; else hi = mid;
    }
    return lo;
}

/* The shard that holds entry g's dentry: what one writer must own alone. */
static uint32_t entry_shard(uint32_t d, uint64_t g)
{
    char name[24];
    file_name(g, name);
    return d < S.nbig ? efs_kv_lane_shard(S.ino[d], efs_kv_dir_lane(name)) : efs_kv_inode_shard(S.ino[d]);
}

/* ---- the store, its log and its counters ------------------------------- */

static struct efs_kv *kv;
static FILE *kvlog; /* the store's own lines (fd 2) and ours, for the per-class bytes */
static int err_fd = 2;

static uint64_t io_val(const char *key)
{
    char line[256];
    uint64_t v = 0;
    FILE *f = fopen("/proc/self/io", "r");
    while (f && fgets(line, sizeof(line), f))
        if (!strncmp(line, key, strlen(key))) v = strtoull(line + strlen(key), NULL, 10);
    if (f) fclose(f);
    return v;
}

/* A failed OK() writes to fd 2, which is the log: show its end on the terminal. */
static void show_failure(void)
{
    char p[2048], line[512];
    snprintf(p, sizeof(p), "%s.kvlog", path);
    FILE *f = fopen(p, "r");
    while (f && fgets(line, sizeof(line), f))
        if (!strncmp(line, "FAIL", 4)) dprintf(err_fd, "%s", line);
    if (f) fclose(f);
}

static long rss_kb(void)
{
    char line[256];
    long v = 0;
    FILE *f = fopen("/proc/self/status", "r");
    while (f && fgets(line, sizeof(line), f))
        if (!strncmp(line, "VmRSS:", 6)) v = atol(line + 6);
    if (f) fclose(f);
    return v;
}

static int fd_count(void)
{
    int n = 0;
    DIR *d = opendir("/proc/self/fd");
    while (d && readdir(d)) n++;
    if (d) closedir(d);
    return n > 3 ? n - 3 : 0; /* ".", ".." and the scan's own */
}

static void open_kv(void)
{
    if (kv) return;
    struct efs_kv_lsm_cfg cfg;
    memset(&cfg, 0, sizeof(cfg)); /* as raft_host.c: SYNC, every default */
    cfg.sync_mode = nosync ? EFS_KV_LSM_NOSYNC : EFS_KV_LSM_SYNC;
    double t = now_s();
    kv = efs_kv_lsm_open(path, &cfg);
    if (!kv) { dprintf(err_fd, "FAIL open %s\n", path); exit(1); }
    printf("OPEN s=%.3f nosync=%d rss_kb=%ld fds=%d\n", now_s() - t, nosync, rss_kb(), fd_count());
    fflush(stdout);
}

/* ---- counting store ---------------------------------------------------- */

static struct { uint64_t get, put, del, scan, rbytes, wbytes, ops; } C;
static const struct efs_kv_ops *real_ops;

static int c_put(void *x, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{ C.put++; C.wbytes += kl + vl; return real_ops->put(x, k, kl, v, vl); }
static int c_get(void *x, const uint8_t *k, uint32_t kl, uint8_t *v, uint32_t *vl)
{ C.get++; int rc = real_ops->get(x, k, kl, v, vl); if (rc == EFS_OK) C.rbytes += *vl; return rc; }
static int c_del(void *x, const uint8_t *k, uint32_t kl)
{ C.del++; C.wbytes += kl; return real_ops->del(x, k, kl); }
static int c_scan(void *x, int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ C.scan++; return real_ops->scan(x, cb, u); }
static int c_scan_prefix(void *x, const uint8_t *p, uint32_t pl,
                         int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ C.scan++; return real_ops->scan_prefix(x, p, pl, cb, u); }
static int c_scan_from(void *x, const uint8_t *p, uint32_t pl, const uint8_t *s, uint32_t sl,
                       int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ C.scan++; return real_ops->scan_from(x, p, pl, s, sl, cb, u); }
static int c_batch(void *x, const struct efs_kv_item *it, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        if (it[i].op == EFS_KV_DEL) { C.del++; C.wbytes += it[i].klen; }
        else { C.put++; C.wbytes += it[i].klen + it[i].vlen; }
    }
    return real_ops->batch(x, it, n);
}
static const struct efs_kv_ops count_ops = {c_put, c_get, c_del, c_scan, c_scan_prefix, c_scan_from,
                                            c_batch, NULL, NULL};

/* ---- one operation ----------------------------------------------------- */

enum kind { ADD, READ, EDIT, DEL };
static const char *const KIND[] = {"add", "read", "edit", "delete"};

static int no_txn(void *ctx, const struct efs_txid *t, uint32_t shard, int *decision)
{
    (void)ctx; (void)t; (void)shard; (void)decision;
    return EFS_ERR_NOT_FOUND;
}

struct worker {
    pthread_t th;
    int id, n;                  /* this writer of n */
    struct efs_kv *kv;
    uint64_t done, errors, misses, hist[BUCKETS];
};

static struct {
    enum kind kind;
    uint64_t n, first;          /* operations; first new entry of an add */
    uint32_t first_dir;         /* first new directory of an add */
    uint64_t seq_base;          /* opid sequence of operation 0 */
    uint64_t done;              /* all writers, for the progress lines */
    int parallel;               /* writers split the work by shard (writes with --threads > 1) */
    uint64_t count_every;       /* every how many operations go through the counting store */
    int efsd;                   /* one writer of rows: the applier's sequence */
    uint64_t *clients;          /* --order interleaved=M: the directory each client fills */
    double t0;
} P;

/* Files of the first batch are numbered exactly as kv_scale_load numbers them, so the exports of an
 * apply-built and a bulk-built store compare byte for byte. */
static void add_entry(struct efs_kv *k, uint32_t d, uint64_t g, uint64_t *errors)
{
    char name[24];
    uint64_t ino;
    struct efs_meta_attrs at = {0, 0, T0 + 1 + S.ndirs + g};
    struct efs_opid_req q = opid_of(P.seq_base + S.ndirs + g + 1);
    file_name(g, name);
    int rc = efs_meta_apply_create_file_log_op(k, &at, S.ino[d], S_IFREG | 0644, name, 0, -1, &q, &ino);
    if (rc != EFS_OK && !(*errors)++) fprintf(stderr, "FAIL create entry %" PRIu64 " rc=%d\n", g, rc);
}

static void raw_key(uint64_t i, uint8_t *k)
{
    uint32_t s = (uint32_t)(mix64(i ^ SALT) % SHARDS);
    k[0] = (uint8_t)(s >> 8);
    k[1] = (uint8_t)s;
    k[2] = 0x7f;
    for (int b = 0; b < 8; b++) k[3 + b] = (uint8_t)(i >> (56 - 8 * b));
}

/* Operation number op of the phase on entry (or raw key) g. */
static void one_op(struct worker *w, uint64_t op, uint64_t g)
{
    int rc = EFS_OK;
    if (raw) {
        uint8_t k[11], v[RAW_VALUE];
        uint32_t vl = sizeof(v);
        raw_key(g, k);
        memset(v, (int)op, sizeof(v));
        if (P.kind == ADD || P.kind == EDIT) rc = efs_kv_put(w->kv, k, sizeof(k), v, sizeof(v));
        else if (P.kind == READ) rc = efs_kv_get(w->kv, k, sizeof(k), v, &vl);
        else rc = efs_kv_del(w->kv, k, sizeof(k));
    } else if (P.kind == ADD && add_order != 1) {
        /* into directories the plan does not number: later phases do not pick these files */
        uint32_t d = S.ndirs > S.nbig ? S.nbig + (uint32_t)(mix64(P.seq_base + op) % (S.ndirs - S.nbig)) : 0;
        uint64_t dir = add_order ? P.clients[op % add_order] : S.ino[d], ino;
        char name[24];
        struct efs_meta_attrs at = {0, 0, T0 + P.seq_base + op};
        struct efs_opid_req q = opid_of(P.seq_base + add_order + op + 1);
        snprintf(name, sizeof(name), "o%x-%" PRIu64, (unsigned)(P.seq_base >> 30), op);
        rc = efs_meta_apply_create_file_log_op(w->kv, &at, dir, S_IFREG | 0644, name, 0, -1, &q, &ino);
    } else if (P.kind == ADD) {
        add_entry(w->kv, dir_of(g), g, &w->errors);
    } else {
        uint32_t d = dir_of(g);
        char name[24];
        struct efs_meta_dentry de = {0};
        struct efs_opid_req q = opid_of(P.seq_base + op + 1);
        uint64_t now = T0 + 1 + S.ndirs + S.entries + op;
        file_name(g, name);
        if (P.kind == DEL) {
            rc = efs_meta_apply_unlink_op(w->kv, S.ino[d], name, now, &q);
        } else {
            rc = efs_meta_apply_lookup_tx(w->kv, S.ino[d], name, no_txn, NULL, &de);
            if (rc == EFS_OK && P.kind == READ) {
                struct efs_meta_stat st;
                uint64_t rev = 0, epoch = 0;
                rc = efs_meta_apply_getattr_cached(w->kv, de.ino, efs_kv_lsm_ino_revision, no_txn, NULL,
                                                   &st, &rev, &epoch);
            } else if (rc == EFS_OK) {
                struct efs_meta_setattr sa;
                memset(&sa, 0, sizeof(sa));
                sa.mask = EFS_META_SET_MODE;
                sa.mode = S_IFREG | 0600;
                sa.request = q;
                rc = efs_meta_apply_setattr(w->kv, de.ino, now, &sa);
            }
        }
    }
    if (raw && rc == EFS_ERR_NOT_FOUND && P.kind != ADD) { w->misses++; rc = EFS_OK; } /* deleted earlier */
    if (rc != EFS_OK && !w->errors++) fprintf(stderr, "FAIL %s %" PRIu64 " rc=%d\n", KIND[P.kind], g, rc);
}

/* ---- running a phase --------------------------------------------------- */

static void room(void)
{
    int rc;
    while ((rc = efs_kv_lsm_apply_room(kv, 1)) == EFS_ERR_BUSY) usleep(1000);
    OK(rc);
}

static void progress(uint64_t done)
{
    static double last_t;
    static uint64_t last_done, last_wr, wr0;
    struct efs_kv_lsm_stats st = {0};
    double t = now_s();
    uint64_t wr = io_val("write_bytes:");
    if (!done) { last_t = t; last_done = 0; last_wr = wr0 = wr; return; }
    efs_kv_lsm_stats(kv, &st);
    char line[512];
    snprintf(line, sizeof(line), "PROG done=%" PRIu64 " rate=%.0f wr=%" PRIu64 " wr_total=%" PRIu64
             " t=%.1f n_l0=%u n_l1=%u l0_bytes=%" PRIu64 " fds=%d rss_kb=%ld\n", done,
             (double)(done - last_done) / (t - last_t), wr - last_wr, wr - wr0, t - P.t0, st.n_l0, st.n_l1,
             st.l0_bytes, fd_count(), rss_kb());
    fputs(line, stdout);
    fputs(line, kvlog);
    fflush(stdout);
    fflush(kvlog);
    last_t = t;
    last_done = done;
    last_wr = wr;
}

/* One operation with its latency; progress every 1%. */
static void timed_op(struct worker *w, uint64_t op, uint64_t g)
{
    if (S.gone && !raw && P.kind != ADD && (__atomic_load_n(&S.gone[g / 8], __ATOMIC_RELAXED) & (1u << (g % 8)))) {
        w->misses++;
    } else {
        double t = now_s();
        uint64_t errors = w->errors;
        if (P.efsd) efsd_begin(w->kv);
        if (op % P.count_every == 0 && threads == 1) {
            struct efs_kv proxy = {&count_ops, w->kv->ctx}, *real = w->kv;
            real_ops = real->ops;
            w->kv = &proxy;
            one_op(w, op, g);
            w->kv = real;
            C.ops++;
        } else {
            one_op(w, op, g);
        }
        if (P.efsd) efsd_end(w->kv, w->errors == errors);
        double us = (now_s() - t) * 1e6;
        int b = us > 1 ? (int)(log(us) / log(1.01)) : 0;
        w->hist[b < BUCKETS ? b : BUCKETS - 1]++;
        if (P.kind == DEL && !raw) __atomic_fetch_or(&S.gone[g / 8], (uint8_t)(1u << (g % 8)), __ATOMIC_RELAXED);
    }
    uint64_t done = __atomic_add_fetch(&P.done, 1, __ATOMIC_RELAXED), step = P.n / 100 ? P.n / 100 : 1;
    if (done % step == 0 && w->id == 0) progress(done);
}

/* The entry (or raw key) operation op works on. */
static uint64_t target(uint64_t op)
{
    uint64_t total = raw ? S.raw : S.entries;
    return P.kind == ADD ? P.first + op : mix64(op ^ P.seq_base) % total;
}

static void *writer(void *arg)
{
    struct worker *w = arg;
    uint64_t in_hold = 0;
    if (P.parallel && P.kind == ADD && !raw) {
        /* Its directories only, in directory order, so each shard's allocator sees the same order as
         * a single thread would give it. */
        for (uint32_t d = P.first_dir; d < S.ndirs; d++) {
            if (d < S.nbig || efs_kv_inode_shard(S.ino[d]) % (uint32_t)w->n != (uint32_t)w->id) continue;
            for (uint64_t g = S.base[d]; g < S.base[d + 1]; g++) {
                room();
                timed_op(w, g - P.first, g);
            }
        }
        return NULL;
    }
    for (uint64_t op = 0; op < P.n; op++) {
        uint64_t g;
        if (P.parallel && !raw) { /* edit, delete: the entry's shard decides the writer */
            g = target(op);
            if (entry_shard(dir_of(g), g) % (uint32_t)w->n != (uint32_t)w->id) continue;
        } else {
            if (op % (uint64_t)w->n != (uint64_t)w->id) continue;
            g = target(op);
        }
        if (P.efsd) {
            if (in_hold == 0) OK(efs_kv_lsm_sync_hold(kv));
            efsd_room(kv, NULL);
        } else if (P.kind != READ) {
            room();
        }
        timed_op(w, op, g);
        if (P.efsd && ++in_hold == MC.batch) { efsd_cycle(kv); in_hold = 0; }
    }
    if (in_hold) efsd_cycle(kv);
    return NULL;
}

static double pct(const uint64_t *h, uint64_t total, double p)
{
    uint64_t want = (uint64_t)((double)total * p), seen = 0;
    for (int i = 0; i < BUCKETS; i++)
        if ((seen += h[i]) > want) return pow(1.01, i + 0.5);
    return 0;
}

/* Bytes of the merges logged since offset from, by class. */
static void merges(long from, double *fold, double *small, double *big)
{
    char p[2048], line[512];
    int is_fold = 0, range = -1;
    *fold = *small = *big = 0;
    snprintf(p, sizeof(p), "%s.kvlog", path);
    FILE *f = fopen(p, "r");
    if (!f) return;
    fseek(f, from, SEEK_SET);
    while (fgets(line, sizeof(line), f)) {
        char *s;
        if (!strncmp(line, "kv-compact: start", 17) && (s = strstr(line, "range="))) {
            range = atoi(s + 6);
            is_fold = strstr(line, "l0only=1") != NULL;
        } else if (!strncmp(line, "kv-compact: end", 15) && (s = strstr(line, "bytes="))) {
            double b = strtod(s + 6, NULL);
            if (is_fold) *fold += b; else if (range >= 0 && range < 256) *small += b; else *big += b;
        }
    }
    fclose(f);
}

static pid_t profile_start(void)
{
    char out[2100], secs[16], pid[16];
    snprintf(out, sizeof(out), "%s.%s.perf", path, KIND[P.kind]);
    snprintf(secs, sizeof(secs), "%d", profile_s);
    snprintf(pid, sizeof(pid), "%d", getpid());
    pid_t c = fork();
    if (c == 0) {
        execlp("perf", "perf", "record", "-g", "-o", out, "-p", pid, "--", "sleep", secs, (char *)NULL);
        _exit(127);
    }
    return c;
}

/* --profile: wait for the middle of the phase, then perf. */
static int phase_over;
static void *profiler(void *arg)
{
    pid_t *c = arg;
    while (!__atomic_load_n(&phase_over, __ATOMIC_RELAXED) && __atomic_load_n(&P.done, __ATOMIC_RELAXED) < P.n / 2)
        usleep(100000);
    if (!__atomic_load_n(&phase_over, __ATOMIC_RELAXED)) *c = profile_start();
    return NULL;
}

static void run_phase(enum kind kind, uint64_t n)
{
    struct worker *w = calloc((size_t)threads, sizeof(*w));
    if (!w) { perror("calloc"); exit(1); }
    P.kind = kind;
    P.n = n;
    P.done = 0;
    P.parallel = threads > 1 && kind != READ;
    P.efsd = threads == 1 && kind != READ && !raw;
    /* 2000 operations spread over the phase; all of them if it is small */
    P.count_every = n > 2000 ? n / 2000 : 1;
    memset(&C, 0, sizeof(C));
    fflush(kvlog);
    fseek(kvlog, 0, SEEK_END);
    long log_at = ftell(kvlog);
    uint64_t wr = io_val("write_bytes:");
    if (P.efsd) efsd_start(kv);
    P.t0 = now_s();
    progress(0);
    pid_t perf = 0;
    pthread_t prof;
    __atomic_store_n(&phase_over, 0, __ATOMIC_RELAXED);
    if (profile_s && pthread_create(&prof, NULL, profiler, &perf)) { perror("pthread_create"); exit(1); }

    if (kind == ADD && !raw && threads > 1) { /* the 1,000,000-file directories: one writer */
        struct worker *one = &w[0];
        one->kv = kv;
        for (uint32_t d = P.first_dir; d < S.nbig; d++)
            for (uint64_t g = S.base[d]; g < S.base[d + 1]; g++) {
                room();
                timed_op(one, g - P.first, g);
            }
    }
    for (int i = 0; i < threads; i++) {
        w[i].id = i;
        w[i].n = threads;
        w[i].kv = kv;
        if (threads > 1 && pthread_create(&w[i].th, NULL, writer, &w[i])) { perror("pthread_create"); exit(1); }
    }
    if (threads == 1) writer(&w[0]);
    else for (int i = 0; i < threads; i++) pthread_join(w[i].th, NULL);
    double secs = now_s() - P.t0;
    if (P.efsd) efsd_stop(kv);

    __atomic_store_n(&phase_over, 1, __ATOMIC_RELAXED);
    if (profile_s) {
        pthread_join(prof, NULL);
        if (perf > 0) {
            int st = 0;
            waitpid(perf, &st, 0);
            if (!WIFEXITED(st) || WEXITSTATUS(st) == 127) printf("PROFILE failed (is perf installed?)\n");
            else printf("PROFILE %s.%s.perf\n", path, KIND[kind]);
        } else {
            printf("PROFILE phase too short to sample\n");
        }
    }
    if (kind != READ) { /* count the writes this phase caused, merges included */
        OK(efs_kv_lsm_flush(kv));
        struct efs_kv_lsm_stats a, b;
        do {
            efs_kv_lsm_stats(kv, &a);
            sleep((unsigned)settle_s);
            efs_kv_lsm_stats(kv, &b);
        } while (a.compactions != b.compactions || a.n_l0 != b.n_l0);
    }
    wr = io_val("write_bytes:") - wr;

    uint64_t h[BUCKETS] = {0}, ran = 0, errors = 0, misses = 0;
    for (int i = 0; i < threads; i++) {
        errors += w[i].errors;
        misses += w[i].misses;
        for (int b = 0; b < BUCKETS; b++) h[b] += w[i].hist[b], ran += w[i].hist[b];
    }
    free(w);
    printf("PHASE %s%s n=%" PRIu64 " threads=%d s=%.1f rate=%.0f p50_us=%.1f p99_us=%.1f errors=%" PRIu64
           " misses=%" PRIu64 "\n", KIND[kind], raw ? " raw" : "", n, threads, secs, (double)n / secs,
           pct(h, ran, 0.50), pct(h, ran, 0.99), errors, misses);
    double fold, small, big, wal = 0;
    fflush(kvlog);
    merges(log_at, &fold, &small, &big);
    char walbuf[32] = "uncounted", restbuf[32];
    if (C.ops) {
        printf("KV per op (%" PRIu64 " sampled): get=%.2f put=%.2f del=%.2f scan=%.2f rbytes=%.0f wbytes=%.0f\n",
               C.ops, (double)C.get / C.ops, (double)C.put / C.ops, (double)C.del / C.ops,
               (double)C.scan / C.ops, (double)C.rbytes / C.ops, (double)C.wbytes / C.ops);
        /* derived: key and value bytes, 9 B per item and 12 B per record */
        if (C.put + C.del)
            wal = (double)(C.wbytes + 9 * (C.put + C.del)) / C.ops * (double)ran + 12.0 * (double)ran;
        snprintf(walbuf, sizeof(walbuf), "%.0f", wal);
    }
    snprintf(restbuf, sizeof(restbuf), "%.0f", (double)wr - wal - fold - small - big);
    /* wal is derived from the counted operations (one writer only); uncounted, it is in the last figure */
    printf("BYTES write_bytes=%" PRIu64 " wal=%s fold=%.0f small_l1=%.0f big_l1=%.0f flush_manifest_other=%s\n",
           wr, walbuf, fold, small, big, restbuf);
    fflush(stdout);
    if (errors) { dprintf(err_fd, "FAIL %" PRIu64 " %s errors, see %s.kvlog\n", errors, KIND[kind], path); exit(1); }
}

/* ---- adding entries ---------------------------------------------------- */

static uint64_t dir_size(uint32_t n)
{
    double u = (double)(mix64(n) >> 11) / 9007199254740992.0;
    uint64_t s = (uint64_t)exp(u * log(1001.0));
    return s < 1 ? 1 : s > 1000 ? 1000 : s;
}

/* New directories for n more entries: the wanted 1,000,000-file ones first (only on an empty store,
 * where they keep indexes 0..nbig-1), then log-uniform ones, the last cut to fit. */
static void add_dirs(uint64_t n)
{
    int fresh = S.ndirs == 0;
    uint32_t nbig = fresh ? big_dirs : S.nbig;
    if (fresh && (uint64_t)nbig * BIG_FILES > n) { dprintf(err_fd, "FAIL --big-dirs needs %u M entries\n", nbig); exit(1); }
    size_t cap = S.ndirs + nbig + n / 100 + 1024;
    S.base = realloc(S.base, (cap + 1) * 8);
    S.ino = realloc(S.ino, cap * 8);
    S.gone = realloc(S.gone, (S.entries + n) / 8 + 1);
    if (!S.base || !S.ino || !S.gone) { perror("realloc"); exit(1); }
    memset(S.gone + (S.entries ? S.entries / 8 + 1 : 0), 0, (S.entries + n) / 8 + 1 - (S.entries ? S.entries / 8 + 1 : 0));
    P.first = S.entries;
    P.first_dir = S.ndirs;
    S.base[0] = 0;
    uint64_t left = n;
    while (left) {
        uint64_t s = S.ndirs < nbig ? BIG_FILES : dir_size(S.ndirs);
        if (s > left) s = left;
        if (S.ndirs == cap) { dprintf(err_fd, "FAIL dir cap\n"); exit(1); }
        S.base[S.ndirs + 1] = S.base[S.ndirs] + s;
        S.ndirs++;
        left -= s;
    }
    S.nbig = nbig;
    S.entries += n;
}

/* Directory inodes are numbered by their mkdir, so all of them come first. */
static void make_dirs(void)
{
    double t = now_s();
    for (uint32_t i = P.first_dir; i < S.ndirs; i++) {
        char name[16];
        efs_ino_t ino = 0;
        struct efs_meta_attrs at = {0, 0, T0 + 1 + i};
        struct efs_opid_req q = opid_of(P.seq_base + i + 1);
        dir_name(i, name);
        if (i % HOLD == 0 || i == P.first_dir) { room(); OK(efs_kv_lsm_sync_hold(kv)); }
        OK(efs_meta_apply_mkdir_log_op(kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, name, 0, -1, &q, &ino));
        S.ino[i] = ino;
        if (i < S.nbig) {
            OK(efs_meta_dir_begin_split(kv, ino));
            OK(efs_meta_dir_finish_hashed(kv, ino));
        }
        if (i % HOLD == HOLD - 1 || i + 1 == S.ndirs) OK(efs_kv_lsm_sync_release(kv));
    }
    printf("MKDIR dirs=%u s=%.1f\n", S.ndirs - P.first_dir, now_s() - t);
}

void kvs_bulk(const char *dir, struct plan *pl, int nthreads);

static void add_entries(uint64_t n)
{
    if (raw) {
        open_kv();
        P.first = S.raw;
        P.seq_base = 0;
        S.raw += n; /* target() of an add is P.first + op */
        run_phase(ADD, n);
        return;
    }
    if (bulk) {
        if (S.entries || kv || !access(path, F_OK)) { dprintf(err_fd, "FAIL --mode bulk needs a new --path\n"); exit(1); }
        static struct plan pl;
        plan_build(&pl, n, big_dirs);
        double t = now_s();
        kvs_bulk(path, &pl, threads > 1 ? threads : 16);
        S.entries = n, S.ndirs = pl.ndirs, S.nbig = pl.nbig, S.batches = 1;
        S.base = pl.base, S.ino = pl.ino;
        S.gone = calloc(n / 8 + 1, 1);
        printf("PHASE add bulk n=%" PRIu64 " s=%.1f rate=%.0f\n", n, now_s() - t, (double)n / (now_s() - t));
        return;
    }
    int fresh = access(path, F_OK) != 0;
    open_kv();
    if (fresh) base_setup(kv);
    else if (!S.ndirs) { dprintf(err_fd, "FAIL %s has no %s.state\n", path, path); exit(1); }
    if (add_order != 1 && (threads != 1 || (!add_order && S.ndirs <= S.nbig))) {
        dprintf(err_fd, "FAIL --order needs --threads 1, and random needs entries already added\n");
        exit(1);
    }
    /* The first batch numbers its requests as kv_scale_load does; later ones stay above every run. */
    P.seq_base = S.batches ? run_base() : 0;
    if (add_order == 1) {
        add_dirs(n);
        make_dirs();
        S.batches++;
        run_phase(ADD, n);
        return;
    }
    P.seq_base = run_base();
    if (add_order) {
        P.clients = xmalloc(add_order * 8ull);
        for (uint32_t i = 0; i < add_order; i++) {
            char name[32];
            efs_ino_t ino = 0;
            struct efs_meta_attrs at = {0, 0, T0 + P.seq_base};
            struct efs_opid_req q = opid_of(P.seq_base + i + 1);
            snprintf(name, sizeof(name), "c%x-%u", (unsigned)(P.seq_base >> 30), i);
            OK(efs_meta_apply_mkdir_log_op(kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, name, 0, -1, &q, &ino));
            if (!ino) { dprintf(err_fd, "FAIL mkdir gave no inode\n"); exit(1); }
            P.clients[i] = ino;
        }
    }
    run_phase(ADD, n);
    free(P.clients);
}

/* ---- command line ------------------------------------------------------ */

static uint64_t number(const char *s)
{
    char *end;
    errno = 0;
    double v = strtod(s, &end);
    if (end != s && (*end == 'K' || *end == 'k')) v *= 1e3, end++;
    else if (end != s && *end == 'M') v *= 1e6, end++;
    else if (end != s && (*end == 'B' || *end == 'G')) v *= 1e9, end++;
    if (errno || end == s || *end || v < 1 || v > 1e12) { fprintf(stderr, "FAIL not a count: %s\n", s); exit(2); }
    return (uint64_t)v;
}

int kvs_load_main(int argc, char **argv);
int kvs_bench_main(int argc, char **argv);
void kvs_export(const char *dir, const char *prefix);

int main(int argc, char **argv)
{
    /* The positional tools behind this one (the recorded runs use them). */
    if (argc > 1 && !strcmp(argv[1], "load")) return kvs_load_main(argc - 1, argv + 1);
    if (argc > 1 && !strcmp(argv[1], "bench")) return kvs_bench_main(argc - 1, argv + 1);
    int i = 1;
    if (argc < 4 || strcmp(argv[1], "--path")) { fputs(usage, stderr); return 2; }
    path = argv[2];
    state_load();

    /* The store's messages go to <path>.kvlog; ours stay on the terminal. */
    char p[2048];
    snprintf(p, sizeof(p), "%s.kvlog", path);
    kvlog = fopen(p, "a+");
    if (!kvlog) { perror(p); return 1; }
    err_fd = dup(2);
    atexit(show_failure);
    if (dup2(fileno(kvlog), 2) < 0) { perror("dup2"); return 1; }

    for (i = 3; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--raw")) raw = 1;
        else if (!strcmp(a, "--nosync")) nosync = 1;
        else if (!strncmp(a, "--profile", 9)) profile_s = a[9] == '=' ? atoi(a + 10) : 30;
        else if (!v) { dprintf(err_fd, "%s", usage); return 2; }
        else if (i++, !strcmp(a, "--threads")) {
            threads = atoi(v);
            if (threads < 1 || threads > 256) { dprintf(err_fd, "FAIL --threads 1..256\n"); return 2; }
        } else if (!strcmp(a, "--mode")) {
            if (strcmp(v, "real") && strcmp(v, "bulk")) { dprintf(err_fd, "FAIL --mode real|bulk\n"); return 2; }
            bulk = !strcmp(v, "bulk");
        } else if (!strcmp(a, "--settle")) {
            settle_s = atoi(v);
        } else if (!strcmp(a, "--readers")) {
            MC.readers = atoi(v);
            if (MC.readers < 0 || MC.readers > 4096) { dprintf(err_fd, "FAIL --readers 0..4096\n"); return 2; }
        } else if (!strcmp(a, "--seconds")) {
            MC.seconds = atof(v);
        } else if (!strcmp(a, "--apply-rate")) {
            MC.rate = !strcmp(v, "max") ? -1 : !strcmp(v, "0") ? 0 : (double)number(v);
        } else if (!strcmp(a, "--apply-batch")) {
            MC.batch = (uint32_t)number(v);
        } else if (!strcmp(a, "--export-every")) {
            MC.export_every = !strcmp(v, "0") ? 0 : number(v);
        } else if (!strcmp(a, "--order")) {
            if (!strcmp(v, "random")) MC.order = add_order = 0;
            else if (!strcmp(v, "load")) MC.order = add_order = 1;
            else if (!strncmp(v, "interleaved=", 12) && atoi(v + 12) > 1 && atoi(v + 12) <= 65536)
                MC.order = add_order = (uint32_t)atoi(v + 12);
            else { dprintf(err_fd, "FAIL --order interleaved=M|random|load\n"); return 2; }
        } else if (!strcmp(a, "--model")) {
            if (strcmp(v, "efsd")) { dprintf(err_fd, "FAIL --model efsd\n"); return 2; }
            if (!S.entries || S.ndirs <= S.nbig) { dprintf(err_fd, "FAIL --model needs added entries in %s\n", path); return 1; }
            open_kv();
            MC.seed = run_base();
            struct model_files mf = {S.entries, S.ndirs, S.nbig, S.base, S.ino, S.gone};
            model_run(kv, path, &MC, &mf);
        } else if (!strcmp(a, "--adopt")) {
            if (S.entries || access(path, F_OK)) { dprintf(err_fd, "FAIL --adopt needs a loaded store without a .state\n"); return 1; }
            static struct plan pl;
            uint64_t n = number(v);
            plan_build(&pl, n, big_dirs);
            S.entries = n, S.ndirs = pl.ndirs, S.nbig = pl.nbig, S.batches = 1;
            S.base = pl.base, S.ino = pl.ino;
            S.gone = calloc(n / 8 + 1, 1);
            state_save();
        } else if (!strcmp(a, "--seed")) {
            seed = strtoull(v, NULL, 0);
        } else if (!strcmp(a, "--big-dirs")) {
            big_dirs = (uint32_t)atoi(v);
        } else if (!strcmp(a, "--add-entries")) {
            add_entries(number(v));
            state_save();
        } else if (!strcmp(a, "--read-random-entries") || !strcmp(a, "--edit-random-entries") ||
                   !strcmp(a, "--delete-random-entries")) {
            enum kind k = a[2] == 'r' ? READ : a[2] == 'e' ? EDIT : DEL;
            if (!(raw ? S.raw : S.entries)) { dprintf(err_fd, "FAIL nothing added to %s yet\n", path); return 1; }
            open_kv();
            P.seq_base = run_base();
            run_phase(k, number(v));
            state_save();
        } else if (!strcmp(a, "--ops")) {
            /* Those operations work on the rows of one plan: a single batch, nothing deleted by us. */
            if (S.batches != 1 || kv) { dprintf(err_fd, "FAIL --ops needs a store of one --add-entries, and no earlier phase in this run\n"); return 1; }
            char files[24], big[16], ops[1024];
            snprintf(files, sizeof(files), "%" PRIu64, S.entries);
            snprintf(big, sizeof(big), "%u", S.nbig);
            snprintf(ops, sizeof(ops), "ops=%s", v);
            char *av[] = {"bench", (char *)path, files, big, ops, NULL};
            fflush(stdout);
            if (kvs_bench_main(5, av)) return 1;
        } else if (!strcmp(a, "--export")) {
            if (kv) { efs_kv_lsm_close(kv); kv = NULL; }
            kvs_export(path, v);
        } else {
            dprintf(err_fd, "%s", usage);
            return 2;
        }
    }
    if (kv) efs_kv_lsm_close(kv);
    return 0;
}
