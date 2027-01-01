#include "efs/settings.h"
#include "client_internal.h"
#include "progress.h"
#include "efs/protocol.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <execinfo.h>



/* Named test seams delegate to the shared client geometry rules. */
static uint32_t data_chunk_size(void)
{
    return efs_client_chunk_size();
}

static uint64_t now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint64_t)ts.tv_sec;
}

static void now_ns(uint64_t *sec, uint32_t *nsec)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    *sec = (uint64_t)ts.tv_sec;
    *nsec = (uint32_t)ts.tv_nsec;
}

void efs_client_ensure_dir_locks(void)
{
    if (g_client.dir_locks_ready)
        return;
    static pthread_mutex_t init_mu = PTHREAD_MUTEX_INITIALIZER;
    pthread_mutex_lock(&init_mu);
    if (!g_client.dir_locks_ready) {
        for (int i = 0; i < EFS_DIR_LOCKS; i++)
            pthread_mutex_init(&g_client.dir_lock[i], NULL);
        pthread_mutex_init(&g_client.dirty_mu, NULL);
        pthread_mutex_init(&g_client.idx_mu, NULL);
        g_client.dir_locks_ready = 1;
    }
    pthread_mutex_unlock(&init_mu);
}

static int dir_stripe(efs_ino_t parent)
{
    return (int)efs_ino_lock_slot(parent, EFS_DIR_LOCKS);
}

/* The dir locks are plain (non-recursive) mutexes and the client flush thread
 * takes every stripe at once, so a stripe taken twice on one thread — or one
 * left held when an op returns — wedges the whole mount. Stripes are shared
 * by mixed inode identity, so nesting two *different* inodes can collide too. Track what
 * this thread holds and say so loudly instead of deadlocking silently. */
static __thread unsigned char t_dir_held[EFS_DIR_LOCKS];

int efs_client_dir_locks_held(void);

static void dir_lock_report(const char *what, int stripe, efs_ino_t parent)
{
    static int reported;
    fprintf(stderr, "DIRLOCK-%s stripe=%d ino=%llu\n", what, stripe,
            (unsigned long long)parent);
    if (__atomic_fetch_add(&reported, 1, __ATOMIC_RELAXED) < 8) {
        void *frames[32];
        int nf = backtrace(frames, 32);
        backtrace_symbols_fd(frames, nf, STDERR_FILENO);
    }
}

/* Diagnostic only: sample long local stripe waits without changing locking.
 * The same EFS_RPC_PROF switch enables the RPC timings used for comparison. */
static void dir_lock_take(int stripe, efs_ino_t parent)
{
    /* W143: read once, per-op path. Any thread may be first: the static is
     * read and set atomically and the function uses its local copy (TSan). */
    static int env_rpc_prof_s = -1;
    int env_rpc_prof = __atomic_load_n(&env_rpc_prof_s, __ATOMIC_ACQUIRE);
    if (env_rpc_prof < 0) {
        env_rpc_prof = getenv("EFS_RPC_PROF") != NULL;
        __atomic_store_n(&env_rpc_prof_s, env_rpc_prof, __ATOMIC_RELEASE);
    }
    struct timespec before, after;
    int profile = env_rpc_prof;
    if (profile)
        clock_gettime(CLOCK_MONOTONIC, &before);
    pthread_mutex_lock(&g_client.dir_lock[stripe]);
    if (profile) {
        clock_gettime(CLOCK_MONOTONIC, &after);
        int64_t elapsed = (int64_t)(after.tv_sec - before.tv_sec) * 1000000 +
                          (after.tv_nsec - before.tv_nsec) / 1000;
        if (elapsed >= 20000)
            fprintf(stderr, "DIRLOCK-WAIT stripe=%d ino=%llu wait_us=%lld\n",
                    stripe, (unsigned long long)parent, (long long)elapsed);
    }
}

void efs_client_lock_dir(efs_ino_t parent)
{
    int s = dir_stripe(parent);
    efs_client_ensure_dir_locks();
    if (t_dir_held[s])
        dir_lock_report("RECURSE", s, parent);
    else if (efs_client_dir_locks_held())
        dir_lock_report("NEST", s, parent);
    dir_lock_take(s, parent);
    t_dir_held[s]++;
}

void efs_client_unlock_dir(efs_ino_t parent)
{
    int s = dir_stripe(parent);
    if (!t_dir_held[s])
        dir_lock_report("UNDERFLOW", s, parent);
    else
        t_dir_held[s]--;
    pthread_mutex_unlock(&g_client.dir_lock[s]);
}

/* Non-zero when this thread still holds a stripe; a FUSE op that returns
 * with one held has leaked it. */
int efs_client_dir_locks_held(void)
{
    int n = 0;
    for (int i = 0; i < EFS_DIR_LOCKS; i++)
        n += t_dir_held[i];
    return n;
}

void efs_client_lock_dirs2(efs_ino_t a, efs_ino_t b)
{
    efs_client_ensure_dir_locks();
    int ia = dir_stripe(a), ib = dir_stripe(b);
    if (ia == ib) {
        dir_lock_take(ia, a);
        t_dir_held[ia]++;
        return;
    }
    if (ia < ib) {
        dir_lock_take(ia, a);
        dir_lock_take(ib, b);
    } else {
        dir_lock_take(ib, b);
        dir_lock_take(ia, a);
    }
    t_dir_held[ia]++;
    t_dir_held[ib]++;
}

void efs_client_unlock_dirs2(efs_ino_t a, efs_ino_t b)
{
    int ia = dir_stripe(a), ib = dir_stripe(b);
    if (ia == ib) {
        t_dir_held[ia]--;
        pthread_mutex_unlock(&g_client.dir_lock[ia]);
        return;
    }
    t_dir_held[ia]--;
    t_dir_held[ib]--;
    pthread_mutex_unlock(&g_client.dir_lock[ia]);
    pthread_mutex_unlock(&g_client.dir_lock[ib]);
}

void efs_client_lock_all_dirs(void)
{
    efs_client_ensure_dir_locks();
    for (int i = 0; i < EFS_DIR_LOCKS; i++) {
        dir_lock_take(i, 0);
        t_dir_held[i]++;
    }
}

void efs_client_unlock_all_dirs(void)
{
    for (int i = EFS_DIR_LOCKS - 1; i >= 0; i--) {
        t_dir_held[i]--;
        pthread_mutex_unlock(&g_client.dir_lock[i]);
    }
}

void efs_client_table_lock(void)
{
    pthread_mutex_lock(&g_client.lock);
    efs_client_lock_all_dirs();
}

void efs_client_table_unlock(void)
{
    efs_client_unlock_all_dirs();
    pthread_mutex_unlock(&g_client.lock);
}

static uint64_t row_floor(efs_ino_t ino);
int efs_client_set_chunk(struct efs_export *ex, efs_ino_t ino,
                         uint32_t chunk_index,
                         const efs_node_id_t fragment_nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE])
{
    efs_dcache_yield_extra(ino, chunk_index);
    int had = efs_export_get_chunk(ex, ino, chunk_index, NULL) == EFS_OK;
    int rc = efs_export_set_chunk(ex, ino, chunk_index, fragment_nodes,
                                  checksums);
    if (rc == EFS_OK && !had) /* K485: a new row starts at its bucket's last removal */
        (void)efs_export_set_chunk_own(ex, ino, chunk_index, row_floor(ino), 0);
    return rc;
}

int efs_client_ensure_meta_room(uint64_t extra_inodes, uint64_t extra_chunks)
{
    (void)extra_inodes;
    (void)extra_chunks;
    if (g_client.write_readonly) {
        g_client.last_err = EFS_ERR_BUSY;
        return EFS_ERR_BUSY;
    }
    /* The staging table is a bounded cache, not the capacity limit: quota
     * is enforced server-side. If the last evictor pass saw the table over
     * EFS_CLIENT_META_MB this nudges it to run now instead of at the next
     * 1 s tick; it is a no-op when the table is under the cap. */
    efs_client_stage_evict_kick();
    return EFS_OK;
}


/* idx_mu protects the comparison and installation. Equality is deliberately
 * conservative: even padding differences may evict, but no changed mapping
 * may retain decoded bytes or a pending prefetch claim. This does not replace
 * the authoritative GETCHUNKS refresh. */
static int chunk_rec_same_read(const struct efs_chunk_entry *ce,
                               const struct efs_chunk_rec *r)
{
    uint64_t gen = r->chunk_generation ? r->chunk_generation : r->base_gen;
    if (ce->ino != r->ino || ce->chunk_index != r->chunk_index ||
        ce->generation != gen || ce->ndelta != r->delta_base_n ||
        ce->ndelta > EFS_CHUNK_DELTA_MAX ||
        ce->delta_seq != r->delta_base_seq ||
        memcmp(ce->fragment_nodes, r->nodes, sizeof(r->nodes)) ||
        memcmp(ce->checksums, r->checksums, sizeof(r->checksums)) ||
        memcmp(&ce->read_view, &r->read_view, sizeof(r->read_view)))
        return 0;
    {
        struct efs_pack_ref ref;
        memset(&ref, 0, sizeof(ref));
        if ((r->publish_flags & EFS_CHUNK_REC_F_PACKED) &&
            efs_pack_ref_decode(r->packed_ref, sizeof(r->packed_ref), &ref) != EFS_OK)
            return 0;
        uint8_t a[EFS_PACK_REF_BYTES] = {0}, b[EFS_PACK_REF_BYTES] = {0};
        if (ce->packed.segment_id) (void)efs_pack_ref_encode(&ce->packed, a);
        if (ref.segment_id) (void)efs_pack_ref_encode(&ref, b);
        if (memcmp(a, b, sizeof(a))) return 0;
    }
    return memcmp(ce->deltas, r->deltas,
                  ce->ndelta * sizeof(ce->deltas[0])) == 0;
}

/* Structural view checks plus, for a packed base, a full decode of its
 * reference: a reply that cannot be trusted is refused as a whole. */
static int chunk_rec_valid(const struct efs_chunk_rec *r)
{
    struct efs_pack_ref ref;
    if (efs_chunk_rec_view_valid(r) != EFS_OK) return EFS_ERR_PROTO;
    if ((r->publish_flags & EFS_CHUNK_REC_F_PACKED) &&
        efs_pack_ref_decode(r->packed_ref, sizeof(r->packed_ref), &ref) != EFS_OK)
        return EFS_ERR_PROTO;
    return EFS_OK;
}

/* W77: every GETCHUNKS reply is one server snapshot (the host
 * double-collects its window); its mappings carry one fresh id. */
static uint64_t g_map_snap;

static uint64_t map_snap_next(void)
{
    return __atomic_add_fetch(&g_map_snap, 1, __ATOMIC_RELAXED);
}

/* K485: the last removal of a chunk row, per inode bucket. A reply asked before it may name what the row no longer
 * did, so it creates no row. Under idx_mu. */
#define ROW_FLOORS 1024
static uint64_t g_row_floor[ROW_FLOORS];

static uint64_t row_floor(efs_ino_t ino)
{
    return g_row_floor[ino % ROW_FLOORS];
}

static void row_floor_raise_at(efs_ino_t ino, uint64_t seq)
{
    if (g_row_floor[ino % ROW_FLOORS] < seq)
        g_row_floor[ino % ROW_FLOORS] = seq;
}

void efs_client_row_floor_raise(efs_ino_t ino)
{
    row_floor_raise_at(ino, efs_client_seq_next());
}

void efs_client_row_floor_raise_all(void)
{
    uint64_t seq = efs_client_seq_next();
    for (efs_ino_t i = 0; i < ROW_FLOORS; i++)
        row_floor_raise_at(i, seq);
}

/* K485: this mount committed the chunk. Replies asked before now are older than that, and the next reader pulls. */
void efs_client_row_committed(efs_ino_t ino, uint32_t ci)
{
    pthread_mutex_lock(&g_client.idx_mu);
    if (efs_export_set_chunk_own(&g_client.export, ino, ci, efs_client_seq_next(), 1) != EFS_OK)
        efs_client_row_floor_raise(ino);
    pthread_mutex_unlock(&g_client.idx_mu);
}

struct pull_absent {
    uint8_t *bits;
    uint32_t base;
    uint32_t end;
    /* K485: a reply not installed is kept here for this caller, chunks [rbase, rend) */
    struct efs_chunk_entry *refused;
    uint32_t rbase, rend;
    uint64_t hits;
};

/* The row a reply's record would install. */
static void chunk_rec_entry(struct efs_chunk_entry *ce, const struct efs_chunk_rec *r)
{
    memset(ce, 0, sizeof(*ce));
    ce->ino = r->ino;
    ce->chunk_index = r->chunk_index;
    ce->generation = r->chunk_generation ? r->chunk_generation : r->base_gen;
    memcpy(ce->fragment_nodes, r->nodes, sizeof(ce->fragment_nodes));
    memcpy(ce->checksums, r->checksums, sizeof(ce->checksums));
    ce->ndelta = r->delta_base_n;
    ce->delta_seq = r->delta_base_seq;
    memcpy(ce->deltas, r->deltas, ce->ndelta * sizeof(ce->deltas[0]));
    ce->read_view = r->read_view;
    if (r->publish_flags & EFS_CHUNK_REC_F_PACKED)
        (void)efs_pack_ref_decode(r->packed_ref, sizeof(r->packed_ref), &ce->packed);
}

