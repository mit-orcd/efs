#ifndef EFS_METADATA_H
#define EFS_METADATA_H

/* Table implementation: src/meta/metadata.c (Phase M step 3). Persistence
 * goes through efs/kv.h once serialize is wired (step 4). */

#include "efs/common.h"
#include "efs/fence_view.h"
#include "efs/packed_segment.h"
#include <stdint.h>
#include <stdio.h>
#include <sys/types.h>

/* Virtual per-directory stats file (FUSE-only; not a real inode). */
#define EFS_STATS_NAME ".stats"
/* Virtual per-directory search file (FUSE-only; not a real inode). */
#define EFS_FIND_NAME ".find"

/* EFS_FEATURE_* / EFS_FEATURES_DEFAULT live in common.h (shared with the wire
 * protocol and efs-mgmt). */

/* One immutable sub-chunk publish (architecture.md §9). A disjoint small
 * write appends one of these to the chunk instead of CAS-replacing the
 * whole image. At most EFS_CHUNK_DELTA_MAX live per chunk; the next
 * full-chunk publish folds them into a new base and drops the list. */
#define EFS_CHUNK_DELTA_MAX 8
struct efs_chunk_delta {
    uint32_t off;
    uint32_t len;
    uint64_t generation;
    uint64_t seq;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
};

struct efs_chunk_entry {
    efs_ino_t ino;
    uint32_t chunk_index;
    efs_node_id_t fragment_nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    uint64_t generation;
    uint32_t ndelta;
    uint64_t delta_seq; /* newest delta seq; 0 if ndelta == 0 */
    struct efs_fence_view read_view; /* authoritative GETCHUNKS masks; count 0 = local row */
    struct efs_chunk_delta deltas[EFS_CHUNK_DELTA_MAX];
    struct efs_pack_ref packed; /* W125: segment_id zero means an ordinary base */
    /* W77: client-local id of the GETCHUNKS snapshot this mapping came from;
     * 0 = not a server snapshot (a local write, or a new base). */
    uint64_t map_snap;
    /* K485, K560: client-local, not stored. own_seq: the number of the request whose reply the row holds, or of this
     * mount's later commit of the chunk; a reply asked before it is not installed. pull_first: no newer reply has
     * been installed since that commit. */
    uint64_t own_seq;
    uint8_t pull_first;
    /* K631: client-local, on a flush's or replay's observation (efs_chunk_own_run): the image holds the program's own
     * bytes from 0 this far and either covers the chunk or was built on a truly empty row, so zeros follow. 0: anything
     * else, taken as assumed bytes. */
    uint32_t own_run;
};

/* K631: what of the image built on `obs` is the program's own, before it is stored: `one` run of its bytes at [a, a+n)
 * of a chunk of `len` (pointers: the call that sets them sits in the same argument list). A part run counts only over a
 * truly empty row (no base generation, no span, not packed); any of those holds bytes the image carries beyond the run,
 * so only a whole cover counts there. */
static inline void efs_chunk_own_run(struct efs_chunk_entry *obs, int one, const uint32_t *a, const uint32_t *n,
                                     uint32_t len)
{
    obs->own_run = one && !*a &&
                   (*n == len || (!obs->generation && !obs->ndelta && !obs->packed.segment_id)) ? *n : 0;
}

/* A late fetch retains the identity it captured. Include every byte/view
 * dependency, not only the newest span, so an old completion cannot match a
 * changed mapping merely because the base generation stayed the same. */
