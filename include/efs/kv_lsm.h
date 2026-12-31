#ifndef EFS_KV_LSM_H
#define EFS_KV_LSM_H

#include "efs/kv.h"
#include "efs/kv_key.h"

/* Durable ordered KV behind efs_kv_ops (architecture.md §10 step 10.5a).
 *
 * WAL + immutable sorted segments + compaction. ONE engine per node: the
 * 12-bit shard prefix in every key (kv_key.h) multiplexes all Raft groups
 * into this store, so its WAL is the shared group-committed log — 4096
 * logical groups, never 4096 physical WALs (arch/performance.md §5.4).
 *
 * RAM held is the memtable plus one sparse index entry per segment block,
 * so it is bounded by write rate and segment count, not by key count.
 *
 * Thread-safe: concurrent put/get/del/scan/batch are serialized internally,
 * and concurrent batches share one fsync. This differs from efs_kv_mem,
 * which is single-threaded. A scan callback may read this same store; it
 * must not write to it (that would mutate what the scan is iterating).
 *
 * A batch is atomic and durable when it returns: its WAL record is fsynced
 * before any item becomes visible, so a failed batch leaves no trace. */

#define EFS_KV_LSM_SYNC   0 /* fsync every batch (production) */
#define EFS_KV_LSM_NOSYNC 1 /* write the WAL, skip fsync (simulator) */

struct efs_kv_lsm_cfg {
    int sync_mode;         /* EFS_KV_LSM_SYNC or EFS_KV_LSM_NOSYNC */
    uint32_t memtable_max; /* bytes before flush; 0 = default */
    uint32_t l0_max;       /* L0 segments before compaction; 0 = default */
    /* L0 byte cap; 0 = the production 1 GiB. Not an operator setting:
     * tests size it, and fault builds take EFS_FAULT_L0_BYTES. */
    uint64_t l0_bytes;
};

/* Creates dir if absent, else recovers from it: load segments, replay the
 * WAL tail. A torn trailing record is discarded — it was never ACKed. */
struct efs_kv *efs_kv_lsm_open(const char *dir, const struct efs_kv_lsm_cfg *cfg);
/* An immutable, stopped store with its complete numbered WAL. The caller
 * excludes writers. Only GET and scan are supported. Close as usual. */
struct efs_kv *efs_kv_lsm_inspect(const char *dir);
/* Only for a new bulk MANIFEST and segments before the first WAL exists. */
struct efs_kv *efs_kv_lsm_inspect_bulk(const char *dir);
/* Every live segment gets a point-get filter, built in the background. */
void efs_kv_lsm_close(struct efs_kv *kv);
/* Install once before starting readers. Called on a typed stored-value
 * decode failure, possibly under a scan lock: callback must not take KV
 * or host locks or perform blocking I/O (a nonblocking pump notification
 * is allowed). Apply poisons its scope with UNSUPPORTED; serving redirects. */
void efs_kv_lsm_set_decode_error(struct efs_kv *,
    void (*)(void *, const uint8_t *, uint32_t), void *);


#if EFS_FAULTS
/* 1 while the calling thread holds any LSM view, shared (a get, or a scan and
 * its callback) or exclusive. K175: apply needs the view, so such a thread must
 * not wait for Raft progress. */
int efs_kv_lsm_thread_holds_view(void);
#endif

/* Two ordered gets. Read the second key only when the first is absent.
 * On success first_found selects the output. The live LSM shares read
 * admission, but may release its view for disk I/O as in any point get.
 * This does not provide a snapshot across keys. */
int efs_kv_lsm_get_first(struct efs_kv *kv,
    const uint8_t *first, uint32_t flen, uint8_t *fval, uint32_t *fvlen,
    const uint8_t *key, uint32_t klen, uint8_t *val, uint32_t *vlen, int *first_found);

/* Bounded maintenance scan: counts merged keys including tombstones.
 * rc1 with resume_len>0 is a work stop; resume is the last consumed key.
 * Restart inclusively and skip that key in the callback. rc0 is exhaustion;
 * callback stops/errors preserve their ordinary cursor and resume_len0.
 * This bounds key work, not wall time or segment initialization. */
