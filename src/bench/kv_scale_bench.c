/* Temporary benchmark for a store filled by kv_scale_load: the real apply and read functions over
 * kv_lsm, one POSIX-shaped operation at a time, then mixes and reader threads beside a writer.
 *   kv_scale_bench DIR FILES BIGDIRS [ops=a,b,..] [n=COUNT] [threads]
 * ops: lookup getattr create unlink mkdir rename rename_x setattr utimens truncate pub_new pub_append
 *      chunkmap readdir_small readdir_big mix_easy mix_hard mix_ior mix_read
 * `threads` adds the read operations at 1, 8 and 64 threads, idle and beside a create load.
 * Each operation is first run 200 times through a forwarding kv that counts calls and bytes (the
 * lsm-only calls, such as the getattr cache revision, are then no-ops), then timed on the store itself.
 * Deviations from production, all single-store: no two-group transaction steps (cross-directory
 * rename and mkdir are one apply), unlink_op instead of unlink_admitted, truncate_lazy instead of
 * truncate_guarded, non-ticketed publication, no background reap/sweep/GC, a transaction coordinator
 * that has no records. */
#include "kv_scale.h"
#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <unistd.h>

static struct plan PL;
static uint64_t seq_next;  /* opid sequence, see main */
static uint64_t name_next; /* unique names across runs */

static uint64_t next_seq(void) { return __atomic_add_fetch(&seq_next, 1, __ATOMIC_RELAXED); }
static uint64_t next_name(void) { return __atomic_add_fetch(&name_next, 1, __ATOMIC_RELAXED); }
static uint64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }

/* ---- counting proxy ---------------------------------------------------- */

static const struct efs_kv_ops *real_ops;
static struct { uint64_t get, put, del, scan, rows, rbytes, wbytes, get_again, put_read; } C;

/* Keys point-read by the current operation: a second get of one, and a put of one (read then rewritten). */
static struct { uint32_t len; uint8_t k[EFS_KV_KEY_MAX]; } seen[128];
static uint32_t nseen;

static int was_read(const uint8_t *k, uint32_t kl)
{
    for (uint32_t i = 0; i < nseen; i++)
        if (seen[i].len == kl && !memcmp(seen[i].k, k, kl)) return 1;
    return 0;
}

static int c_put(void *x, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{ C.put++; C.put_read += was_read(k, kl); C.wbytes += kl + vl; return real_ops->put(x, k, kl, v, vl); }
static int c_get(void *x, const uint8_t *k, uint32_t kl, uint8_t *v, uint32_t *vl)
{
  C.get++;
  if (was_read(k, kl)) C.get_again++;
  else if (nseen < 128 && kl <= EFS_KV_KEY_MAX) { seen[nseen].len = kl; memcpy(seen[nseen++].k, k, kl); }
  int rc = real_ops->get(x, k, kl, v, vl); if (rc == EFS_OK) C.rbytes += *vl; return rc; }
static int c_del(void *x, const uint8_t *k, uint32_t kl)
{ C.del++; C.wbytes += kl; return real_ops->del(x, k, kl); }
struct fwd { int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t); void *u; };
static int c_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{ struct fwd *f = u; C.rows++; C.rbytes += kl + vl; return f->cb(f->u, k, kl, v, vl); }
static int c_scan(void *x, int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ struct fwd f = {cb, u}; C.scan++; return real_ops->scan(x, c_cb, &f); }
static int c_scan_prefix(void *x, const uint8_t *p, uint32_t pl, int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ struct fwd f = {cb, u}; C.scan++; return real_ops->scan_prefix(x, p, pl, c_cb, &f); }
static int c_scan_from(void *x, const uint8_t *p, uint32_t pl, const uint8_t *s, uint32_t sl,
                       int (*cb)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *u)
{ struct fwd f = {cb, u}; C.scan++; return real_ops->scan_from(x, p, pl, s, sl, c_cb, &f); }
static int c_batch(void *x, const struct efs_kv_item *it, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        if (it[i].op == EFS_KV_DEL) { C.del++; C.wbytes += it[i].klen; }
        else { C.put++; C.put_read += was_read(it[i].key, it[i].klen); C.wbytes += it[i].klen + it[i].vlen; }
    }
    return real_ops->batch(x, it, n);
}