static inline uint64_t efs_chunk_read_key(const struct efs_chunk_entry *ce)
{
    uint64_t g = 14695981039346656037ull;
    if (ce->ndelta > EFS_CHUNK_DELTA_MAX ||
        ce->read_view.count > EFS_FENCE_PART_MAX)
        return 0;
#define EFS_READ_KEY_VALUE(v) do { g = (g ^ (uint64_t)(v)) * 1099511628211ull; } while (0)
    EFS_READ_KEY_VALUE(ce->ino);
    EFS_READ_KEY_VALUE(ce->chunk_index);
    EFS_READ_KEY_VALUE(ce->generation);
    for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; ++i) {
        EFS_READ_KEY_VALUE(ce->fragment_nodes[i]);
        for (unsigned j = 0; j < EFS_SUM_SIZE; ++j)
            EFS_READ_KEY_VALUE(ce->checksums[i][j]);
    }
    EFS_READ_KEY_VALUE(ce->ndelta);
    EFS_READ_KEY_VALUE(ce->delta_seq);
    for (uint32_t i = 0; i < ce->ndelta; ++i) {
        const struct efs_chunk_delta *d = &ce->deltas[i];
        EFS_READ_KEY_VALUE(d->off); EFS_READ_KEY_VALUE(d->len);
        EFS_READ_KEY_VALUE(d->generation); EFS_READ_KEY_VALUE(d->seq);
        for (unsigned j = 0; j < EFS_NUM_FRAGMENTS; ++j) {
            EFS_READ_KEY_VALUE(d->nodes[j]);
            for (unsigned k = 0; k < EFS_SUM_SIZE; ++k)
                EFS_READ_KEY_VALUE(d->checksums[j][k]);
        }
    }
    EFS_READ_KEY_VALUE(ce->packed.segment_id);
    if (ce->packed.segment_id) {
        EFS_READ_KEY_VALUE(ce->packed.ino);
        EFS_READ_KEY_VALUE(ce->packed.inode_generation);
        EFS_READ_KEY_VALUE(ce->packed.content_epoch);
        EFS_READ_KEY_VALUE(ce->packed.record_generation);
        EFS_READ_KEY_VALUE(ce->packed.segment_generation);
        EFS_READ_KEY_VALUE(ce->packed.geometry);
        EFS_READ_KEY_VALUE(ce->packed.publication_group);
        EFS_READ_KEY_VALUE(ce->packed.offset); EFS_READ_KEY_VALUE(ce->packed.len);
        for (unsigned i = 0; i < EFS_SUM_SIZE; ++i)
            EFS_READ_KEY_VALUE(ce->packed.digest[i]);
    }
    EFS_READ_KEY_VALUE(ce->read_view.fence_epoch);
    EFS_READ_KEY_VALUE(ce->read_view.revision);
    EFS_READ_KEY_VALUE(ce->read_view.chunk_size);
    EFS_READ_KEY_VALUE(ce->read_view.count);
    for (uint32_t i = 0; i < ce->read_view.count; ++i) {
        EFS_READ_KEY_VALUE(ce->read_view.parts[i].epoch);
        EFS_READ_KEY_VALUE(ce->read_view.parts[i].off);
        EFS_READ_KEY_VALUE(ce->read_view.parts[i].len);
    }
#undef EFS_READ_KEY_VALUE
    return g ? g : 1;
}

struct efs_inode {
    efs_ino_t ino;
    efs_ino_t parent;
    uint32_t mode;
    uid_t uid;
    gid_t gid;
    uint64_t size;
    uint64_t mtime;
    uint32_t mtime_nsec; /* nanoseconds portion of mtime (for rsync etc.) */
    uint32_t ctime_nsec; /* was alignment padding; offsets/size unchanged */
    uint64_t ctime;
    uint64_t atime; /* set on create / utimens; never bumped on read */
    uint32_t nlink;
    uint32_t atime_nsec; /* was alignment padding; offsets/size unchanged */
    char name[EFS_MAX_NAME];
    /* Directory rollups (contents only; zero on files). Immediate = direct
     * children; tree = all descendants. Size sums regular-file sizes
     * (dent-based; hard links may double-count). */
    uint64_t imm_files, imm_dirs, tree_files, tree_dirs;
    uint64_t imm_bytes, tree_bytes;
    uint64_t imm_tmin, imm_tmax, tree_tmin, tree_tmax;
    /* D25: the inode's content epoch in RPC replies (the slot was reserved
     * and always zero; layout unchanged). Zero in locally made rows. */
    uint64_t content_epoch;
    /* K121: the sum of the inode's lane sequence numbers plus one, read in
     * the getattr collect. Zero = unknown (rows made locally, replies that
     * did no collect); a real value is never zero. A truncate names the
     * revision it observed and the server refuses it when it moved. */
    uint64_t revision;
    /* D17: server-side present-chunk count (the lane stamps reduced at
     * getattr). Zero on rows answered without a lane collect (fresh
     * create) and on locally synthesized rows. */
    uint64_t alloc_chunks;
    /* K126: the inode's generation in RPC replies (zero in locally made
     * rows); unlink and rename name it in the victim they observed. */
    uint64_t generation;
};

