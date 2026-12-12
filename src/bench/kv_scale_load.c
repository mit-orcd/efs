/* Temporary loader for the KV scale test. No daemon, no Raft, no sockets: one efs_kv_lsm store.
 *   kv_scale_load real  DIR FILES BIGDIRS          every row through the real apply functions
 *   kv_scale_load bulk  DIR FILES BIGDIRS THREADS  the same rows written as sorted L1 segments
 *   kv_scale_load burst DIR FILES BIGDIRS COUNT [OUT]
 *       COUNT more real creates into existing LOCAL dirs. With OUT, after COUNT/3 creates a second
 *       thread exports both groups from one pinned view (as raft_host's GC thread does) while the
 *       creates go on; SNAPRUN reports the create rate before and during the export.
 *   kv_scale_load export DIR OUT                   snapshot export of groups 0 and 2 to OUT.g0, OUT.g2
 * real and burst hold the WAL sync for HOLD creates (one fsync per HOLD) and obey apply_room, as
 * raft_host's apply does. */
#include "../kv/kv_lsm_internal.h"
#include "../meta/meta_apply/rows.h"
#include "kv_scale.h"
#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <unistd.h>

#define HOLD 256

/* ---- progress ---------------------------------------------------------- */

static uint64_t proc_val(const char *file, const char *key)
{
    char line[256];
    uint64_t v = 0;
    FILE *f = fopen(file, "r");
    if (!f) return 0;
    while (fgets(line, sizeof(line), f))
        if (!strncmp(line, key, strlen(key))) { v = strtoull(line + strlen(key), NULL, 10); break; }
    fclose(f);
    return v;
}

static int cmp_u64(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}

/* Segment files per level: count, bytes and L0 size quantiles. */
static void seg_report(const char *dir)
{
    static uint64_t l0[1 << 16];
    uint64_t n[2] = {0}, bytes[2] = {0};
    DIR *d = opendir(dir);
    struct dirent *e;
    if (!d) return;
    while ((e = readdir(d))) {
        char path[2048];
        struct stat st;
        if (strncmp(e->d_name, "seg-", 4) || !strstr(e->d_name, ".sst") || strstr(e->d_name, ".tmp")) continue;
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        if (stat(path, &st)) continue;
        int lv = e->d_name[4] == '1';
        if (!lv && n[0] < (1 << 16)) l0[n[0]] = (uint64_t)st.st_size;
        n[lv]++;
        bytes[lv] += (uint64_t)st.st_size;
    }
    closedir(d);
    uint64_t m = n[0] < (1 << 16) ? n[0] : (1 << 16);
    qsort(l0, m, 8, cmp_u64);
    printf(" files_l0=%" PRIu64 " bytes_l0=%" PRIu64 " files_l1=%" PRIu64 " bytes_l1=%" PRIu64
           " l0_p50=%" PRIu64 " l0_p95=%" PRIu64,
           n[0], bytes[0], n[1], bytes[1], m ? l0[m / 2] : 0, m ? l0[m * 95 / 100] : 0);
}

static uint64_t fd_count(void)
{
    uint64_t n = 0;
    DIR *d = opendir("/proc/self/fd");
    struct dirent *e;
    if (!d) return 0;
    while ((e = readdir(d))) n += e->d_name[0] != '.';
    closedir(d);
    return n - 1; /* the scan's own */
}

struct prog {
    const char *dir;
    struct efs_kv *kv;
    uint64_t total, done, step, next, last_done, stall_us;
    uint64_t wr0, last_wr;
    double t0, last_t;
};

/* Where the writing thread's time goes, seconds since open: waiting for apply room, in sync_release
 * (the WAL fsync of 256 creates), and in the create call itself (wall and this thread's CPU). */
static double t_room, t_release, t_create, t_create_cpu;