/* asked: the request's efs_client_seq_next(), taken before it was sent. */
static uint64_t apply_chunk_recs(efs_ino_t lock_ino, const struct efs_chunk_rec *recs,
                                 uint32_t n, uint64_t asked, struct pull_absent *ab,
                                 int *norow)
{
    uint64_t snap = map_snap_next();

    efs_client_lock_dir(lock_ino);
    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t i = 0; i < n; i++) {
        struct efs_chunk_entry old;
        int have = efs_export_get_chunk(&g_client.export, recs[i].ino, recs[i].chunk_index, &old) == EFS_OK;
        uint64_t floor = row_floor(recs[i].ino);
        if (asked < (have ? old.own_seq : floor)) {
            if (ab && ab->refused && recs[i].chunk_index >= ab->rbase && recs[i].chunk_index < ab->rend) {
                chunk_rec_entry(&ab->refused[recs[i].chunk_index - ab->rbase], &recs[i]);
                ab->hits |= 1ull << (recs[i].chunk_index - ab->rbase);
            }
            if (!have)
                *norow = 1; /* no row for it: the range is not fresh */
            continue;
        }
        int same = have && chunk_rec_same_read(&old, &recs[i]);
        (void)efs_client_set_chunk(&g_client.export, recs[i].ino,
                                   recs[i].chunk_index, recs[i].nodes,
                                   recs[i].checksums);
        (void)efs_export_set_chunk_gen(&g_client.export, recs[i].ino,
                                       recs[i].chunk_index,
                                       recs[i].chunk_generation
                                           ? recs[i].chunk_generation
                                           : recs[i].base_gen);
        /* set_chunk_gen drops any previous span list. Install the one
         * this reply carries (empty when the image has no spans).
         * Do not keep local spans the reply lacks: their seq is not the
         * lane seq, and a later full-image CAS would name the wrong
         * list and STALE forever. */
        (void)efs_export_set_chunk_deltas(&g_client.export, recs[i].ino,
                                          recs[i].chunk_index,
                                          recs[i].deltas, recs[i].delta_base_n,
                                          recs[i].delta_base_seq);
        (void)efs_export_set_chunk_view(&g_client.export, recs[i].ino,
                                        recs[i].chunk_index, &recs[i].read_view);
        /* W125: a packed base carries its record reference. A malformed
         * one leaves the entry unpacked and the read fails its checksum
         * rather than misreading a segment as a chunk. */
        if (recs[i].publish_flags & EFS_CHUNK_REC_F_PACKED) {
            struct efs_pack_ref ref;
            if (efs_pack_ref_decode(recs[i].packed_ref, sizeof(recs[i].packed_ref), &ref) == EFS_OK)
                (void)efs_export_set_chunk_packed(&g_client.export, recs[i].ino,
                                                  recs[i].chunk_index, &ref);
        }
        (void)efs_export_set_chunk_snap(&g_client.export, recs[i].ino,
                                        recs[i].chunk_index, snap);
        /* K560: the row keeps its request's number, so a reply sent earlier and answered later is refused above.
         * A GETCHUNKS answer follows a ReadIndex: a later-sent one is never the older state. */
        (void)efs_export_set_chunk_own(&g_client.export, recs[i].ino, recs[i].chunk_index, asked, 0);
        if (!same)
            efs_rdcache_invalidate(recs[i].ino, recs[i].chunk_index);
        efs_client_stage_touch(recs[i].ino);
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(lock_ino);
    return snap;
}

/* Fetch chunk mappings in [start_ci, end_ci). Split at group boundaries so
 * each GETCHUNKS goes to that group's owner. An empty group is a hole, not
 * the end of the file. Returns the first RPC error; the table is then
 * partial for the range and the caller must not treat a missing row as a
 * hole. */
/* Absence bitmap: bit (ci - base) set for every chunk in the pulled range
 * the server returned no row for. The local table keeps whatever it held
 * for those chunks — usually this client's own unreported PUT — so a
 * caller that must tell "the host committed our object" from "we only
 * PUT it" (the STALE classifier) reads this, not the table generation. */
/* D25 per-inode content epoch, as last shown by a server reply. Lossy
 * (a colliding inode evicts the slot); a miss reads 0, which only makes a
 * tagged publication STALE once and refetch. Leaf locks. */
#define EPOCH_SLOTS 4096u
static struct { efs_ino_t ino; uint64_t epoch; } g_epochs[EPOCH_SLOTS];
static pthread_mutex_t g_epoch_mu[64] = {[0 ... 63] = PTHREAD_MUTEX_INITIALIZER};

/* K185: the newest content epoch any reply showed for an inode. Unlike the
 * lossy table above it does not evict by collision and never goes down: a read
 * compares it with the epoch of the size it used. Only truncated files (epoch
 * above 0) get an entry, and efs_client_epoch_sweep drops the entries of
 * inodes the client no longer caches. Chains are guarded by the same stripes. */
#define EPOCH_BUCKETS 65536u
#define EPOCH_SWEEP_MIN 4096u
struct epoch_seen {
    struct epoch_seen *next;
    efs_ino_t ino;
    uint64_t epoch;
    /* K201: the largest size a server reply or an applied REPORT of this mount showed, the content epoch of the
     * reply it came from, and 1 + the lowest byte past it this mount gave up (0 none). cut_at: g_pub_cuts when the
     * file was last cut (this mount's truncate, or a newer content epoch). */
    uint64_t pub, pub_epoch, lost, cut_at;
};
static struct epoch_seen *g_epoch_seen[EPOCH_BUCKETS];
static size_t g_epoch_seen_n;
static int g_epoch_seen_lost; /* one could not be stored: no read can be judged */
static int g_lost_byte_dropped; /* a given-up byte could not be recorded: no claim may extend a file */
static uint64_t g_pub_cuts;               /* cuts seen, of any file */
static __thread uint64_t t_pub_round;     /* g_pub_cuts when this thread's REPORT chose its claims */

static struct epoch_seen *epoch_seen_find(uint32_t b, efs_ino_t ino)
{
    struct epoch_seen *e = g_epoch_seen[b];
    while (e && e->ino != ino)
        e = e->next;
    return e;
}

/* Find or add; the caller holds the bucket's stripe. */
static struct epoch_seen *epoch_seen_get(uint32_t b, efs_ino_t ino)
{
    struct epoch_seen *e = epoch_seen_find(b, ino);
    if (!e && (e = malloc(sizeof(*e))) != NULL) {
        *e = (struct epoch_seen){.next = g_epoch_seen[b], .ino = ino};
        g_epoch_seen[b] = e;
        __atomic_add_fetch(&g_epoch_seen_n, 1, __ATOMIC_RELAXED);
    }
    return e;
}

static void epoch_seen_raise(efs_ino_t ino, uint64_t epoch)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_get(b, ino);
    if (!e)
        __atomic_store_n(&g_epoch_seen_lost, 1, __ATOMIC_RELEASE);
    else if (epoch > e->epoch)
        e->epoch = epoch;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
}

int efs_client_epoch_seen(efs_ino_t ino, uint64_t *epoch)
{
    if (__atomic_load_n(&g_epoch_seen_lost, __ATOMIC_ACQUIRE))
        return EFS_ERR_NOMEM;
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_find(b, ino);
    *epoch = e ? e->epoch : 0;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    return EFS_OK;
}

/* K201 (rule a2): a REPORT's size never passes a byte this client accepted and has not published, at or past the
 * size already published. That size is known only from here; too low only holds more records back. Without memory
 * it stays 0. A newer content epoch replaces it (a truncate), an older reply is ignored. */
void efs_client_published_note(efs_ino_t ino, uint64_t epoch, uint64_t size)
{
    if (!size && !epoch)
        return;
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_get(b, ino);
    if (e && (epoch > e->pub_epoch || (epoch == e->pub_epoch && size > e->pub))) {
        if (epoch > e->pub_epoch)
            e->cut_at = __atomic_add_fetch(&g_pub_cuts, 1, __ATOMIC_ACQ_REL);
        e->pub = size;
        e->pub_epoch = epoch;
    }
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
}

/* This thread's REPORT is about to choose its claims. */
void efs_client_published_round(void)
{
    t_pub_round = __atomic_load_n(&g_pub_cuts, __ATOMIC_ACQUIRE);
}

/* An applied REPORT claimed `size`. One whose file was cut since its claims were chosen says nothing about the file
 * now: too low only holds more. */
void efs_client_published_raise(efs_ino_t ino, uint64_t size)
{
    if (!size)
        return;
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_get(b, ino);
    if (e && e->cut_at <= t_pub_round && size > e->pub)
        e->pub = size;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
}

/* This mount's truncate: the file now ends at `size`, and a byte given up at or past it is gone with the rest. */
void efs_client_published_cut(efs_ino_t ino, uint64_t size)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    int cleared = 0;
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_get(b, ino);
    if (e) {
        e->cut_at = __atomic_add_fetch(&g_pub_cuts, 1, __ATOMIC_ACQ_REL);
        e->pub = size;
        if (e->lost > size) {
            e->lost = 0;
            cleared = 1;
        }
    }
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    if (cleared)
        efs_wb_loss_cleared(ino);
}

/* The recorded given-up byte of ino, UINT64_MAX none. Not the fallback below: nothing is discarded for that one. */
uint64_t efs_client_lost_byte(efs_ino_t ino)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_find(b, ino);
    uint64_t lost = e && e->lost ? e->lost - 1 : UINT64_MAX;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    return lost;
}

static int g_any_lost;

int efs_client_any_lost(void) { return __atomic_load_n(&g_any_lost, __ATOMIC_ACQUIRE); }

int efs_client_lost_clear_if(efs_ino_t ino, uint64_t lost)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_find(b, ino);
    int cleared = e && e->lost == lost + 1;
    if (cleared)
        e->lost = 0;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    return cleared;
}

/* The bytes [at, end) were accepted and are given up. Below the published size they change nothing. */
int efs_client_lost_note(efs_ino_t ino, uint64_t at, uint64_t end)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    int noted = 0;
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_get(b, ino);
    if (!e) {
        __atomic_store_n(&g_lost_byte_dropped, 1, __ATOMIC_RELEASE);
    } else if (end > e->pub) {
        noted = 1;
        if (at < e->pub)
            at = e->pub;
        if (!e->lost || at + 1 < e->lost)
            e->lost = at + 1;
        __atomic_store_n(&g_any_lost, 1, __ATOMIC_RELEASE);
    }
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    return noted;
}

/* The published size; *lost the lowest given-up byte past it, UINT64_MAX none. */
uint64_t efs_client_published(efs_ino_t ino, uint64_t *lost)
{
    uint32_t b = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 48);
    pthread_mutex_lock(&g_epoch_mu[b & 63]);
    struct epoch_seen *e = epoch_seen_find(b, ino);
    uint64_t pub = e ? e->pub : 0;
    *lost = e && e->lost ? e->lost - 1 : UINT64_MAX;
    pthread_mutex_unlock(&g_epoch_mu[b & 63]);
    if (__atomic_load_n(&g_lost_byte_dropped, __ATOMIC_ACQUIRE) && pub < *lost)
        *lost = pub;
    return pub;
}

/* K185: keep the table within the row cache, which EFS_CLIENT_META_MB bounds.
 * An entry goes only when its inode has no row and no open descriptor: no read
 * can then hold an old size for it. A row that appears later is new, so
 * adopting it fences every cached mapping, and the pull that follows notes the
 * epoch again before a read is judged. Called by the staging evictor's thread;
 * walks the table once it has doubled since the last walk. Lock order: idx_mu
 * (no row can be added), then a stripe, then the open table's leaf lock.
 * shortcut: a library client registers no open table, so only the row keeps
 * its entries. */
void efs_client_epoch_sweep(void)
{
    static size_t again = EPOCH_SWEEP_MIN; /* the evictor thread's alone */
    if (__atomic_load_n(&g_epoch_seen_n, __ATOMIC_RELAXED) <= again)
        return;
    size_t dropped = 0;
    for (uint32_t lo = 0; lo < EPOCH_BUCKETS; lo += 256) {
        pthread_mutex_lock(&g_client.idx_mu);
        for (uint32_t b = lo; b < lo + 256; b++) {
            pthread_mutex_lock(&g_epoch_mu[b & 63]);
            for (struct epoch_seen **p = &g_epoch_seen[b]; *p;) {
                struct epoch_seen *e = *p;
                struct efs_inode row;
                if (efs_export_get_inode(&g_client.export, e->ino, &row) == EFS_OK ||
                    efs_client_stage_is_open(e->ino)) {
                    p = &e->next;
                    continue;
                }
                *p = e->next;
                free(e);
                dropped++;
                __atomic_sub_fetch(&g_epoch_seen_n, 1, __ATOMIC_RELAXED);
            }
            pthread_mutex_unlock(&g_epoch_mu[b & 63]);
        }
        pthread_mutex_unlock(&g_client.idx_mu);
    }
    size_t kept = __atomic_load_n(&g_epoch_seen_n, __ATOMIC_RELAXED);
    again = kept > EPOCH_SWEEP_MIN / 2 ? 2 * kept : EPOCH_SWEEP_MIN;
    if (getenv("EFS_STAGE_DBG"))
        fprintf(stderr, "epoch-sweep: kept=%zu dropped=%zu next=%zu\n", kept, dropped, again);
}

void efs_client_epoch_note(efs_ino_t ino, uint64_t epoch)
{
    uint32_t s = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 52) & (EPOCH_SLOTS - 1);
    if (!ino)
        return;
    pthread_mutex_lock(&g_epoch_mu[s & 63]);
    g_epochs[s].ino = ino;
    g_epochs[s].epoch = epoch;
    pthread_mutex_unlock(&g_epoch_mu[s & 63]);
    if (epoch)
        epoch_seen_raise(ino, epoch);
}

uint64_t efs_client_epoch_get(efs_ino_t ino)
{
    uint32_t s = (uint32_t)((ino * 0x9E3779B97F4A7C15ull) >> 52) & (EPOCH_SLOTS - 1);
    uint64_t e = 0;
    pthread_mutex_lock(&g_epoch_mu[s & 63]);
    if (g_epochs[s].ino == ino)
        e = g_epochs[s].epoch;
    pthread_mutex_unlock(&g_epoch_mu[s & 63]);
    return e;
}

