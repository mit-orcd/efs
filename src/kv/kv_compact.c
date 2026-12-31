/* Turning the memtable into segments, and segments into fewer segments.
 *
 * Flush writes the memtable as one L0 segment per key[0] range. Those
 * files do not overlap, so a read skips every L0 whose range misses the
 * key, and compaction merges one range plus the L1 segments that overlap
 * it. A segment left by an older flush that itself spans several ranges
 * is still compacted whole, and the output is split on the range boundary
 * so the next cycle is narrow. L1 segments stay disjoint. Both publish
 * by writing the MANIFEST, which is the only authority on which segment
 * files are live; the old files are unlinked once nothing still pins them.
 *
 * kv_flush_locked and kv_maybe_flush_locked are called with l->mu held.
 * kv_compact_locked is too, but async=1 drops the lock for the merge:
 * segment files are immutable, so the compactor reads private opens of
 * them and only the manifest swap needs the lock. The background thread
 * is what production uses; the synchronous call remains for tests and
 * for the case where the thread failed to start. */

#include <errno.h>
#include "kv_lsm_internal.h"
#include "efs/telemetry.h"

#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include "efs/fault_exit.h"

/* Fault hooks, compiled only with -DEFS_FAULTS=1. W23 stalled compactor (the
 * stalled-compactor test, tests/measure/w23_stalled_compactor.sh). A
 * process started with EFS_FAULT_COMPACT_STALL=1 parks its compactor
 * between iterations — holding neither l->mu nor a pinned view — while
 * the fault file exists. Memtable flushes to L0 continue; only the
 * L0->L1 and L0->L0 merges stop. Removing the file releases it. */
#if EFS_FAULTS
#define KV_FAULT_COMPACT_FILE "/tmp/efs/fault"
static const char *fault_compact_file(void)
{
    const char *v = getenv("EFS_FAULT_COMPACT_FILE");
    return v && v[0] ? v : KV_FAULT_COMPACT_FILE;
}
static int fault_compact_stall_on(void)
{
    const char *v = getenv("EFS_FAULT_COMPACT_STALL");

    return v && v[0] && !(v[0] == '0' && !v[1]);
}

/* EFS_FAULT_COMPACT_DIE=N exits after the Nth finished output segment, before
 * the manifest rename (tests/faults/test_kv_compact_crash). Recovery must
 * still serve every key. A normal build has no such exit (K24). */
static void compact_maybe_die(void)
{
    const char *e = getenv("EFS_FAULT_COMPACT_DIE");
    static uint32_t n;

    if (!e || !e[0])
        return;
    n++;
    if ((uint32_t)atoi(e) == n)
        efs_fault_exit(99);
}
#else
#define compact_maybe_die() ((void)0)
#endif

/* Range ids: kv_key_range / KV_RANGE_N in kv_lsm_internal.h (the point
 * get filters segments by the same ids). */
#define key_range kv_key_range

static void flush_drop_new(struct kv_lsm *l, struct seg_slot *neu, uint32_t n)
{
    uint32_t i;

    for (i = 0; i < n; i++) {
        char path[KV_LSM_PATH_MAX + 64];

        kv_seg_path(l, 0, neu[i].seq, path, sizeof(path));
        if (neu[i].seg)
            kv_seg_close(neu[i].seg);
        unlink(path);
    }
}

static uint64_t mono_ms(void);

/* Independent immutable outputs may share the device's durability epoch.
 * Every file still runs the unchanged checked finish/fsync/rename. Bound
 * live writers/threads, join all accepted jobs even on error, and publish
 * no segment until the entire flush has succeeded. No user-facing mode. */
#define KV_FLUSH_FINISH_MAX 16u
struct kv_flush_job {
    struct kv_seg_w *writer;
    uint32_t slot;
    int rc;
};

static void *kv_flush_finish_one(void *arg)
{
    struct kv_flush_job *job = arg;
    job->rc = kv_seg_w_finish(job->writer); /* consumes writer on every result */
    return NULL;
}

/* A new file is read back before it replaces its inputs or the WAL: the open alone serves a file whose last block
 * cannot be read. */
static int seg_open_new(struct kv_lsm *l, const char *path, struct kv_seg **out)
{
    const uint8_t *lk = NULL;
    uint32_t ll = 0;
    struct kv_seg *seg = NULL;
    int rc = kv_seg_open(path, &seg);

    if (rc == EFS_OK)
        rc = kv_seg_last_key(seg, &lk, &ll);
    if (rc == EFS_OK) {
        *out = seg;
        return EFS_OK;
    }
    kv_seg_close(seg);
    if (rc == EFS_ERR_IO || rc == EFS_ERR_PROTO) /* a read has no "no space" case; no memory says nothing */
        __atomic_store_n(&l->store_bad, 1, __ATOMIC_RELEASE);
    return rc;
}

static int kv_flush_finish_jobs(struct kv_lsm *l, struct seg_slot *neu,
                                 struct kv_flush_job *jobs, uint32_t count)
{
    pthread_t threads[KV_FLUSH_FINISH_MAX];
    int started[KV_FLUSH_FINISH_MAX] = {0}, rc = EFS_OK;
    char path[KV_LSM_PATH_MAX + 64];

    for (uint32_t i = 0; i < count; i++) {
        if (count > 1 && pthread_create(&threads[i], NULL, kv_flush_finish_one, &jobs[i]) == 0)
            started[i] = 1;
        else
            (void)kv_flush_finish_one(&jobs[i]); /* resource failure: same checked finish */
    }
    for (uint32_t i = 0; i < count; i++) {
        if (started[i] && pthread_join(threads[i], NULL) != 0) {
            /* These are our joinable children, never self or transferred.
             * A broken join invariant cannot release their borrowed jobs
             * or let the manifest publish without a completion proof. */
            /* sync: the process aborts next; a queued line would be lost */
            fprintf(stderr, "kv-flush: cannot join owned finish job; refusing publication\n");
            abort();
        }
        jobs[i].writer = NULL;
        if (rc == EFS_OK && jobs[i].rc != EFS_OK)
            rc = jobs[i].rc;
    }
    if (rc != EFS_OK)
        return rc;
    for (uint32_t i = 0; i < count; i++) {
        uint32_t slot = jobs[i].slot;
        struct kv_seg *seg = NULL;
        kv_seg_path(l, 0, neu[slot].seq, path, sizeof(path));
        rc = seg_open_new(l, path, &seg);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_NOMEM)
                efs_telemetry_log(0, "kv-flush: no memory to read back %s: this server takes no more metadata changes"
                        " until it is restarted\n", path);
            return rc;
        }
        seg_slot_set(&neu[slot], seg);
        neu[slot].level = 0;
    }
    return EFS_OK;
}

static void compact_kick(struct kv_lsm *l);

/* The L0 files of one frozen memtable, one per key range, newest sequence first at publication. Runs without
 * mu: imm does not change and the ids are reserved. */