/* ---- operations -------------------------------------------------------- */

struct wk { /* one worker's state */
    struct efs_kv *kv;
    uint64_t rng, errors, entries;
    uint64_t dir, dir2;        /* private LOCAL directories for mutations */
    uint64_t file, chunk, size; /* private published file */
    uint64_t target;            /* a plan file picked outside the timed section */
    struct { uint64_t dir; char name[24]; } *made; /* created, not yet unlinked */
    uint64_t nmade, made_cap;
};

static uint64_t rnd(struct wk *w) { return w->rng = mix64(w->rng); }

#define TRY(x) do { int rc_ = (x); if (rc_ != EFS_OK && !w->errors++) \
    fprintf(stderr, "ERR %s:%d rc=%d\n", __FILE__, __LINE__, rc_); } while (0)

/* No transaction exists in this store, so a coordinator that is asked has no record. */
static int no_txn(void *ctx, const struct efs_txid *t, uint32_t shard, int *decision)
{
    (void)ctx; (void)t; (void)shard; (void)decision;
    return EFS_ERR_NOT_FOUND;
}

/* A random existing file of the plan: its directory and global number. */
static void pick(struct wk *w, uint32_t *dir, uint64_t *g)
{
    *g = rnd(w) % PL.files;
    uint32_t lo = 0, hi = PL.ndirs;
    while (hi - lo > 1) {
        uint32_t mid = lo + (hi - lo) / 2;
        if (PL.base[mid] <= *g) lo = mid; else hi = mid;
    }
    *dir = lo;
}

static uint64_t small_dir(struct wk *w) { return PL.ino[PL.nbig + rnd(w) % (PL.ndirs - PL.nbig)]; }

/* Path walk of /dNNN/fNNN, one LOOKUP per component. */
static uint64_t resolve_random(struct wk *w)
{
    uint32_t dir;
    uint64_t g;
    char dn[16], fn[24];
    struct efs_meta_dentry d = {0}, f = {0};
    pick(w, &dir, &g);
    dir_name(dir, dn);
    file_name(g, fn);
    TRY(efs_meta_apply_lookup_tx(w->kv, EFS_ROOT_INO, dn, no_txn, NULL, &d));
    TRY(efs_meta_apply_lookup_tx(w->kv, d.ino, fn, no_txn, NULL, &f));
    return f.ino;
}

static void getattr(struct wk *w, uint64_t ino)
{
    struct efs_meta_stat st;
    uint64_t rev = 0, epoch = 0;
    TRY(efs_meta_apply_getattr_cached(w->kv, ino, efs_kv_lsm_ino_revision, no_txn, NULL, &st, &rev, &epoch));
}

static uint64_t create(struct wk *w, uint64_t dir, char *name)
{
    uint64_t ino = 0;
    struct efs_meta_attrs at = {0, 0, now_ns()};
    struct efs_opid_req q = opid_of(next_seq());
    snprintf(name, 24, "x%016" PRIx64, next_name());
    TRY(efs_meta_apply_create_file_log_op(w->kv, &at, dir, S_IFREG | 0644, name, 0, -1, &q, &ino));
    return ino;
}

static void remember(struct wk *w, uint64_t dir, const char *name)
{
    if (w->nmade == w->made_cap) {
        w->made_cap = w->made_cap ? w->made_cap * 2 : 4096;
        w->made = realloc(w->made, w->made_cap * sizeof(*w->made));
        if (!w->made) { fprintf(stderr, "FAIL out of memory\n"); exit(1); }
    }
    w->made[w->nmade].dir = dir;
    memcpy(w->made[w->nmade++].name, name, 24);
}

static void unlink_one(struct wk *w)
{
    if (!w->nmade) { /* nothing left: make one (not expected: create runs first) */
        char name[24];
        create(w, w->dir, name);
        remember(w, w->dir, name);
    }
    w->nmade--;
    struct efs_opid_req q = opid_of(next_seq());
    TRY(efs_meta_apply_unlink_op(w->kv, w->made[w->nmade].dir, w->made[w->nmade].name, now_ns(), &q));
}

