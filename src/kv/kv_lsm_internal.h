#ifndef EFS_KV_LSM_INTERNAL_H
#define EFS_KV_LSM_INTERNAL_H
/* Lock order: writers -> mu -> view_rw -> peek_mu; cand_mu and the WAL's own mutex are leaves (the WAL mutex is
 * taken under mu at a freeze, never the other way round). manifest_busy is not a mutex but a flag under mu,
 * waited for on cv: its owner may drop mu while it writes the MANIFEST, so no order against mu exists to
 * break. Publishers of a MANIFEST (flush thread, compaction, reader requirement) hold it from the snapshot of
 * the level lists to the rename, so MANIFESTs reach disk in the order their lists were taken. */
#include "kv_order.h"
#include "efs/byteorder.h"

#include "efs/checksum.h"
#include <errno.h>
#include <time.h>
#include <stdlib.h>
#include <stdio.h>
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* Shared by kv_lsm.c / kv_wal.c / kv_seg.c. Not a public header.
 *
 * WAL record:  u32 crc32(payload) · u32 paylen · payload
 *   payload:   u32 nitems · nitems × (u8 op · u32 klen · u32 vlen · key · val)
 * A short or crc-failing record ends the replay: it is the crash point.
 *
 * Segment file: block* · index · footer(32B, at EOF)
 *   block:     entry* , entries never split, cut at KV_LSM_BLOCK_TARGET
 *   entry:     u8 op · u32 klen · u32 vlen · key · val
 *   index:     nblocks × (u32 klen · key · u64 off · u32 len)  -- first key
 *   footer:    u64 index_off · u32 index_len · u32 nblocks · u32 magic
 *              u32 version · u32 crc32(first 24B) · u32 pad
 * The block index is resident; live readers also use bounded cached blocks. */

/* The historical linear get/scan path made 64 KiB blocks expensive under
 * the 144-way mkdir workload. Point reads now index cached records; scans
 * still traverse records. Retain the 8 KiB target and existing disk format.
 * Readers accept older block sizes until compaction rewrites them. */
#define KV_LSM_BLOCK_TARGET (8u * 1024u)
#define KV_LSM_MEM_DEFAULT  (4u * 1024u * 1024u)
#define KV_LSM_L0_DEFAULT   4u
#define KV_LSM_MAX_SEGS     64u
/* Merge sources a scan holds on its stack before it takes the heap (not a limit): two levels of segments, then staging,
 * pending, the live memtable and the frozen one. */
#define KV_SCAN_STACK_SRCS (KV_LSM_MAX_SEGS * 2 + 4)
/* Query-source scan scratch, distinct from borrowed authoritative indexes.
 * At most 256 private block buffers of 128 KiB plus fixed iterator/merge
 * objects; broad or oversized input refuses without poisoning the store. */
#define KV_LSM_SNAPSHOT_SCAN_SEGS 256u
#define KV_LSM_SNAPSHOT_BLOCK_MAX (128u * 1024u)
/* L0 admission. The file count is not the constraint (a read probes
 * every L0); 1 GiB of L0 is. The slot array grows to hold it. */
#define KV_LSM_L0_BYTES     (1ull << 30)
/* The longest key any caller builds (kv_key.c). Scan callbacks copy keys into buffers of this size, so the
 * writers, the block index and the iterator all refuse a longer one. */
#define KV_LSM_KLEN_MAX     EFS_KV_KEY_MAX
#define KV_LSM_VLEN_MAX     (16u * 1024u * 1024u)
/* Enforced at append AND at replay: a record replay would refuse to read
 * must be impossible to commit, or a crash silently drops ACKed writes. */
#define KV_LSM_REC_MAX      (256u * 1024u * 1024u)
#define KV_LSM_FOOTER_LEN   32u
#define KV_LSM_SEG_MAGIC    0x4B565347u /* KVSG */
#define KV_LSM_SEG_VERSION  1u

#define KV_OP_PUT 1
#define KV_OP_DEL 2 /* tombstone: shadows older segments, never returned */


/* K545: call directly after the failing call, before any clean-up: errno is per thread and close or unlink replace it.
 * EIO, or EROFS (a file system turned read-only by a write error), says the store is bad. ENOSPC, EDQUOT and ENOMEM do
 * not. */
static inline void kv_note_bad(int *bad)
{
    if (bad && (errno == EIO || errno == EROFS))
        __atomic_store_n(bad, 1, __ATOMIC_RELEASE);
}

static inline int kv_has_prefix(const uint8_t *k, uint32_t kl,
                                const uint8_t *p, uint32_t pl)
{
    return pl == 0 || (kl >= pl && memcmp(k, p, pl) == 0);
}