static int flush_write(struct kv_lsm *l, const struct kv_imm *im, struct seg_slot *neu, uint32_t *out_n,
                       uint64_t seq)
{
    char path[KV_LSM_PATH_MAX + 64];
    struct kv_seg_w *w = NULL;
    struct kv_flush_job jobs[KV_FLUSH_FINISH_MAX] = {0};
    uint32_t njobs = 0, nneu = 0, i;
    int cur = -1, rc = EFS_OK;

    for (i = 0; i < im->mt.n; i++) {
        struct kv_ent *e = im->mt.e[i];
        int r = key_range(e->key, e->klen);

        if (r != cur) {
            if (w) {
                jobs[njobs++] = (struct kv_flush_job){.writer=w, .slot=nneu++};
                w = NULL;
                if (njobs == KV_FLUSH_FINISH_MAX) {
                    rc = kv_flush_finish_jobs(l, neu, jobs, njobs);
                    njobs = 0;
                    if (rc != EFS_OK)
                        goto fail;
                }
            }
            neu[nneu].seq = seq++;
            kv_seg_path(l, 0, neu[nneu].seq, path, sizeof(path));
            rc = kv_seg_w_open(path, &w);
            if (rc != EFS_OK) {
                if (rc == EFS_ERR_IO)
                    kv_note_bad(&l->store_bad);
                goto fail;
            }
            kv_seg_w_note(w, &l->store_bad);
            cur = r;
        }
        rc = kv_seg_w_add(w, e->op, e->key, e->klen, e->val, e->vlen);
        if (rc != EFS_OK) {
            kv_seg_w_abort(w);
            w = NULL;
            goto fail;
        }
    }
    if (w)
        jobs[njobs++] = (struct kv_flush_job){.writer=w, .slot=nneu++};
    if (njobs) {
        rc = kv_flush_finish_jobs(l, neu, jobs, njobs);
        njobs = 0;
        if (rc != EFS_OK)
            goto fail;
    }
    *out_n = nneu;
    return EFS_OK;

fail:
    /* Queued jobs have not started until finish_jobs; a returned cohort
     * already joined every child and consumed every writer. */
    for (uint32_t j = 0; j < njobs; j++)
        if (jobs[j].writer)
            kv_seg_w_abort(jobs[j].writer);
    *out_n = nneu;
    return rc;
}

/* One flush, on the flush thread: segments, the log synced through what they hold, L0 and MANIFEST, then the
 * older log files. imm stays a read source until the end; after a failure it stays for good and the engine
 * refuses writes (the log has every record). */
static void flush_one(struct kv_lsm *l, struct kv_imm *im)
{
    struct seg_slot neu[KV_RANGE_N];
    uint32_t nneu = 0, i, runs = 0;
    int prev = -1, rc = EFS_OK, published = 0;
    uint64_t t0 = mono_ms(), t_io, first;

    for (i = 0; i < im->mt.n; i++) {
        int r = key_range(im->mt.e[i]->key, im->mt.e[i]->klen);

        if (r != prev) {
            runs++;
            prev = r;
        }
    }
    if (runs > KV_RANGE_N)
        rc = EFS_ERR_PROTO; /* ranges ascend with the keys */
    memset(neu, 0, sizeof(neu));
    lsm_lock(l);
    first = l->next_seq;
    l->next_seq += runs;
    lsm_unlock(l);
    if (rc == EFS_OK)
        rc = flush_write(l, im, neu, &nneu, first);
    t_io = mono_ms() - t0;
    /* Segments about to be durable may hold records the log has not synced. Without this a power loss could
     * replay a shorter log over newer segments. */
    if (rc == EFS_OK)
        rc = kv_wal_sync_prefix(l->wal, im->upto);
    lsm_lock(l);
    if (rc == EFS_OK) {
        while (l->manifest_busy)
            lsm_cond_wait(l, &l->cv);
        rc = kv_l0_reserve(l, l->n_l0 + nneu);
    }
    if (rc == EFS_OK) {
        if (nneu && l->n_l0)
            memmove(&l->l0[nneu], &l->l0[0], l->n_l0 * sizeof(l->l0[0]));
        for (i = 0; i < nneu; i++)
            l->l0[i] = neu[nneu - 1 - i];
        l->n_l0 += nneu;
        published = 1;
        im->in_l0 = 1;
        kv_views_publish(l, neu, nneu);
        kv_candidates_changed(l);
        memcpy(l->query_flushed, im->query, sizeof(l->query_flushed));
        /* Until imm goes, readers find the rows in both it and the new L0 files, with identical values. */
        rc = kv_manifest_publish(l, 1);
    }
    lsm_unlock(l);
    if (rc == EFS_OK && im->switched)
        rc = kv_wal_drop_old(l->wal);
    if (rc == EFS_OK) {
        rc = kv_wal_prepare_next(l->wal); /* so the next freeze finds it */
        /* Its failing open or directory sync leaves errno. A failed log barrier or old-log removal is the WAL's own
         * sticky state; the segment and MANIFEST writers note their errors where they fail. */
        if (rc == EFS_ERR_IO)
            kv_note_bad(&l->store_bad);
    }
    if (!published)
        flush_drop_new(l, neu, nneu);
    const uint64_t ms = mono_ms() - t0;
    const uint64_t bytes = im->mt.bytes;
    lsm_lock(l);
    if (rc == EFS_OK) {
        l->done_gen = im->gen;
        l->imm = NULL;
        __atomic_add_fetch(&l->flushes, 1, __ATOMIC_RELAXED);
        uint32_t l0max = l->cfg.l0_max ? l->cfg.l0_max : KV_LSM_L0_DEFAULT;
        if (l->n_l0 >= l0max && l->compact_started)
            compact_kick(l);
    } else {
        l->io_failed = 1;
        l->flush_rc = rc;
    }
    const uint32_t n_l0 = l->n_l0;
    pthread_cond_broadcast(&l->cv);
    lsm_unlock(l);
    if (rc == EFS_OK)
        kv_imm_unref(im); /* the engine's reference; views may keep it */
    if (ms >= 100 || rc != EFS_OK)
        efs_telemetry_log(0, "kv-flush: files=%u io_ms=%llu manifest_ms=%llu rc=%d\n", nneu,
                (unsigned long long)t_io, (unsigned long long)(ms - t_io), rc);
    const char *observe = getenv("EFS_RAFT_OBS");
    if (observe && !strcmp(observe, "1") && ms >= 20)
        efs_telemetry_log(0, "kv-flush-prof: bytes=%llu ms=%llu l0=%u rc=%d\n",
                (unsigned long long)bytes, (unsigned long long)ms, n_l0, rc);
}