/* Live table row: same attrs as efs_inode but the 256 B name lives in the
 * per-tab name arena (EFSM v7 already packs names separately on the wire).
 * RPC replies still fill a stack efs_inode via efs_export_inode_to_rpc. */
struct efs_inode_mem {
    efs_ino_t ino;
    efs_ino_t parent;
    uint32_t mode;
    uid_t uid;
    gid_t gid;
    uint64_t size;
    uint64_t mtime;
    uint32_t mtime_nsec;
    uint32_t ctime_nsec; /* was padding; sizeof was unchanged at the time */
    uint64_t ctime;
    uint64_t atime;
    uint32_t nlink;
    uint32_t name_off; /* byte offset into the owning slab's name arena */
    uint16_t name_len;
    /* Owning slab, so a row pointer resolves to its arena and its slot in
     * O(1). Bounded by EFS_META_INO_PAGE_MAX slabs, which fits u16. */
    uint16_t slab_idx;
    /* A stat served from this table returned atime with nsec 0 until
     * Sep 30 2026 (ecopy --verify: 119 "(atime)" mismatches). */
    uint32_t atime_nsec; /* was padding */
    uint64_t imm_files, imm_dirs, tree_files, tree_dirs;
    uint64_t imm_bytes, tree_bytes;
    uint64_t imm_tmin, imm_tmax, tree_tmin, tree_tmax;
    uint64_t content_epoch;
    uint64_t revision; /* K121: see struct efs_inode */
    /* W20: chunks in this client's table, plus dirty dcache chunks that
     * are not in the table yet. st_blocks reads the sum. Not serialized. */
    uint32_t present_chunks;
    uint32_t present_extra;
    /* D17: the server-side present-chunk count from the last adopted row
     * image. st_blocks takes the larger of this and the local sum. */
    uint64_t alloc_chunks;
};

/* One slab == one serialized inode page. names is the slab's private name
 * arena: a shared append-only arena could never give bytes back, so every
 * evict/refault cycle re-appended the whole slab's names and grew RAM
 * monotonically. Owning them per slab makes eviction actually reclaim. */
struct efs_ino_slab {
    struct efs_inode_mem *rows; /* NULL = evicted */
    char *names;
    uint32_t names_used;
    uint32_t names_cap;
};

/* In-memory parent → child slot list (not serialized). */
struct efs_child_vec {
    uint64_t *slots;
    uint64_t count;
    uint64_t cap;
    /* AW: reverse slot -> position map (keyed slot + 1: idx_* reserves key 0,
     * and slot 0 can be a child) so deletion and relocation repair are
     * O(1) instead of a full vector scan. Values are positions in `slots`;
     * charged to the same staged_child_bytes budget as the vector itself. */
    uint64_t *pos_keys;
    uint64_t *pos_vals;
    uint64_t pos_mask;
};

/* What is left of the old fully-replicated export root: the shard geometry
 * the staging table needs to route by shard. Nothing serializes, fetches or
 * commits a root since the Raft+KV engine replaced the page flush. */
struct efs_export_root {
    uint32_t shard_count;
    uint32_t shard_bits;
};