static double cpu_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void prog_line(struct prog *p, const char *tag)
{
    double t = now_s();
    uint64_t wr = proc_val("/proc/self/io", "write_bytes:");
    struct efs_kv_lsm_stats st = {0};
    efs_kv_lsm_stats(p->kv, &st);
    printf("%s done=%" PRIu64 " rate=%.0f wr=%" PRIu64 " wr_total=%" PRIu64 " stall_s=%.1f t=%.1f rss_kb=%" PRIu64
           " mt=%" PRIu64 " l0_bytes=%" PRIu64 " n_l0=%u n_l1=%u flushes=%" PRIu64 " compactions=%" PRIu64 " fds=%" PRIu64,
           tag, p->done, (double)(p->done - p->last_done) / (t - p->last_t), wr - p->last_wr, wr - p->wr0,
           (double)p->stall_us / 1e6, t - p->t0, proc_val("/proc/self/status", "VmRSS:"),
           st.mt_bytes, st.l0_bytes, st.n_l0, st.n_l1, st.flushes, st.compactions, fd_count());
    seg_report(p->dir);
    printf(" room_s=%.2f release_s=%.2f create_s=%.2f create_cpu_s=%.2f thread_cpu_s=%.2f", t_room, t_release,
           t_create, t_create_cpu, cpu_s());
    printf("\n");
    fflush(stdout);
    p->last_done = p->done;
    p->last_t = t;
    p->last_wr = wr;
}

static void prog_start(struct prog *p, const char *dir, struct efs_kv *kv, uint64_t total)
{
    memset(p, 0, sizeof(*p));
    p->dir = dir;
    p->kv = kv;
    p->total = total;
    p->step = total / 100 ? total / 100 : 1;
    p->next = p->step;
    p->t0 = p->last_t = now_s();
    p->wr0 = p->last_wr = proc_val("/proc/self/io", "write_bytes:");
}

/* Call before each create: opens a hold of HOLD creates and waits for apply room. */
static void op_begin(struct prog *p)
{
    if (p->done % HOLD) return;
    double t = now_s();
    if (p->done) OK(efs_kv_lsm_sync_release(p->kv));
    t_release += now_s() - t;
    t = now_s();
    for (;;) {
        int rc = efs_kv_lsm_apply_room(p->kv, 1);
        if (rc == EFS_OK) break;
        if (rc != EFS_ERR_BUSY) OK(rc);
        usleep(1000);
        p->stall_us += 1000;
    }
    t_room += now_s() - t;
    OK(efs_kv_lsm_sync_hold(p->kv));
}

static void op_end(struct prog *p)
{
    if (++p->done >= p->next) {
        p->next += p->step;
        prog_line(p, "PROG");
    }
}

/* Wait for the compactor to go idle: no merge finished for 3 s. efs_kv_lsm_quiesce is not usable: it
 * spins while n_l0 >= 4 even when no key range qualifies for a merge. */
static void settle(struct efs_kv *kv)
{
    struct efs_kv_lsm_stats a = {0}, b = {0};
    do {
        efs_kv_lsm_stats(kv, &a);
        sleep(3);
        efs_kv_lsm_stats(kv, &b);
    } while (a.compactions != b.compactions || a.n_l0 != b.n_l0);
}

static void finish(struct prog *p)
{
    if (p->done) OK(efs_kv_lsm_sync_release(p->kv));
    prog_line(p, "LOADED");
    OK(efs_kv_lsm_flush(p->kv));
    settle(p->kv);
    prog_line(p, "DONE");
    efs_kv_lsm_close(p->kv);
}

static int nosync;

static struct efs_kv *open_store(const char *dir)
{
    struct efs_kv_lsm_cfg cfg;
    memset(&cfg, 0, sizeof(cfg)); /* as raft_host.c: SYNC, every default */
    cfg.sync_mode = EFS_KV_LSM_SYNC;
    if (nosync) {
        cfg.sync_mode = EFS_KV_LSM_NOSYNC;
        printf("NOSYNC\n");
    }
    double t = now_s();
    struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
    if (!kv) { fprintf(stderr, "FAIL open %s\n", dir); exit(1); }
    printf("OPEN s=%.3f\n", now_s() - t);
    return kv;
}

/* ---- real creates ------------------------------------------------------ */

static void create_one(struct efs_kv *kv, uint64_t parent, const char *name, uint64_t seq, uint64_t now, uint64_t *ino)
{
    struct efs_meta_attrs at = {0, 0, now};
    struct efs_opid_req q = opid_of(seq);
    double t = now_s(), c = cpu_s();
    OK(efs_meta_apply_create_file_log_op(kv, &at, parent, S_IFREG | 0644, name, 0, -1, &q, ino));
    t_create += now_s() - t;
    t_create_cpu += cpu_s() - c;
}