/* True when seg's key range intersects [lo,hi]. */
static int overlaps(struct kv_seg *seg, const uint8_t *lo, uint32_t lol,
                    const uint8_t *hi, uint32_t hil)
{
    const uint8_t *fk = NULL, *lk = NULL;
    uint32_t fl = 0, ll = 0;

    /* Fails only for a segment with no block, which open refuses: "apart" is then true. */
    if (kv_seg_first_key(seg, &fk, &fl) != EFS_OK)
        return 0;
    /* The caller reads a negative result as the error. */
    _Static_assert(EFS_ERR_IO < 0 && EFS_ERR_NOMEM < 0 && EFS_ERR_PROTO < 0 && EFS_ERR_NOT_FOUND < 0,
                   "overlaps() returns an error code");
    /* Unknown is neither "apart" nor "overlapping": either guess can put two level 1 segments over one range.
     * The compaction fails instead. */
    int rc = kv_seg_last_key(seg, &lk, &ll);
    if (rc != EFS_OK)
        return rc;
    return kv_key_cmp(fk, fl, hi, hil) <= 0 && kv_key_cmp(lk, ll, lo, lol) >= 0;
}

struct compact_ctx {
    struct kv_lsm *l;
    struct kv_seg_w *w;
    uint64_t seq;
    uint64_t bytes;
    struct seg_slot *out;
    uint32_t n_out;
    uint32_t out_cap;
    int range;
    int out_level; /* 1 = L1 rewrite; 0 = D13 L0 fold */
    int rc;
};

static int compact_out_slot(struct compact_ctx *c)
{
    struct seg_slot *p;
    uint32_t ncap;

    if (c->n_out < c->out_cap)
        return EFS_OK;
    ncap = c->out_cap ? c->out_cap * 2u : 8u;
    if (ncap < c->n_out + 1)
        ncap = c->n_out + 1;
    p = realloc(c->out, (size_t)ncap * sizeof(*p));
    if (!p)
        return EFS_ERR_NOMEM;
    memset(p + c->out_cap, 0, (size_t)(ncap - c->out_cap) * sizeof(*p));
    c->out = p;
    c->out_cap = ncap;
    return EFS_OK;
}

struct seg_id {
    int level;
    uint64_t seq;
};

static uint64_t take_seq(struct kv_lsm *l)
{
    uint64_t s;

    /* Recursive mutex: a synchronous compact already holds l->mu. */
    lsm_lock(l);
    s = l->next_seq++;
    lsm_unlock(l);
    return s;
}

static uint64_t mono_ms(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
}

static int id_has(const struct seg_id *d, uint32_t n, int level, uint64_t seq)
{
    uint32_t i;

    for (i = 0; i < n; i++)
        if (d[i].level == level && d[i].seq == seq)
            return 1;
    return 0;
}

static int compact_emit(struct compact_ctx *c, uint8_t op, const uint8_t *key,
                        uint32_t klen, const uint8_t *val, uint32_t vlen)
{
    char path[KV_LSM_PATH_MAX + 64];
    int rc;

    /* An L0 fold is one file. Splitting it could leave the file count
     * unchanged and the compactor would spin. */
    if (c->w && ((c->out_level != 0 &&
                  kv_seg_w_bytes(c->w) >= KV_LSM_L1_TARGET) ||
                 c->range != key_range(key, klen))) {
        c->bytes += kv_seg_w_bytes(c->w);
        rc = kv_seg_w_finish(c->w);
        c->w = NULL;
        if (rc != EFS_OK)
            return rc;
        compact_maybe_die();
        c->n_out++;
    }
    if (!c->w) {
        rc = compact_out_slot(c);
        if (rc != EFS_OK)
            return rc;
        c->range = key_range(key, klen);
        c->seq = take_seq(c->l);
        c->out[c->n_out].seq = c->seq;
        c->out[c->n_out].level = c->out_level;
        kv_seg_path(c->l, c->out_level, c->seq, path, sizeof(path));
        rc = kv_seg_w_open(path, &c->w);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_IO)
                kv_note_bad(&c->l->store_bad);
            return rc;
        }
        kv_seg_w_note(c->w, &c->l->store_bad);
    }
    return kv_seg_w_add(c->w, op, key, klen, val, vlen);
}

/* Lowest index wins a tie: L0 is appended newest-first, then L1.
 * The linear scan used strict <, so that source supplies the value. */
static int cm_before(const struct msrc *src, uint32_t a, uint32_t b)
{
    int c = kv_key_cmp(src[a].key, src[a].klen, src[b].key, src[b].klen);

    if (c != 0)
        return c < 0;
    return a < b;
}

static void cm_swap(uint32_t *h, uint32_t i, uint32_t j)
{
    uint32_t t = h[i];

    h[i] = h[j];
    h[j] = t;
}

static void cm_sift_up(uint32_t *h, const struct msrc *src, uint32_t i)
{
    while (i > 0) {
        uint32_t p = (i - 1) / 2;

        if (!cm_before(src, h[i], h[p]))
            break;
        cm_swap(h, i, p);
        i = p;
    }
}

static void cm_sift_down(uint32_t *h, uint32_t n, const struct msrc *src,
                         uint32_t i)
{
    for (;;) {
        uint32_t l = i * 2 + 1;
        uint32_t r = l + 1;
        uint32_t best = i;

        if (l < n && cm_before(src, h[l], h[best]))
            best = l;
        if (r < n && cm_before(src, h[r], h[best]))
            best = r;
        if (best == i)
            break;
        cm_swap(h, i, best);
        i = best;
    }
}

static void cm_push(uint32_t *h, uint32_t *n, const struct msrc *src,
                    uint32_t idx)
{
    h[*n] = idx;
    cm_sift_up(h, src, *n);
    (*n)++;
}

static uint32_t cm_pop(uint32_t *h, uint32_t *n, const struct msrc *src)
{
    uint32_t top = h[0];

    (*n)--;
    if (*n > 0) {
        h[0] = h[*n];
        cm_sift_down(h, *n, src, 0);
    }
    return top;
}

/* K545: an input whose last key cannot be read at the range step is unreadable like any other. */
static void range_unread(struct kv_lsm *l, struct kv_seg *seg, int rc)
{
    const char *path = kv_seg_filepath(seg), *name = strrchr(path, '/');

    if (rc != EFS_ERR_IO && rc != EFS_ERR_PROTO)
        return;
    snprintf(l->bad_seg, sizeof(l->bad_seg), "%s", name ? name + 1 : path);
    __atomic_store_n(&l->store_bad, 1, __ATOMIC_RELEASE);
}

/* A failed input is named: the compaction keeps its inputs and somebody has to find the bad one. */
static void cm_failed(struct kv_lsm *l, const struct seg_id *drop, uint32_t i, int rc)
{
    char path[KV_LSM_PATH_MAX + 64];

    kv_seg_path(l, drop[i].level, drop[i].seq, path, sizeof(path));
    efs_telemetry_log(0, "kv-compact: segment %s: rc=%d\n", path, rc);
    if (rc == EFS_ERR_IO || rc == EFS_ERR_PROTO) /* K545: an unreadable input, wherever it is met */
        __atomic_store_n(&l->store_bad, 1, __ATOMIC_RELEASE);
}