int efs_kv_lsm_scan_work(struct efs_kv *,const uint8_t *,uint32_t,
    const uint8_t *,uint32_t,uint32_t,
    int (*)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *,
    uint8_t [EFS_KV_KEY_MAX],uint32_t *);

/* Background hint scan, NOT a snapshot: release the KV read lock after each
 * max_keys merged keys (including tombstones), then yield to writers. Rows
 * inserted behind the cursor can wait for the next maintenance pass. Callers
 * must revalidate mutations in serialized apply; never use for read authority
 * or to infer absence. Callback stop/error codes are returned unchanged. */
int efs_kv_lsm_scan_yield(struct efs_kv *, const uint8_t *, uint32_t, uint32_t,
    int (*)(void *, const uint8_t *, uint32_t, const uint8_t *, uint32_t), void *);

/* Minimum-reader barrier. Before format-dependent rows become visible,
 * persist their capability bits in KVLSM2. Requirements only increase.
 * Unknown bits and archived capability 1 are refused. Only success establishes
 * durability; retry after an uncertain failure. In-memory KVs have no disk
 * format. Fresh matching clusters are required; no mixed-version fallback.
 * A store made by this binary carries every bit this binary knows, so the apply
 * path never writes one; only a store written with fewer still raises them. */
#define EFS_KV_READER_PACK_V2 2u
#define EFS_KV_READER_SYMLINK 4u /* targets and EXCL values through 4095 bytes */
#define EFS_KV_READER_WAL_NUMBERED 8u /* the log is wal.<n>; every store this build writes */
#define EFS_KV_READER_OPID32 16u /* can retain and replay 32 unacknowledged replies */
#define EFS_KV_READER_SUPPORTED (EFS_KV_READER_PACK_V2 | EFS_KV_READER_SYMLINK | EFS_KV_READER_WAL_NUMBERED | EFS_KV_READER_OPID32)
int efs_kv_lsm_require_reader(struct efs_kv *, uint32_t required);

/* Test/maintenance hooks. flush returns once every applied record is in a
 * durable L0 segment; compact merges L0 plus the overlapping L1 into a new L1. */
int efs_kv_lsm_flush(struct efs_kv *kv);
/* Hands the memtable to the flush thread and returns: no file I/O and no
 * waiting. BUSY while an earlier memtable is still being written and there
 * are new rows, or L0 is at its byte cap. A view pinned afterwards holds the
 * rows, and its export waits until they are durable. The raft pump uses this. */
int efs_kv_lsm_flush_nowait(struct efs_kv *kv);
int efs_kv_lsm_compact(struct efs_kv *kv);

/* K549: two level 1 segments (their numbers) that both hold keys in lo..hi, so reads there can miss rows. nth counts
 * the pairs from 0; EFS_ERR_NOT_FOUND past the last. The server does not use the range: any pair halts both groups. */
struct efs_kv_lsm_overlap {
    uint64_t a, b;
    uint8_t lo[EFS_KV_KEY_MAX], hi[EFS_KV_KEY_MAX];
    uint32_t lo_len, hi_len;
};
int efs_kv_lsm_overlap(struct efs_kv *kv, uint32_t nth, struct efs_kv_lsm_overlap *out);
/* 1 if the store holds any such pair: the server reads it at attach. */
int efs_kv_lsm_damaged(struct efs_kv *kv);
int efs_kv_lsm_seg_count(struct efs_kv *kv, uint32_t *l0, uint32_t *l1);
/* Shape snapshot for the pump's `kv-obs` line (the W23 stalled-compactor
 * test samples it). mt_bytes grows past memtable_max while L0 stays hot
 * (D9); l0_bytes is the D9/D10 byte budget. */