static void load_real(const char *dir, struct plan *pl)
{
    struct efs_kv *kv = open_store(dir);
    struct prog p;
    base_setup(kv);
    prog_start(&p, dir, kv, pl->files);
    for (uint32_t i = 0; i < pl->ndirs; i++) {
        char name[16];
        efs_ino_t ino = 0;
        struct efs_meta_attrs at = {0, 0, T0 + 1 + i};
        struct efs_opid_req q = opid_of(i + 1);
        dir_name(i, name);
        OK(efs_meta_apply_mkdir_log_op(kv, &at, EFS_ROOT_INO, S_IFDIR | 0755, name, 0, -1, &q, &ino));
        if (ino != pl->ino[i]) { fprintf(stderr, "FAIL dir %u ino %" PRIu64 " plan %" PRIu64 "\n", i, ino, pl->ino[i]); exit(1); }
        if (i < pl->nbig) {
            OK(efs_meta_dir_begin_split(kv, ino));
            OK(efs_meta_dir_finish_hashed(kv, ino));
        }
    }
    printf("MKDIR dirs=%u s=%.1f\n", pl->ndirs, now_s() - p.t0);
    for (uint32_t i = 0; i < pl->ndirs; i++)
        for (uint64_t g = pl->base[i]; g < pl->base[i + 1]; g++) {
            char name[24];
            uint64_t ino;
            file_name(g, name);
            op_begin(&p);
            create_one(kv, pl->ino[i], name, pl->ndirs + g + 1, T0 + 1 + pl->ndirs + g, &ino);
            op_end(&p);
        }
    finish(&p);
}

struct snaprun { struct efs_kv_lsm_view *view; const char *out; pthread_t th; double t0, s; int done; };

static void *snap_export(void *arg)
{
    struct snaprun *x = arg;
    for (int g = 0; g <= 2; g += 2) {
        char path[2048];
        struct stat st;
        double t = now_s();
        snprintf(path, sizeof(path), "%s.g%d", x->out, g);
        OK(efs_kv_lsm_view_export(x->view, (uint8_t)g, path));
        OK(stat(path, &st) ? EFS_ERR_IO : EFS_OK);
        printf("SNAPRUN group=%d s=%.3f bytes=%" PRIu64 "\n", g, now_s() - t, (uint64_t)st.st_size);
    }
    x->s = now_s() - x->t0;
    __atomic_store_n(&x->done, 1, __ATOMIC_RELEASE);
    return NULL;
}

static void load_burst(const char *dir, struct plan *pl, uint64_t count, const char *snap_out)
{
    struct snaprun sx = {0};
    uint64_t before = count / 3, during = 0;
    double during_s = 0;
    struct efs_kv *kv = open_store(dir);
    struct prog p;
    uint64_t seq0 = (uint64_t)time(NULL) << 30; /* above every earlier run's opid window */
    /* A second burst on the same store continues the session's sequence. */
    char side[2048];
    uint64_t prev = 0;
    snprintf(side, sizeof(side), "%s.burst", dir);
    FILE *f = fopen(side, "r");
    if (f) { if (fscanf(f, "%" SCNu64, &prev) != 1) prev = 0; fclose(f); }
    f = fopen(side, "w");
    if (!f) { perror(side); exit(1); }
    fprintf(f, "%" PRIu64 "\n", prev + count);
    fclose(f);
    prog_start(&p, dir, kv, count);
    double t_start = now_s(), before_s = 0;
    for (uint64_t k = prev; k < prev + count; k++) {
        if (snap_out && p.done == before) {
            int rc;
            before_s = now_s() - t_start;
            sx.out = snap_out;
            sx.t0 = now_s();
            while ((rc = efs_kv_lsm_flush_nowait(kv)) == EFS_ERR_BUSY) usleep(1000);
            OK(rc);
            OK(efs_kv_lsm_view_pin(kv, &sx.view));
            OK(pthread_create(&sx.th, NULL, snap_export, &sx) ? EFS_ERR_IO : EFS_OK);
        }
        if (sx.view && !during_s && __atomic_load_n(&sx.done, __ATOMIC_ACQUIRE)) {
            during_s = now_s() - sx.t0;
            during = p.done - before;
        }
        char name[24];
        uint64_t ino;
        uint32_t i = pl->nbig + (uint32_t)(mix64(k ^ SALT) % (pl->ndirs - pl->nbig));
        snprintf(name, sizeof(name), "b%012" PRIu64, k);
        op_begin(&p);
        create_one(kv, pl->ino[i], name, seq0 + k, T0 + pl->ndirs + pl->files + 1 + k, &ino);
        op_end(&p);
    }
    if (sx.view) {
        if (!during_s) { during_s = now_s() - sx.t0; during = p.done - before; }
        int cut = !__atomic_load_n(&sx.done, __ATOMIC_ACQUIRE); /* creates ran out first */
        OK(pthread_join(sx.th, NULL) ? EFS_ERR_IO : EFS_OK);
        efs_kv_lsm_view_unpin(sx.view);
        printf("SNAPRUN before_rate=%.0f during_rate=%.0f during_creates=%" PRIu64
               " export_s=%.3f export_outlived_creates=%d\n",
               before / before_s, during / during_s, during, sx.s, cut);
    }
    finish(&p);
}