/* K503: an input is a source with no reader until it is at the top of the heap, and again after its last row. */
static int cm_open(struct kv_lsm *l, const struct seg_id *drop, struct kv_seg **priv, struct msrc *src, uint32_t i)
{
    struct msrc *s = &src[i];
    char path[KV_LSM_PATH_MAX + 64];
    int rc;

    if (s->it)
        return EFS_OK;
    kv_seg_path(l, drop[i].level, drop[i].seq, path, sizeof(path));
    rc = kv_seg_open(path, &priv[i]);
    if (rc == EFS_OK)
        rc = kv_seg_iter_open(priv[i], &s->it); /* the held-compaction test parks here */
    if (rc == EFS_OK)
        rc = kv_seg_merge_first(s->it, s->key, s->klen, &s->key, &s->klen, &s->val, &s->vlen, &s->op);
    if (rc != EFS_OK)
        cm_failed(l, drop, i, rc);
    return rc;
}

static int cm_advance(struct kv_lsm *l, const struct seg_id *drop, struct kv_seg **priv, struct msrc *src,
                      uint32_t i)
{
    int rc = kv_msrc_advance(l, &src[i], NULL, 0);

    if (rc != EFS_OK) {
        cm_failed(l, drop, i, rc);
    } else if (src[i].done) {
        kv_seg_iter_close(src[i].it);
        src[i].it = NULL;
        kv_seg_close(priv[i]);
        priv[i] = NULL;
    }
    return rc;
}

/* Merges one key[0] range of L0, plus the L1 segments overlapping it,
 * into fresh L1 runs. A wide L0 (several ranges in one file) still pulls
 * every L0 so the old shape drains in one pass. Caller holds l->mu.
 * async=1 releases it across the file merge. */