/* Growable scratch buffer for values read out of a segment. */
struct kv_buf {
    uint8_t *p;
    uint32_t len;
    uint32_t cap;
};

int kv_buf_set(struct kv_buf *b, const uint8_t *src, uint32_t n);
void kv_buf_free(struct kv_buf *b);

/* --- WAL ------------------------------------------------------------- */

struct kv_wal;

int kv_wal_read_only(const char *dir, int unopened_bulk,
                     int (*cb)(void *, uint8_t, const uint8_t *, uint32_t,
                               const uint8_t *, uint32_t), void *user);

/* Replays <dir>/wal.<n> through cb, removes what does not continue the log and opens it for appends.
 * prealloc is what a new file reserves. */
int kv_wal_open(const char *dir, int sync_mode, uint64_t prealloc,
                int (*cb)(void *user, uint8_t op, const uint8_t *key,
                          uint32_t klen, const uint8_t *val, uint32_t vlen),
                void *user, struct kv_wal **out);
void kv_wal_close(struct kv_wal *w);
/* Appends one record and returns only once it is durable (SYNC mode).
 * Concurrent callers share one fsync. *out_seq is the record's position in
 * the log, or 0 when nothing was written; it is set even when a later fsync
 * fails, so the caller can still release its place in the apply order. */
int kv_wal_append(struct kv_wal *w, const struct efs_kv_item *items, uint32_t n,
                  uint64_t *out_seq);
/* on=1 defers the next appends' fsync; on=0 (last nest) fsyncs them. */
int kv_wal_hold(struct kv_wal *w, int on);
int kv_wal_detach(struct kv_wal *w,uint64_t *prefix);
int kv_wal_sync_prefix(struct kv_wal *w,uint64_t prefix);
int kv_wal_sync_now(struct kv_wal *w);
int kv_wal_sync_covered(struct kv_wal *w,uint64_t prefix,int *covered);
/* A flush: prepare_next, switch (every record logged is applied, so the older files hold only what the flush
 * writes), and after its MANIFEST is durable drop_old. */
int kv_wal_prepare_next(struct kv_wal *w);
int kv_wal_switch(struct kv_wal *w, uint64_t applied);
int kv_wal_drop_old(struct kv_wal *w);
int kv_wal_bad(struct kv_wal *w); /* a failed log write said the drive is bad, not full */

/* --- engine (shared by kv_lsm.c and kv_compact.c) -------------------- */

#define KV_LSM_L1_TARGET (64ull * 1024ull * 1024ull)
/* One L0 file per distinct key[0]. efs keys store the shard in the first
 * two bytes (0x0000..0x0FFF), so a flush of the live table is at most 16
 * files and compaction can rewrite one of those ranges instead of L1. */
#define KV_LSM_RANGE_MAX 16u
#define KV_LSM_PATH_MAX  1024

/* key[0] is the range, except key[0]==0, which was 1.8 GB. That one
 * splits on key[1] (256 subranges, ids 256..511) now that L0 is bounded
 * by bytes rather than 64 files. A file written before the split still
 * spans several ids and is compacted whole once, then cut here.
 *
 * Every segment records the range ids of its first and last key at open
 * (kv_seg_range). A point get compares one int per segment against the
 * key's range instead of two key compares: with 230 L0 + 277 L1 files
 * the walk was 10.6 us per get on a warm block cache, and a publish
 * apply is four gets.
 *
 * Ids are monotonic in key order — key[0]==0 keys sort first, so their
 * subranges are 0..255 and key[0]>=1 is 255+key[0] — because a segment
 * written before the split covers [first key, last key] and the filter
 * takes that as an id interval. With 0's subranges numbered above the
 * others, a wide segment's interval was inverted and clamped, and every
 * key[0]>=1 key it held was skipped (wrong NOT_FOUND). */
#define KV_RANGE_N 512

static inline int kv_key_range(const uint8_t *key, uint32_t klen)
{
    if (!klen)
        return 0;
    if (key[0] == 0)
        return klen >= 2 ? (int)key[1] : 0;
    return 255 + (int)key[0];
}

/* Range ids a key with this prefix can fall in. A one-byte prefix of 0
 * covers every subrange of range 0. */
static inline void kv_prefix_ranges(const uint8_t *prefix, uint32_t plen,
                                    int *rlo, int *rhi)
{
    if (!plen) {
        *rlo = 0;
        *rhi = KV_RANGE_N - 1;
        return;
    }
    if (prefix[0] == 0 && plen < 2) {
        *rlo = 0;
        *rhi = 255;
        return;
    }
    *rlo = *rhi = kv_key_range(prefix, plen);
}