struct efs_export {
    efs_export_id_t id;
    char name[EFS_MAX_NAME];
    uint32_t chunk_size; /* data EC unit; default EFS_DEFAULT_CHUNK_SIZE */
    uint32_t features;   /* EFS_FEATURE_* bitmask; mirrors root.features */
    struct efs_inode_mem *inodes; /* NULL when using ino_slabs */
    struct efs_ino_slab *ino_slabs;
    uint32_t ino_slab_n;
    uint32_t ino_slabs_resident;
    uint64_t inode_count;
    uint64_t inode_capacity;
    /* Names live in per-slab arenas (struct efs_ino_slab), not one table-wide
     * blob: a shared arena cannot return bytes when a slab is evicted. */
    struct efs_chunk_entry *chunks;
    uint64_t chunk_count;
    uint64_t chunk_capacity;

    /* Open-addressing indexes (key 0 = empty). Kept in sync on
     * create/unlink/rename/set_chunk so lookups stay O(1) at scale. */
    uint64_t *ino_keys;
    uint64_t *ino_vals;
    uint64_t ino_mask;
    uint64_t *name_keys;
    uint64_t *name_vals;
    uint64_t name_mask;
    uint64_t *chunk_keys;
    uint64_t *chunk_vals;
    uint64_t chunk_mask;
    /* ino → live chunk count in THIS table (key 0 = empty). Rebuilt alongside
     * chunk_idx in export_reindex_chunks; inc/dec on set_chunk/merge/
     * remove_chunk_at. Lets drop_chunks touch only the ino's chunks instead
     * of scanning the whole chunk array under the metadata lock. */
    uint64_t *icnt_keys;
    uint32_t *icnt_vals;
    uint64_t icnt_mask;

    /* parent_ino → efs_child_vec (in-memory only; rebuilt on load/merge). */
    uint64_t *child_keys;
    uint64_t *child_vals; /* index into child_vecs */
    uint64_t child_mask;
    struct efs_child_vec *child_vecs;
    uint64_t child_vec_count;
    uint64_t child_vec_cap;
    /* ino -> efs_alias_vec of every row slot holding that ino on THIS table,
     * kept for hard-linked inos only (ino_idx holds one slot per ino).
     * In-memory only; rebuilt with ino_idx. alias_bytes is the vectors'
     * heap, charged to the stage estimate. */
    uint64_t *alias_keys;
    uint64_t *alias_vals;
    uint64_t alias_mask;
    uint64_t alias_inos;
    uint64_t alias_bytes;
    /* Running sums of the two walks in the staging-byte estimate: per-slab
     * row and name arenas, and each child vector's slot array. The rest of
     * the estimate is capacities and index masks, read in constant time.
     * The evictor used to recompute the walks on every pass. */
    uint64_t staged_slab_bytes;
    uint64_t staged_child_bytes;
    /* W21: this table's last resident-byte estimate, and on the root
     * the sum over itself and every shard tab. Refreshed where a
     * capacity changes, so efs_export_staged_bytes is one load. */
    uint64_t staged_est;
    uint64_t staged_total;

    /* Size/mtime updated via *_norollup; parent dir tree stats/times need
     * efs_export_ensure_rollups before serialize or incremental rollups. */
    int rollups_stale;
    /* Net size deltas / time touches deferred from *_norollup (applied by
     * efs_export_ensure_rollups — O(pending), not a full tree recompute). */
    efs_ino_t *pending_rollup_inos;
    int64_t *pending_rollup_deltas;
    uint8_t *pending_rollup_touch;
    uint64_t pending_rollup_count;
    uint64_t pending_rollup_cap;
    /* Bumped when rows are swap-removed, so a dirty-set snapshot can tell
     * that slot indexes it captured no longer mean the same rows. */
    uint64_t layout_epoch;
    struct efs_export_root root;
    /* On-demand tables for shard > 0. shard 0 is this export;
     * shard_tabs[i] is NULL until first create/lookup in that shard. */
    struct efs_export **shard_tabs;
    uint32_t shard_tab_cap;
    uint32_t shard_id;
    /* Shard tab → the root export that holds the inode rows. NULL on the
     * root. present_chunks lives on the root row. */
    struct efs_export *owner;
    uint64_t shard_tick;
};