/* ---- bulk fill --------------------------------------------------------- */

struct row { uint64_t off; uint32_t klen, vlen, prio; };
struct rows { struct row *r; uint8_t *a; size_t n, cap, alen, acap; };

static __thread const uint8_t *sort_arena;

static void row_add(struct rows *rs, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl, uint32_t prio)
{
    if (rs->n == rs->cap) {
        rs->cap = rs->cap ? rs->cap * 2 : 1 << 16;
        rs->r = realloc(rs->r, rs->cap * sizeof(*rs->r));
    }
    while (rs->alen + kl + vl > rs->acap) {
        rs->acap = rs->acap ? rs->acap * 2 : 1 << 20;
        rs->a = realloc(rs->a, rs->acap);
    }
    if (!rs->r || !rs->a) { fprintf(stderr, "FAIL rows: out of memory\n"); exit(1); }
    rs->r[rs->n++] = (struct row){rs->alen, kl, vl, prio};
    memcpy(rs->a + rs->alen, k, kl);
    memcpy(rs->a + rs->alen + kl, v, vl);
    rs->alen += kl + vl;
}

static int row_cmp(const void *x, const void *y)
{
    const struct row *a = x, *b = y;
    uint32_t n = a->klen < b->klen ? a->klen : b->klen;
    int c = memcmp(sort_arena + a->off, sort_arena + b->off, n);
    if (c) return c;
    if (a->klen != b->klen) return a->klen < b->klen ? -1 : 1;
    return a->prio < b->prio ? -1 : a->prio > b->prio;
}

struct csr { uint64_t start[SHARDS + 1]; uint32_t *v; };

static struct plan *P;
static struct csr by_csh, by_dsh;
static struct rows base_rows[SHARDS];
static uint64_t *big_used; /* lane bits of each big dir */
static uint64_t root_used;
static const char *out_dir;
static uint64_t next_seq = 1, out_bytes, out_rows;
static int next_range = 270;

static int base_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)u;
    uint32_t s = ((uint32_t)k[0] << 8) | k[1];
    if (s >= SHARDS) { fprintf(stderr, "FAIL base row outside the shard space\n"); exit(1); }
    row_add(&base_rows[s], k, kl, v, vl, 0);
    return 0;
}

struct lane_acc { uint64_t n, now; };

static void put_dentry(struct rows *rs, uint32_t s, uint64_t parent, const char *name, uint64_t ino, uint32_t type)
{
    uint8_t k[EFS_KV_KEY_MAX], v[EFS_META_DENT_BYTES];
    uint32_t kl;
    struct efs_meta_dentry d;
    memset(&d, 0, sizeof(d));
    d.ino = ino;
    d.generation = 1;
    d.type = type;
    OK(efs_meta_pack_dentry(&d, v, sizeof(v)));
    OK(efs_kv_key_dentry(s, parent, name, k, &kl));
    row_add(rs, k, kl, v, sizeof(v), 1);
}

static void put_inode(struct rows *rs, uint32_t s, const struct efs_meta_row *r)
{
    uint8_t k[EFS_KV_KEY_MAX], v[EFS_META_INO_BYTES];
    uint32_t kl;
    OK(efs_meta_pack_inode(r, v, sizeof(v)));
    OK(efs_kv_key_inode(s, r->ino, k, &kl));
    row_add(rs, k, kl, v, sizeof(v), 1);
}

static void put_dseq(struct rows *rs, uint32_t s, uint64_t dir, uint8_t lane, uint64_t n)
{
    uint8_t k[EFS_KV_KEY_MAX], v[8];
    uint32_t kl;
    for (int i = 0; i < 8; i++) v[i] = (uint8_t)(n >> (56 - 8 * i));
    OK(efs_kv_key_dseq(s, dir, lane, k, &kl));
    row_add(rs, k, kl, v, 8, 1);
}