struct kv_ent {
    uint8_t op;
    uint32_t klen;
    uint32_t vlen;
    uint8_t *key;
    uint8_t *val;
};

/* Sorted by key; binary search, single insertion or committed batch merge. */
struct kv_mtab {
    struct kv_ent **e;
    __uint128_t *pfx; /* first 16 key bytes, big-endian, zero-padded */
    uint32_t n;
    uint32_t cap;
    uint64_t bytes;
};

struct seg_slot {
    struct kv_seg *seg;
    uint64_t seq;
    int level;
    /* kv_seg_range of seg, copied here so the point-get walk reads a
     * contiguous array: one deref per segment struct was a cache miss
     * per segment (513 of them, 1.5 us per get). Set by seg_slot_set. */
    int rlo;
    int rhi;
};

void kv_seg_range(const struct kv_seg *s, int *rlo, int *rhi);

void kv_seg_bloom_request(struct kv_seg *s);
static inline void seg_slot_set(struct seg_slot *sl, struct kv_seg *s)
{
    sl->seg = s;
    kv_seg_range(s, &sl->rlo, &sl->rhi);
    kv_seg_bloom_request(s); /* live segments only */
}

static inline int seg_slot_excludes(const struct seg_slot *sl, int r)
{
    return r < sl->rlo || r > sl->rhi;
}

/* A frozen memtable: immutable from the freeze on. The flush thread writes it to L0 segments; readers and
 * pinned views hold it as the source right behind the live memtable. Freed by the last reference. */
struct kv_imm {
    struct kv_mtab mt;
    uint32_t refs;            /* atomic */
    uint64_t gen;             /* freeze number; done_gen reaches it once it is a durable segment */
    uint64_t upto;            /* last WAL append number in it */
    int switched;             /* the log moved on: older files hold only what is in here */
    uint64_t query[4096];     /* query_revision at the freeze */
    int in_l0;                /* its segments are in L0: a view pinned now takes those, not this */
};

static inline void kv_imm_unref(struct kv_imm *im)
{
    if (im && __atomic_sub_fetch(&im->refs, 1, __ATOMIC_ACQ_REL) == 0) {
        void kv_mtab_clear(struct kv_mtab *m);
        kv_mtab_clear(&im->mt);
        free(im);
    }
}

/* A pinned view: the segments of that moment, newest first. */
struct efs_kv_lsm_view {
    struct kv_seg **seg;
    uint32_t n;
    struct kv_imm *imm; /* newer than every segment, held only until its flush puts it in L0 */
    uint64_t gen;       /* done_gen reaches it once every row of the view is durable */
    struct kv_lsm *l;
    struct efs_kv_lsm_view *next; /* l->held */
};