static void publish(struct wk *w, uint64_t ino, uint32_t ci, uint64_t new_size)
{
    struct efs_meta_pub p;
    struct efs_meta_row row;
    TRY(efs_meta_apply_get_inode(w->kv, ino, &row));
    memset(&p, 0, sizeof(p));
    p.ino = ino;
    p.chunk_index = ci;
    p.new_size = new_size;
    p.now = now_ns();
    p.candidate_gen = mix64(ino ^ ((uint64_t)ci << 40) ^ p.now) | 1;
    p.coding_profile_id = EFS_META_PROFILE_K2F1;
    p.inode_gen = row.generation;
    p.content_epoch = row.content_epoch;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        p.ch.nodes[i] = (efs_node_id_t)(i + 1);
        p.ch.checksums[i][0] = (uint8_t)(0x10 + i);
    }
    TRY(efs_meta_apply_publish(w->kv, &p));
}

#define CHUNK 131072u

static void op_lookup(struct wk *w) { resolve_random(w); }
static void op_getattr(struct wk *w) { getattr(w, resolve_random(w)); }
static void op_create(struct wk *w)
{
    char name[24];
    uint64_t dir = small_dir(w);
    create(w, dir, name);
    remember(w, dir, name);
}
static void op_unlink(struct wk *w) { unlink_one(w); }
static void op_mkdir(struct wk *w)
{
    char name[24];
    uint64_t ino = 0;
    struct efs_meta_attrs at = {0, 0, now_ns()};
    struct efs_opid_req q = opid_of(next_seq());
    snprintf(name, sizeof(name), "m%016" PRIx64, next_name());
    TRY(efs_meta_apply_mkdir_log_op(w->kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, name, 0, -1, &q, &ino));
}
static void rename_one(struct wk *w, uint64_t from, uint64_t to)
{
    char a[24], b[24];
    create(w, from, a); /* timed with the rename; subtract the create line */
    snprintf(b, sizeof(b), "r%016" PRIx64, next_name());
    TRY(efs_meta_apply_rename(w->kv, from, a, to, b, now_ns()));
}
static void op_rename(struct wk *w) { rename_one(w, w->dir, w->dir); }
static void op_rename_x(struct wk *w) { rename_one(w, w->dir, w->dir2); }
/* The row mutations hit a random file of the fill, not one this worker just wrote. */
static void prep_target(struct wk *w) { w->target = resolve_random(w); }
static void op_setattr(struct wk *w)
{
    struct efs_meta_setattr sa;
    memset(&sa, 0, sizeof(sa));
    sa.mask = EFS_META_SET_MODE;
    sa.mode = S_IFREG | 0600;
    sa.request = opid_of(next_seq());
    TRY(efs_meta_apply_setattr(w->kv, w->target, now_ns(), &sa));
}
static void op_utimens(struct wk *w)
{
    struct efs_meta_utimens u;
    memset(&u, 0, sizeof(u));
    u.mask = EFS_META_SET_ATIME | EFS_META_SET_MTIME;
    u.mtime = u.atime = now_ns();
    struct efs_meta_row row;
    TRY(efs_meta_apply_get_inode(w->kv, w->target, &row)); /* as the handler: captures mtime_gen */
    u.mtime_gen = row.mtime_gen + 1; /* raft_host.c:27051 */
    u.request = opid_of(next_seq());
    TRY(efs_meta_apply_utimens(w->kv, w->target, u.mtime, &u));
}
static void op_truncate(struct wk *w)
{
    struct efs_meta_truncate_lazy t;
    struct efs_meta_row row;
    uint64_t epoch = 0;
    TRY(efs_meta_apply_get_inode(w->kv, w->target, &row));
    memset(&t, 0, sizeof(t));
    t.ino = w->target;
    t.inode_gen = row.generation;
    t.expect_epoch = row.content_epoch;
    t.expect_base_size = row.base_size;
    t.size = row.base_size + CHUNK;
    t.kind = EFS_META_TRUNCATE_EXTEND;
    t.mtime_ns = now_ns();
    t.q = opid_of(next_seq());
    TRY(efs_meta_apply_truncate_lazy(w->kv, &t, &epoch));
}
static void op_pub_new(struct wk *w)
{
    char name[24];
    uint64_t ino = create(w, small_dir(w), name); /* timed with it; subtract the create line */
    publish(w, ino, 0, 3901);
}
static void op_pub_append(struct wk *w)
{
    publish(w, w->file, (uint32_t)w->chunk, (w->chunk + 1) * CHUNK);
    w->chunk++;
}
static void op_chunkmap(struct wk *w)
{
    struct efs_meta_chunk ch;
    TRY(efs_meta_apply_get_chunk(w->kv, w->file, (uint32_t)(rnd(w) % w->chunk), &ch));
}
static void readdir_all(struct wk *w, uint64_t dir)
{
    static __thread struct efs_meta_dir_ent ents[256];
    struct efs_meta_dir_cursor cur;
    memset(&cur, 0, sizeof(cur));
    while (!cur.done) {
        uint32_t n = 0, remaining = UINT32_MAX;
        int rc = efs_meta_apply_readdir_tx_bounded(w->kv, dir, &cur, ents, 256, &n, &remaining, no_txn, NULL);
        if (rc != EFS_OK) { TRY(rc); return; }
        w->entries += n;
    }
}
static void op_readdir_small(struct wk *w) { readdir_all(w, small_dir(w)); }
static void op_readdir_big(struct wk *w) { if (PL.nbig) readdir_all(w, PL.ino[rnd(w) % PL.nbig]); }