int kv_compact_locked(struct kv_lsm *l, int async)
{
    struct msrc *src = NULL;
    struct kv_seg **priv = NULL;
    struct kv_seg **pin = NULL; /* K503: the live inputs: their first keys, and no unlink before they are read */
    struct seg_id *drop = NULL;
    struct seg_slot *keep = NULL;
    struct seg_slot *nl0 = NULL;
    struct seg_slot *doomed = NULL;
    struct seg_slot *nl1 = NULL;
    struct compact_ctx c;
    uint32_t *heap = NULL;
    const uint8_t *lo = NULL, *hi = NULL;
    uint32_t lol = 0, hil = 0;
    uint32_t nsrc = 0, n_drop = 0, n_keep = 0, n_doomed = 0, hn = 0, i, j;
    uint32_t n_l0_in = 0, cap = 0;
    int rc = EFS_OK;
    int have_range = 0;
    int held = 1;
    int wide = 0;
    int chosen = -1;
    uint64_t l0b[KV_RANGE_N], l1b[KV_RANGE_N];
    uint32_t l0n[KV_RANGE_N], oldest[KV_RANGE_N];
    uint32_t skip_l0 = UINT32_MAX;
    uint32_t l0max;
    int over_files;
    int l0_only;
    uint64_t t0;

    l->bad_seg[0] = 0;

    if (l->n_l0 == 0)
        return EFS_OK;
    memset(&c, 0, sizeof(c));
    memset(l0b, 0, sizeof(l0b));
    memset(l1b, 0, sizeof(l1b));
    memset(l0n, 0, sizeof(l0n));
    l0max = l->cfg.l0_max ? l->cfg.l0_max : KV_LSM_L0_DEFAULT;
    /* D13: past the file cap, fold one range's L0 files into a single
     * L0 file and do not read its L1. The 1/8 rule (and the 1 GiB byte
     * cap) stay the only merges that rewrite L1. */
    over_files = l->n_l0 >= l0max;
    l0_only = 0;
    c.l = l;
    c.range = -1;
    n_l0_in = l->n_l0;
    for (i = 0; i < l->n_l0; i++) {
        const uint8_t *fk = NULL, *lk = NULL;
        uint32_t fl = 0, ll = 0;
        int rlo, rhi;

        /* the first key has been in memory since the open: this fails only for a file with no block */
        if (kv_seg_first_key(l->l0[i].seg, &fk, &fl) != EFS_OK)
            continue;
        rc = kv_seg_last_key(l->l0[i].seg, &lk, &ll);
        if (rc != EFS_OK) {
            range_unread(l, l->l0[i].seg, rc);
            return rc;
        }
        rlo = key_range(fk, fl);
        rhi = key_range(lk, ll);
        if (rlo != rhi)
            wide = 1;
        else if (rlo >= 0 && rlo < KV_RANGE_N) {
            l0b[rlo] += kv_seg_data_bytes(l->l0[i].seg);
            l0n[rlo]++;
            oldest[rlo] = i; /* MANIFEST order is newest first, not sequence order. */
        }
    }
    if (!wide) {
        uint64_t best = 0;
        int over_bytes = kv_l0_bytes(l) >= kv_l0_cap(l);
        int r;

        for (i = 0; i < l->n_l1; i++) {
            const uint8_t *fk = NULL, *lk = NULL;
            uint32_t fl = 0, ll = 0;
            int rlo, rhi;

            if (kv_seg_first_key(l->l1[i].seg, &fk, &fl) != EFS_OK)
                continue;
            if (kv_seg_last_key(l->l1[i].seg, &lk, &ll) != EFS_OK)
                continue;
            rlo = key_range(fk, fl);
            rhi = key_range(lk, ll);
            if (rlo == rhi && rlo >= 0 && rlo < KV_RANGE_N)
                l1b[rlo] += kv_seg_data_bytes(l->l1[i].seg);
        }
        for (r = 0; r < KV_RANGE_N; r++) {
            int eighth = l0b[r] > 0 &&
                         (l1b[r] == 0 || l0b[r] * 8 >= l1b[r]);
            int bytes = over_bytes && l0b[r] > 0;

            if ((eighth || bytes) && l0b[r] > best) {
                best = l0b[r];
                chosen = r;
            }
        }
        /* The file-cap fold is only used when no range already qualifies
         * for an L1 rewrite. Doing the L1 rewrite first also drops files. */
        if (chosen < 0) {
            uint32_t bn = 0;
            int pick = -1;

            /* A small flush should not copy a large older run on every
             * pass. Keep at most one such run per range, and only for
             * ordinary background folds. Explicit drains, a configured
             * file cap and global file pressure retain full folds. */
            int tiers = async && !l->cfg.l0_max && !l->compact_drains &&
                        l->n_l0 < KV_RANGE_N;
            int deferred = 0;
            for (r = 0; r < KV_RANGE_N; r++) {
                if (!over_files || l0n[r] < 2)
                    continue;
                uint32_t inputs = l0n[r], skip = UINT32_MAX;
                if (tiers) {
                    uint64_t base = kv_seg_data_bytes(l->l0[oldest[r]].seg);
                    if (base >= (1u << 20) && l0b[r] - base <= base / 8) {
                        /* Leave up to two updates beside the base. Fold
                         * on the third so each small flush need not copy
                         * the entire accumulated update. */
                        if (inputs <= 3) {
                            deferred = 1;
                            continue;
                        }
                        skip = oldest[r];
                        inputs--;
                    }
                }
                if (pick < 0 || inputs > bn ||
                    (inputs == bn && l0b[r] > l0b[pick])) {
                    bn = inputs;
                    pick = r;
                    skip_l0 = skip;
                }
            }
            if (pick < 0 && !deferred)
                l->compact_idle = 1; /* Only singleton ranges remain. */
            if (pick >= 0) {
                chosen = pick;
                l0_only = 1;
            }
        }
        if (chosen < 0)
            return EFS_ERR_BUSY;
    }
    cap = l->n_l0 + l->n_l1;
    src = calloc(cap, sizeof(*src));
    priv = calloc(cap, sizeof(*priv));
    pin = calloc(cap, sizeof(*pin));
    drop = calloc(cap, sizeof(*drop));
    doomed = calloc(cap, sizeof(*doomed));
    heap = calloc(cap, sizeof(*heap));
    if (!src || !priv || !pin || !drop || !doomed || !heap) {
        rc = EFS_ERR_NOMEM;
        goto cleanup;
    }
    for (i = 0; i < l->n_l0; i++) {
        const uint8_t *fk = NULL, *lk = NULL;
        uint32_t fl = 0, ll = 0;
        int rlo, rhi;

        /* the first key has been in memory since the open: this fails only for a file with no block */
        if (kv_seg_first_key(l->l0[i].seg, &fk, &fl) != EFS_OK)
            continue;
        rc = kv_seg_last_key(l->l0[i].seg, &lk, &ll);
        if (rc != EFS_OK) {
            range_unread(l, l->l0[i].seg, rc);
            goto cleanup;
        }
        rlo = key_range(fk, fl);
        rhi = key_range(lk, ll);
        /* Only an L0-only fold may leave an older version behind.
         * The selected newer runs remain contiguous within the range,
         * and the normal L0 emitter retains their tombstones. */
        if (i == skip_l0 || (!wide && (rlo != chosen || rhi != chosen)))
            continue;
        if (!have_range || kv_key_cmp(fk, fl, lo, lol) < 0) {
            lo = fk;
            lol = fl;
        }
        if (!have_range || kv_key_cmp(lk, ll, hi, hil) > 0) {
            hi = lk;
            hil = ll;
        }
        have_range = 1;
        if (n_drop >= cap) {
            rc = EFS_ERR_NOMEM;
            goto cleanup;
        }
        drop[n_drop].level = 0;
        drop[n_drop].seq = l->l0[i].seq;
        pin[n_drop] = l->l0[i].seg;
        kv_seg_pin(pin[n_drop]);
        n_drop++;
    }
    if (!have_range) {
        rc = EFS_OK;
        goto cleanup;
    }
    /* D13: a file-cap fold never opens L1. A wide L0 still takes the
     * full merge; new flushes are one range per file. */
    if (!l0_only) {
        for (i = 0; i < l->n_l1; i++) {
            int ov = overlaps(l->l1[i].seg, lo, lol, hi, hil);
            if (ov < 0 && ov != EFS_ERR_NOMEM) { /* a failed malloc says nothing about the store */
                const char *path = kv_seg_filepath(l->l1[i].seg), *name = strrchr(path, '/');
                snprintf(l->bad_seg, sizeof(l->bad_seg), "%s", name ? name + 1 : path);
            }
            if (ov < 0) {
                rc = ov;
                goto cleanup;
            }
            if (!ov)
                continue;
            if (n_drop >= cap) {
                rc = EFS_ERR_NOMEM;
                goto cleanup;
            }
            drop[n_drop].level = 1;
            drop[n_drop].seq = l->l1[i].seq;
            pin[n_drop] = l->l1[i].seg;
            kv_seg_pin(pin[n_drop]);
            n_drop++;
        }
    }
    /* K549: merged, the value of the segment that starts first wins and the newer one is left in no file. Refuse while
     * nothing has changed; IO is never a command's verdict. */
    for (uint32_t k = 0, a, b; kv_l1_pair(l, k, &a, &b); k++) {
        unsigned long long sa = l->l1[a].seq, sb = l->l1[b].seq;
        if (!id_has(drop, n_drop, 1, sa) && !id_has(drop, n_drop, 1, sb))
            continue;
        efs_telemetry_log(0, "kv-compact: seg-1-%010llu.sst and seg-1-%010llu.sst cover one key range: not merged\n",
                sa, sb);
        snprintf(l->bad_seg, sizeof(l->bad_seg), "seg-1-%010llu.sst", sa);
        rc = EFS_ERR_IO;
        goto cleanup;
    }
    c.out_level = l0_only ? 0 : 1;
    t0 = mono_ms();
    efs_telemetry_log(0, "kv-compact: start l0=%u inputs=%u range=%d l0only=%d\n",
            n_l0_in, n_drop, wide ? -1 : chosen, l0_only);
    if (async) {
        lsm_unlock(l);
        held = 0;
    }
    for (i = 0; i < n_drop; i++) {
        rc = kv_seg_first_key(pin[i], &src[i].key, &src[i].klen);
        src[i].done = rc == EFS_ERR_NOT_FOUND; /* a segment with no block */
        if (src[i].done)
            rc = EFS_OK;
        if (rc != EFS_OK)
            goto out;
        nsrc++;
    }
    for (i = 0; i < nsrc; i++) {
        if (!src[i].done)
            cm_push(heap, &hn, src, i);
    }
    while (hn > 0) {
        uint32_t win;
        int unique = 0;

        rc = cm_open(l, drop, priv, src, heap[0]);
        if (rc != EFS_OK)
            goto out;
        win = cm_pop(heap, &hn, src);

emit_winner:
        /* A tombstone is dropped only once nothing older can survive it:
         * every older run is an input here, so L1 output needs no marker.
         * An L0 fold leaves L1 in place, so its tombstones stay. */
        if (src[win].op == KV_OP_PUT ||
            (l0_only && src[win].op == KV_OP_DEL)) {
            rc = compact_emit(&c, src[win].op, src[win].key, src[win].klen,
                              src[win].val, src[win].vlen);
            if (rc != EFS_OK)
                goto out;
        }
        /* The winner advances last. Advancing it first would change the
         * key the other sources are matched against, and an older copy
         * would survive its tombstone. A scan of every input per key was
         * the compactor's share of efsd cpu-clock during posix. */
        while (!unique && hn > 0 &&
               kv_key_cmp(src[heap[0]].key, src[heap[0]].klen,
                          src[win].key, src[win].klen) == 0) {
            uint32_t o = heap[0];

            rc = cm_open(l, drop, priv, src, o);
            if (rc != EFS_OK)
                goto out;
            (void)cm_pop(heap, &hn, src);
            rc = cm_advance(l, drop, priv, src, o);
            if (rc != EFS_OK)
                goto out;
            if (!src[o].done)
                cm_push(heap, &hn, src, o);
        }
        rc = cm_advance(l, drop, priv, src, win);
        if (rc != EFS_OK)
            goto out;
        if (src[win].done)
            continue;
        /* The open iterator may still lead every other input. Its next
         * key is unique only if strictly below the remaining minimum.
         * Equal keys always re-enter the normal newest-first tie break. */
        if (!hn || kv_key_cmp(src[win].key, src[win].klen,
                             src[heap[0]].key, src[heap[0]].klen) < 0) {
            unique = 1;
            goto emit_winner;
        }
        cm_push(heap, &hn, src, win);
    }
    if (c.w) {
        c.bytes += kv_seg_w_bytes(c.w);
        rc = kv_seg_w_finish(c.w);
        c.w = NULL;
        if (rc != EFS_OK)
            goto out;
        compact_maybe_die();
        c.n_out++;
    }
    for (i = 0; i < nsrc; i++) {
        kv_seg_iter_close(src[i].it);
        src[i].it = NULL;
    }
    for (i = 0; i < n_drop; i++) {
        kv_seg_close(priv[i]); /* NULL once its source was done */
        priv[i] = NULL;
        kv_seg_close(pin[i]); /* before the inputs are doomed: their last close unlinks without mu */
        pin[i] = NULL;
    }
    for (i = 0; i < c.n_out; i++) {
        char path[KV_LSM_PATH_MAX + 64];

        kv_seg_path(l, c.out[i].level, c.out[i].seq, path, sizeof(path));
        rc = seg_open_new(l, path, &c.out[i].seg);
        if (rc != EFS_OK) {
            if (rc == EFS_ERR_NOMEM) {
                efs_telemetry_log(0, "kv-compact: no memory to read back %s: its inputs are kept and merged again later\n",
                        path);
                rc = EFS_ERR_BUSY; /* not a failed merge: the next flush or quiesce kicks it again */
            }
            goto out;
        }
        seg_slot_set(&c.out[i], c.out[i].seg);
    }
    if (!held) {
        lsm_lock(l);
        held = 1;
    }
    for (i = 0; i < n_drop; i++) {
        int found = 0;

        if (drop[i].level == 0) {
            for (j = 0; j < l->n_l0; j++)
                if (l->l0[j].seq == drop[i].seq)
                    found = 1;
        } else {
            for (j = 0; j < l->n_l1; j++)
                if (l->l1[j].seq == drop[i].seq)
                    found = 1;
        }
        if (!found) {
            /* A synchronous compact published these inputs already.
             * Discard our outputs; the manifest is the live one. */
            rc = EFS_OK;
            goto discard;
        }
    }
    n_keep = 0;
    keep = calloc(l->n_l0 ? l->n_l0 : 1, sizeof(*keep));
    if (!keep) {
        rc = EFS_ERR_NOMEM;
        goto discard;
    }
    /* keep_at: index in keep[] before which the fold's output goes.
     * L0 is newest first, and a lookup takes the first hit. A file of
     * the same range flushed while the merge ran is newer than every
     * input, sits ahead of them, and must stay ahead of the output;
     * the output goes where the newest input was. */
    {
        uint32_t keep_at = UINT32_MAX;

        for (i = 0; i < l->n_l0; i++) {
            if (id_has(drop, n_drop, 0, l->l0[i].seq)) {
                if (n_doomed >= cap) {
                    rc = EFS_ERR_NOMEM;
                    goto discard;
                }
                doomed[n_doomed++] = l->l0[i];
                if (keep_at == UINT32_MAX)
                    keep_at = n_keep;
                continue;
            }
            keep[n_keep++] = l->l0[i];
        }
        if (keep_at == UINT32_MAX)
            keep_at = 0;
        {
        uint32_t nl0n = 0, nl1n = 0;
        uint32_t nl0_cap = n_keep + (l0_only ? c.n_out : 0);
        uint32_t nl1_cap = l->n_l1 + (l0_only ? 0 : c.n_out);

        nl0 = calloc(nl0_cap ? nl0_cap : 1, sizeof(*nl0));
        nl1 = calloc(nl1_cap ? nl1_cap : 1, sizeof(*nl1));
        if (!nl0 || !nl1) {
            rc = EFS_ERR_NOMEM;
            goto discard;
        }
        for (i = 0; i <= n_keep; i++) {
            if (l0_only && i == keep_at) {
                for (j = 0; j < c.n_out; j++) {
                    if (nl0n >= nl0_cap) {
                        rc = EFS_ERR_NOMEM;
                        goto discard;
                    }
                    nl0[nl0n++] = c.out[j];
                }
            }
            if (i == n_keep)
                break;
            if (nl0n >= nl0_cap) {
                rc = EFS_ERR_NOMEM;
                goto discard;
            }
            nl0[nl0n++] = keep[i];
        }
        for (i = 0; i < l->n_l1; i++) {
            if (id_has(drop, n_drop, 1, l->l1[i].seq)) {
                if (n_doomed >= cap) {
                    rc = EFS_ERR_NOMEM;
                    goto discard;
                }
                doomed[n_doomed++] = l->l1[i];
                continue;
            }
            if (nl1n >= nl1_cap) {
                rc = EFS_ERR_NOMEM;
                goto discard;
            }
            nl1[nl1n++] = l->l1[i];
        }
        if (!l0_only) {
            for (i = 0; i < c.n_out; i++) {
                if (nl1n >= nl1_cap) {
                    rc = EFS_ERR_NOMEM;
                    goto discard;
                }
                nl1[nl1n++] = c.out[i];
            }
        }
        rc = kv_l1_reserve(l, nl1n);
        if (rc != EFS_OK)
            goto discard;
        rc = kv_l0_reserve(l, nl0n);
        if (rc != EFS_OK)
            goto discard;
        l->n_l0 = nl0n;
        for (i = 0; i < nl0n; i++)
            l->l0[i] = nl0[i];
        l->n_l1 = nl1n;
        for (i = 0; i < nl1n; i++)
            l->l1[i] = nl1[i];
        }
    }
    if (l->n_l1 > 1)
        qsort(l->l1, l->n_l1, sizeof(l->l1[0]), kv_l1_cmp);
    kv_candidates_changed(l);
    /* The replacement files are complete and logically equivalent to the
     * still-retained inputs. The compactor thread drops mu across the
     * MANIFEST I/O: the apply thread must not wait for it. */
    rc = kv_manifest_publish(l, async);
    if (rc != EFS_OK) {
        /* Release detached view references without dooming their files:
         * a lost MANIFEST rename still needs every original input. */
        for (i = 0; i < n_doomed; i++)
            kv_seg_close(doomed[i].seg);
        /* Outputs are already in the live level. The old MANIFEST still
         * names the inputs, so a restart GCs the outputs; this engine stops. */
        l->io_failed = 1;
        efs_telemetry_log(0, "kv-compact: end bytes=%llu ms=%llu rc=%d\n",
                (unsigned long long)c.bytes,
                (unsigned long long)(mono_ms() - t0), rc);
        goto cleanup;
    }
    /* The inputs are out of the lists, so only pinned views still hold them. The last close unlinks the file:
     * the compactor thread does that without mu, which the apply thread takes. */
    if (async)
        lsm_unlock(l);
    for (i = 0; i < n_doomed; i++) {
        char path[KV_LSM_PATH_MAX + 64];

        kv_seg_path(l, doomed[i].level, doomed[i].seq, path, sizeof(path));
        kv_seg_doom(doomed[i].seg, path);
        kv_seg_close(doomed[i].seg);
    }
    if (async)
        lsm_lock(l);
    /* The checked MANIFEST directory barrier above already made the new
     * live set authoritative. Unlink durability is optional: a crash may
     * resurrect old SST names, which open() discards as manifest orphans.
     * Pinned readers may defer these unlinks past this point anyway. */
    __atomic_add_fetch(&l->compactions, 1, __ATOMIC_RELAXED);
    efs_telemetry_log(0, "kv-compact: end bytes=%llu ms=%llu l0=%u l1=%u rc=0\n",
            (unsigned long long)c.bytes, (unsigned long long)(mono_ms() - t0),
            l->n_l0, l->n_l1);
    rc = EFS_OK;
    goto cleanup;

discard:
    for (i = 0; i < c.n_out; i++) {
        char path[KV_LSM_PATH_MAX + 64];

        if (c.out[i].seg)
            kv_seg_close(c.out[i].seg);
        kv_seg_path(l, c.out[i].level, c.out[i].seq, path, sizeof(path));
        unlink(path);
        c.out[i].seg = NULL;
    }
    efs_telemetry_log(0, "kv-compact: end bytes=%llu ms=%llu rc=%d\n",
            (unsigned long long)c.bytes, (unsigned long long)(mono_ms() - t0),
            rc);
    goto cleanup;

out:
    for (i = 0; i < nsrc; i++)
        kv_seg_iter_close(src[i].it);
    for (i = 0; i < n_drop; i++)
        if (priv[i])
            kv_seg_close(priv[i]);
    for (i = 0; i < n_drop; i++) { /* here, without mu: a last close unlinks */
        kv_seg_close(pin[i]);
        pin[i] = NULL;
    }
    if (c.w)
        kv_seg_w_abort(c.w);
    for (i = 0; i < c.n_out; i++) {
        char path[KV_LSM_PATH_MAX + 64];

        if (c.out[i].seg)
            kv_seg_close(c.out[i].seg);
        if (c.out[i].seq) {
            kv_seg_path(l, c.out[i].level, c.out[i].seq, path, sizeof(path));
            unlink(path);
        }
    }
    if (!held)
        lsm_lock(l);
    efs_telemetry_log(0, "kv-compact: end bytes=%llu ms=%llu rc=%d\n",
            (unsigned long long)c.bytes, (unsigned long long)(mono_ms() - t0),
            rc);
cleanup:
    free(src);
    if (pin)
        for (i = 0; i < n_drop; i++)
            kv_seg_close(pin[i]);
    free(pin);
    free(priv);
    free(drop);
    free(doomed);
    free(heap);
    free(keep);
    free(nl0);
    free(nl1);
    free(c.out);
    return rc;
}