struct kv_lsm {
    void (*decode_error)(void *, const uint8_t *, uint32_t);
    void *decode_error_ctx;
    uint32_t magic;
    char dir[KV_LSM_PATH_MAX];
    struct efs_kv_lsm_cfg cfg;
    uint32_t apply_io_dwell_ms; /* K507; 0 = default */
    struct kv_wal *wal;
    struct kv_mtab mt;
    struct kv_mtab pending_mt; /* bounded, newer insertion buffer; l->mu */
    struct seg_slot *l0;
    uint32_t n_l0;
    uint32_t l0_cap;
    /* Ascending, disjoint ranges. The MANIFEST is one "1 <seq>" line per
     * file, so this list grows. L0 grows the same way, bounded by
     * KV_LSM_L0_BYTES rather than a file count. */
    struct seg_slot *l1;
    uint32_t n_l1;
    uint32_t l1_cap;
    /* Rebuildable, mutex-protected range -> segment bitsets. Positions retain
     * L0 newest-first then L1 order. Never an authority for private snapshots. */
    uint64_t *candidate_bits;
    uint32_t candidate_words;
    int candidate_valid;
    uint64_t segment_revision;
    uint64_t next_seq;
    uint32_t required_reader; /* monotonic, versioned authoritative MANIFEST */
    uint32_t durable_reader; /* barriers proven durable, never inferred */
    pthread_mutex_t mu;
    pthread_rwlock_t writers; /* ordinary batches share; staged apply excludes */
    /* Readers (point gets, scans) share view_rw. Every mu holder also owns
     * it exclusively, taken after mu on the thread's first (outermost) mu
     * acquisition; see lsm_lock. */
    pthread_rwlock_t view_rw;
    /* Peeks only (lsm_peek_lock). A writer takes it after view_rw and
     * holds it exactly while it holds view_rw exclusively. */
    pthread_mutex_t peek_mu;
    pthread_mutex_t cand_mu; /* lazy candidate-index build by readers */
    pthread_cond_t cv;
    /* Compaction runs on compact_thr so a full-L1 rewrite never holds mu
     * (and therefore never holds the raft apply lock). compact_cv wakes
     * the thread; cv wakes writers blocked on KV_LSM_MAX_SEGS. */
    pthread_t compact_thr;
    pthread_cond_t compact_cv;
    int compact_started;
    int compact_stop;
    int compact_busy;
    int compact_req;
    unsigned compact_drains; /* quiesce requests a full file-count drain */
    int compact_idle;       /* no mergeable range in this segment view */
    int bp_logged;
    /* The flush thread writes imm to segments; the apply thread only freezes (memory and the log's header). */
    pthread_t flush_thr;
    pthread_cond_t flush_cv;
    int flush_started, flush_stop, flush_todo, flush_rc;
    struct kv_imm *imm;       /* NULL when nothing is being flushed */
    struct efs_kv_lsm_view *held; /* views holding imm until it is in L0 */
    uint64_t freeze_gen, done_gen;
    int manifest_busy;
    uint64_t l0_cap_bytes;  /* K22: cfg.l0_bytes or KV_LSM_L0_BYTES */
    uint64_t mem_budget;    /* K22: derived; see efs_kv_lsm_mem_budget */
    uint64_t apply_deferred;
    uint64_t flushes, compactions; /* completed since open (efs_kv_lsm_stats) */
    int room_logged;
    uint64_t apply_next; /* WAL seq whose turn it is to hit the memtable */
    int io_failed;
    int store_bad;   /* K545: a failed flush or merge that says the store is bad, not full or out of memory; atomic */
    char bad_seg[32]; /* K543: the segment whose unread last key failed a compaction, for the line that says so */
    int fail_next_batch;
    /* Process-local dirty hints, not Raft watermarks. Incremented under mu
     * by applied metadata-key writes, including transaction resolve/import. */
    uint64_t metadata_revision[4096];
    uint64_t cleanup_deferred; /* deletes kept out of metadata_revision */
    uint64_t query_revision[4096],query_flushed[4096],query_lineage[2];
    int query_tracking; /* startup policy; protected by mu */
    /* K269: bumped with each committed key the GETATTR reduction reads, in the
     * hashed slot of the inode the key names. Starts at a per-open stamp, so
     * a value never repeats across a reopen. */
    uint64_t ino_revision[4096];
    uint64_t transaction_revision; /* prepare/resolve/decision fence, under mu */
    uint64_t transaction_activity[8]; /* bounded diagnostic hints, not authority */
#if EFS_FAULTS
    uint64_t dirty_kind[256][2],dirty_trace_ms;
    unsigned dirty_trace_records;
    int dirty_trace_enabled;
#endif
    struct kv_buf scratch;
};

/* Call under mu whenever the published segment arrays change, even on a
 * failed MANIFEST publication. Readers dropping mu must retry that view. */
static inline void kv_candidates_changed(struct kv_lsm *l)
{
    __atomic_store_n(&l->candidate_valid, 0, __ATOMIC_RELEASE);
    l->compact_idle = 0;
    l->segment_revision++;
}

/* Concurrent metadata reads. l->mu (recursive) serialises writers and
 * structure changes as before; view_rw lets point gets and scans run in
 * parallel. A writer owns view_rw exclusively from its outermost mu
 * acquisition to its last release, so everything a reader touches is
 * stable while readers hold it shared. A thread that already owns the
 * writer side (recursive callers, apply) reads without the shared lock.
 * Order: mu, then view_rw, then peek_mu; readers never take mu. Oct 16
 * Intel profile: ~43 metadata threads queued on mu on the leader.
 * W126: peek_mu is the peeks' lock. A writer holds it from the moment
 * it owns view_rw until it gives view_rw up, so a writer still waiting
 * for readers (holding mu only) never holds a peek back. */
struct lsm_owner { const struct kv_lsm *l; unsigned depth; int yielded; };
#define LSM_OWNER_SLOTS 4
extern __thread struct lsm_owner lsm_owned[LSM_OWNER_SLOTS];
/* Shared-side depth. Scan callbacks read the same KV (transaction
 * coordinator decision gets inside getattr's reduce scan, session close
 * probes): a nested reader must join the hold it already has. A second
 * rdlock would deadlock behind a queued writer (writer preference). */
extern __thread struct lsm_owner lsm_reading[LSM_OWNER_SLOTS];

/* A macro over the named thread-local array, not a function over a
 * struct lsm_owner *: GCC 15 -fsanitize=null checks a pointer parameter
 * that is the address of a TLS array, and its code for that check
 * (lea, then je on the flags of whatever ran before) fires on a slot
 * that was found, in kv_flush_locked's lsm_view_reclaim (K84). Indexing
 * the array itself has no pointer to check. */