/* Read keys of the local entries in [lo, hi) (one chunk group), 0 = none. */
static void map_snapshot(efs_ino_t ino, uint32_t lo, uint32_t hi, uint64_t *keys)
{
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t ci = lo; ci < hi; ci++) {
        struct efs_chunk_entry ce;
        keys[ci - lo] = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0 ?
                        efs_chunk_read_key(&ce) : 0;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
}

/* A successful GETCHUNKS is authority for the chunks it covered and did
 * not return: their rows are gone (a peer's truncate deleted them), unless
 * the entry is this client's own PUT awaiting its REPORT. Keeping
 * the local entry served the old objects until GC removed them, so a peer
 * read after shrink-then-extend returned the discarded bytes. Drop an
 * absent entry only if it is still the one seen before the RPC; a local
 * publish that installed a newer entry in between keeps it. */
static void map_drop_absent(efs_ino_t ino, uint32_t lo, uint32_t hi,
                            const struct efs_chunk_rec *recs, uint32_t n,
                            uint32_t asked, const uint64_t *before, uint64_t seq)
{
    uint32_t covered = n < asked ? hi : recs[n - 1].chunk_index + 1, r = 0;
    for (uint32_t ci = lo; ci < covered && ci < hi; ci++) {
        while (r < n && recs[r].chunk_index < ci)
            r++;
        if (!before[ci - lo] || (r < n && recs[r].chunk_index == ci))
            continue;
        struct efs_chunk_entry ce;
        int dropped = 0;
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        /* This client's own unreported PUT stays: absence on the host is
         * expected until its REPORT lands, and the STALE classifier needs
         * the entry to replay it (it read a dropped entry as truncated). */
        if (efs_export_get_chunk(&g_client.export, ino, ci, &ce) == 0 &&
            efs_chunk_read_key(&ce) == before[ci - lo] &&
            ce.own_seq < seq && /* K485: not committed since this reply was asked */
            !efs_client_putid_owns(ino, ci, ce.generation) &&
            (dropped = efs_export_drop_chunk(&g_client.export, ino, ci)))
            row_floor_raise_at(ino, seq); /* at this reply's number: its other records stay good */
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
        if (dropped)
            efs_rdcache_invalidate(ino, ci);
    }
}

static void pull_absent_mark(struct pull_absent *ab, uint32_t lo, uint32_t hi)
{
    uint32_t ci;

    if (!ab || !ab->bits)
        return;
    if (lo < ab->base)
        lo = ab->base;
    if (hi > ab->end)
        hi = ab->end;
    /* Atomic: the pull fan marks disjoint groups, but a byte can hold
     * bits of two groups when `base` is not 8-aligned. */
    for (ci = lo; ci < hi; ci++)
        (void)__atomic_fetch_or(&ab->bits[(ci - ab->base) >> 3],
                                (uint8_t)(1u << ((ci - ab->base) & 7)),
                                __ATOMIC_RELAXED);
}

static uint32_t pull_group_end(uint32_t start, uint32_t end)
{
    uint64_t next = ((uint64_t)start | (EFS_CHUNK_GROUP_SIZE - 1u)) + 1;
    return next > end ? end : (uint32_t)next;
}

/* Read-mapping freshness: 200 ms, built in (A8; was EFS_READ_MAP_TTL_MS,
 * never set by a test or launch). A read refreshes its chunks' mappings because a
 * peer's span can change a chunk without moving its base generation. A
 * mapping pulled successfully within the last TTL ms is trusted: reads skip
 * the GETCHUNKS round trip, and another client's publication can stay
 * invisible to this client for up to TTL ms (NFS-style attribute caching).
 * This client's own writes update the local map and are always visible.
 * A sequential 1 MiB reader re-asked for mappings a median 153 ms after
 * prefetch fetched them (Oct 15 Intel trace, 89.5% of its GETCHUNKS).
 * Direct-mapped per (ino, ci); a collision only costs a refresh.
 * Close-to-open: an open() stamps the inode's open epoch, and a mapping
 * pulled before it is no longer fresh, so a reader that opens after a
 * peer's close sees the peer's data, as on NFS. The epoch table is hashed
 * by inode without tags; a collision only costs a refresh. */
#define MAP_FRESH_SLOTS 65536u
#define MAP_FRESH_STRIPES 64u
static struct { efs_ino_t ino; uint32_t ci; uint64_t us; } map_fresh[MAP_FRESH_SLOTS];
static pthread_mutex_t map_fresh_mu[MAP_FRESH_STRIPES];
static pthread_once_t map_fresh_once = PTHREAD_ONCE_INIT;
static uint64_t map_fresh_ttl = 200000; /* microseconds */
#define MAP_OPEN_SLOTS 4096u
static uint64_t map_open_us[MAP_OPEN_SLOTS];

static void map_fresh_init(void)
{
    for (uint32_t i = 0; i < MAP_FRESH_STRIPES; i++)
        pthread_mutex_init(&map_fresh_mu[i], NULL);
#if EFS_FAULTS
    /* K185: a test removes an object under a mapping that is still fresh. */
    const char *ttl = getenv("EFS_FAULT_MAP_TTL_MS");
    if (ttl)
        map_fresh_ttl = strtoull(ttl, NULL, 10) * 1000;
#endif
}

/* Microseconds: an open and the pull that follows it usually fall in the
 * same millisecond, and a same-tick pull must count as possibly older. */
static uint64_t map_fresh_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000 + (uint64_t)ts.tv_nsec / 1000;
}

static uint32_t map_fresh_slot(efs_ino_t ino, uint32_t ci)
{
    uint64_t h = (uint64_t)ino * 0x9E3779B97F4A7C15ULL ^ (uint64_t)ci * 0xC2B2AE3D27D4EB4FULL;
    return (uint32_t)(h >> 40) & (MAP_FRESH_SLOTS - 1);
}

/* Stamp [ci0, ci1) as pulled at `us` (taken before the pull started). */
static void map_fresh_mark(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t us)
{
    pthread_once(&map_fresh_once, map_fresh_init);
    for (uint32_t ci = ci0; ci < ci1; ci++) {
        uint32_t s = map_fresh_slot(ino, ci);
        pthread_mutex_t *mu = &map_fresh_mu[s & (MAP_FRESH_STRIPES - 1)];
        pthread_mutex_lock(mu);
        map_fresh[s].ino = ino;
        map_fresh[s].ci = ci;
        map_fresh[s].us = us;
        pthread_mutex_unlock(mu);
    }
}

static uint64_t *map_open_slot(efs_ino_t ino)
{
    return &map_open_us[(uint32_t)(((uint64_t)ino * 0x9E3779B97F4A7C15ULL) >> 52) &
                        (MAP_OPEN_SLOTS - 1)];
}

void efs_client_map_opened(efs_ino_t ino)
{
    __atomic_store_n(map_open_slot(ino), map_fresh_now_us(), __ATOMIC_RELEASE);
}

uint64_t efs_client_map_open_stamp(efs_ino_t ino)
{
    return __atomic_load_n(map_open_slot(ino), __ATOMIC_ACQUIRE);
}

__thread efs_ino_t efs_client_strict_ino;
__thread int efs_client_read_right;

int efs_client_map_fresh(efs_ino_t ino, uint32_t ci0, uint32_t ci1)
{
    if (ino && ino == efs_client_strict_ino)
        return 0;
    pthread_once(&map_fresh_once, map_fresh_init);
    if (ci0 >= ci1)
        return 0;
    uint64_t now = map_fresh_now_us();
    /* Strictly after the open: a pull in the same tick may predate it. */
    uint64_t opened = __atomic_load_n(map_open_slot(ino), __ATOMIC_ACQUIRE);
    for (uint32_t ci = ci0; ci < ci1; ci++) {
        uint32_t s = map_fresh_slot(ino, ci);
        pthread_mutex_t *mu = &map_fresh_mu[s & (MAP_FRESH_STRIPES - 1)];
        pthread_mutex_lock(mu);
        int ok = map_fresh[s].ino == ino && map_fresh[s].ci == ci &&
                 map_fresh[s].us > opened && now - map_fresh[s].us < map_fresh_ttl;
        pthread_mutex_unlock(mu);
        if (!ok)
            return 0;
    }
    /* K485: a row this mount committed to is not fresh, however new its stamp. */
    int ok = 1;
    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t ci = ci0; ci < ci1 && ok; ci++) {
        struct efs_chunk_entry ce;
        ok = efs_export_get_chunk(&g_client.export, ino, ci, &ce) != EFS_OK || !ce.pull_first;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    return ok;
}

/* K187: when a file's size was last asked of its server, kept as a mapping of a chunk no file has: tagged by inode,
 * the same freshness, and the same fence (an open, or a changed size, asks again). */
#define SIZE_ASKED_CI (UINT32_MAX - 1u)

static void size_asked(efs_ino_t ino, uint64_t us)
{
    map_fresh_mark(ino, SIZE_ASKED_CI, SIZE_ASKED_CI + 1, us);
}

static int pull_chunks_range(efs_ino_t ino, uint32_t start_ci, uint32_t end_ci,
                             struct pull_absent *ab)
{
    uint64_t pulled_us = map_fresh_now_us();
    if (!ino || start_ci >= end_ci)
        return EFS_OK;
    uint32_t start = start_ci;
    uint64_t give_up = 0;
    int refused = 0;
    while (start < end_ci) {
        uint32_t group_end = pull_group_end(start, end_ci);
        uint32_t cur = start;
        while (cur < group_end) {
            if (efs_client_rpc_past_deadline())
                return give_up ? EFS_ERR_NET : EFS_ERR_BUSY; /* K485: a run of refusals is EIO, read() has no EBUSY */
            struct efs_chunk_rec recs[EFS_GETCHUNKS_MAX];
            uint64_t before[EFS_CHUNK_GROUP_SIZE];
            uint32_t n = group_end - cur, asked;
            if (n > EFS_GETCHUNKS_MAX)
                n = EFS_GETCHUNKS_MAX;
            asked = n;
            map_snapshot(ino, cur, group_end, before);
            struct efs_map_tag tag;
            efs_client_read_tag(ino, &tag); /* K263: taken before the request leaves */
            uint64_t seq = efs_client_seq_next(); /* K485: this too */
            int grc = efs_client_rpc_getchunks(g_client.export_id, ino, cur,
                                               recs, &n);
            if (grc != EFS_OK)
                return grc;
            map_drop_absent(ino, cur, group_end, recs, n, asked, before, seq);
            if (n == 0) {
                pull_absent_mark(ab, cur, group_end);
                break;
            }
            if (ab && ab->bits) {
                uint32_t i, at = cur;

                for (i = 0; i < n; i++) {
                    if (recs[i].chunk_index > at)
                        pull_absent_mark(ab, at, recs[i].chunk_index);
                    at = recs[i].chunk_index + 1;
                }
            }
            for (uint32_t i = 0; i < n; ++i)
                if (chunk_rec_valid(&recs[i]) != EFS_OK)
                    return EFS_ERR_PROTO;
            int norow = 0;
            efs_client_read_tagged(&tag, apply_chunk_recs(ino, recs, n, seq, ab, &norow));
            if (norow && !(ab && ab->refused)) {
                /* K485: nobody keeps this reply: ask again, past the removal. Ends EIO at the thread's deadline (above)
                 * or one D64 budget after the first of a run of refusals; a refusal renews neither. */
                uint64_t now = map_fresh_now_us();
                if (!give_up)
                    give_up = now + EFS_IO_TIMEOUT_MS * 1000ull;
                else if (now >= give_up)
                    return EFS_ERR_NET;
                continue;
            }
            give_up = 0;
            refused |= norow;
            uint32_t next = recs[n - 1].chunk_index + 1;
            if (next <= cur)
                break;
            cur = next;
            if (n < EFS_GETCHUNKS_MAX) {
                pull_absent_mark(ab, cur, group_end);
                break;
            }
        }
        start = group_end;
    }
    if (!refused)
        map_fresh_mark(ino, start_ci, end_ci, pulled_us);
    return EFS_OK;
}

/* K485: the reader's own pull: a record that creates no row goes to mine[ci - base], bit ci - base of *hits. */
int efs_client_pull_chunks_range_mine(efs_ino_t ino, uint32_t start_ci, uint32_t end_ci, uint32_t base,
                                      uint32_t count, struct efs_chunk_entry *mine, uint64_t *hits)
{
    struct pull_absent ab = {.refused = mine, .rbase = base, .rend = base + (count < 64 ? count : 64)};
    int rc = pull_chunks_range(ino, start_ci, end_ci, &ab);
    *hits = ab.hits;
    return rc;
}

/* K485: a row this mount committed to since it was asked for is not the chunk: pull it once. 0: the table's row will
 * do; 1: the reply was not installed, *mine is it, for this caller only; 2: this reply says there is no row;
 * negative: the pull failed, and the old row is not used. */
int efs_client_row_refresh(efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *mine)
{
    struct efs_chunk_entry ce;
    pthread_mutex_lock(&g_client.idx_mu);
    int due = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == EFS_OK && ce.pull_first;
    pthread_mutex_unlock(&g_client.idx_mu);
    if (!due)
        return 0;
    uint8_t absent = 0;
    struct pull_absent ab = {.bits = &absent, .base = ci, .end = ci + 1,
                             .refused = mine, .rbase = ci, .rend = ci + 1};
    int rc = pull_chunks_range(ino, ci, ci + 1, &ab);
    if (rc == EFS_ERR_NOT_FOUND)
        return 0; /* unlinked and open: this mount's rows are all there is */
    if (rc != EFS_OK)
        return rc;
    if (ab.hits)
        return 1;
    if (!(absent & 1u))
        return 0;
    pthread_mutex_lock(&g_client.idx_mu);
    due = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == EFS_OK && ce.pull_first;
    pthread_mutex_unlock(&g_client.idx_mu);
    return due ? 2 : 0;
}

uint64_t efs_client_map_clock(void)
{
    return map_fresh_now_us();
}