static void compact_kick(struct kv_lsm *l)
{
    if (!l->compact_started)
        return;
    l->compact_req = 1;
    pthread_cond_signal(&l->compact_cv);
}

int kv_freeze_locked(struct kv_lsm *l)
{
    if (l->io_failed)
        return EFS_ERR_IO;
    if (l->imm || l->flush_stop)
        return EFS_ERR_BUSY;
    int rc = kv_mtab_merge(&l->mt, &l->pending_mt);
    if (rc != EFS_OK)
        return rc;
    if (l->mt.n == 0)
        return EFS_OK;
    if (kv_l0_bytes(l) >= kv_l0_cap(l)) {
        compact_kick(l);
        return EFS_ERR_BUSY;
    }
    struct kv_imm *im = calloc(1, sizeof(*im));
    if (!im)
        return EFS_ERR_NOMEM;
    im->refs = 1;
    im->upto = l->apply_next - 1;
    /* The memtable holds everything the older log files hold, unless a record is logged and not yet applied:
     * then the switch refuses and the whole log stays. */
    rc = kv_wal_switch(l->wal, im->upto);
    if (rc != EFS_OK && rc != EFS_ERR_BUSY) {
        free(im);
        return rc;
    }
    im->switched = rc == EFS_OK;
    im->mt = l->mt;
    memset(&l->mt, 0, sizeof(l->mt));
    memcpy(im->query, l->query_revision, sizeof(im->query));
    im->gen = ++l->freeze_gen;
    l->imm = im;
    l->flush_todo = 1;
    pthread_cond_signal(&l->flush_cv);
    return EFS_OK;
}