#define lsm_slot_in(arr, owner, add) __extension__({                    \
    struct lsm_owner *slot_ = NULL, *free_ = NULL;                      \
    for (unsigned i_ = 0; i_ < LSM_OWNER_SLOTS && !slot_; i_++) {       \
        if ((arr)[i_].l == (owner) && (arr)[i_].depth)                  \
            slot_ = &(arr)[i_];                                         \
        else if (!(arr)[i_].depth && !free_)                            \
            free_ = &(arr)[i_];                                         \
    }                                                                   \
    if (!slot_ && (add) && free_) {                                     \
        free_->l = (owner);                                             \
        slot_ = free_;                                                  \
    }                                                                   \
    slot_;                                                              \
})

static inline struct lsm_owner *lsm_owner_slot(const struct kv_lsm *l, int add)
{
    return lsm_slot_in(lsm_owned, l, add);
}

static inline int lsm_writer_owned(const struct kv_lsm *l)
{
    return lsm_owner_slot(l, 0) != NULL;
}

static inline void lsm_lock(struct kv_lsm *l)
{
    /* A write inside this thread's own read section can never acquire
     * view_rw; fail loudly rather than hang (no such caller is known). */
    if (lsm_slot_in(lsm_reading, l, 0)) {
        /* sync: the process aborts next; a queued line would be lost */
        fprintf(stderr, "kv-lsm: writer requested inside a read section\n");
        abort();
    }
    pthread_mutex_lock(&l->mu);
    struct lsm_owner *o = lsm_owner_slot(l, 1);
    if (!o) abort(); /* more than LSM_OWNER_SLOTS LSMs held by one thread */
    if (o->depth++ == 0) {
        pthread_rwlock_wrlock(&l->view_rw);
        pthread_mutex_lock(&l->peek_mu);
        o->yielded = 0;
    }
}

static inline void lsm_unlock(struct kv_lsm *l)
{
    struct lsm_owner *o = lsm_owner_slot(l, 0);
    if (o && --o->depth == 0) {
        pthread_mutex_unlock(&l->peek_mu);
        pthread_rwlock_unlock(&l->view_rw);
        o->l = NULL;
    }
    pthread_mutex_unlock(&l->mu);
}

/* Read-only peek at writer-owned state (flags, counters, level sizes):
 * every write to it happens with view_rw exclusive, hence under peek_mu,
 * so peek_mu alone gives a consistent value. A peek takes neither mu nor
 * view_rw: it neither waits for in-flight readers nor, as a queued
 * writer under writer preference, holds new readers back, and it does
 * not wait for a writer that holds mu while it waits for readers (K30's
 * pinned case). It waits only while a writer owns the view exclusively.
 * W126: the apply's flag check and REPORT's l0-hot check each drained
 * the leader's LOOKUP readers once per call. A peek inside a read
 * section is fine (view_rw, then peek_mu). Never wait on cv or change
 * reader-visible state under a peek. */
static inline int lsm_peek_owned(const struct kv_lsm *l)
{
    /* The owning writer already holds peek_mu unless it yielded; that
     * state cannot change between a peek's lock and unlock. */
    const struct lsm_owner *o = lsm_owner_slot(l, 0);
    return o && !o->yielded;
}

static inline void lsm_peek_lock(struct kv_lsm *l)
{
    if (!lsm_peek_owned(l))
        pthread_mutex_lock(&l->peek_mu);
}

static inline void lsm_peek_unlock(struct kv_lsm *l)
{
    if (!lsm_peek_owned(l))
        pthread_mutex_unlock(&l->peek_mu);
}

/* W126: let readers in during a writer's file I/O. At the outermost
 * writer level only, drop the exclusive view but keep mu: every writer
 * still waits on mu, and readers see the state exactly as it stands.
 * Until lsm_view_reclaim the holder must not change anything a reader
 * can see (memtables, level arrays, candidates); it may write files and
 * writer-owned fields. Returns nonzero when the view was dropped. */
static inline int lsm_view_yield(struct kv_lsm *l)
{
    struct lsm_owner *o = lsm_owner_slot(l, 0);
    if (!o || o->depth != 1)
        return 0;
    /* Peeks run during the I/O too, so the yielded holder must not
     * change anything a peek reads either (next_seq is not peeked). */
    o->yielded = 1;
    pthread_mutex_unlock(&l->peek_mu);
    pthread_rwlock_unlock(&l->view_rw);
    return 1;
}