static void put_lane(struct rows *rs, uint32_t s, uint64_t dir, uint8_t lane, const struct lane_acc *a)
{
    uint8_t k[EFS_KV_KEY_MAX], v[EFS_META_LANE_BYTES];
    uint32_t kl;
    struct lane_rec l;
    memset(&l, 0, sizeof(l));
    l.max_mtime = l.max_ctime = a->now;
    l.seq = a->n;
    pack_lane(v, &l);
    OK(efs_kv_key_lane(s, dir, 1, lane, k, &kl));
    row_add(rs, k, kl, v, sizeof(v), 1);
}

static struct efs_meta_row new_row(uint64_t ino, uint32_t mode, uint32_t nlink, uint64_t parent, uint64_t now)
{
    struct efs_meta_row r;
    memset(&r, 0, sizeof(r));
    r.ino = ino;
    r.generation = 1;
    r.mode = mode;
    r.nlink = nlink;
    r.parent = parent;
    r.base_mtime = r.base_atime = r.base_ctime = now;
    return r;
}

/* Every row whose key starts with shard s, unsorted. */
static void gen_shard(struct rows *rs, uint32_t s)
{
    uint64_t files_here = 0, last_seq = 0, last_ino = 0, next_ino = first_ino(s) + P->ndirs_on[s] * SHARDS;

    rs->n = rs->alen = 0;
    for (size_t i = 0; i < base_rows[s].n; i++) {
        struct row *b = &base_rows[s].r[i];
        row_add(rs, base_rows[s].a + b->off, b->klen, base_rows[s].a + b->off + b->klen, b->vlen, 0);
    }

    /* directory inodes allocated here */
    for (uint64_t x = by_csh.start[s]; x < by_csh.start[s + 1]; x++) {
        uint32_t i = by_csh.v[x];
        uint64_t made = T0 + 1 + i;
        struct efs_meta_row r = new_row(P->ino[i], S_IFDIR | 0755, 2, EFS_ROOT_INO, made);
        if (i < P->nbig) {
            r.layout = EFS_META_LAYOUT_HASHED;
            r.layout_epoch = 1;
            r.used_shards = big_used[i];
        } else if (P->size[i]) {
            r.base_mtime = r.base_ctime = T0 + 1 + P->ndirs + P->base[i] + P->size[i] - 1;
            r.nents = P->size[i];
            put_dseq(rs, s, P->ino[i], 0, P->size[i]);
        }
        put_inode(rs, s, &r);
    }

    /* root's entries, lanes and witnesses that live here */
    struct lane_acc root[64] = {{0, 0}};
    for (uint64_t x = by_dsh.start[s]; x < by_dsh.start[s + 1]; x++) {
        uint32_t i = by_dsh.v[x];
        char name[16];
        dir_name(i, name);
        uint8_t lane = efs_kv_dir_lane(name);
        put_dentry(rs, s, EFS_ROOT_INO, name, P->ino[i], S_IFDIR);
        root[lane].n++;
        root[lane].now = T0 + 1 + i;
        last_seq = i + 1;
        last_ino = P->ino[i];
    }
    for (unsigned l = 0; l < 64; l++)
        if (root[l].n) {
            put_lane(rs, s, EFS_ROOT_INO, (uint8_t)l, &root[l]);
            put_dseq(rs, s, EFS_ROOT_INO, (uint8_t)l, root[l].n);
        }

    /* files: big dirs first (lowest dir index), then LOCAL dirs allocated here, in create order */
    for (uint32_t i = 0; i < P->nbig; i++) {
        struct lane_acc la[64] = {{0, 0}};
        uint32_t lshard[64];
        int any = 0;
        for (unsigned l = 0; l < 64; l++) {
            lshard[l] = efs_kv_lane_shard(P->ino[i], (uint8_t)l);
            any |= lshard[l] == s;
        }
        if (!any) continue;
        for (uint64_t g = P->base[i]; g < P->base[i + 1]; g++) {
            char name[24];
            file_name(g, name);
            uint8_t lane = efs_kv_dir_lane(name);
            if (lshard[lane] != s) continue;
            uint64_t ino = next_ino, now = T0 + 1 + P->ndirs + g;
            next_ino += SHARDS;
            struct efs_meta_row r = new_row(ino, S_IFREG | 0644, 1, P->ino[i], now);
            put_inode(rs, s, &r);
            put_dentry(rs, s, P->ino[i], name, ino, S_IFREG);
            la[lane].n++;
            la[lane].now = now;
            files_here++;
            if (P->ndirs + g + 1 > last_seq) { last_seq = P->ndirs + g + 1; last_ino = ino; }
        }
        for (unsigned l = 0; l < 64; l++)
            if (la[l].n) {
                put_lane(rs, s, P->ino[i], (uint8_t)l, &la[l]);
                put_dseq(rs, s, P->ino[i], (uint8_t)l, la[l].n);
            }
    }
    for (uint64_t x = by_csh.start[s]; x < by_csh.start[s + 1]; x++) {
        uint32_t i = by_csh.v[x];
        if (i < P->nbig) continue;
        for (uint64_t g = P->base[i]; g < P->base[i + 1]; g++) {
            char name[24];
            file_name(g, name);
            uint64_t ino = next_ino, now = T0 + 1 + P->ndirs + g;
            next_ino += SHARDS;
            struct efs_meta_row r = new_row(ino, S_IFREG | 0644, 1, P->ino[i], now);
            put_inode(rs, s, &r);
            put_dentry(rs, s, P->ino[i], name, ino, S_IFREG);
            files_here++;
            if (P->ndirs + g + 1 > last_seq) { last_seq = P->ndirs + g + 1; last_ino = ino; }
        }
    }

    uint64_t allocs = P->ndirs_on[s] + files_here;
    if (allocs) {
        uint8_t k[EFS_KV_KEY_MAX], vk[EFS_KV_KEY_MAX], v[8], vv[8];
        uint32_t kl, vl;
        for (int i = 0; i < 8; i++) {
            v[i] = (uint8_t)(next_ino >> (56 - 8 * i));
            vv[i] = (uint8_t)(allocs >> (56 - 8 * i));
        }
        OK(efs_kv_key_alloc(s, k, &kl));
        OK(efs_kv_key_ver(k, kl, vk, &vl));
        row_add(rs, k, kl, v, 8, 1);
        row_add(rs, vk, vl, vv, 8, 1);
    }
    if (last_seq) {
        uint8_t k[EFS_KV_KEY_MAX], v[EFS_OPID_VAL_MAX];
        uint32_t kl, vl = sizeof(v);
        struct efs_opid_req q = opid_of(last_seq);
        struct efs_opid_reply rep;
        memset(&rep, 0, sizeof(rep));
        rep.rc = EFS_OK;
        rep.ino = last_ino;
        OK(efs_opid_fold(NULL, 0, UUID, 1, &q, &rep, v, &vl));
        OK(efs_kv_key_opid(s, UUID, 1, k, &kl));
        row_add(rs, k, kl, v, vl, 1);
    }
    if (s == efs_kv_inode_shard(EFS_ROOT_INO)) {
        uint8_t k[EFS_KV_KEY_MAX];
        uint32_t kl;
        OK(efs_kv_key_inode(s, EFS_ROOT_INO, k, &kl));
        for (size_t i = 0; i < base_rows[s].n; i++) {
            struct row *b = &base_rows[s].r[i];
            if (b->klen != kl || memcmp(base_rows[s].a + b->off, k, kl)) continue;
            struct efs_meta_row r;
            OK(efs_meta_unpack_inode(base_rows[s].a + b->off + b->klen, b->vlen, &r));
            r.nlink = 2 + P->ndirs;
            r.used_shards = root_used;
            put_inode(rs, s, &r);
        }
    }
}