static void compact_failed(struct kv_lsm *l, int rc)
{
        /* K545: an unreadable segment; EIO and EROFS of the writes are noted where they fail. */
        if (l->bad_seg[0])
            __atomic_store_n(&l->store_bad, 1, __ATOMIC_RELEASE);
        /* A merge that failed after it started has set io_failed and printed its "end rc=" line. */
        if (!l->io_failed && l->bad_seg[0])
            efs_telemetry_log(0, "kv-lsm: %s: compaction failed (rc %d) %s: this server takes no more metadata"
                    " changes; stop this server and do not let it supply its metadata to another (K543)\n",
                    l->dir, rc, l->bad_seg);
        else if (!l->io_failed && __atomic_load_n(&l->store_bad, __ATOMIC_ACQUIRE))
            /* A restart does not mend a store K545 calls bad. */
            efs_telemetry_log(0, "kv-lsm: %s: compaction failed (rc %d): this server takes no more metadata"
                    " changes and leads no group; check its metadata drive, then stop it and run efsd --rebuild-kv"
                    " STORAGE\n", l->dir, rc);
        else if (!l->io_failed)
            efs_telemetry_log(0, "kv-lsm: %s: compaction failed (rc %d): this server takes no more metadata"
                    " changes until it is restarted; if this line comes back, check its metadata drive\n",
                    l->dir, rc);
        l->io_failed = 1;
}

/* K580: a merge run here, without the compactor thread, fails like the thread's: nothing retries it without end. */
static int compact_inline(struct kv_lsm *l)
{
    int rc = kv_compact_locked(l, 0);
    if (rc != EFS_OK && rc != EFS_ERR_BUSY)
        compact_failed(l, rc);
    return rc;
}