static inline void lsm_view_reclaim(struct kv_lsm *l, int yielded)
{
    if (!yielded)
        return;
    pthread_rwlock_wrlock(&l->view_rw);
    pthread_mutex_lock(&l->peek_mu);
    lsm_owner_slot(l, 0)->yielded = 0;
}

/* Callers wait at depth 1 (a recursive mutex releases one level). */
static inline void lsm_cond_wait(struct kv_lsm *l, pthread_cond_t *cv)
{
    pthread_mutex_unlock(&l->peek_mu);
    pthread_rwlock_unlock(&l->view_rw);
    pthread_cond_wait(cv, &l->mu);
    pthread_rwlock_wrlock(&l->view_rw);
    pthread_mutex_lock(&l->peek_mu);
}

static inline int lsm_cond_timedwait(struct kv_lsm *l, pthread_cond_t *cv,
                                     const struct timespec *ts)
{
    pthread_mutex_unlock(&l->peek_mu);
    pthread_rwlock_unlock(&l->view_rw);
    int rc = pthread_cond_timedwait(cv, &l->mu, ts);
    pthread_rwlock_wrlock(&l->view_rw);
    pthread_mutex_lock(&l->peek_mu);
    return rc;
}

/* Nonzero when this call joined the shared side (release with
 * lsm_runlock). Writers read without it; nested readers only count. */
static inline int lsm_rlock(struct kv_lsm *l)
{
    if (lsm_writer_owned(l))
        return 0;
    struct lsm_owner *r = lsm_slot_in(lsm_reading, l, 0);
    if (r) {
        r->depth++;
        return 1;
    }
    r = lsm_slot_in(lsm_reading, l, 1);
    if (!r) abort(); /* more than LSM_OWNER_SLOTS LSMs read by one thread */
    pthread_rwlock_rdlock(&l->view_rw);
    r->depth = 1;
    return 1;
}

static inline void lsm_runlock(struct kv_lsm *l, int taken)
{
    if (!taken)
        return;
    struct lsm_owner *r = lsm_slot_in(lsm_reading, l, 0);
    if (r && --r->depth == 0) {
        r->l = NULL;
        pthread_rwlock_unlock(&l->view_rw);
    }
}

/* Only the outermost shared reader may drop its hold around a pread: a
 * nested lookup runs under an outer scan's iterators. */
static inline int lsm_reader_outermost(const struct kv_lsm *l)
{
    struct lsm_owner *r = lsm_slot_in(lsm_reading, l, 0);
    return r && r->depth == 1;
}

/* One merge input: the memtable when it holds no iterator, else a segment.
 * Precedence is the array position, newest first. */
struct msrc {
    struct kv_seg_iter *it;
    const struct kv_mtab *mt; /* NULL defaults to the committed memtable */
    uint32_t mi;
    const uint8_t *key;
    uint32_t klen;
    const uint8_t *val;
    uint32_t vlen;
    uint8_t op;
    int done;
};

/* The live memtable: what the next freeze takes. */
static inline uint64_t kv_memtable_bytes(const struct kv_lsm *l)
{
    return l->mt.bytes + l->pending_mt.bytes;
}
/* Everything not yet in a segment: what the memory budget bounds. */
static inline uint64_t kv_unflushed_bytes(const struct kv_lsm *l)
{
    return kv_memtable_bytes(l) + (l->imm ? l->imm->mt.bytes : 0);
}
/* K22/W23: the engine's L0 byte cap (production KV_LSM_L0_BYTES). */
static inline uint64_t kv_l0_cap(const struct kv_lsm *l)
{
    return l->l0_cap_bytes ? l->l0_cap_bytes : KV_LSM_L0_BYTES;
}
int kv_mtab_merge(struct kv_mtab *to, struct kv_mtab *from);

void kv_seg_path(const struct kv_lsm *l, int level, uint64_t seq, char *out,
                 size_t n);
int kv_sync_dir(const char *dir);
void kv_mtab_clear(struct kv_mtab *m);
uint32_t kv_mtab_pos(const struct kv_mtab *m, const uint8_t *key, uint32_t klen,
                     int *found);
int kv_mtab_batch(struct kv_mtab *m, const struct efs_kv_item *items, uint32_t n);
int kv_mtab_merge_full(struct kv_mtab *m, struct kv_mtab *pending);
int kv_mtab_set(struct kv_mtab *m, uint8_t op, const uint8_t *key,
                uint32_t klen, const uint8_t *val, uint32_t vlen);
/* Advances past keys below lower; sets done at the end of the source. */
int kv_msrc_advance(struct kv_lsm *l, struct msrc *s, const uint8_t *lower,
                    uint32_t lower_len);
/* K503: a merge opens a segment only when it reaches its first key. The first row of the reader it just opened,
 * made sequential, must be `first` (the index's), else the segment is damaged (PROTO). */