/* Rollup bookkeeping flags for the deferred *_norollup paths. */
#define EFS_ROLLUP_TOUCH      1
#define EFS_ROLLUP_CREATE     2

/* Inode row: the compact payload followed by the name inline. 512 divides the
 * 128 KiB slab exactly, and 512-126 leaves room for a full EFS_MAX_NAME. */
#define EFS_INODE_ROW_SIZE     512
#define EFS_INO_SLAB_ROWS      (EFS_META_PAGE_SIZE / EFS_INODE_ROW_SIZE)

/* K224: sanitizer and fault builds on Linux abort when a thread reads or writes the watched table without its lock. */
/* gcc defines __SANITIZE_*; clang (checked: Apple clang 21) does not, it answers __has_feature. */
#ifndef __has_feature
#define __has_feature(x) 0
#define K224_HAS_FEATURE_SHIM
#endif
#if defined(__linux__) && (EFS_FAULTS || defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_THREAD__) || \
                           __has_feature(address_sanitizer) || __has_feature(thread_sanitizer))
#define EFS_TABLE_CHECK 1
/* held() says whether the calling thread holds the lock of `ex` and its shard tabs. efs_export_free(ex) ends it. */
void efs_export_watch(const struct efs_export *ex, int (*held)(void));
#endif
#ifdef K224_HAS_FEATURE_SHIM
#undef __has_feature
#undef K224_HAS_FEATURE_SHIM
#endif

uint32_t efs_export_shard_of(efs_ino_t ino, uint32_t shard_bits);
/* Shard that stores the chunk mapping for (ino, chunk_index). bits==0 → 0.
 * Independent of inode-row placement (shard_of(ino)). */
uint32_t efs_export_chunk_shard_of(efs_ino_t ino, uint32_t chunk_index,
                                   uint32_t shard_bits);
/* Table that stores the chunk mapping (loads the shard on demand). */
struct efs_export *efs_export_table_for_chunk(struct efs_export *ex,
                                              efs_ino_t ino,
                                              uint32_t chunk_index);
/* Dentry shard for a spread directory. bits==0 → 0. */
uint32_t efs_export_dentry_shard_of(efs_ino_t parent, const char *name,
                                    uint32_t shard_bits);
/* Derived from rollups: imm_files + imm_dirs >= EFS_DIR_SPREAD_MIN. */
int efs_inode_dir_is_spread(const struct efs_inode *dir);
int efs_export_dir_is_spread(struct efs_export *ex, efs_ino_t dir);
/* Owner among live node ids (sorted or not). shard_count<=1 → lowest id;
 * else live[shard % nlive]. */
efs_node_id_t efs_shard_owner_of(uint32_t shard, uint32_t shard_count,
                                 const efs_node_id_t *live, uint32_t nlive);
/* Table that owns `ino` (or parent for name ops). bits==0 → `ex`. */
struct efs_export *efs_export_table_for_ino(struct efs_export *ex, efs_ino_t ino);
struct efs_export *efs_export_table(struct efs_export *ex, uint32_t shard);
/* Existing shard table only — does not allocate. shard 0 / bits=0 → ex. */
struct efs_export *efs_export_shard_tab(struct efs_export *ex, uint32_t shard);
/* Initialize an empty export. */
void efs_export_init(struct efs_export *ex, efs_export_id_t id, const char *name);

/* Free an export. */
void efs_export_free(struct efs_export *ex);

/* Find a child inode by name under a parent. Returns 0 if found. */
int efs_export_lookup(struct efs_export *ex, efs_ino_t parent,
                      const char *name, struct efs_inode *out);

/* Find an inode by inode number. Returns 0 if found. */
int efs_export_get_inode(struct efs_export *ex, efs_ino_t ino,
                         struct efs_inode *out);

/* Create a new inode with an explicit inode number (used by clients that
 * allocate from their own namespace so concurrent clients never collide).
 * Returns the inode number or 0 on error (including if the ino is taken). */
efs_ino_t efs_export_create_with_ino(struct efs_export *ex, efs_ino_t ino_num,
                                     efs_ino_t parent, uint32_t mode,
                                     uid_t uid, gid_t gid, const char *name);