struct efs_kv_lsm_stats {
    uint64_t mt_bytes;
    uint64_t l0_bytes;
    uint32_t n_l0;
    uint32_t n_l1;
    /* K22/W23 bound: the L0 byte cap and the memory budget derived from
     * it, min(L0 cap / 8, physical memory / 16), at least 4 memtables.
     * mt_bytes (memtable + insertion buffer = unflushed WAL tail) is
     * held at mem_budget by efs_kv_lsm_apply_room. */
    uint64_t l0_cap;
    uint64_t mem_budget;
    uint64_t apply_deferred; /* apply_room refusals since open */
    uint64_t flushes, compactions; /* D4: completed since open (maintenance progress) */
};
int efs_kv_lsm_stats(struct efs_kv *kv, struct efs_kv_lsm_stats *out);

/* 1 when L0 has reached its byte cap. This is an observation, not a
 * proposal-admission verdict: apply_room bounds the unflushed tail. */
int efs_kv_lsm_l0_hot(struct efs_kv *kv);
/* K22/W23: room for one more state-machine apply. EFS_ERR_BUSY while the
 * unflushed memtable/WAL tail is at mem_budget (flushes are deferred because
 * L0 is at its cap, e.g. a stalled compactor); it kicks the flush or the
 * compactor and the caller retries the same entry later, never skipping it.
 * admit: 1 = admission watermark (3/4 of the budget) for new proposals. */
int efs_kv_lsm_apply_room(struct efs_kv *kv, int admit);
/* Same derivation, for a caller sizing other bounds before/without a KV. */
uint64_t efs_kv_lsm_mem_budget(uint64_t l0_cap, uint32_t memtable_max);
/* Nested. Hold: WAL write + memtable apply, no fsync. Release (last nest):
 * one fsync. No-op on a non-LSM store. Raft apply of a batched PUBLISH
 * holds across the entry so 256 pubs share one durable boundary. */
int efs_kv_lsm_sync_hold(struct efs_kv *kv);
int efs_kv_lsm_sync_release(struct efs_kv *kv);
/* Detach exactly one outer hold without claiming durability. A successful
 * sync_prefix is required before publishing its captured recovery cursor.
 * Nested holds return BUSY unchanged, permitting synchronous fallback. */
int efs_kv_lsm_sync_detach(struct efs_kv *kv,uint64_t *prefix);
int efs_kv_lsm_sync_prefix(struct efs_kv *kv,uint64_t prefix);
/* fsync every record appended so far, under any hold. The hold stays owned.
 * A caller that must order a write before another durable record uses this. */
int efs_kv_lsm_sync_now(struct efs_kv *kv);
/* Nonblocking probe of the actual durable WAL frontier. Unknown/future
 * prefixes and sticky storage failures never produce covered=true. */
/* K545: a flush or merge failed for an unreadable segment or EIO (not for no space or no memory). Lock-free. */
int efs_kv_lsm_store_bad(struct efs_kv *kv);
int efs_kv_lsm_sync_covered(struct efs_kv *kv,uint64_t prefix,int *covered);

/* One bounded Raft entry: reads/scans see this thread's staged changes;
 * other readers see the old committed table. Writers are excluded until end.
 * End commits all effects and the supplied cursor in one atomic WAL record,
 * under the existing sync hold. NULL cursor aborts; no staged effects escape.
 * At most EFS_KV_APPLY_KEYS effect keys / EFS_KV_APPLY_BYTES plus one cursor, independent of filesystem size. A
 * batch past either is EFS_ERR_TXN_FULL, now and on every replay, and end returns it with nothing committed.
 * Non-LSM stores return INVAL; begin/end must run on the same thread. */
/* K507: the block read apply last failed on in this process (pass 0: none). */
struct efs_kv_read_state {
    uint32_t pass, err;
    uint64_t off;
    char file[64];
};
void efs_kv_lsm_read_state(struct efs_kv_read_state *out);
int efs_kv_lsm_apply_begin(struct efs_kv *kv);
/* K507: a failing read of the store's own block is EFS_ERR_IO (retried) until it has failed on every attempt for
 * this long, at least three of them; then EFS_ERR_STORE. 0 = 2000, four default election timeouts. Tests shorten
 * it; not a field of the cfg, which many callers initialize by position. */