int kv_seg_merge_first(struct kv_seg_iter *it, const uint8_t *first, uint32_t first_len, const uint8_t **key,
                       uint32_t *klen, const uint8_t **val, uint32_t *vlen, uint8_t *op);
/* Caller holds mu and owns manifest_busy or is alone (open). */
int kv_manifest_write(struct kv_lsm *l);
/* Caller holds mu. Waits for manifest_busy, writes the lists as they stand; with drop_mu (outermost hold only)
 * mu is released across the file I/O. */
int kv_manifest_publish(struct kv_lsm *l, int drop_mu);
/* The flush put `neu` in L0: every view holding the frozen memtable takes these segments instead (lock held). */
void kv_views_publish(struct kv_lsm *l, const struct seg_slot *neu, uint32_t nneu);
int kv_l1_cmp(const void *a, const void *b);
int kv_l1_pair(const struct kv_lsm *l, uint32_t nth, uint32_t *a, uint32_t *b);
/* Caller holds l->mu. Grows l->l1 so n_l1 may exceed KV_LSM_MAX_SEGS. */
int kv_l1_reserve(struct kv_lsm *l, uint32_t need);
int kv_l0_reserve(struct kv_lsm *l, uint32_t need);
/* Caller holds l->mu. */
uint64_t kv_l0_bytes(const struct kv_lsm *l);

/* Callers hold l->mu. kv_compact_locked(async=1) drops mu across the
 * merge and reacquires it before returning. */
/* Moves the memtable to imm for the flush thread. BUSY: one is still being written, or L0 has no room. */
int kv_freeze_locked(struct kv_lsm *l);
int kv_flusher_start(struct kv_lsm *l);
/* Finishes the flush in hand; freezes nothing more. */
void kv_flusher_stop(struct kv_lsm *l);
int kv_compact_locked(struct kv_lsm *l, int async);
int kv_maybe_flush_locked(struct kv_lsm *l);
void kv_compactor_start(struct kv_lsm *l);
void kv_compactor_stop(struct kv_lsm *l);

/* --- segments -------------------------------------------------------- */

struct kv_seg;
struct kv_seg_w;
struct kv_seg_iter;

int kv_seg_open(const char *path, struct kv_seg **out);
void kv_seg_close(struct kv_seg *s);
/* EFS_OK with *op set, or EFS_ERR_NOT_FOUND when this segment is silent
 * about the key. A tombstone is EFS_OK with *op == KV_OP_DEL. */
int kv_seg_get(struct kv_seg *s, const uint8_t *key, uint32_t klen,
               struct kv_buf *val, uint8_t *op);
/* Where a miss has to read. fd/off/len are copied so the pread can run
 * without the LSM lock; the segment stays alive across that only if the
 * caller pinned it first. */
struct kv_seg_io {
    struct kv_seg *seg;
    int fd;
    uint64_t off;
    uint32_t len;
    uint32_t bi;
};
/* EFS_OK and *need_io == 0: found (*op set). EFS_ERR_NOT_FOUND: this
 * segment does not hold the key. EFS_OK and *need_io == 1: *io is filled. */
int kv_seg_probe(struct kv_seg *s, const uint8_t *key, uint32_t klen,
                 struct kv_buf *val, uint8_t *op, int *need_io,
                 struct kv_seg_io *io);
int kv_seg_read(const struct kv_seg_io *io, uint8_t **blk);
/* K507: count one failed apply pass against the block of this thread's last
 * read error; returns the consecutive count, 0 if there was none, and in *ms
 * the time since the first of them. */
unsigned kv_seg_apply_io_failed(uint64_t *ms);
void kv_seg_apply_io_forget(void);
/* Takes ownership of blk. Caches it, then searches. */
int kv_seg_install(struct kv_seg *s, const struct kv_seg_io *io, uint8_t *blk,
                   const uint8_t *key, uint32_t klen, struct kv_buf *val,
                   uint8_t *op);
void kv_seg_pin(struct kv_seg *s);
void kv_seg_bloom_build_now(struct kv_seg *s);
int kv_seg_has_bloom(const struct kv_seg *s);
void kv_seg_unpin(struct kv_seg *s);
/* Unlink path when the last pin drops, not before. A pinned view keeps
 * the file (and the fd) alive across a compaction that has already
 * dropped the segment from the manifest. */