/* K263 (c): a GETATTR sent at `us` proved the held mappings of [ci0, ci1) current. */
void efs_client_map_held(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t us)
{
    map_fresh_mark(ino, ci0, ci1, us);
}

/* Read keys of [ci0, ci1) (0 = no row). 1 when every row carries one
 * snapshot id; `holes` admits absent rows (only right after a pull). A row
 * this client wrote and has not seen published is served from its own
 * cache (read-your-writes) and needs no snapshot. */
static int map_snap_keys(efs_ino_t ino, uint32_t ci0, uint32_t ci1, int holes,
                         uint64_t *keys)
{
    uint64_t snap = 0, row_snap[EFS_PUB_UNIT_MAX];
    int ok = 1;

    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t ci = ci0; ci < ci1; ci++) {
        struct efs_chunk_entry ce;
        if (efs_export_get_chunk(&g_client.export, ino, ci, &ce) != EFS_OK) {
            keys[ci - ci0] = 0;
            row_snap[ci - ci0] = 0;
            ok &= holes;
            continue;
        }
        keys[ci - ci0] = efs_chunk_read_key(&ce);
        row_snap[ci - ci0] = ce.map_snap;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    for (uint32_t ci = ci0; ok && ci < ci1; ci++) {
        uint64_t rs = row_snap[ci - ci0];
        if (!keys[ci - ci0])
            continue;
        if (!rs) {
            ok = efs_dcache_has(ino, ci) || efs_client_putid_owns(ino, ci, 0);
            continue;
        }
        if (snap && rs != snap)
            ok = 0;
        snap = rs;
    }
    return ok;
}

/* One id for a range validated across windows, only while every row is
 * still the one validated. */
static int map_snap_restamp(efs_ino_t ino, uint32_t ci0, uint32_t ci1,
                            const uint64_t *keys)
{
    uint64_t snap = map_snap_next();
    int same = 1;

    pthread_mutex_lock(&g_client.idx_mu);
    for (uint32_t ci = ci0; same && ci < ci1; ci++) {
        struct efs_chunk_entry ce;
        int have = efs_export_get_chunk(&g_client.export, ino, ci, &ce) == EFS_OK;
        same = have ? efs_chunk_read_key(&ce) == keys[ci - ci0] : keys[ci - ci0] == 0;
    }
    for (uint32_t ci = ci0; same && ci < ci1; ci++)
        if (keys[ci - ci0])
            (void)efs_export_set_chunk_snap(&g_client.export, ino, ci, snap);
    pthread_mutex_unlock(&g_client.idx_mu);
    return same;
}

#define MAP_SNAPSHOT_TRIES 4
int efs_client_map_snapshot(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t *keys)
{
    uint64_t again[EFS_PUB_UNIT_MAX];
    uint32_t last;

    if (!ino || ci0 >= ci1 || ci1 - ci0 > EFS_PUB_UNIT_MAX || !keys)
        return EFS_ERR_INVAL;
    if (efs_client_map_fresh(ino, ci0, ci1) && map_snap_keys(ino, ci0, ci1, 0, keys))
        return EFS_OK;
    last = (ci1 - 1) & ~(EFS_CHUNK_GROUP_SIZE - 1u);
    for (unsigned attempt = 0; attempt < MAP_SNAPSHOT_TRIES; attempt++) {
        int rc = pull_chunks_range(ino, ci0, ci1, NULL);
        if (rc != EFS_OK)
            return rc;
        if (last <= ci0) {
            /* One window, one reply. */
            if (map_snap_keys(ino, ci0, ci1, 1, keys))
                return EFS_OK;
            continue;
        }
        /* Windows are separate snapshots: re-read every earlier one after
         * the last. Unchanged mappings were the state when the last window
         * was read, so the range is one state of the file. */
        (void)map_snap_keys(ino, ci0, ci1, 1, keys);
        rc = pull_chunks_range(ino, ci0, last, NULL);
        if (rc != EFS_OK)
            return rc;
        (void)map_snap_keys(ino, ci0, ci1, 1, again);
        if (!memcmp(keys, again, (ci1 - ci0) * sizeof(*keys)) &&
            map_snap_restamp(ino, ci0, ci1, keys))
            return EFS_OK;
    }
    return EFS_MAP_CHANGING;
}

int efs_client_map_snapshot_same(efs_ino_t ino, uint32_t ci0, uint32_t ci1,
                                 const uint64_t *keys)
{
    uint64_t now[EFS_PUB_UNIT_MAX];

    if (!ino || ci0 >= ci1 || ci1 - ci0 > EFS_PUB_UNIT_MAX || !keys)
        return 0;
    (void)map_snap_keys(ino, ci0, ci1, 1, now);
    return !memcmp(keys, now, (ci1 - ci0) * sizeof(*keys));
}

/* Records an open's FileID GETCHUNKS already carried: apply them like a
 * pull and stamp exactly those chunks fresh as of `pulled_us`, so the
 * first read does not ask the same owner for the same mapping again. */
void efs_client_map_install(efs_ino_t ino, const struct efs_chunk_rec *recs,
                            uint32_t n, uint64_t pulled_us, uint64_t asked)
{
    if (!ino || !recs || !n)
        return;
    for (uint32_t i = 0; i < n; ++i)
        if (chunk_rec_valid(&recs[i]) != EFS_OK)
            return;
    int norow = 0;
    apply_chunk_recs(ino, recs, n, asked, NULL, &norow);
    if (norow)
        return;
    for (uint32_t i = 0; i < n; ++i)
        map_fresh_mark(ino, recs[i].chunk_index, recs[i].chunk_index + 1, pulled_us);
}

/* One GETCHUNKS per chunk group, concurrent. A 1 GiB file is 128 groups;
 * issuing them one after another is the open-time stall D2 removes.
 * Up to PULL_FAN threads take groups from a shared cursor until the
 * range is covered. The STALE repull of a 36-rank shared-file fsync
 * walks the whole file (1600 groups of a 12 GiB IOR hard file); one
 * RPC at a time that was 12 s of the 8 s REPORT budget
 * (`report-stale … pull_ms=12115`, Sep 30 IO-500). */
#define PULL_FAN 16

struct pull_fan {
    efs_ino_t ino;
    uint32_t next;
    uint32_t end;
    int rc;
    uint64_t deadline;
    pthread_mutex_t mu;
    struct pull_absent *ab;
};

static void *pull_fan_thread(void *arg)
{
    struct pull_fan *f = arg;
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(f->deadline);

    for (;;) {
        uint32_t s, ge;
        int rc;

        pthread_mutex_lock(&f->mu);
        if (f->rc != EFS_OK || f->next >= f->end) {
            pthread_mutex_unlock(&f->mu);
            break;
        }
        if (efs_client_rpc_past_deadline()) {
            f->rc = EFS_ERR_BUSY;
            pthread_mutex_unlock(&f->mu);
            break;
        }
        s = f->next;
        ge = pull_group_end(s, f->end);
        f->next = ge;
        pthread_mutex_unlock(&f->mu);
        rc = pull_chunks_range(f->ino, s, ge, f->ab);
        if (rc != EFS_OK) {
            pthread_mutex_lock(&f->mu);
            if (f->rc == EFS_OK)
                f->rc = rc;
            pthread_mutex_unlock(&f->mu);
        }
    }
    efs_client_rpc_set_deadline_ms(previous);
    return NULL;
}

static int pull_groups_parallel(efs_ino_t ino, uint32_t start_ci,
                                uint32_t end_ci, struct pull_absent *ab)
{
    struct pull_fan f;
    pthread_t th[PULL_FAN];
    int started[PULL_FAN];
    uint32_t ngroups;
    int nth, i;

    if (start_ci >= end_ci)
        return EFS_OK;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    ngroups = ((end_ci - 1) >> EFS_CHUNK_GROUP_SHIFT) -
              (start_ci >> EFS_CHUNK_GROUP_SHIFT) + 1u;
    if (ngroups <= 1)
        return pull_chunks_range(ino, start_ci, end_ci, ab);
    f.ino = ino;
    f.next = start_ci;
    f.end = end_ci;
    f.rc = EFS_OK;
    f.ab = ab;
    f.deadline = efs_client_rpc_deadline_ms();
    pthread_mutex_init(&f.mu, NULL);
    nth = ngroups < PULL_FAN ? (int)ngroups : PULL_FAN;
    for (i = 1; i < nth; i++)
        started[i] = pthread_create(&th[i], NULL, pull_fan_thread, &f) == 0;
    pull_fan_thread(&f); /* the caller is worker 0 */
    for (i = 1; i < nth; i++)
        if (started[i])
            pthread_join(th[i], NULL);
    pthread_mutex_destroy(&f.mu);
    return f.rc;
}

int efs_client_pull_chunks_range(efs_ino_t ino, uint32_t start_ci,
                                 uint32_t end_ci)
{
    return pull_groups_parallel(ino, start_ci, end_ci, NULL);
}

/* Same pull; `absent` (caller-zeroed, (end_ci - start_ci + 7) / 8 bytes)
 * gets bit (ci - start_ci) for every chunk the host has no row for. On
 * an RPC error the bitmap is partial like the table. */
int efs_client_pull_chunks_range_absent(efs_ino_t ino, uint32_t start_ci,
                                        uint32_t end_ci, uint8_t *absent)
{
    /* K485's members too: a refused reply writes through `refused` when it is not NULL */
    struct pull_absent ab = {.bits = absent, .base = start_ci, .end = end_ci};

    return pull_groups_parallel(ino, start_ci, end_ci, absent ? &ab : NULL);
}

static void pull_file_layout(const struct efs_inode *rpc)
{
    if ((rpc->mode & S_IFMT) != S_IFREG)
        return;
    /* D2: a regular file adopts the inode row only. pull_layout_miss
     * is the chunk-map path. The 64-lane size stat stays at open. */
}

/* Read-miss resolution (Phase 2b follow-on, tightened Sep 19): the local
 * chunk table is only a cache — rows are pulled at adopt, and the row
 * (with its whole chunk array) is EVICTED on the last close
 * (efs_client_stage_evict_ino) or by the Part A evictor. So a missing
 * chunk row inside the file size is, in the common case, not a hole but a
 * cache miss, and the pull that refills it can fail under load (GETCHUNKS
 * NET/BUSY on a busy owner; pull_chunks_range used to swallow that).
 *
 * The old version rate-limited this to one pull per ino per SECOND and
 * let every other miss zero-fill. IO-500 ior-easy-read (rank N reads the
 * 1.2 GiB file rank N+1 just wrote and closed on the same node): the
 * writer's row was evicted at close, the reopen pull was partial under
 * the 9x4 load, and 38054 of 42234 1 MiB reads came back as zeros in
 * 1.36 s — no fetch at all. Earlier the writer's dcache image papered
 * over the missing map; once the overlay demanded a current map entry
 * (dcache_image_current) the zeros showed.
 *
 * Now: always pull the missing range; a miss is a hole only after a
 * SUCCESSFUL pull that covered it. On a pull error the caller gets the
 * error and must not zero-fill. A successful pull of a superset range is
 * reused for 200 ms per ino so a genuinely sparse file read in small
 * pieces costs one GETCHUNKS per range, not one per read. */
int efs_client_pull_layout_miss(efs_ino_t ino, uint32_t ci0, uint32_t ci1)
{
    /* Metadata window: start at the prefetch depth, double while the
     * caller keeps asking at the end of the covered range, cap so this
     * never becomes a whole-map pull. One extra window is pulled ahead
     * of the range the read asked for. Internal; no knob. */
    enum { META_WIN_MIN = 16, META_WIN_MAX = 256 };
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static struct {
        efs_ino_t ino;
        uint32_t ci0, ci1;
        uint32_t win;
        uint64_t ns;
    } seen[64];
    static uint32_t next;
    if (!ino || ci0 >= ci1 || efs_ino_is_meta_table(ino))
        return EFS_OK;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
    pthread_mutex_lock(&mu);
    int slot = -1;
    for (uint32_t i = 0; i < 64; i++) {
        if (seen[i].ino == ino) {
            slot = (int)i;
            break;
        }
    }
    int seq = slot >= 0 && seen[slot].ns &&
              ci0 >= seen[slot].ci0 &&
              (uint64_t)ci0 <= (uint64_t)seen[slot].ci1 + EFS_CHUNK_GROUP_SIZE;
    /* Fresh means the requested range [ci0, ci1) is inside a pull
     * younger than 200 ms AND that pull still has a full window of
     * lookahead past ci1. The old test required seen.ci1 >= ci0+2*win.
     * seen.ci1 was the previous call's ahead, which is one group short
     * of this call's ahead once the window stops growing, so every
     * 1 MiB read issued a GETCHUNKS (Oct 1 dd). Extend only when the
     * covered range ends within `win` of ci1; pull [seen.ci1, ci1+2*win)
     * then, not the range we already have. */
    int covered = ino != efs_client_strict_ino && slot >= 0 && seen[slot].ns &&
                  now - seen[slot].ns < 200000000ull &&
                  seen[slot].ci0 <= ci0 && seen[slot].ci1 >= ci1;
    uint32_t win = META_WIN_MIN;
    if (seq && seen[slot].win)
        win = seen[slot].win;
    if (covered && (uint64_t)seen[slot].ci1 >= (uint64_t)ci1 + win) {
        pthread_mutex_unlock(&mu);
        return EFS_OK;
    }
    uint32_t pull_from = ci0;
    uint32_t cov0 = ci0;
    uint32_t ahead;
    if (covered) {
        pull_from = seen[slot].ci1;
        cov0 = seen[slot].ci0;
    } else if (seq && seen[slot].ci1 > ci0) {
        cov0 = seen[slot].ci0;
    }
    if (seq && win < META_WIN_MAX / 2)
        win = win ? win * 2 : META_WIN_MIN;
    else if (seq)
        win = META_WIN_MAX;
    uint64_t limit = (uint64_t)ci1 + win * 2u;
    ahead = limit > UINT32_MAX ? UINT32_MAX : (uint32_t)limit;
    if (!covered && seq && seen[slot].ci1 > ci0 && seen[slot].ci1 < ahead)
        pull_from = seen[slot].ci1;
    if (ahead < pull_from)
        ahead = pull_from;
    pthread_mutex_unlock(&mu);
    int rc = EFS_OK;
    if (pull_from < ahead)
        rc = pull_groups_parallel(ino, pull_from, ahead, NULL);
    if (rc != EFS_OK)
        return rc;
    pthread_mutex_lock(&mu);
    if (slot < 0 || seen[slot].ino != ino) {
        slot = -1;
        for (uint32_t i = 0; i < 64; i++)
            if (seen[i].ino == ino) {
                slot = (int)i;
                break;
            }
        if (slot < 0)
            slot = (int)(next++ % 64);
    }
    seen[slot].ino = ino;
    seen[slot].ci0 = cov0;
    seen[slot].ci1 = ahead;
    seen[slot].win = win;
    seen[slot].ns = now;
    pthread_mutex_unlock(&mu);
    return EFS_OK;
}