int kv_maybe_flush_locked(struct kv_lsm *l)
{
    uint32_t mmax = l->cfg.memtable_max ? l->cfg.memtable_max : KV_LSM_MEM_DEFAULT;
    uint32_t l0max = l->cfg.l0_max ? l->cfg.l0_max : KV_LSM_L0_DEFAULT;
    int rc;

    if (kv_memtable_bytes(l) < mmax)
        return EFS_OK;
    /* D9: the apply path is the pump and holds h->mu. Waiting here for a
     * compaction (24 s for range 0) is a 24 s pump hold. Leave the
     * memtable in place and let the compactor catch up; the leader's
     * apply_room admission watermark bounds the unflushed tail. */
    if (kv_l0_bytes(l) >= kv_l0_cap(l) && l->n_l0 > 0) {
        if (!l->bp_logged) {
            efs_telemetry_log(0, "kv-compact: backpressure n_l0=%u\n", l->n_l0);
            l->bp_logged = 1;
        }
        compact_kick(l);
        if (!l->compact_started)
            return compact_inline(l);
        return EFS_OK;
    }
    l->bp_logged = 0;
    if (l->n_l0 >= l0max && !l->compact_started) {
        rc = compact_inline(l);
        if (rc != EFS_OK && !(rc == EFS_ERR_BUSY && l->compact_idle))
            return rc;
    }
    /* BUSY: the last one is still being written. The keys stay here and in the WAL; the apply must not fail. */
    rc = kv_freeze_locked(l);
    return rc == EFS_ERR_BUSY ? EFS_OK : rc;
}

static void *flush_main(void *arg)
{
    struct kv_lsm *l = arg;

    lsm_lock(l);
    for (;;) {
        while (!l->flush_todo && !l->flush_stop)
            lsm_cond_wait(l, &l->flush_cv);
        if (!l->flush_todo)
            break;
        l->flush_todo = 0;
        struct kv_imm *im = l->imm;
        lsm_unlock(l);
        flush_one(l, im);
        lsm_lock(l);
        /* Writes piled up behind that flush may have stopped since: take them without waiting for one. */
        if (!l->flush_stop && !l->io_failed) {
            int rc = kv_maybe_flush_locked(l);
            if (rc != EFS_OK)
                l->io_failed = 1;
        }
    }
    lsm_unlock(l);
    return NULL;
}

int kv_flusher_start(struct kv_lsm *l)
{
    /* The first freeze finds its file. */
    int rc = kv_wal_prepare_next(l->wal);
    if (rc != EFS_OK)
        return rc;
    if (pthread_create(&l->flush_thr, NULL, flush_main, l) != 0)
        return EFS_ERR_IO;
    l->flush_started = 1;
    return EFS_OK;
}

void kv_flusher_stop(struct kv_lsm *l)
{
    if (!l || !l->flush_started)
        return;
    lsm_lock(l);
    l->flush_stop = 1;
    pthread_cond_signal(&l->flush_cv);
    pthread_cond_broadcast(&l->cv);
    lsm_unlock(l);
    pthread_join(l->flush_thr, NULL);
    l->flush_started = 0;
}

static void *compactor_main(void *arg)
{
    struct kv_lsm *l = arg;
#if EFS_FAULTS
    const int fault_stall = fault_compact_stall_on();
    int fault_parked = 0;
#endif

    for (;;) {
        uint32_t l0max;
        int rc;

#if EFS_FAULTS
        while (fault_stall && access(fault_compact_file(), F_OK) == 0) {
            int stop;

            if (!fault_parked) {
                /* sync: test-only fault or debug hook */
                fprintf(stderr, "kv-fault: compactor parked (%s)\n",
                        fault_compact_file());
                fault_parked = 1;
            }
            usleep(100 * 1000);
            lsm_lock(l);
            stop = l->compact_stop;
            lsm_unlock(l);
            if (stop)
                break;
        }
        if (fault_parked) {
            /* sync: test-only fault or debug hook */
            fprintf(stderr, "kv-fault: compactor released\n");
            fault_parked = 0;
        }
#endif
        lsm_lock(l);
        l0max = l->cfg.l0_max ? l->cfg.l0_max : KV_LSM_L0_DEFAULT;
        while (!l->compact_stop && !l->compact_req && l->n_l0 < l0max) {
#if EFS_FAULTS
            /* Armed: wake periodically so a fault file created while the
             * compactor is idle is still noticed (the park check at the
             * loop top runs only after a wake). */
            if (fault_stall) {
                struct timespec ts;

                clock_gettime(CLOCK_REALTIME, &ts);
                ts.tv_nsec += 100 * 1000 * 1000;
                if (ts.tv_nsec >= 1000000000) {
                    ts.tv_sec++;
                    ts.tv_nsec -= 1000000000;
                }
                lsm_cond_timedwait(l, &l->compact_cv, &ts);
                if (access(fault_compact_file(), F_OK) == 0)
                    break;
                continue;
            }
#endif
            lsm_cond_wait(l, &l->compact_cv);
        }
#if EFS_FAULTS
        if (fault_stall && !l->compact_stop &&
            access(fault_compact_file(), F_OK) == 0) {
            lsm_unlock(l);
            continue;
        }
#endif
        if (l->compact_stop) {
            lsm_unlock(l);
            break;
        }
        l->compact_req = 0;
        if (l->n_l0 == 0 || l->io_failed) {
            pthread_cond_broadcast(&l->cv);
            lsm_unlock(l);
            continue;
        }
        while (l->compact_busy && !l->compact_stop)
            lsm_cond_wait(l, &l->cv);
        if (l->compact_stop) {
            lsm_unlock(l);
            break;
        }
        l->compact_busy = 1;
        rc = kv_compact_locked(l, 1);
        l->compact_busy = 0;
        /* Writes deferred at the L0 byte cap remain in the memtable. Once
         * the merge frees capacity, flush them even if no new write arrives.
         * Otherwise an idle follower retains the oversized table/WAL forever. */
        if (rc == EFS_OK && kv_memtable_bytes(l) >=
                (l->cfg.memtable_max ? l->cfg.memtable_max : KV_LSM_MEM_DEFAULT))
            rc = kv_maybe_flush_locked(l);
        if (rc != EFS_OK && rc != EFS_ERR_BUSY) {
            compact_failed(l, rc);
        }
        pthread_cond_broadcast(&l->cv);
        /* A failed merge must not spin. The next flush or quiesce kicks. */
        if (rc != EFS_OK && !l->compact_stop && !l->compact_req)
            lsm_cond_wait(l, &l->compact_cv);
        lsm_unlock(l);
    }
    return NULL;
}

int kv_compactor_start(struct kv_lsm *l)
{
    if (pthread_create(&l->compact_thr, NULL, compactor_main, l) != 0) {
        efs_telemetry_log(0, "kv-compact: %s: thread start failed; the store is not opened\n", l->dir);
        return EFS_ERR_IO;
    }
    l->compact_started = 1;
    return EFS_OK;
}

void kv_compactor_stop(struct kv_lsm *l)
{
    if (!l || !l->compact_started)
        return;
    lsm_lock(l);
    l->compact_stop = 1;
    pthread_cond_signal(&l->compact_cv);
    pthread_cond_broadcast(&l->cv);
    lsm_unlock(l);
    pthread_join(l->compact_thr, NULL);
    l->compact_started = 0;
}