void efs_kv_lsm_set_apply_io_dwell(struct efs_kv *kv, uint32_t ms);
int efs_kv_lsm_apply_end(struct efs_kv *kv, const struct efs_kv_item *cursor);

/* A pinned view is the segment set at pin time. Flush and compaction
 * publish a new set; reads through the view stay on the old files until
 * the last unpin (that is when the file is unlinked). */
struct efs_kv_lsm_view;
int efs_kv_lsm_view_pin(struct efs_kv *kv, struct efs_kv_lsm_view **out);
int efs_kv_lsm_view_get(struct efs_kv_lsm_view *v, const uint8_t *key,
                        uint32_t klen, uint8_t *val, uint32_t *vlen);
void efs_kv_lsm_view_unpin(struct efs_kv_lsm_view *v);
/* Write this group's live keys to path (atomic rename). The view must
 * have been pinned after a memtable flush. Does not take the LSM lock. */
int efs_kv_lsm_view_export(struct efs_kv_lsm_view *v, uint8_t group,
                           const char *path);
/* For the background sender only. After the generation barrier, stop(ctx)
 * can abandon an unfinished export with EFS_ERR_BUSY. A published image is
 * never cancelled. The caller retains the pin until return. */
int efs_kv_lsm_view_export_until_stop(struct efs_kv_lsm_view *v, uint8_t group,
                                     const char *path, int (*stop)(void *), void *ctx);
/* Full applied-state snapshot for background metadata/index work. Unlike a
 * segment view, this includes a private copy of the live memtable (including
 * tombstones), captured atomically with the pinned segment set. No flush or
 * WAL write is required. mt_limit bounds the snapshot object, copied memtable
 * and retained segment/pin arrays under the KV lock;
 * BUSY means that budget was exceeded, IO means the engine is poisoned.
 * This is a local KV cut, not a cross-group Raft/transaction watermark.
 * Call from a background worker. Release snapshots promptly: compaction's old
 * segment files remain pinned. scans/gets may run concurrently and callbacks
 * may read the snapshot or mutate the live KV without taking its lock.
 * The caller must join all readers before release. */
struct efs_kv_lsm_snapshot;
int efs_kv_lsm_snapshot_pin(struct efs_kv *kv, uint64_t mt_limit,
                            struct efs_kv_lsm_snapshot **out);
/* Capture while the caller holds the Raft apply mutex. Never wait for
 * the KV writer and never change the live memtables. AGAIN means drop
 * that mutex and retry the whole capture. Same budget and lifetime. */
int efs_kv_lsm_snapshot_try_pin(struct efs_kv *kv, uint64_t mt_limit,
                                struct efs_kv_lsm_snapshot **out);
/* Private source scans admit at most 256 relevant segments and 128 KiB per
 * block (under 33 MiB iterator/merge scratch). Wider/oversized inputs return
 * BUSY; authoritative live reads/writes retain their existing limits. */
int efs_kv_lsm_snapshot_scan(struct efs_kv_lsm_snapshot *s,
                             const uint8_t *prefix, uint32_t plen,
                             const uint8_t *start, uint32_t slen,
                             int (*cb)(void *, const uint8_t *, uint32_t,
                                       const uint8_t *, uint32_t), void *user);
int efs_kv_lsm_snapshot_get(struct efs_kv_lsm_snapshot *s,
                            const uint8_t *key, uint32_t klen,
                            uint8_t *val, uint32_t *vlen);
void efs_kv_lsm_snapshot_release(struct efs_kv_lsm_snapshot *s);
/* Retained snapshot allocations; excludes borrowed engine segments and
 * temporary per-reader scan iterators, whose limits are reported separately. */