static void invalidate_file_layout(const struct efs_inode *rpc, int drop_dcache)
{
    /* The new inode authority also fences map freshness. Dropping decoded
     * bytes alone leaves pre-truncate mappings usable until their TTL, and
     * pull_file_layout deliberately performs no eager GETCHUNKS. A late pull
     * stamped before this boundary must not make those mappings fresh again. */
    efs_client_map_opened(rpc->ino);
    uint32_t cs = data_chunk_size();
    uint32_t nci = 0;
    if (cs && rpc->size)
        nci = (uint32_t)((rpc->size + cs - 1) / cs);
    for (uint32_t ci = 0; ci < nci; ci++) {
        efs_rdcache_invalidate(rpc->ino, ci);
        /* A size grow (O_APPEND) must not drop the published have_base=1
         * cache. That forced every close to GET+merge and blew the
         * mtime_monotonic 80-stat budget. Shrink or same-size remap
         * (peer hole fill) still drops. */
        if (drop_dcache)
            efs_dcache_drop_if_clean(rpc->ino, ci);
    }
}

/* Adopt an inode the primary just confirmed. A local row that this client
 * dirtied stays (size/pack fresher until REPORT_CHUNKS). A peer's later
 * write is newer on the primary — merge size/pack when remote grew or
 * has a newer mtime (posix2 peer_shared_pwrite). */