/* mdtest-easy: a private directory per task; create, stat, remove. */
static void op_mix_easy(struct wk *w)
{
    char name[24];
    uint64_t ino = create(w, w->dir, name);
    getattr(w, ino);
    remember(w, w->dir, name);
    unlink_one(w);
}
/* mdtest-hard: one shared directory; create, write 3901 bytes, stat, read the chunk map, remove. */
static uint64_t shared_dir;
static void op_mix_hard(struct wk *w)
{
    char name[24];
    struct efs_meta_chunk ch;
    uint64_t ino = create(w, shared_dir, name);
    publish(w, ino, 0, 3901);
    getattr(w, ino);
    TRY(efs_meta_apply_get_chunk(w->kv, ino, 0, &ch));
    remember(w, shared_dir, name);
    unlink_one(w);
}
/* ior write: chunk publications of one growing file. */
static void op_mix_ior(struct wk *w) { op_pub_append(w); }
/* 90% stat of a random file, 5% readdir, 5% create. */
static void op_mix_read(struct wk *w)
{
    uint64_t r = rnd(w) % 100;
    if (r < 90) op_getattr(w);
    else if (r < 95) op_readdir_small(w);
    else op_create(w);
}

static const struct op { const char *name; void (*fn)(struct wk *); uint32_t n; int read; void (*prep)(struct wk *); } OPS[] = {
    {"lookup", op_lookup, 100000, 1, NULL},     {"getattr", op_getattr, 100000, 1, NULL},
    {"chunkmap", op_chunkmap, 100000, 1, NULL}, {"readdir_small", op_readdir_small, 5000, 1, NULL},
    {"readdir_big", op_readdir_big, 2, 1, NULL}, {"create", op_create, 100000, 0, NULL},
    {"unlink", op_unlink, 50000, 0, NULL},      {"mkdir", op_mkdir, 20000, 0, NULL},
    {"rename", op_rename, 20000, 0, NULL},      {"rename_x", op_rename_x, 20000, 0, NULL},
    {"setattr", op_setattr, 50000, 0, prep_target},
    {"utimens", op_utimens, 50000, 0, prep_target},
    {"truncate", op_truncate, 20000, 0, prep_target},
    {"pub_new", op_pub_new, 50000, 0, NULL},
    {"pub_append", op_pub_append, 50000, 0, NULL}, {"mix_easy", op_mix_easy, 50000, 0, NULL},
    {"mix_hard", op_mix_hard, 20000, 0, NULL},  {"mix_ior", op_mix_ior, 50000, 0, NULL},
    {"mix_read", op_mix_read, 100000, 0, NULL},
};
#define NOPS (sizeof(OPS) / sizeof(OPS[0]))