uint64_t efs_kv_lsm_snapshot_bytes(const struct efs_kv_lsm_snapshot *s);
/* Dirty hints for incremental index refresh. Arrays have 4096 entries. They
 * count applied writes to inode/dentry/lane and transaction metadata families,
 * not user operations. Reset on engine open/recovery; zero is not proof of an
 * empty/rebuilt shard. The index must rebuild once per server boot. Snapshot
 * hints belong to the same local KV cut as its data. Failed/poisoned state is
 * never presented as a fresh snapshot or an advanced index watermark. */
/* Startup-only host policy; enabling requires a fresh full catalog build. */
void efs_kv_lsm_query_tracking(struct efs_kv *kv,int enabled);
int efs_kv_lsm_metadata_revisions(struct efs_kv *kv, uint64_t *out, uint32_t n);
/* Dead-inode cleanup scope for the calling thread (nestable; 1 enters,
 * 0 leaves). Inside it, deletes of INODE, LANE and APPEND_CUR rows still
 * advance the shard's query revision, so the next catalog build rebuilds
 * that shard exactly, but not the metadata revision above: removing rows of
 * an inode that no name references never schedules a refresh by itself.
 * Puts and every other family count as before. Process-local and
 * saturating, efs_kv_lsm_cleanup_deferred counts the deferred deletes. */
void efs_kv_lsm_cleanup_scope(int enter);
uint64_t efs_kv_lsm_cleanup_deferred(struct efs_kv *kv);
/* Process-local transaction activity fence. Snapshot value is captured under
 * the same KV lock as the metadata image. Saturation refuses comparisons. */
int efs_kv_lsm_transaction_revision(struct efs_kv *kv,uint64_t *out);
/* K269: changes whenever a committed key may have changed what GETATTR of
 * `ino` reduces to (hash collisions only add changes). Never repeats within a
 * process, a reopen included. 0 = do not reuse anything. */
uint64_t efs_kv_lsm_ino_revision(struct efs_kv *kv, efs_ino_t ino);
/* Same open store only. Dentries and their intents share this counter.
 * UINT64_MAX means no proof, including while reading staged writes. */
uint64_t efs_kv_lsm_dir_revision(struct efs_kv *kv, uint32_t shard);
int efs_kv_lsm_snapshot_transaction_revision(struct efs_kv_lsm_snapshot *s,uint64_t *out);
/* Diagnostic hints only, under the same lock/cut as transaction revision.
 * Eight saturating counters: INTENT/GUARD/REDUCE/DECISION, PUT then DEL.
 * Never use these process-local counts as authority or participant coverage. */
int efs_kv_lsm_transaction_activity(struct efs_kv *kv,uint64_t out[8]);
int efs_kv_lsm_snapshot_transaction_activity(struct efs_kv_lsm_snapshot *s,uint64_t out[8]);
/* Durable partition change checkpoints, paired with the exact KV manifest.
 * WAL replay may conservatively advance counters twice after an interrupted
 * reset. Compare only inside the same lineage; missing/corrupt sidecars create
 * a new lineage and force a derived rebuild. Tracking remains active while
 * command serving is disabled. These are not cross-group authority seals. */
int efs_kv_lsm_snapshot_query_revisions(struct efs_kv_lsm_snapshot *s,
                                       uint64_t lineage[2],uint64_t revisions[4096]);
int efs_kv_lsm_snapshot_revisions(struct efs_kv_lsm_snapshot *s,
                                  uint64_t *out, uint32_t n);


/* Wait for background compaction to drain below the file trigger or
 * exhaust mergeable ranges, with no compaction still in progress. */
int efs_kv_lsm_quiesce(struct efs_kv *kv);

/* W44 step a: what the CALLING THREAD's prefix scans (merge_scan) did
 * since the last reset — scans run, segment iterators opened, merged
 * keys visited, of which emitted to the callback vs tombstones consumed.
 * Per thread, so the GC thread can print its own numbers on the
 * `gc-pass` line without handler lookups mixed in. */
struct efs_kv_scan_stats {
    uint64_t scans;
    uint64_t segs;
    uint64_t keys;
    uint64_t emitted;
    uint64_t tombstones;
};
void efs_kv_lsm_scan_stats(struct efs_kv_scan_stats *out, int reset);

#endif