void kv_seg_doom(struct kv_seg *s, const char *path);
const char *kv_seg_filepath(const struct kv_seg *s);
int kv_seg_first_key(struct kv_seg *s, const uint8_t **key, uint32_t *klen);
uint64_t kv_seg_data_bytes(const struct kv_seg *s);
int kv_seg_last_key(struct kv_seg *s, const uint8_t **key, uint32_t *klen);
/* Range ids (kv_key_range) of the first and last key, fixed at open. An
 * unknown last key reports KV_RANGE_N - 1. (Declared above seg_slot.)
 * 1 when no key of the segment can fall in [rlo, rhi]: */
int kv_seg_range_excludes(const struct kv_seg *s, int rlo, int rhi);
/* 1 when the segment holds no key >= seek with the prefix (either may be
 * empty = unconstrained). Caller holds the LSM lock. */
int kv_seg_excludes(struct kv_seg *s, const uint8_t *seek, uint32_t slen,
                    const uint8_t *prefix, uint32_t plen);

/* Immutable query filtering must not allocate an unbounded tail block or
 * populate source-wide mutable tail caches. Errors are distinct from exclusion. */
int kv_seg_snapshot_excludes(struct kv_seg *s,const uint8_t *seek,uint32_t slen,
                            const uint8_t *prefix,uint32_t plen,int *excluded);
int kv_seg_iter_open(struct kv_seg *s, struct kv_seg_iter **out);
/* 1 MiB readahead for a reader that walks the whole segment (compaction,
 * snapshot export). Off by default: a prefix scan reads one block. */
void kv_seg_iter_set_seq(struct kv_seg_iter *it, int seq);
/* Immutable snapshot scans run without the live LSM lock. Skip mutable point
 * cache slots while retaining shared immutable indexes and pinned fds. */
void kv_seg_iter_set_private(struct kv_seg_iter *it, int private_read);
void kv_seg_iter_close(struct kv_seg_iter *it);
/* Positions at the first key >= seek (whole segment when plen is 0). */
int kv_seg_iter_seek(struct kv_seg_iter *it, const uint8_t *seek, uint32_t plen);
/* EFS_OK and pointers valid until the next call, or EFS_ERR_NOT_FOUND at end. */
int kv_seg_iter_next(struct kv_seg_iter *it, const uint8_t **key, uint32_t *klen,
                     const uint8_t **val, uint32_t *vlen, uint8_t *op);

int kv_seg_w_open(const char *path, struct kv_seg_w **out);
/* Keys must arrive strictly ascending. */
int kv_seg_w_add(struct kv_seg_w *w, uint8_t op, const uint8_t *key,
                 uint32_t klen, const uint8_t *val, uint32_t vlen);
uint64_t kv_seg_w_bytes(const struct kv_seg_w *w);
int kv_seg_w_finish(struct kv_seg_w *w);
/* The writer's failures are noted in *bad (kv_note_bad). */
void kv_seg_w_note(struct kv_seg_w *w, int *bad);
void kv_seg_w_abort(struct kv_seg_w *w);

/* A group image is a 24-byte header and then the records (u8 PUT · u32 klen · u32 vlen · key · val, little-endian):
 * magic, row count (LE64), FNV-1a-64 of those 16 bytes (LE64). The file export completes the header last; until
 * then it starts with zeros, which the reader refuses. The rows themselves have no checksum (K469). */
#define KV_IMG_HDR   24u
#define KV_IMG_MAGIC "EFSKVX02"
static inline uint64_t kv_img_sum(const uint8_t *h)
{
    uint64_t s = 1469598103934665603ull;
    for (int i = 0; i < 16; i++) s = (s ^ h[i]) * 1099511628211ull;
    return s;
}
static inline void kv_img_put64(uint8_t *p, uint64_t v)
{
    efs_store_le32(p, (uint32_t)v);
    efs_store_le32(p + 4, (uint32_t)(v >> 32));
}
static inline uint64_t kv_img_get64(const uint8_t *p)
{
    return efs_load_le32(p) | (uint64_t)efs_load_le32(p + 4) << 32;
}
static inline void kv_img_hdr_put(uint8_t h[KV_IMG_HDR], uint64_t rows)
{
    memcpy(h, KV_IMG_MAGIC, 8);
    kv_img_put64(h + 8, rows);
    kv_img_put64(h + 16, kv_img_sum(h));
}

/* Unit entries only (K352): the row count starts at `start`, so a unit can cross 2^32 rows without writing them.
 * The export writes start + rows in the header; the import of that incoming image expects the same. Nothing in a
 * product build passes anything but 0. */
struct efs_kv_import;
int efs_kv_lsm_view_export_from(struct efs_kv_lsm_view *v, uint8_t group,
                                const char *path, uint64_t start);
int efs_kv_import_open_from(struct efs_kv *kv, uint8_t group, const char *incoming,
                            const char *local, uint64_t start, struct efs_kv_import **out);

#endif