static void seg_finish(struct kv_seg_w **w)
{
    if (!*w) return;
    __atomic_add_fetch(&out_bytes, kv_seg_w_bytes(*w), __ATOMIC_RELAXED);
    OK(kv_seg_w_finish(*w));
    *w = NULL;
}

/* One compaction range per worker step, so files are cut as compaction cuts them. */
static void *bulk_worker(void *arg)
{
    uint64_t *seqs = NULL;
    size_t nseq = 0, cap = 0;
    struct rows rs = {0};
    (void)arg;
    for (;;) {
        int range = __atomic_fetch_sub(&next_range, 1, __ATOMIC_RELAXED);
        if (range < 0) break;
        uint32_t s0 = range < 256 ? (uint32_t)range : (uint32_t)(range - 255) * 256u;
        uint32_t s1 = range < 256 ? s0 + 1 : s0 + 256;
        struct kv_seg_w *w = NULL;
        for (uint32_t s = s0; s < s1; s++) {
            gen_shard(&rs, s);
            sort_arena = rs.a;
            qsort(rs.r, rs.n, sizeof(rs.r[0]), row_cmp);
            for (size_t i = 0; i < rs.n; i++) {
                struct row *r = &rs.r[i];
                /* equal keys: the last (highest prio) wins */
                if (i + 1 < rs.n && r->klen == rs.r[i + 1].klen &&
                    !memcmp(rs.a + r->off, rs.a + rs.r[i + 1].off, r->klen)) continue;
                if (w && kv_seg_w_bytes(w) >= KV_LSM_L1_TARGET) seg_finish(&w);
                if (!w) {
                    char path[2048];
                    uint64_t seq = __atomic_fetch_add(&next_seq, 1, __ATOMIC_RELAXED);
                    snprintf(path, sizeof(path), "%s/seg-%d-%010llu.sst", out_dir, 1, (unsigned long long)seq);
                    OK(kv_seg_w_open(path, &w));
                    if (nseq == cap) {
                        cap = cap ? cap * 2 : 1024;
                        seqs = realloc(seqs, cap * 8);
                        if (!seqs) { fprintf(stderr, "FAIL out of memory\n"); exit(1); }
                    }
                    seqs[nseq++] = seq;
                }
                OK(kv_seg_w_add(w, KV_OP_PUT, rs.a + r->off, r->klen, rs.a + r->off + r->klen, r->vlen));
                __atomic_add_fetch(&out_rows, 1, __ATOMIC_RELAXED);
            }
        }
        seg_finish(&w);
        fprintf(stderr, "range %d done\n", range);
    }
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static FILE *manifest;
    pthread_mutex_lock(&mu);
    if (!manifest) {
        char path[2048];
        snprintf(path, sizeof(path), "%s/MANIFEST.body", out_dir);
        manifest = fopen(path, "w");
        if (!manifest) { perror(path); exit(1); }
    }
    for (size_t i = 0; i < nseq; i++) fprintf(manifest, "1 %" PRIu64 "\n", seqs[i]);
    fflush(manifest);
    pthread_mutex_unlock(&mu);
    free(seqs);
    free(rs.r);
    free(rs.a);
    return NULL;
}