/* Authoritative upsert of a complete inode record: the incoming row wins
 * outright (unlike efs_export_merge's newer-wins). Keeps the ino/name/child
 * indexes and dentry_bytes in sync; does not touch chunks or rollups —
 * callers re-add chunks and recompute rollups. Used by the client rebase
 * that preserves uncommitted dirty state across a STALE resync. */
int efs_export_upsert_inode(struct efs_export *ex, const struct efs_inode *rec);
/* A namespace reply: upsert that keeps a held regular file's size, mtime and content epoch (K206). */
int efs_export_upsert_namespace(struct efs_export *ex, const struct efs_inode *reply);

/* Remove an inode and all of its chunk entries. */
int efs_export_unlink(struct efs_export *ex, efs_ino_t ino);

/* Remove one directory name. If it was the last hard link, also remove chunks.
 * keep_last: drop the name but keep inode+chunks (open fds still exist). */
int efs_export_unlink_name_ex(struct efs_export *ex, efs_ino_t parent,
                              const char *name, int keep_last);

/* Add a hard link (extra name) for an existing non-directory inode. */
int efs_export_link(struct efs_export *ex, efs_ino_t src_ino,
                    efs_ino_t new_parent, const char *new_name);

/* Cross-server hardlink helpers. nlink_inc/dec mutate every local row of
 * src_ino (canonical child table + any dentry copies). link_dentry writes
 * the new name on new_parent using src as the template; src.nlink is the
 * already-bumped value. */
int efs_export_nlink_inc(struct efs_export *ex, efs_ino_t src_ino,
                         struct efs_inode *out);
int efs_export_nlink_dec_ex(struct efs_export *ex, efs_ino_t src_ino,
                            struct efs_inode *out, int keep_last);
int efs_export_link_dentry(struct efs_export *ex, const struct efs_inode *src,
                           efs_ino_t new_parent, const char *new_name);

/* Set inode size. */
int efs_export_set_size(struct efs_export *ex, efs_ino_t ino, uint64_t size);

/* Update size (and mtime) without parent directory rollups. Marks
 * ex->rollups_stale; call efs_export_ensure_rollups before .stats/serialize. */
int efs_export_set_size_norollup(struct efs_export *ex, efs_ino_t ino,
                                 uint64_t size);

/* Drop one chunk map entry; 1 if one was present. */
int efs_export_drop_chunk(struct efs_export *ex, efs_ino_t ino, uint32_t ci);
/* Chunk rows the calling thread has removed so far (K485). */
uint64_t efs_export_chunk_rows_left(void);
/* Drop chunk map entries with chunk_index >= first_chunk (truncate shrink). */
void efs_export_drop_chunks_from(struct efs_export *ex, efs_ino_t ino,
                                 uint32_t first_chunk);
/* 1 if this ino has any staged chunk-map entry on ex or a loaded shard
 * tab. Used to drop maps before the row. */
int efs_export_ino_has_chunks(const struct efs_export *ex, efs_ino_t ino);

/* Cache eviction (client staging table): drop every staged trace of ino —
 * chunk recs across all loaded tabs, then the inode row(s). A create
 * dual-apply stages a dentry stub on the parent's tab plus the full row on
 * the ino's tab, and hardlinks add one row per link, so every loaded tab is
 * probed. No rollup/nlink bookkeeping: this is a cache drop, not an unlink
 * (staged .stats rollups are approximate by design). Everything evicted is
 * re-fetchable from the server (getattr/GETCHUNKS/LOOKUP). Caller holds the
 * table locks. */
void efs_export_forget_ino(struct efs_export *ex, efs_ino_t ino);
/* Drop matching cached dentry copies only; preserve chunks/other names and
 * leave a concurrently replaced name alone. Caller holds table locks. */
void efs_export_forget_name(struct efs_export *ex, efs_ino_t parent,
                            const char *name, efs_ino_t expected);