/* ---- driving ------------------------------------------------------------ */

static void wk_init(struct wk *w, struct efs_kv *kv, uint64_t seed)
{
    char name[24], dname[24];
    memset(w, 0, sizeof(*w));
    w->kv = kv;
    w->rng = mix64(seed);
    for (int i = 0; i < 2; i++) {
        uint64_t ino = 0;
        struct efs_meta_attrs at = {0, 0, now_ns()};
        struct efs_opid_req q = opid_of(next_seq());
        snprintf(dname, sizeof(dname), "w%016" PRIx64, next_name());
        TRY(efs_meta_apply_mkdir_log_op(kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, dname, 0, -1, &q, &ino));
        if (i) w->dir2 = ino; else w->dir = ino;
    }
    w->file = create(w, w->dir, name);
    for (w->chunk = 0; w->chunk < 64; w->chunk++) publish(w, w->file, (uint32_t)w->chunk, (w->chunk + 1) * CHUNK);
    if (w->errors) { fprintf(stderr, "FAIL worker setup\n"); exit(1); }
}

static int cmp_f(const void *a, const void *b)
{
    float x = *(const float *)a, y = *(const float *)b;
    return x < y ? -1 : x > y;
}

struct run { const struct op *op; struct wk w; float *lat; uint32_t n; };

static void *run_ops(void *arg)
{
    struct run *r = arg;
    for (uint32_t i = 0; i < r->n; i++) {
        if (r->op->prep) r->op->prep(&r->w);
        double t = now_s();
        r->op->fn(&r->w);
        r->lat[i] = (float)((now_s() - t) * 1e6);
    }
    return NULL;
}

static volatile int load_stop;
static uint64_t load_done;

/* The writer beside the readers: creates in HOLD-sized syncs, as apply does. */
static void *create_load(void *arg)
{
    struct wk *w = arg;
    while (!load_stop) {
        while (efs_kv_lsm_apply_room(w->kv, 1) == EFS_ERR_BUSY) usleep(1000);
        TRY(efs_kv_lsm_sync_hold(w->kv));
        for (int i = 0; i < 256; i++) {
            char name[24];
            create(w, small_dir(w), name);
        }
        TRY(efs_kv_lsm_sync_release(w->kv));
        __atomic_add_fetch(&load_done, 256, __ATOMIC_RELAXED);
    }
    return NULL;
}

static uint64_t read_bytes(void)
{
    char line[256];
    uint64_t v = 0;
    FILE *f = fopen("/proc/self/io", "r");
    while (f && fgets(line, sizeof(line), f))
        if (!strncmp(line, "read_bytes:", 11)) v = strtoull(line + 11, NULL, 10);
    if (f) fclose(f);
    return v;
}