static void adopt_rpc_inode(const struct efs_inode *rpc)
{
    if (!rpc || rpc->ino == 0)
        return;
    efs_client_stage_touch(rpc->ino);
    int is_new = 0;
    int take_remote = 0;
    int drop_dcache = 0;
    efs_ino_t lock = rpc->parent ? rpc->parent : rpc->ino;
    efs_client_lock_dir(lock);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode local;
    if (efs_export_get_inode(&g_client.export, rpc->ino, &local) != 0) {
        /* K185: a read that sees this row's size must not trust an older
         * mapping: fence first, under the same idx_mu hold. */
        efs_client_map_opened(rpc->ino);
        (void)efs_export_upsert_inode(&g_client.export, rpc);
        is_new = 1;
    } else if ((rpc->mode & S_IFMT) == S_IFREG) {
        /* Size growth may be peer publication. A clean owner EOF also
         * permits shrink regardless of wall-clock mtime; unpublished local
         * bodies protect their EOF below. Attribute-only changes must not
         * discard the writer's unflushed dcache. */
        int newer = rpc->mtime > local.mtime ||
                    (rpc->mtime == local.mtime &&
                     rpc->mtime_nsec > local.mtime_nsec);
        int times_differ = rpc->mtime != local.mtime ||
                           rpc->mtime_nsec != local.mtime_nsec;
        /* An inode-only REPORT can retire its size mark before its dirty
         * dcache body is PUT. That body still owns the accepted local EOF;
         * a newer empty owner echo must not shrink it in that interval. */
        int local_dirty = efs_client_ino_has_unpublished_data(rpc->ino);
        int mtime_pinned = efs_client_mtime_is_pinned(rpc->ino);
        /* Equal-size with a newer mtime also takes the remote: a peer can
         * change chunk mappings without changing size (writing into a
         * pre-sized file's holes). Size-only growth misses that — the
         * reader then serves zeros/stale mappings forever (mc_stress
         * rwfile). Our own reports echo back with the same mtime, so this
         * does not re-pull on our own writes.
         * utimens may move mtime backwards. Once REPORT has cleared dirty
         * the owner is authoritative, including an older setattr. A
         * pinned dirty row must not take a newer REPORT echo ("now"). */
        int take_mtime = 0;
        if (mtime_pinned && local_dirty)
            take_mtime = 0;
        else if (!local_dirty && times_differ)
            take_mtime = 1;
        else if (newer)
            take_mtime = 1;
        /* A fresh clean EOF does not need a newer wall-clock mtime:
         * utimens can move time backwards. Pending data ownership above,
         * rather than a timestamp guess, protects an unpublished EOF. */
        /* K564: resize_file installs the SETATTR collect under idx_mu.
         * A shrink advances the epoch. Within one epoch a base-only
         * extension can leave the lane revision unchanged, so the smaller
         * of two such sizes cannot supersede the larger. Zero revisions
         * are unversioned local rows. Still merge link and set-ID bits. */
        int stale = local.revision && rpc->revision &&
            (rpc->content_epoch < local.content_epoch ||
             (rpc->content_epoch == local.content_epoch &&
              (rpc->revision < local.revision ||
               (rpc->revision == local.revision && rpc->size < local.size))));
        if (stale)
            take_mtime = 0;
        int grow = !stale && rpc->size > local.size;
        int same = rpc->size == local.size;
        int shrink = !stale && rpc->size < local.size && !local_dirty;
        /* Owner nlink is cluster-shared. Dual-apply of this client's
         * link/unlink only bumps locally; a peer's concurrent link is
         * missing until GETATTR/LOOKUP. Merge it here without treating
         * it as a data-layout change. */
        int nlink_changed = rpc->nlink != local.nlink;
        /* K185: the row keeps the epoch of the size it holds: the reply's
         * when its size is taken, a newer one when the sizes agree, and
         * unchanged when unpublished data refused a shrink. */
        int newer_epoch = same && rpc->content_epoch > local.content_epoch;
        /* K220: write() asks about set-ID bits only when the held row shows one. A bit in any reply goes in and no
         * reply takes it out: no field of the row orders two readings of a mode (chmod moves neither mtime nor
         * content_epoch, and ctime here is also stamped by this client's clock). This mount's chmod removes it. */
        uint32_t setid = rpc->mode & (S_ISUID | S_ISGID) & ~local.mode;
        local.mode |= setid;
        int newer_rev = same && !stale && rpc->revision > local.revision;
        if (grow || (take_mtime && same) || shrink || nlink_changed || newer_epoch || newer_rev || setid) {
            if (grow || shrink || newer_epoch || newer_rev)
                local.revision = rpc->revision;
            if (grow || shrink)
                local.size = rpc->size;
            if (grow || shrink || newer_epoch) {
                local.content_epoch = rpc->content_epoch;
                efs_client_map_opened(rpc->ino); /* before the row shows it */
            }
            if (take_mtime) {
                local.mtime = rpc->mtime;
                local.mtime_nsec = rpc->mtime_nsec;
            }
            if (nlink_changed) {
                local.nlink = rpc->nlink;
                local.ctime = rpc->ctime;
            }
            /* The accepted row's present count rides along; stat still
             * takes the max with the local table at read time. */
            if (!stale)
                local.alloc_chunks = rpc->alloc_chunks;
            (void)efs_export_upsert_inode(&g_client.export, &local);
            if (grow || shrink || (same && take_mtime)) {
                take_remote = 1;
                /* Only a shrink drops clean dcache slots. Same-size +
                 * newer mtime used to drop too (peer hole-fill visibility,
                 * mc_stress rwfile), but that also fired on our OWN report
                 * echo (server-stamped mtime) during O_APPEND getattr and
                 * discarded a clean-but-unreported slot — the only replay
                 * source for its in-flight object. The next append rebuilt
                 * the slot from the committed map gen with just its own
                 * range; when the in-flight report lost its CAS the replay
                 * overlaid only that range and the earlier bytes were gone
                 * (concurrent_appends 190→22/200 lines). Reads no longer
                 * need the drop: efs_dcache_copy serves a whole image only
                 * when the chunk map still names it (dcache_image_current),
                 * and take_remote re-pulls the map. */
                drop_dcache = shrink;
            }
        }
    } else if (efs_mode_is_dir(rpc->mode)) {
        /* Namespace mutations do not own unpublished directory attrs.
         * The local directory LOOKUP shortcut needs the committed times. */
        (void)efs_export_upsert_inode(&g_client.export, rpc);
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(lock);
    if (is_new) {
        pull_file_layout(rpc);
        return;
    }
    if (take_remote) {
        invalidate_file_layout(rpc, drop_dcache);
        pull_file_layout(rpc);
    }
}

/* K224: a read of the table needs idx_mu: another thread's insert, under another directory's stripe, moves the slab
 * directory and the indexes. A stripe alone only keeps the evictor out. */
int efs_client_stat_local(efs_ino_t ino, struct efs_inode *out)
{
    if (!out || !ino)
        return EFS_ERR_INVAL;
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_inode(&g_client.export, ino, out);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    return rc == 0 ? EFS_OK : EFS_ERR_NOT_FOUND;
}

/* Pending local writes retain their EOF/mtime until publication. The RPC
 * supplies every other attribute. more=1 is a walk intermediate; directories
 * never receive a local data overlay. */
static void overlay_local_size(struct efs_inode *child, int more)
{
    /* Directory attrs are authoritative: local namespace dirtiness does
     * not grant ownership of parent times after a committed rename. */
    if (efs_mode_is_dir(child->mode))
        return;
    int dirty = efs_client_ino_has_unpublished_data(child->ino);
    (void)more;
    if (!dirty)
        return;
    efs_ino_t lk = child->parent ? child->parent : child->ino;
    struct efs_inode local;
    int have;
    efs_client_lock_dir(lk);
    pthread_mutex_lock(&g_client.idx_mu);
    have = (efs_export_get_inode(&g_client.export, child->ino, &local) == 0);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(lk);
    if (have && dirty) {
        /* Pending writes own these data attributes, not an entire inode.
         * Replacing the row also restored stale DAC, name/parent and epoch
         * fields over a successful authority read. */
        /* K188: past the authority's size only this client's own unpublished
         * bytes count; the cached size may predate another client's truncate. */
        if (local.size > child->size) {
            uint64_t end = efs_client_ino_written_end(child->ino, child->size, local.size);
            if (end > local.size)
                end = local.size;
            if (end > child->size)
                child->size = end;
        }
        child->mtime = local.mtime;
        child->mtime_nsec = local.mtime_nsec;
    }
}

/* Data operations use an operation-local owner row. A transport failure is
 * not an EOF answer, and no shared inode or replay image is replaced here. */
int efs_client_data_view(efs_ino_t ino, struct efs_inode *out)
{
    int rc = efs_client_rpc_getattr(g_client.export_id, ino, out);
    if (rc == EFS_OK)
        overlay_local_size(out, 0);
    return rc;
}

/* Open-handle getattr always asks the authority. Only locally accepted data
 * (EOF/mtime while unpublished) overlays that
 * reply. Permissions, ownership, names, link count and content epoch are never
 * supplied by dirty data. On transport failure a held open file can still
 * expose its local data row; permission/namespace callers must use the strict
 * stat_refresh path, which propagates authority failures. */
int efs_client_stat_open(efs_ino_t ino, struct efs_inode *out)
{
    struct efs_inode local, rpc;
    int have, rpc_ok;

    if (!out || !ino)
        return EFS_ERR_INVAL;
    have = efs_client_stat_local(ino, &local) == EFS_OK;
    uint64_t asked = map_fresh_now_us();
    rpc_ok = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (!have && rpc_ok != EFS_OK)
        return rpc_ok;
    if (!have) {
        adopt_rpc_inode(&rpc);
        /* Another lookup may hydrate the cache between the initial miss
         * and this reply. Its row is not this operation's authority. */
        *out = rpc;
        overlay_local_size(out, 0);
        return EFS_OK;
    }
    /* Both OPEN and CREATE hold a lease, so the last unlink stores nlink
     * zero until last close. A missing row still leaves the local ghost
     * available; transport errors keep the local count. */
    if (rpc_ok == EFS_ERR_NOT_FOUND)
        rpc.nlink = 0;
    else if (rpc_ok != EFS_OK) {
        *out = local;
        return EFS_OK;
    }
    /* K220: stat() shows this reply's mode even when the row is not adopted below (unpublished data). */
    uint32_t setid = rpc_ok == EFS_OK ? rpc.mode & (S_ISUID | S_ISGID) & ~local.mode : 0;
    if (rpc.nlink != local.nlink || setid) {
        struct efs_inode cur;

        local.mode |= setid;
        local.nlink = rpc.nlink;
        if (rpc_ok == EFS_OK)
            local.ctime = rpc.ctime;
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        if (efs_export_get_inode(&g_client.export, ino, &cur) == 0) {
            cur.nlink = local.nlink;
            cur.mode |= setid;
            if (rpc_ok == EFS_OK)
                cur.ctime = rpc.ctime;
            (void)efs_export_upsert_inode(&g_client.export, &cur);
            local = cur;
        }
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
    }
    if (rpc_ok == EFS_OK) {
        /* fstat's accepted clean EOF must also bound the subsequent data
         * read: FOPEN_DIRECT_IO does not clamp that read to kernel i_size.
         * Adoption keeps unpublished bodies, and invalidates a clean shrink. */
        if (!efs_client_ino_has_unpublished_data(ino)) {
            adopt_rpc_inode(&rpc);
            size_asked(ino, asked);
        }
        *out = rpc;
        overlay_local_size(out, 0);
    } else {
        *out = local; /* the leased unlink-open ghost */
    }
    return EFS_OK;
}

int efs_client_stat_ino(efs_ino_t ino, struct efs_inode *out)
{
    if (!out || !ino)
        return EFS_ERR_INVAL;
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    if (efs_export_get_inode(&g_client.export, ino, out) == 0) {
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
        return EFS_OK;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);

    struct efs_inode rpc;
    uint64_t asked = map_fresh_now_us();
    int grc = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (grc != EFS_OK)
        return grc;
    adopt_rpc_inode(&rpc);
    size_asked(ino, asked);
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    if (efs_export_get_inode(&g_client.export, ino, out) == 0) {
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
        return EFS_OK;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    *out = rpc;
    return EFS_OK;
}

int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *out)
{
    if (!out || !ino)
        return EFS_ERR_INVAL;
    struct efs_inode rpc;
    uint64_t asked = map_fresh_now_us();
    int grc = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (grc != EFS_OK)
        return grc;
    efs_client_adopt_lookup(&rpc, out);
    size_asked(ino, asked);
    return EFS_OK;
}

/* K195: the size stat() reports for a file this client holds unpublished data for, taken into the caller's copy of
 * the row with the epoch it belongs to. The cached row is not touched: it caps what a REPORT may claim. */
int efs_client_size_unpublished(efs_ino_t ino, struct efs_inode *row)
{
    /* Sampled before the question: a REPORT applied between the reply and the overlay takes its end out of the cache. */
    uint64_t own = efs_client_ino_written_end(ino, 0, row->size);
    struct efs_inode now;
    int rc = efs_client_rpc_getattr(g_client.export_id, ino, &now);
    if (rc != EFS_OK)
        return rc;
    overlay_local_size(&now, 0);
    uint64_t size = own > now.size ? own : now.size;
    if (size < row->size)
        row->size = size;
    row->content_epoch = now.content_epoch;
    return EFS_OK;
}

/* K187: a read stopped at byte `at`, short of its request, on the cached size. When that size was not asked within the
 * map freshness, ask. Only growth is adopted here (a shrink shows as a newer truncate epoch, read_round_check).
 * *grew: the file reaches past `at`. No inode (removed, held open) leaves the cached answer. A failed request
 * leaves *grew 0 and no stamp, so the next such read asks again. */
int efs_client_size_catch_up(efs_ino_t ino, uint64_t at, int *grew)
{
    *grew = 0;
    if (efs_client_map_fresh(ino, SIZE_ASKED_CI, SIZE_ASKED_CI + 1))
        return EFS_OK;
    struct efs_inode rpc, local;
    uint64_t asked = map_fresh_now_us();
    int rc = efs_client_rpc_getattr(g_client.export_id, ino, &rpc);
    if (rc != EFS_OK)
        return rc == EFS_ERR_NOT_FOUND ? EFS_OK : rc;
    if (efs_client_stat_local(ino, &local) == EFS_OK && rpc.size > local.size)
        adopt_rpc_inode(&rpc);
    size_asked(ino, asked);
    *grew = rpc.size > at;
    return EFS_OK;
}

void efs_client_adopt_lookup(const struct efs_inode *rpc, struct efs_inode *out)
{
    if (!rpc || rpc->ino == 0)
        return;
    adopt_rpc_inode(rpc);
    if (out) {
        *out = *rpc;
        overlay_local_size(out, 0);
    }
}

/* A path can hold at most one component per two bytes ("/x"). */
#define EFS_WALK_MAX_COMPS 2048
/* Below this depth a path costs so few round trips that the extra RPC on a
 * batch miss would not pay for itself. */
#define EFS_WALK_BATCH_MIN 8

/* Resolve comp[0 .. ncomp-2] -- the leaf's ancestor chain -- with batched
 * LOOKUP_PATH calls of up to 64 components each. On EFS_OK *parent is the
 * leaf's parent and *idx is ncomp-1. Any other return means "could not
 * batch" and the caller
 * does the per-component walk, so a batch miss can never change an answer.
 */
static int walk_batch_ancestors(char *const *comp, size_t ncomp,
                                efs_ino_t *parent, size_t *idx)
{
    efs_ino_t cur = EFS_ROOT_INO;
    size_t done = 0;

    while (done < ncomp - 1) {
        struct efs_msg_inode_lookup_path_reply r;
        char cbuf[4096];
        size_t n = 0, len = 0;

        while (done + n < ncomp - 1 && n < EFS_LOOKUP_PATH_MAX_DEPTH) {
            size_t cl = strlen(comp[done + n]);
            if (len + cl + 2 > sizeof(cbuf))
                break;
            cbuf[len++] = '/';
            memcpy(cbuf + len, comp[done + n], cl);
            len += cl;
            n++;
        }
        if (n == 0)
            return EFS_ERR_NOT_FOUND;
        cbuf[len] = '\0';

        if (efs_client_rpc_lookup_path(g_client.export_id, cur, cbuf,
                                       EFS_LOOKUP_PATH_F_ANCESTORS,
                                       &r) != EFS_OK)
            return EFS_ERR_NOT_FOUND;
        /* The server records an ancestor for every component but the last of
         * the path it was given; anything else means it truncated and the
         * exec chain would have a hole. */
        if (r.ancestor_count != n - 1)
            return EFS_ERR_NOT_FOUND;

        cur = r.inode.ino;
        done += n;
    }

    *parent = cur;
    *idx = ncomp - 1;
    return EFS_OK;
}

static int lookup_walk(const char *path, struct efs_inode *out)
{
    if (!path || path[0] != '/')
        return EFS_ERR_INVAL;

    if (strcmp(path, "/") == 0)
        return efs_client_stat_local(EFS_ROOT_INO, out);

    /* Cut 4: names/nlink always from the owner. The local table is not a
     * metadata replica — dir short-circuit, created_recent, and lookup_cache
     * served stale nlink/dentry (posix2 hardlink, rename chase). Dirty
     * size/pack still overlay after RPC so unflushed writes stay visible. */

    /* Copy onto the stack (bounded by PATH_MAX) instead of a per-lookup
     * strdup/free on the getattr/lookup hot path. */
    char pbuf[4096];
    size_t plen = strlen(path + 1);
    if (plen >= sizeof(pbuf))
        return EFS_ERR_INVAL;
    memcpy(pbuf, path + 1, plen + 1);

    char *comp[EFS_WALK_MAX_COMPS];
    size_t ncomp = 0, i;
    {
        char *save = NULL;
        char *part = strtok_r(pbuf, "/", &save);
        while (part) {
            if (ncomp == EFS_WALK_MAX_COMPS)
                return EFS_ERR_INVAL;
            comp[ncomp++] = part;
            part = strtok_r(NULL, "/", &save);
        }
    }
    if (ncomp == 0)
        return EFS_ERR_INVAL;

    efs_client_ensure_dir_locks();

    /* Cut 4: per-component LOOKUP(+GETATTR) for the leaf -- names/nlink
     * always come from the owner. The ancestor chain above it carries no
     * such requirement, so deep paths batch it (see walk_batch_ancestors);
     * LOOKUP_PATH misses nested names on extra shards (hashed ROOT dest),
     * which falls back to walking every component from the root. */

    efs_ino_t parent = EFS_ROOT_INO;
    int rc = EFS_ERR_NOT_FOUND;
    i = 0;
    if (ncomp > EFS_WALK_BATCH_MIN) {
        int brc = walk_batch_ancestors(comp, ncomp, &parent, &i);
        if (brc != EFS_OK) {
            parent = EFS_ROOT_INO;
            i = 0;
        }
    }
    for (; i < ncomp; i++) {
        int more = (i + 1 < ncomp);
        struct efs_inode child;
        int lrc = efs_client_rpc_lookup(g_client.export_id, parent, comp[i],
                                        &child);
        if (lrc != EFS_OK) {
            rc = (lrc == EFS_ERR_NOT_FOUND) ? EFS_ERR_NOT_FOUND : lrc;
            break;
        }
        adopt_rpc_inode(&child);
        overlay_local_size(&child, more);
        parent = child.ino;
        *out = child;
        rc = EFS_OK;
    }

    return rc;
}

int efs_client_lookup(const char *path, struct efs_inode *out)
{
    return lookup_walk(path, out);
}

efs_ino_t efs_client_create(efs_ino_t parent, const char *name, uint32_t mode,
                            uid_t uid, gid_t gid)
{
    return efs_client_create_ex(parent, name, mode, uid, gid, 0);
}

efs_ino_t efs_client_create_ex(efs_ino_t parent, const char *name, uint32_t mode,
                               uid_t uid, gid_t gid, uint32_t flags)
{
    efs_ino_t ino = 0;
    (void)efs_client_create_result(parent, name, mode, uid, gid, flags, &ino);
    return ino;
}

static void create_stage_inode(efs_ino_t parent, const char *name, uint32_t mode,
                                uid_t uid, gid_t gid, const struct efs_inode *out,
                                int publish)
{
    /* Pin across the local insert. Generic regular-file staging retains dirty rows
     * for later data publication; committed directory mirrors may evict. */
    efs_client_stage_pin(out->ino);
    efs_client_stage_pin(parent);
    efs_client_lock_dir(parent);
    pthread_mutex_lock(&g_client.idx_mu);
    /* create_with_ino applies the same side effects as the primary
     * (parent nlink++ for a subdirectory, indexes, rollups). Upsert
     * alone would leave the local parent nlink stale.
     * On a sharded export mirror the server's apply: the full row lives
     * on the child shard's table (so the data path's get_inode finds it),
     * plus a dentry row on the parent's shard when the two differ.
     * bits==0: both are the main table — identical to the old path. */
    struct efs_export *ctab = efs_export_table_for_ino(&g_client.export,
                                                       out->ino);
    struct efs_export *ptab = efs_export_table_for_ino(&g_client.export,
                                                       parent);
    if (!ctab)
        ctab = &g_client.export;
    if (efs_export_create_with_ino(ctab, out->ino, parent, mode,
                                   uid, gid, name) == 0)
        efs_export_upsert_inode(ctab, out);
    if (ptab && ptab != ctab) {
        if (efs_export_create_with_ino(ptab, out->ino, parent, mode,
                                       uid, gid, name) == 0)
            efs_export_upsert_inode(ptab, out);
    }
    efs_export_set_mtime(&g_client.export, parent, now());
    efs_client_stage_touch(out->ino);
    /* Mark dirty BEFORE dropping the locks: the staging-table evictor runs
     * under the same table lock, so staging + dirty-mark must be one atomic
     * hold — otherwise the row could be evicted in the gap and the later
     * REPORT would skip the missing row (its size/chunk recs never reach
     * the server). Peers never mark this ino dirty. */
    /* CREATE/MKDIR already committed these rows. Generic regular-file
     * staging retains dirty protection; FUSE's adopted open pin protects
     * its clean mirror. Never clear existing dirty ownership. */
    if (publish && !S_ISDIR(out->mode)) {
        efs_client_mark_ino_dirty(out->ino);
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(parent);
    efs_client_stage_unpin(parent);
    efs_client_stage_unpin(out->ino);
}

/* FUSE calls this only after retained adoption owns the open pin. CREATE's
 * returned empty row is already committed; an empty close owes no REPORT.
 * Real writes establish dirty ownership normally. Generic library CREATE
 * keeps its old dirty protection because it may have no open-pin hooks. */
int efs_client_create_stage_open_result(const struct efs_client_create_request *request)
{
    if(!request || !request->complete || request->result!=EFS_OK ||
       !request->inode.ino || !S_ISREG(request->inode.mode))return EFS_ERR_STALE;
    if(!efs_client_stage_is_open(request->inode.ino))return EFS_ERR_BUSY;
    create_stage_inode(request->wire.create.parent,request->wire.create.name,
        request->wire.create.mode,request->wire.create.uid,request->wire.create.gid,
        &request->inode,0);
    /* A failed cache allocation must not acknowledge a descriptor whose
     * first write cannot find its pinned row. The caller retains CLOSE. */
    struct efs_inode staged;
    return efs_client_stat_local(request->inode.ino,&staged)==EFS_OK ?
        EFS_OK : EFS_ERR_NOMEM;
}

int efs_client_create_result_inode(efs_ino_t parent, const char *name, uint32_t mode,
                                   uid_t uid, gid_t gid, uint32_t flags,
                                   efs_ino_t *ino, struct efs_inode *created)
{
    if (created)
        memset(created, 0, sizeof(*created));
    if (!ino)
        return EFS_ERR_INVAL;
    *ino = 0;
    /* Direct library callers have no FUSE request deadline. Give admission
     * and transport one shared normal I/O budget: the receipt window must
     * not fail at its unrelated one-second fallback while an older valid
     * RPC still owns the oldest slot. Never extend an inherited deadline. */
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous) {
        struct timespec ts;
        if (clock_gettime(CLOCK_MONOTONIC, &ts)) return EFS_ERR_IO;
        uint64_t end = (uint64_t)ts.tv_sec * 1000u + ts.tv_nsec / 1000000u + EFS_IO_TIMEOUT_MS;
        efs_client_rpc_set_deadline_ms(end);
    }
    int publish = !S_ISDIR(mode);
    int admission = publish ? efs_client_report_admit(1) : EFS_OK;
    if (admission != EFS_OK) {
        efs_client_rpc_set_deadline_ms(previous);
        return admission;
    }
    /* Phase 2b: the mutation runs on the metadata primary (which allocates the
     * ino and persists via the server flush thread). Dual-apply the returned
     * inode to the local snapshot so the data path sees it immediately. */
    struct efs_inode out;
    int rc = efs_client_rpc_create(g_client.export_id, parent, name, mode,
                                   uid, gid, flags, NULL, &out);
    if (rc == EFS_OK) {
        create_stage_inode(parent, name, mode, uid, gid, &out,1);
        *ino = out.ino;
        if (created)
            *created = out;
    }
    if (publish) efs_client_report_unreserve();
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

int efs_client_create_result(efs_ino_t parent, const char *name, uint32_t mode,
                               uid_t uid, gid_t gid, uint32_t flags, efs_ino_t *ino)
{
    return efs_client_create_result_inode(parent, name, mode, uid, gid, flags,
                                           ino, NULL);
}

int efs_client_symlink_result(efs_ino_t parent, const char *name,
                               const uint8_t *target, uint32_t target_len,
                               uid_t uid, gid_t gid, efs_ino_t *ino)
{
    if (!ino)
        return EFS_ERR_INVAL;
    *ino = 0;
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous) {
        struct timespec ts;
        if (clock_gettime(CLOCK_MONOTONIC, &ts)) return EFS_ERR_IO;
        efs_client_rpc_set_deadline_ms((uint64_t)ts.tv_sec * 1000u +
                                       ts.tv_nsec / 1000000u + EFS_IO_TIMEOUT_MS);
    }
    /* Target bytes commit with metadata. No data-write admission, dirty
     * ownership or later REPORT is needed for this committed mirror. */
    struct efs_inode out;
    int rc = efs_client_rpc_symlink(g_client.export_id, parent, name, target,
                                    target_len, uid, gid, &out);
    if (rc == EFS_OK) {
        create_stage_inode(parent, name, S_IFLNK | 0777, uid, gid, &out, 0);
        *ino = out.ino;
    }
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

/* Phase 2b: setattr via the primary; dual-apply the returned inode. */
static int setattr_rpc_dual_apply(efs_ino_t ino, uint32_t mask, uint32_t mode,
                                  uid_t uid, gid_t gid, uint64_t size,
                                  uint64_t mtime, uint32_t mtime_nsec,
                                  uint64_t atime, uint32_t atime_nsec)
{
    /* wr() close kicks REPORT async with mtime=now. A later SETATTR
     * (utimens or truncate) must drain that snap first: a late newer-only
     * rec would restore "now" over a backdated utime (posix2
     * peer_utimens_visible: B saw now, want 1500000000). Per-ino so a
     * chmod of one file does not wait out a 9-job write REPORT. */
    if (mask & (EFS_SETATTR_SIZE | EFS_SETATTR_MTIME | EFS_SETATTR_ATIME))
        (void)efs_client_report_dirty_ino(ino, 1);
    struct efs_inode out, held;
    uint32_t held_before = efs_client_stat_local(ino, &held) == EFS_OK ? held.mode & (S_ISUID | S_ISGID) : 0;
    int rc = efs_client_rpc_setattr(g_client.export_id, ino, mask, mode,
                                    uid, gid, size, mtime, mtime_nsec, atime,
                                    atime_nsec, NULL, &out);
    if (rc != EFS_OK) {
        g_client.last_err = rc;
        return rc;
    }
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    /* The primary's returned inode lags the data path: it learns the size only
     * via the async REPORT_CHUNKS flush, so for a non-truncate setattr its
     * size can be stale (0 after a chmod hides the file's data — reads then
     * return empty). Preserve the local data-path size (tracked synchronously
     * by writes) unless this setattr is itself a truncate. */
    struct efs_inode cur;
    int have_cur = efs_export_get_inode(&g_client.export, ino, &cur) == 0;
    if (!(mask & EFS_SETATTR_SIZE) && have_cur) {
        out.size = cur.size;
        out.content_epoch = cur.content_epoch; /* K185: the size's epoch */
    }
    /* Owner reply can lag the data path (mtime still "now" from the
     * write, or a hollow extra-shard row). chmod already applied
     * mode/owner locally for that reason — do the same for times,
     * then stamp them on `out` so a later upsert cannot put "now"
     * back. Pin so dcache_note_size / REPORT cannot either. */
    if (mask & EFS_SETATTR_MTIME) {
        out.mtime = mtime;
        out.mtime_nsec = mtime_nsec;
    }
    if (mask & EFS_SETATTR_ATIME) {
        out.atime = atime;
        out.atime_nsec = atime_nsec;
    }
    if (mask & EFS_SETATTR_MODE) {
        /* K220: a set-ID bit that reached the held row while this request was out may be newer than it. */
        uint32_t arrived = have_cur ? cur.mode & (S_ISUID | S_ISGID) & ~held_before : 0;
        efs_export_set_mode(&g_client.export, ino, mode | arrived);
    }
    if (mask & (EFS_SETATTR_UID | EFS_SETATTR_GID))
        efs_export_set_owner(&g_client.export, ino, uid, gid);
    if (!(mask & (EFS_SETATTR_MODE | EFS_SETATTR_UID | EFS_SETATTR_GID))) {
        if (!have_cur || out.size != cur.size || out.content_epoch != cur.content_epoch)
            efs_client_map_opened(ino); /* K185 */
        if (have_cur)
            out.mode |= cur.mode & (S_ISUID | S_ISGID); /* K220: only chmod removes a held bit */
        efs_export_upsert_inode(&g_client.export, &out);
    }
    if (mask & EFS_SETATTR_MTIME) {
        efs_export_set_mtime_ns(&g_client.export, ino, mtime, mtime_nsec);
        efs_client_mtime_pin(ino);
    }
    if (mask & EFS_SETATTR_ATIME)
        efs_export_set_atime(&g_client.export, ino, atime, atime_nsec);
    efs_client_stage_touch(ino);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    return EFS_OK;
}

int efs_client_chmod(efs_ino_t ino, uint32_t mode)
{
    /* A matching cached value does not prove a peer has not changed it. */
    return setattr_rpc_dual_apply(ino, EFS_SETATTR_MODE, mode, 0, 0, 0, 0, 0,
                                  0, 0);
}

int efs_client_chmod_chown(efs_ino_t ino, uint32_t mode, uid_t uid, gid_t gid)
{
    uint32_t mask = EFS_SETATTR_MODE;
    if (uid != (uid_t)-1)
        mask |= EFS_SETATTR_UID;
    if (gid != (gid_t)-1)
        mask |= EFS_SETATTR_GID;
    return setattr_rpc_dual_apply(ino, mask, mode, uid, gid, 0, 0, 0, 0, 0);
}

int efs_client_chown(efs_ino_t ino, uid_t uid, gid_t gid)
{
    uint32_t mask = 0;
    if (uid != (uid_t)-1)
        mask |= EFS_SETATTR_UID;
    if (gid != (gid_t)-1)
        mask |= EFS_SETATTR_GID;
    if (!mask)
        return EFS_OK;
    return setattr_rpc_dual_apply(ino, mask, 0, uid, gid, 0, 0, 0, 0, 0);
}

int efs_client_utimens(efs_ino_t ino, uint64_t mtime, uint32_t mtime_nsec)
{
    return setattr_rpc_dual_apply(ino, EFS_SETATTR_MTIME, 0, 0, 0, 0,
                                  mtime, mtime_nsec, 0, 0);
}

int efs_client_set_atime(efs_ino_t ino, uint64_t atime, uint32_t atime_nsec)
{
    return setattr_rpc_dual_apply(ino, EFS_SETATTR_ATIME, 0, 0, 0, 0, 0, 0,
                                  atime, atime_nsec);
}

int efs_client_utimens_both(efs_ino_t ino, uint64_t mtime, uint32_t mtime_nsec,
                            uint64_t atime, uint32_t atime_nsec)
{
    return setattr_rpc_dual_apply(ino, EFS_SETATTR_ATIME | EFS_SETATTR_MTIME,
                                  0, 0, 0, 0, mtime, mtime_nsec, atime,
                                  atime_nsec);
}

static int resize_file(efs_ino_t ino, uint64_t size, int grow_only)
{
    struct efs_inode inode;
    int cached = efs_client_stat_local(ino, &inode) == EFS_OK;
    if (!cached) {
        /* Eviction is not namespace absence. Refill from authority within
         * the inherited budget; never invent ENOENT from a cache miss. */
        int rc = efs_client_stat_refresh(ino, &inode);
        if (rc != EFS_OK)
            return rc;
    }
    uint64_t old_size = inode.size;

    /* Even equal local EOF is not an authoritative no-op: a peer can have
     * extended the file since this client cached that size. */

    /* D25: no tail rewrite. The server's single TRUNCATE entry records the
     * boundary in the inode's history, which masks the discarded bytes;
     * a client-side rewrite would be a second, non-atomic step. */

    /* Phase 2b: the size change (and server-side chunk drop on shrink) runs on
     * the primary. Dual-apply: drop the same chunks locally + upsert the
     * returned inode. Grow is a logical sparse hole (no chunk work).
     * Stamp client-clock mtime with SIZE: REPORT grow is rejected when
     * the report mtime is older than the row. Server-clock "now" from
     * set_size alone is a different host, so a slightly-behind client
     * then REPORTs size 1 with an older mtime and the grow is dropped
     * (peer_o_trunc_visible: B saw 0). Same-client now is strictly
     * after the pre-trunc write, so the stale close-REPORT stays stale
     * and the post-trunc write is newer. */
    /* Same ino as fsync: a process-wide REPORT waits on every other
     * file's recs (and holds report_mu). Under the posix suite that
     * stacked two 15 s truncates + a symlink EIO abort. */
    int report_rc = efs_client_report_dirty_ino(ino, 1);
    if (report_rc != EFS_OK)
        return report_rc;
    uint64_t sec;
    uint32_t nsec;
    now_ns(&sec, &nsec);
    if (sec < inode.mtime ||
        (sec == inode.mtime && nsec <= inode.mtime_nsec)) {
        sec = inode.mtime;
        nsec = inode.mtime_nsec + 1u;
        if (nsec >= 1000000000u) {
            sec++;
            nsec = 0;
        }
    }
    struct efs_inode out;
    int rc;
    /* K121: the truncate names the state it was decided against (revision,
     * epoch, size from a getattr after the flush above). The server refuses
     * it, with no effect and no receipt, when that state moved; the caller
     * then looks again and resends under a NEW identity. A refused copy
     * that is applied later, after this call returned an error, therefore
     * cannot cut data written since. Bounded by the caller's deadline or,
     * with none, the request's end (K510); outside both a refusal is
     * returned as it is. */
    /* The loop's bound is the request's end as of the last real move of the file (K510, D64). Every answered RPC renews
     * the request's end (inode_rpc.c), a STALE answer too, so reading that end on each turn never ends a loop of
     * refusals. A move is a change of revision, content_epoch or size in the GETATTR just taken; that GETATTR renewed the
     * end, and the bound stays there until the next move. A refusal with no move since the last look is no progress and
     * does not renew the bound: the loop ends at it with the refusal. The first resend is at once; later ones pause with
     * the client's pace (efs_client_retry_pause). A caller's own deadline bounds the loop as before. */
    uint64_t bound = 0, prev[3] = {0, 0, 0};
    int looked = 0;
    unsigned stale = 0;
    for (;;) {
        struct efs_inode seen;
        uint64_t expect[3];

        rc = efs_client_rpc_getattr(g_client.export_id, ino, &seen);
        if (rc != EFS_OK)
            break;
        /* A concurrent shared publication may have grown the file since
         * fallocate selected this range. A retry must never cut it back. */
        if (grow_only && seen.size >= size)
            return EFS_OK;
        expect[0] = seen.revision;
        expect[1] = seen.content_epoch;
        expect[2] = seen.size;
        if (!looked || memcmp(prev, expect, sizeof(prev)) != 0) {
            bound = efs_request_end_ms();
            memcpy(prev, expect, sizeof(prev));
            looked = 1;
        }
        rc = efs_client_rpc_setattr(g_client.export_id, ino,
                                    EFS_SETATTR_SIZE | EFS_SETATTR_MTIME,
                                    0, 0, 0, size, sec, nsec, 0, 0, expect, &out);
        if (rc != EFS_ERR_STALE)
            break;
        uint64_t limit = efs_client_rpc_deadline_ms() ? efs_client_rpc_deadline_ms() : bound;
        if (!limit || efs_wait_now_ms() >= limit || efs_client_rpc_past_deadline())
            break;
        if (++stale > 1 && efs_client_retry_pause(stale - 2) != EFS_OK)
            break;
    }
    if (rc != EFS_OK) {
        g_client.last_err = rc;
        return rc;
    }
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    uint32_t drop = 0, old_nci = 0;
    if (size < old_size) {
        uint32_t cs = data_chunk_size();
        /* The boundary chunk's row stays, now masked; its local entry
         * and cached image predate the mask and must be pulled again. */
        drop = cs ? (uint32_t)(size / cs) : 0;
        old_nci = cs ? (uint32_t)((old_size + cs - 1) / cs) : 0;
        uint64_t left = efs_export_chunk_rows_left();
        efs_export_drop_chunks_from(&g_client.export, ino, drop);
        if (efs_export_chunk_rows_left() != left)
            efs_client_row_floor_raise(ino); /* K485 */
    }
    efs_client_map_opened(ino); /* K185: chunks below the cut may predate a peer's rewrite */
    struct efs_inode held;
    if (efs_export_get_inode(&g_client.export, ino, &held) == 0)
        out.mode |= held.mode & (S_ISUID | S_ISGID); /* K220: only chmod removes a held bit */
    efs_export_upsert_inode(&g_client.export, &out);
    efs_client_stage_touch(ino);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    /* The dropped chunks' cached images are the pre-truncate bytes; a
     * later extend must read them as a hole, not resurrect them. Dirty
     * dcache slots stay (a racing write past the new EOF is newer). */
    for (uint32_t ci = drop; ci < old_nci; ci++) {
        efs_rdcache_invalidate(ino, ci);
        efs_dcache_drop_if_clean(ino, ci);
    }
    return EFS_OK;
}

int efs_client_truncate(efs_ino_t ino, uint64_t size)
{
    return resize_file(ino, size, 0);
}

int efs_client_extend(efs_ino_t ino, uint64_t size)
{
    return resize_file(ino, size, 1);
}

/* K126: for a move within a directory, a local miss lets us try the
 * server's absent-destination precondition. The local mirror cannot prove
 * absence. A destination present on the server causes MOVED before PREPARE.
 * Always look again there after a refusal, even if the mirror still misses. */
static int victim_observe(efs_ino_t parent, const char *name, int fresh,
                          int same_parent, struct efs_victim *v)
{
    if (!fresh) {
        struct efs_inode li;
        int lrc;

        efs_client_lock_dir(parent);
        pthread_mutex_lock(&g_client.idx_mu);
        lrc = efs_export_lookup(&g_client.export, parent, name, &li);
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(parent);
        if (same_parent && lrc == EFS_ERR_NOT_FOUND) {
            memset(v, 0, sizeof(*v));
            return EFS_OK;
        }
        if (lrc == 0 &&
            efs_client_victim_known(li.ino, S_ISREG(li.mode), v))
            return EFS_OK;
    }
    return efs_client_victim_lookup(parent, name, v);
}

int efs_client_rename_at(efs_ino_t ino, efs_ino_t old_parent, const char *old_name,
                         efs_ino_t new_parent, const char *new_name)
{
    struct efs_inode out;
    int rc = EFS_ERR_BUSY;
    int t;

    /* Hold the mirror across the RPC, local apply and parent refresh. */
    efs_client_stage_pin(ino);
    efs_client_stage_pin(old_parent);
    efs_client_stage_pin(new_parent);
    /* One budget covers nested RPC retries. Eight separate 10-second RPC
     * budgets made a permanent namespace envelope refusal stall for >80s. */
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = (uint64_t)ts.tv_sec * 1000ull +
                        (uint64_t)ts.tv_nsec / 1000000ull + 8000ull;
    if (previous && previous < deadline) deadline = previous;
    efs_client_rpc_set_deadline_ms(deadline);
    struct efs_victim vic;
    int have_vic = 0, fresh_vic = 0;
    for (t = 0; t < 8; t++) {
        if (efs_client_rpc_past_deadline()) break;
        /* K126: the destination victim is named in the request. A refusal
         * (it moved) looks again at once and resends under a new identity,
         * inside the same deadline and try budget; no pause. */
        if (!have_vic) {
            rc = victim_observe(new_parent, new_name, fresh_vic, old_parent == new_parent, &vic);
            have_vic = rc == EFS_OK;
        }
        if (have_vic) {
            rc = efs_client_rpc_rename_at(g_client.export_id, old_parent, old_name,
                                          new_parent, new_name, &vic, &out);
            if (rc == EFS_ERR_STALE) {
                /* a refusal costs no try: the caller's deadline bounds it */
                have_vic = 0;
                fresh_vic = 1;
                t--;
                continue;
            }
        }
        if (rc != EFS_ERR_BUSY && rc != EFS_ERR_NET &&
            rc != EFS_ERR_NO_QUORUM)
            break;
        usleep(2000u << (unsigned)(t < 4 ? t : 4));
    }
    efs_client_rpc_set_deadline_ms(previous);
    /* K126: the destination kept moving until the deadline: a retriable
     * condition, EBUSY to the application, not the EIO default. */
    if (rc == EFS_ERR_STALE)
        rc = EFS_ERR_BUSY;
    if (rc != EFS_OK) {
        /* Rare and otherwise invisible: FUSE collapses this to EIO. */
        fprintf(stderr, "efs: rename_at %llu/%s -> %llu/%s rc=%d after %d tries\n",
                (unsigned long long)old_parent, old_name,
                (unsigned long long)new_parent, new_name, rc, t + 1);
        g_client.last_err = rc;
        efs_client_stage_unpin(new_parent);
        efs_client_stage_unpin(old_parent);
        efs_client_stage_unpin(ino);
        return rc;
    }
    efs_client_lock_dirs2(ino, new_parent);
    pthread_mutex_lock(&g_client.idx_mu);
    /* K231: a renamed-over file leaves a ghost row for descriptors still open on it; one that nobody has open is
     * reclaimed below, an open one at its last close. */
    efs_ino_t victim = 0;
    {
        struct efs_inode vi;
        if (efs_export_lookup(&g_client.export, new_parent, new_name, &vi) == 0 && vi.ino != ino &&
            !efs_mode_is_dir(vi.mode))
            victim = vi.ino;
    }
    if (efs_export_rename_at(&g_client.export, old_parent, old_name,
                             new_parent, new_name) != EFS_OK &&
        efs_export_rename(&g_client.export, ino, new_parent, new_name) != EFS_OK &&
        out.mode != 0) {
        /* mode 0 is a committed rename whose inode was unlinked before
         * the reply (zero stat). Do not plant that over a real row. */
        efs_client_map_opened(out.ino); /* K185 */
        efs_export_upsert_namespace(&g_client.export, &out);
    }
    if (efs_mode_is_dir(out.mode) &&
        (old_parent != new_parent || strcmp(old_name, new_name) != 0)) {
        efs_export_forget_name(&g_client.export, old_parent, old_name, ino); /* keeps chunk rows: no floor */
    }
    efs_client_stage_touch(ino);
    /* No dirty mark: the server committed the rename, so the mirror owes no
     * REPORT, and a mark with no data would answer this mount's old size and
     * mtime over another mount's change. Existing marks stay. */
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dirs2(ino, new_parent);
    if (victim)
        efs_client_stage_evict_ino(victim);
    /* Both parent times changed on the server. Refresh their cached attrs
     * before the directory LOOKUP shortcut can return the pre-rename row.
     * Failure cannot undo the committed rename or turn it into a failure. */
    struct efs_inode parent_view;
    (void)efs_client_stat_refresh(old_parent, &parent_view);
    if (new_parent != old_parent)
        (void)efs_client_stat_refresh(new_parent, &parent_view);
    efs_client_stage_unpin(new_parent);
    efs_client_stage_unpin(old_parent);
    efs_client_stage_unpin(ino);
    return EFS_OK;
}

static int first_child_name_cb(struct efs_export *ex, uint64_t slot, void *arg)
{
    *(const char **)arg = efs_export_inode_name(ex, slot);
    return 1;
}

int efs_client_unlink(efs_ino_t parent, const char *name, bool is_dir)
{
    /* The local dentry is only a cleanup/pinning hint: a peer can have
     * replaced the name with another inode or type. The owner decides. */
    efs_client_lock_dir(parent);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode ino;
    int lrc = efs_export_lookup(&g_client.export, parent, name, &ino);
    if (lrc == 0) {
        /* rmdir: the local table may still list a child whose removal
         * committed elsewhere (another client, or a retry answered from the
         * op-id window) — refusing here made `rmdir` ENOTEMPTY for minutes
         * on one client while the server's row was empty (posix
         * `dir_deep_nesting`, fcstor012 Sep 30, fcstor009 Oct 1). The
         * server is authoritative (EFS_INODE_RPC_NOT_EMPTY); log the
         * stale view and ask it. */
        if (is_dir && efs_mode_is_dir(ino.mode) &&
            !efs_export_dir_empty(&g_client.export, ino.ino)) {
            const char *child = NULL;
            efs_export_foreach_child(&g_client.export, ino.ino,
                                     first_child_name_cb, &child);
            static unsigned logged;
            if (logged < 16) {
                logged++;
                fprintf(stderr, "efs: rmdir ino=%llu local table lists child '%s' — asking the server\n",
                        (unsigned long long)ino.ino, child ? child : "?");
            }
        }
    }
    /* Local miss (cross-client: this client never looked the name up, so the
     * dentry isn't in its local table). Do NOT fail ENOENT — the server
     * authoritatively decides existence/type. Fall through to the RPC. */
    efs_ino_t victim_ino = (lrc == 0) ? ino.ino : 0;
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(parent);

    /* Admission and the RPC share the normal I/O envelope. With no
     * inherited deadline, opid_begin's one-second fallback could fail while
     * a healthy older RPC still owned the receipt frontier. This does not
     * extend a caller's deadline or allocate a second operation identity. */
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous) {
        struct timespec ts;
        if (clock_gettime(CLOCK_MONOTONIC, &ts)) return EFS_ERR_IO;
        uint64_t end = (uint64_t)ts.tv_sec * 1000u + ts.tv_nsec / 1000000u + EFS_IO_TIMEOUT_MS;
        efs_client_rpc_set_deadline_ms(end);
    }
    efs_client_stage_pin(parent);
    if (victim_ino)
        efs_client_stage_pin(victim_ino);
    /* Phase 2b: unlink on the primary; dual-apply removes the local entry. */
    /* K126: name the victim; on a refusal (it moved) look again and resend
     * under a new identity until the caller's deadline. */
    struct efs_victim vic;
    int fresh_vic = 0, rc;
    for (;;) {
        if (lrc == 0 && !fresh_vic &&
            efs_client_victim_known(victim_ino, S_ISREG(ino.mode), &vic))
            rc = EFS_OK;
        else
            rc = efs_client_victim_lookup(parent, name, &vic);
        if (rc == EFS_OK)
            rc = efs_client_rpc_unlink(g_client.export_id, parent, name, is_dir, &vic);
        if (rc != EFS_ERR_STALE || efs_client_rpc_past_deadline())
            break;
        fresh_vic = 1;
    }
    efs_client_rpc_set_deadline_ms(previous);
    if (rc == EFS_ERR_STALE)   /* K126: the victim kept moving until the deadline: EBUSY, not EIO */
        rc = EFS_ERR_BUSY;
    if (rc != EFS_OK) {
        if (victim_ino)
            efs_client_stage_unpin(victim_ino);
        efs_client_stage_unpin(parent);
        return rc;
    }
    efs_client_lock_dir(parent);
    pthread_mutex_lock(&g_client.idx_mu);
    /* Keep a nlink=0 ghost so an already-open fd can still get_inode.
     * Sharded unlink_name_ex now honors keep_last when the dentry slot is
     * the canonical row (co-located file create). */ 
    /* Even RMDIR may be retiring a stale local file binding. Keep a file
     * ghost rather than dropping accepted bytes on its still-open handle. */
    efs_export_unlink_name_ex(&g_client.export, parent, name, 1);
    /* Remaining hardlink rows keep the old nlink unless we nlink_dec the
     * same way the server does — getattr is local after dual-apply
     * (entry_timeout=0 still hits the snapshot). */
    if (!is_dir && victim_ino)
        (void)efs_export_nlink_dec_ex(&g_client.export, victim_ino, NULL, 1);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(parent);
    if (victim_ino) {
        efs_client_stage_unpin(victim_ino);
        /* K231: the nameless row of a last link nobody holds open goes now (nothing dirty, pinned or locked), not
         * when the evictor reaches it; with a descriptor open it stays until the last close. */
        efs_client_stage_evict_ino(victim_ino);
    }
    efs_client_stage_unpin(parent);
    return EFS_OK;
}

int efs_client_link(efs_ino_t src_ino, efs_ino_t new_parent, const char *new_name)
{
    /* Phase 2b: link on the primary. */
    struct efs_inode out;
    /* Admission and the RPC share the normal I/O envelope. With no
     * inherited deadline, opid_begin's one-second fallback could fail while
     * a healthy older RPC still owned the receipt frontier. This does not
     * extend a caller's deadline or allocate a second operation identity. */
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous) {
        struct timespec ts;
        if (clock_gettime(CLOCK_MONOTONIC, &ts)) return EFS_ERR_IO;
        uint64_t end = (uint64_t)ts.tv_sec * 1000u + ts.tv_nsec / 1000000u + EFS_IO_TIMEOUT_MS;
        efs_client_rpc_set_deadline_ms(end);
    }

    efs_client_stage_pin(src_ino);
    efs_client_stage_pin(new_parent);
    int rc = efs_client_rpc_link(g_client.export_id, src_ino, new_parent,
                                 new_name, &out);
    efs_client_rpc_set_deadline_ms(previous);
    if (rc != EFS_OK) {
        g_client.last_err = rc;
        efs_client_stage_unpin(new_parent);
        efs_client_stage_unpin(src_ino);
        return rc;
    }
    efs_client_lock_dirs2(src_ino, new_parent);
    pthread_mutex_lock(&g_client.idx_mu);
    /* Dual-apply by linking the local table too: efs_export_link only bumps
     * nlink + binds the new name, preserving the local data-path state (size,
     * pack fields, chunk mappings) which the server may not have yet (batched
     * flush). The replay fails when the table lacks the inode or holds a stale
     * binding of new_name: then only the reply's namespace fields are taken. */
    if (efs_export_link(&g_client.export, src_ino, new_parent, new_name) != EFS_OK) {
        efs_client_map_opened(out.ino); /* K185 */
        efs_export_upsert_namespace(&g_client.export, &out);
    }
    efs_client_stage_touch(src_ino);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dirs2(src_ino, new_parent);
    efs_client_stage_unpin(new_parent);
    efs_client_stage_unpin(src_ino);
    return EFS_OK;
}

void efs_client_setup_mount_token(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    srandom((unsigned)(ts.tv_nsec ^ ts.tv_sec ^ (getpid() << 8)));
    uint64_t tag = ((uint64_t)getpid() << 32) ^
                   ((uint64_t)ts.tv_sec << 12) ^
                   (uint64_t)ts.tv_nsec ^
                   ((uint64_t)random() << 20);
    tag &= 0x7FFFFF; /* 23 bits: the flock fallback below */
    if (tag == 0)
        tag = 1;
    if (!g_client.flock_token) {
        /* Append receipt identity must remain distinct across many mounts;
         * the 23-bit tag alone is too small for this purpose. */
        struct efs_opid mount_id;
        if (efs_client_publication_id(1, &mount_id) == EFS_OK)
            memcpy(&g_client.flock_token, mount_id.client_uuid, 8);
        else
            g_client.flock_token = tag ^ ((uint64_t)getpid() << 1);
        if (!g_client.flock_token)
            g_client.flock_token = 1;
    }
}