/* Client staging-cache eviction of one ino, visiting only the tabs its
 * row names (falls back to every loaded tab for a missing row, a
 * hard link, or a file whose chunk groups reach most shards). Returns
 * 1 when chunk maps were dropped (rows kept for a later pass), 2 when
 * the rows were dropped (or nothing was staged), 0 for ino 0. */
#define EFS_EVICT_TABS_MAX 256
int efs_export_evict_ino(struct efs_export *ex, efs_ino_t ino);

/* Approximate resident bytes of the staging cache: slab rows, name arenas,
 * chunk array, indexes, child vectors — main table + loaded shard tabs.
 * Client-cap accounting (EFS_CLIENT_META_MB); not a serialization number. */
uint64_t efs_export_staged_bytes(const struct efs_export *ex);

/* Reclaim index/array/slab over-capacity after mass eviction (client staging
 * cache). Frees empty tail slabs, shrinks the chunk array, rebuilds sparse
 * hash indexes. Caller holds the table locks; not a hot-path op. */
void efs_export_compact(struct efs_export *ex);

/* Cold-tab eviction (client staging cache, D18, Oct 1 2026). A loaded
 * shard tab costs its index/slab floor (~90–170 KB) with one row in it,
 * so the row LRU alone cannot bring 4096 loaded tabs under the cap. The
 * evictor drops whole tabs no pinned ino lives on; efs_export_table()
 * rebuilds an empty tab on the next use of that shard.
 *
 * tabs_by_age: loaded tab shard ids, least recently used first
 * (shard_tick ascending); fills out[0..n), returns the count.
 * tab_for_each_ino: every ino the tab holds — inode rows, dentry stubs
 * and chunk recs. cb returning nonzero stops the walk and is returned.
 * drop_tab: free the tab (rows, names, chunk recs, indexes, child vecs);
 * present_chunks of rows living elsewhere are decremented for the chunk
 * recs it held. Returns the tab's staged-byte estimate, 0 if not loaded.
 * All three: caller holds the table locks; shard 0 (the root) is never
 * a tab. */
uint32_t efs_export_tabs_by_age(const struct efs_export *ex, uint32_t *out,
                                uint32_t n);
int efs_export_tab_for_each_ino(struct efs_export *ex, uint32_t shard,
                                int (*cb)(efs_ino_t ino, void *arg),
                                void *arg);
uint64_t efs_export_drop_tab(struct efs_export *ex, uint32_t shard);

/* Set inode mode bits, preserving the file type. */
int efs_export_set_mode(struct efs_export *ex, efs_ino_t ino, uint32_t mode);

/* Set inode owner/group. Use (uid_t)-1 or (gid_t)-1 to leave unchanged. */
int efs_export_set_owner(struct efs_export *ex, efs_ino_t ino, uid_t uid, gid_t gid);

/* Set inode modification time (seconds; clears nanoseconds). */
int efs_export_set_mtime(struct efs_export *ex, efs_ino_t ino, uint64_t mtime);

/* Set inode modification time with nanosecond precision. */
int efs_export_set_mtime_ns(struct efs_export *ex, efs_ino_t ino,
                            uint64_t mtime, uint32_t mtime_nsec);

/* Like efs_export_set_mtime_ns but skips parent directory time rollups. */
int efs_export_set_mtime_ns_norollup(struct efs_export *ex, efs_ino_t ino,
                                     uint64_t mtime, uint32_t mtime_nsec);

/* If rollups_stale, rebuild directory rollups and clear the flag. */
void efs_export_ensure_rollups(struct efs_export *ex);

/* Set inode access time (seconds + nanoseconds). Not bumped on read. */
int efs_export_set_atime(struct efs_export *ex, efs_ino_t ino, uint64_t atime,
                         uint32_t atime_nsec);

/* Rename/move an inode. If a destination inode already exists, it is replaced
   only when the source and destination are both regular files or both empty
   directories. Returns EFS_ERR_NOT_FOUND if the source does not exist. */
int efs_export_rename(struct efs_export *ex, efs_ino_t ino,
                      efs_ino_t new_parent, const char *new_name);