static void time_op(const struct op *op, struct wk *workers, int threads, uint32_t total, const char *tag, int hold)
{
    struct run r[64];
    pthread_t th[64];
    uint32_t each = total / (uint32_t)threads ? total / (uint32_t)threads : 1;
    float *lat = xmalloc((size_t)each * threads * sizeof(float));
    uint64_t errors = 0, entries = 0;
    struct efs_kv_lsm_stats a = {0}, b = {0};
    efs_kv_lsm_stats(workers[0].kv, &a);
    uint64_t rd = read_bytes();
    double t = now_s();
    for (int i = 0; i < threads; i++) {
        r[i] = (struct run){op, workers[i], lat + (size_t)i * each, each};
        r[i].w.errors = r[i].w.entries = 0;
    }
    if (threads == 1 && hold) { /* mutations: one fsync per 256 operations, as apply does */
        uint32_t done = 0;
        while (done < each) {
            uint32_t k = each - done < 256 ? each - done : 256;
            struct run one = r[0];
            while (efs_kv_lsm_apply_room(one.w.kv, 1) == EFS_ERR_BUSY) usleep(1000);
            OK(efs_kv_lsm_sync_hold(one.w.kv));
            one.lat = lat + done;
            one.n = k;
            run_ops(&one);
            OK(efs_kv_lsm_sync_release(one.w.kv));
            r[0].w = one.w;
            done += k;
        }
    } else {
        for (int i = 0; i < threads; i++)
            if (pthread_create(&th[i], NULL, run_ops, &r[i])) { perror("pthread_create"); exit(1); }
        for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);
    }
    t = now_s() - t;
    efs_kv_lsm_stats(workers[0].kv, &b);
    for (int i = 0; i < threads; i++) {
        errors += r[i].w.errors;
        entries += r[i].w.entries;
        workers[i] = r[i].w;
    }
    size_t n = (size_t)each * threads;
    double busy_us = 0, slow_us = 0;
    size_t slow = 0;
    for (size_t i = 0; i < n; i++) {
        busy_us += lat[i];
        if (lat[i] > 500) { slow++; slow_us += lat[i]; }
    }
    if (op->prep) t = busy_us / 1e6 / threads; /* the prep is not the operation */
    qsort(lat, n, sizeof(float), cmp_f);
    printf("OP %s name=%s threads=%d n=%zu rate=%.0f p50_us=%.1f p99_us=%.1f entries_s=%.0f errors=%" PRIu64
           " compactions=%" PRIu64 " n_l0=%u n_l1=%u read_bytes=%" PRIu64 " slow_n=%zu slow_ms=%.0f\n", tag, op->name, threads, n, (double)n / t, lat[n / 2],
           lat[n * 99 / 100], (double)entries / t, errors, b.compactions - a.compactions, b.n_l0, b.n_l1,
           read_bytes() - rd, slow, slow_us / 1000);
    fflush(stdout);
    free(lat);
}

static void count_op(const struct op *op, struct wk *w, uint32_t n)
{
    static const struct efs_kv_ops count_ops = {c_put, c_get, c_del, c_scan, c_scan_prefix, c_scan_from,
                                                c_batch, NULL, NULL};
    struct efs_kv *real = w->kv, proxy = {&count_ops, real->ctx};
    real_ops = real->ops;
    memset(&C, 0, sizeof(C));
    w->errors = 0;
    w->kv = &proxy;
    for (uint32_t i = 0; i < n; i++) {
        if (op->prep) { w->kv = real; op->prep(w); w->kv = &proxy; }
        nseen = 0;
        op->fn(w);
    }
    w->kv = real;
    printf("COUNT name=%s get=%.2f put=%.2f del=%.2f scan=%.2f scanned_rows=%.1f rbytes=%.0f wbytes=%.0f get_again=%.2f put_of_read=%.2f errors=%" PRIu64 "\n",
           op->name, (double)C.get / n, (double)C.put / n, (double)C.del / n, (double)C.scan / n,
           (double)C.rows / n, (double)C.rbytes / n, (double)C.wbytes / n,
           (double)C.get_again / n, (double)C.put_read / n, w->errors);
}

/* Drop the page cache of this store's own segment files (no root: nothing else can be dropped). */
static void drop_cache(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *e;
    if (!d) return;
    while ((e = readdir(d))) {
        char path[2048];
        if (strncmp(e->d_name, "seg-", 4)) continue;
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        int fd = open(path, O_RDONLY);
        if (fd < 0) continue;
        (void)fdatasync(fd);
        (void)posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED);
        close(fd);
    }
    closedir(d);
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

static struct efs_kv *open_timed(const char *dir, const char *tag)
{
    struct efs_kv_lsm_cfg cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.sync_mode = EFS_KV_LSM_SYNC;
    double t = now_s();
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    if (!kv) { fprintf(stderr, "FAIL open %s\n", dir); exit(1); }
    printf("OPEN %s s=%.3f rss_kb=%ld\n", tag, now_s() - t, rss_kb());
    if (!strcmp(tag, "cold")) {
        /* The open's background Bloom build reads the segments: let it end, then drop the cache again. */
        uint64_t was;
        do { was = read_bytes(); sleep(2); } while (read_bytes() != was);
        drop_cache(dir);
    }
    return kv;
}