static void csr_build(struct csr *c, const uint16_t *shard_of, uint32_t n)
{
    uint64_t fill[SHARDS];
    memset(c->start, 0, sizeof(c->start));
    for (uint32_t i = 0; i < n; i++) c->start[shard_of[i] + 1]++;
    for (uint32_t s = 0; s < SHARDS; s++) { c->start[s + 1] += c->start[s]; fill[s] = c->start[s]; }
    c->v = xmalloc((size_t)n * 4);
    for (uint32_t i = 0; i < n; i++) c->v[fill[shard_of[i]]++] = i;
}

static void load_bulk(const char *dir, struct plan *pl, int threads)
{
    double t0 = now_s();
    P = pl;
    out_dir = dir;
    if (mkdir(dir, 0755)) { perror(dir); exit(1); } /* never write into an existing store */

    struct efs_kv *mem = efs_kv_mem_create();
    base_setup(mem);
    OK(efs_kv_scan(mem, base_cb, NULL));

    uint16_t *csh = xmalloc(pl->ndirs * 2ull), *dsh = xmalloc(pl->ndirs * 2ull);
    for (uint32_t i = 0; i < pl->ndirs; i++) {
        char name[16];
        dir_name(i, name);
        csh[i] = (uint16_t)efs_kv_inode_shard(pl->ino[i]);
        dsh[i] = (uint16_t)efs_kv_lane_shard(EFS_ROOT_INO, efs_kv_dir_lane(name));
        root_used |= 1ull << efs_kv_dir_lane(name);
    }
    csr_build(&by_csh, csh, pl->ndirs);
    csr_build(&by_dsh, dsh, pl->ndirs);
    big_used = xmalloc(pl->nbig * 8ull + 8);
    for (uint32_t i = 0; i < pl->nbig; i++) {
        big_used[i] = 0;
        for (uint64_t g = pl->base[i]; g < pl->base[i + 1]; g++) {
            char name[24];
            file_name(g, name);
            big_used[i] |= 1ull << efs_kv_dir_lane(name);
        }
    }

    pthread_t th[64];
    if (threads < 1 || threads > 64) threads = 16;
    for (int i = 0; i < threads; i++)
        if (pthread_create(&th[i], NULL, bulk_worker, NULL)) { perror("pthread_create"); exit(1); }
    for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);

    /* MANIFEST as kv_manifest_write does: header, one line per segment, fsync, rename, dir fsync. */
    char body[2048], tmp[2048], path[2048], line[128];
    snprintf(body, sizeof(body), "%s/MANIFEST.body", dir);
    snprintf(tmp, sizeof(tmp), "%s/MANIFEST.tmp", dir);
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *in = fopen(body, "r"), *out = fopen(tmp, "w");
    if (!in || !out) { perror("MANIFEST"); exit(1); }
    fprintf(out, "KVLSM1 %" PRIu64 "\n", next_seq);
    while (fgets(line, sizeof(line), in)) fputs(line, out);
    fclose(in);
    if (fflush(out) || fsync(fileno(out)) || fclose(out) || rename(tmp, path)) { perror(path); exit(1); }
    unlink(body);
    int fd = open(dir, O_RDONLY | O_DIRECTORY);
    if (fd < 0 || fsync(fd)) { perror(dir); exit(1); }
    close(fd);
    printf("DONE bulk files=%" PRIu64 " dirs=%u rows=%" PRIu64 " bytes=%" PRIu64 " segments=%" PRIu64
           " s=%.1f wr_total=%" PRIu64 " peak_rss_kb=%" PRIu64,
           pl->files, pl->ndirs, out_rows, out_bytes, next_seq - 1, now_s() - t0,
           proc_val("/proc/self/io", "write_bytes:"), proc_val("/proc/self/status", "VmHWM:"));
    seg_report(dir);
    printf("\n");
}