int efs_export_rename_at(struct efs_export *ex, efs_ino_t old_parent,
                         const char *old_name, efs_ino_t new_parent,
                         const char *new_name);

/* Add or update a chunk entry. */
int efs_export_set_chunk(struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                         const efs_node_id_t fragment_nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]);
/* W20. which=0 updates present_chunks (table), which=1 updates
 * present_extra (dirty dcache, not in the table). delta may be negative.
 * No-op when the inode row is not staged. */
void efs_export_present_add(struct efs_export *ex, efs_ino_t ino, int which,
                            int32_t delta);
/* present_chunks + present_extra. 0 when the row is not staged. */
uint32_t efs_export_present_count(const struct efs_export *ex, efs_ino_t ino);
/* Stamp the staging generation after set_chunk / GETCHUNKS adopt.
 * Replaces the delta list: a new base generation retires every delta
 * that was patched onto the previous one. The caller installs the
 * current list afterwards when this gen still has deltas. */
int efs_export_set_chunk_gen(struct efs_export *ex, efs_ino_t ino,
                             uint32_t chunk_index, uint64_t generation);
/* W125: install (or, with segment_id zero, clear) the packed reference of
 * chunk zero's base. The reference must name this file and the entry's
 * current generation. */
int efs_export_set_chunk_packed(struct efs_export *, efs_ino_t, uint32_t, const struct efs_pack_ref *);
/* Replace the chunk's delta list. n == 0 clears it. Does not touch the
 * base generation or its fragment set. */
int efs_export_set_chunk_view(struct efs_export *ex, efs_ino_t ino,
                               uint32_t ci, const struct efs_fence_view *view);
/* W77: stamp the mapping's GETCHUNKS snapshot id (efs_chunk_entry.map_snap). */
/* K485: own_seq 0 keeps the row's. EFS_ERR_NOT_FOUND: no row. */
int efs_export_set_chunk_own(struct efs_export *ex, efs_ino_t ino, uint32_t ci, uint64_t own_seq, int pull_first);
int efs_export_set_chunk_snap(struct efs_export *ex, efs_ino_t ino,
                              uint32_t ci, uint64_t snap);
int efs_export_set_chunk_deltas(struct efs_export *ex, efs_ino_t ino,
                                uint32_t chunk_index,
                                const struct efs_chunk_delta *deltas,
                                uint32_t n, uint64_t newest_seq);
/* Append one delta. EFS_ERR_NOMEM when the chunk already holds
 * EFS_CHUNK_DELTA_MAX (the caller publishes a full image instead). */
int efs_export_add_chunk_delta(struct efs_export *ex, efs_ino_t ino,
                               uint32_t chunk_index,
                               const struct efs_chunk_delta *delta);

/* Get a chunk entry. Returns 0 if found. */
int efs_export_get_chunk(struct efs_export *ex, efs_ino_t ino, uint32_t chunk_index,
                         struct efs_chunk_entry *out);

/* Visit each lookupable child slot under parent (skips the dir itself,
 * ino==0 holes, and rows the name index cannot resolve). */
typedef int (*efs_child_cb)(struct efs_export *ex, uint64_t slot, void *arg);
int efs_export_foreach_child(struct efs_export *ex, efs_ino_t parent,
                             efs_child_cb cb, void *arg);
/* Return 1 if the directory has no children, 0 otherwise. */
int efs_export_dir_empty(struct efs_export *ex, efs_ino_t ino);

/* Live-row name (empty string if slot is unused). */
const char *efs_export_inode_name(const struct efs_export *ex, uint64_t slot);
/* Fill an RPC/stack efs_inode including name[256] from a live slot. */
void efs_export_inode_to_rpc(const struct efs_export *ex, uint64_t slot,
                             struct efs_inode *out);
int efs_export_inode_slot(struct efs_export *ex, efs_ino_t ino, uint64_t *slot);
int efs_export_needs_chunk_grow(const struct efs_export *ex);
int efs_export_reserve_chunks(struct efs_export *ex, uint64_t extra);

#endif