static int wanted(const char *list, const char *name)
{
    size_t n = strlen(name);
    if (!list) return 1;
    for (const char *p = list; (p = strstr(p, name)); p += n)
        if ((p == list || p[-1] == ',') && (p[n] == ',' || !p[n])) return 1;
    return 0;
}

/* efs-kv-bench bench ...: argv[0] is "bench". */
int kvs_bench_main(int argc, char **argv)
{
    const char *list = NULL;
    uint32_t count = 0;
    int threads_pass = 0;
    if (argc < 4) { fprintf(stderr, "usage: %s DIR FILES BIGDIRS [ops=a,b] [n=COUNT] [threads]\n", argv[0]); return 2; }
    for (int i = 4; i < argc; i++) {
        if (!strncmp(argv[i], "ops=", 4)) list = argv[i] + 4;
        else if (!strncmp(argv[i], "n=", 2)) count = (uint32_t)strtoul(argv[i] + 2, NULL, 0);
        else if (!strcmp(argv[i], "threads")) threads_pass = 1;
    }
    plan_build(&PL, strtoull(argv[2], NULL, 0), (uint32_t)strtoul(argv[3], NULL, 0));
    seq_next = name_next = (uint64_t)time(NULL) << 30; /* the burst loader's base: each run above the last */

    /* Cold and warm point reads: same keys, first after dropping the segment files from page cache. */
    drop_cache(argv[1]);
    struct efs_kv *kv = open_timed(argv[1], "cold");
    static struct wk w[64];
    if (!list) {
        const char *tags[2] = {"cold", "warm"};
        for (int pass = 0; pass < 2; pass++) {
            for (int i = 0; i < 2; i++) { /* lookup, getattr */
                struct wk r = {0};
                r.kv = kv;
                r.rng = 1234 + (uint64_t)i;
                time_op(&OPS[i], &r, 1, 10000, tags[pass], 0);
            }
            if (PL.nbig) {
                struct wk r = {0};
                r.kv = kv;
                r.rng = 99;
                time_op(&OPS[4], &r, 1, 1, tags[pass], 0);
            }
        }
    }
    sleep(5); /* segment Bloom filters are built in the background after open */
    printf("RSS after_open_kb=%ld\n", rss_kb());

    wk_init(&w[0], kv, 1);
    shared_dir = w[0].dir;
    for (size_t o = 0; o < NOPS; o++) {
        const struct op *op = &OPS[o];
        if (!wanted(list, op->name) || (!PL.nbig && !strcmp(op->name, "readdir_big"))) continue;
        uint32_t n = count ? count : op->n;
        count_op(op, &w[0], n < 200 ? n : 200);
        time_op(op, w, 1, n, "warm", !op->read);
    }

    if (threads_pass) {
        static struct wk load;
        for (int i = 1; i < 64; i++) wk_init(&w[i], kv, (uint64_t)i + 1);
        wk_init(&load, kv, 1000);
        for (int beside = 0; beside < 2; beside++) {
            pthread_t lt;
            struct efs_kv_lsm_stats a = {0}, b = {0};
            double t = now_s();
            efs_kv_lsm_stats(kv, &a);
            load_stop = 0;
            load_done = 0;
            if (beside && pthread_create(&lt, NULL, create_load, &load)) { perror("pthread_create"); exit(1); }
            if (beside) sleep(10);
            for (size_t o = 0; o < 3; o++) /* lookup, getattr, chunkmap */
                for (int th = 1; th <= 64; th *= 8)
                    time_op(&OPS[o], w, th, 200000, beside ? "load" : "idle", 0);
            if (beside) {
                load_stop = 1;
                pthread_join(lt, NULL);
                efs_kv_lsm_stats(kv, &b);
                printf("LOAD creates=%" PRIu64 " rate=%.0f compactions=%" PRIu64 " errors=%" PRIu64 "\n", load_done,
                       (double)load_done / (now_s() - t), b.compactions - a.compactions, load.errors);
            }
        }
    }
    printf("RSS end_kb=%ld\n", rss_kb());
    efs_kv_lsm_close(kv);
    printf("DONE bench\n");
    return 0;
}