/* Snapshot export of both groups, timed: what a new follower must receive. Also the row diff:
 * two stores with the same rows export byte-identical files. */
static void export_store(const char *dir, const char *prefix)
{
    struct efs_kv *kv = open_store(dir);
    OK(efs_kv_lsm_flush(kv));
    settle(kv);
    for (int group = 0; group <= 2; group += 2) {
        struct efs_kv_lsm_view *v = NULL;
        char path[2048];
        struct stat st;
        uint8_t nb[4] = {0};
        snprintf(path, sizeof(path), "%s.g%d", prefix, group);
        double t = now_s();
        uint64_t rd = proc_val("/proc/self/io", "rchar:"), disk = proc_val("/proc/self/io", "read_bytes:");
        OK(efs_kv_lsm_view_pin(kv, &v));
        OK(efs_kv_lsm_view_export(v, (uint8_t)group, path));
        t = now_s() - t;
        rd = proc_val("/proc/self/io", "rchar:") - rd;
        disk = proc_val("/proc/self/io", "read_bytes:") - disk;
        efs_kv_lsm_view_unpin(v);
        if (stat(path, &st)) { perror(path); exit(1); }
        FILE *f = fopen(path, "r");
        if (!f || fread(nb, 1, 4, f) != 4) { perror(path); exit(1); }
        fclose(f);
        printf("EXPORT group=%d s=%.3f bytes=%lld rows=%u peak_rss_kb=%" PRIu64
               " rchar=%" PRIu64 " read_bytes=%" PRIu64 "\n", group, t,
               (long long)st.st_size, (unsigned)efs_load_le32(nb), proc_val("/proc/self/status", "VmHWM:"), rd, disk);
    }
    efs_kv_lsm_close(kv);
}

void kvs_bulk(const char *dir, struct plan *pl, int threads) { load_bulk(dir, pl, threads); }
void kvs_export(const char *dir, const char *prefix) { export_store(dir, prefix); }

/* efs-kv-bench load ...: argv[0] is "load". */
int kvs_load_main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "export")) { export_store(argv[2], argv[3]); return 0; }
    if (argc < 5) {
        fprintf(stderr, "usage: efs-kv-bench load real|bulk|burst|burst-nosync DIR FILES BIGDIRS "
                        "[THREADS | COUNT [SNAPOUT]]\n       efs-kv-bench load export DIR OUT\n");
        return 2;
    }
    static struct plan pl;
    plan_build(&pl, strtoull(argv[3], NULL, 0), (uint32_t)strtoul(argv[4], NULL, 0));
    printf("PLAN files=%" PRIu64 " dirs=%u bigdirs=%u\n", pl.files, pl.ndirs, pl.nbig);
    fflush(stdout);
    nosync = !strcmp(argv[1], "burst-nosync"); /* control arm: no WAL fsync; segments still sync */
    if (!strcmp(argv[1], "real")) load_real(argv[2], &pl);
    else if (!strcmp(argv[1], "bulk")) load_bulk(argv[2], &pl, argc > 5 ? atoi(argv[5]) : 16);
    else if (!strncmp(argv[1], "burst", 5) && argc > 5)
        load_burst(argv[2], &pl, strtoull(argv[5], NULL, 0), argc > 6 ? argv[6] : NULL);
    else return 2;
    return 0;
}
