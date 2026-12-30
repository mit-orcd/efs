#ifndef EFS_META_APPLY_H
#define EFS_META_APPLY_H
#include "efs/packed_segment.h"
#include "efs/expiry.h"

#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/opid.h"
#include "efs/txn.h" /* stat resolves reduction intents through a coordinator */
#include "efs/fence_view.h"

/* Applied-state SM over the ordered KV (architecture.md §5 / §10 step 3).
 * CREATE file = one atomic batch {dentry, inode, alloc} on the dentry
 * shard (LOCAL: parent shard; SPLITTING/HASHED: hashed 64-lane shard).
 * LOOKUP is layout-aware (hashed-then-local during SPLITTING; I8).
 * A live dentry whose inode row cannot be resolved is I9 (EFS_ERR_IO).
 * Apply visibility: a batch is staged (only the apply thread sees it),
 * committed at efs_kv_lsm_apply_end (table scans see it), and a derived
 * counter's note is visible before that commit; see
 * docs/how-it-works/apply-visibility.md. */

#define EFS_META_LANES 64
/* Shared with admission accounting; changing apply capacity changes its charge. */
#define EFS_META_INO_BYTES   128
#define EFS_META_DENT_BYTES  20
#define EFS_META_ALLOC_BYTES 8
#define EFS_META_LANE_BYTES  96 /* + D25 sweep_target, sweep_next_ci, swept_epoch; K205 bar_gen */

/* History sidecars keep the established inode/lane encodings unchanged.
 * Authority 64 is the inode; 0..63 are its publication lanes. The FileID
 * generation is in the key, so inode reuse cannot inherit discarded bytes. */
#define EFS_META_FENCE_INODE 64u
#define EFS_META_FENCE_BYTES (24u + 24u * EFS_FENCE_HISTORY_MAX)
int efs_meta_get_fence_history(struct efs_kv *kv, efs_ino_t ino,
                               uint64_t generation, uint8_t authority,
                               struct efs_fence_history *out);
int efs_meta_pack_fence_history(const struct efs_fence_history *h,
                                uint8_t *out, uint32_t cap, uint32_t *len);
int efs_meta_unpack_fence_history(const uint8_t *value, uint32_t len,
                                  struct efs_fence_history *out);
/* Inode-authority writer snapshot, independent of chunk/lane existence.
 * Establish inode-group read authority before calling. This is not a lane
 * publication permit: the caller must separately validate/adopt that epoch on
 * its publication authority. The floor covers only the contiguous retained
 * history suffix; older writers must fail closed rather than revive bytes. */
struct efs_meta_writer_view {
    efs_ino_t ino;
    uint64_t generation;
    uint64_t authority_epoch;
    uint64_t oldest_complete_epoch;
    struct efs_fence_history history;
};
int efs_meta_get_writer_view_tx(struct efs_kv *kv, efs_ino_t ino,
                                uint64_t generation, efs_txn_coord_fn coord,
                                void *ctx, struct efs_meta_writer_view *out);

/* Validate the publication lane under the same collected inode authority.
 * An absent inactive lane inherits the inode epoch on first publication.
 * A present lagging lane fails BUSY; this read never mutates/adopts a stamp.
 * Caller establishes read authority on both groups before collecting. */
int efs_meta_get_writer_chunk_view_tx(struct efs_kv *kv, efs_ino_t ino,
                                      uint64_t generation, uint32_t ci,
                                      efs_txn_coord_fn coord, void *ctx,
                                      struct efs_meta_writer_view *out);

/* Lane-local admission requires an exact FileID and geometry. No inode or
 * coordinator read is permitted here: outstanding local EXCL intents are BUSY.
 * Missing authority is NOT_FOUND, requiring cold transactional bootstrap. */
#define EFS_META_LANE_AUTHORITY_BYTES 32u
int efs_meta_get_lane_writer_view(struct efs_kv *kv, efs_ino_t ino,
                                  uint64_t generation, uint32_t ci,
                                  uint32_t chunk_size,
                                  struct efs_meta_writer_view *out);
struct efs_meta_lane_bootstrap {
    struct efs_meta_writer_view view;
    uint64_t active_lanes, base_size, lane_epoch, lane_seq, mtime_gen;
    uint32_t chunk_size;
    uint8_t lane, lane_present;
};
#define EFS_META_LANE_BOOTSTRAP_BYTES (80u + EFS_META_FENCE_BYTES)
/* Cold capture needs inode and lane authority; chunk_size must come from
 * the configured export geometry, not an unvalidated application request.
 * Apply freezes inode/history
 * first, then atomically installs lane stamp/history/authority. Same-shard
 * participants resolve together through the existing transaction machinery. */
int efs_meta_capture_lane_bootstrap(struct efs_kv *kv, efs_ino_t ino,
                                    uint64_t generation, uint32_t ci,
                                    uint32_t chunk_size, efs_txn_coord_fn coord,
                                    void *ctx, struct efs_meta_lane_bootstrap *out);
int efs_meta_encode_lane_bootstrap(const struct efs_meta_lane_bootstrap *q,
                                   uint8_t authority, uint8_t *key, uint32_t *kl,
                                   uint8_t pay[EFS_META_LANE_BOOTSTRAP_BYTES]);
int efs_meta_apply_lane_bootstrap(struct efs_kv *kv, const struct efs_txid *t,
                                  const struct efs_txn_parts *parts,
                                  const uint8_t *key, uint32_t kl,
                                  const uint8_t *pay, uint32_t plen);

/* Regular-file mtime barrier. Capture under authoritative views of every
 * participant, then freeze the inode FIRST and each active lane with exact
 * image CAS. Missing active stamps are created with the current content epoch.
 * Ordinary publication/bootstrap honor these EXCL intents. The durable
 * decision and per-shard resolution use the existing recovery machinery. */
struct efs_meta_mtime_image {
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen, expected_len, new_len;
    uint8_t reduce; /* K218: the receipt: value[] is a REDUCE_OPID record, folded at RESOLVE; nothing is compared */
    uint8_t expected[EFS_OPID_VAL_MAX], value[EFS_OPID_VAL_MAX];
};
struct efs_meta_mtime_plan {
    struct efs_txn_parts parts;
    uint32_t count;
    struct efs_meta_mtime_image images[EFS_META_LANES + 1];
};
int efs_meta_capture_mtime(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                           uint32_t mask, uint64_t mtime, uint64_t atime,
                           efs_txn_coord_fn coord, void *ctx,
                           struct efs_meta_mtime_plan *out);
struct efs_meta_mtime_ops {
    int (*prepare)(void *, const struct efs_txid *, const struct efs_txn_parts *,
                   const struct efs_meta_mtime_image *);
    int (*decide)(void *, const struct efs_txid *, const struct efs_txn_parts *, int);
    int (*resolve)(void *, const struct efs_txid *, const struct efs_txn_parts *, int);
};
int efs_meta_execute_mtime(const struct efs_meta_mtime_plan *plan,
                           const struct efs_txid *t,
                           const struct efs_meta_mtime_ops *ops, void *ctx);
/* Session-owned variant (K5): checks the session on the inode shard and
 * prepares its local row with an exact unchanged image before the plan, so
 * a concurrent fence conflicts instead of letting the change commit. */
struct efs_opid;
int efs_meta_execute_mtime_owned(struct efs_kv *kv,
                                 const struct efs_meta_mtime_plan *plan,
                                 const struct efs_opid *id,
                                 const struct efs_txid *t,
                                 const struct efs_meta_mtime_ops *ops, void *ctx);
/* Strict receipt image shares the inode/lane COMMIT. No effect without room. */
int efs_meta_execute_mtime_identified(struct efs_kv *, const struct efs_meta_mtime_plan *,
                                     const struct efs_opid_req *, const struct efs_txid *,
                                     const struct efs_meta_mtime_ops *, void *);


/* Staged cross-authority APPEND planning. Capture requires authoritative
 * views of the inode and all active lanes. Exact images freeze the inode
 * first, then the cursor/result/reservation and lanes through the existing
 * durable transaction protocol. No reservation is computed again at apply.
 * count==0 is an exact durable replay: no transaction should be started.
 * This API does not activate the production APPEND endpoint by itself. */
struct efs_meta_append_image {
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen, expected_len, new_len;
    int op;
    uint8_t expected[EFS_OPID_VAL_MAX], value[EFS_OPID_VAL_MAX];
};
/* A captured plan's images: inode, cursor, receipt, reservation, then one per lane. */
enum { EFS_META_APPEND_FIXED_IMAGES = 4 };
struct efs_meta_append_plan {
    struct efs_txn_parts parts;
    uint32_t count;
    uint64_t offset;
    struct efs_meta_append_image images[EFS_META_LANES + EFS_META_APPEND_FIXED_IMAGES];
};
struct efs_meta_append_ops {
    int (*prepare)(void *, const struct efs_txid *, const struct efs_txn_parts *,
                   const struct efs_meta_append_image *);
    int (*decide)(void *, const struct efs_txid *, const struct efs_txn_parts *, int);
    int (*resolve)(void *, const struct efs_txid *, const struct efs_txn_parts *, int);
};
/* Offsets one completion transaction takes; it also bounds the captured images. */
#define EFS_META_APPEND_COMPLETE_MAX 8u
/* One completion entry, bounded allocation. Oversized backlog refuses before mutation. */
/* Leave two keys for the cursor and Raft applied marker inside the existing
 * 32,768-key atomic apply scope; do not increase that engine limit. */
#define EFS_META_APPEND_CATCHUP_MAX 32766u
/* 1: *session holds an OPEN reservation of ino. 0: it holds none. Negative: not established. */
int efs_meta_apply_append_owns(struct efs_kv *, efs_ino_t, const struct efs_opid *session);
/* Completes the OPEN reservations of *session (required) that end at or below published_size. */
int efs_meta_apply_append_catchup(struct efs_kv *, efs_ino_t, uint64_t generation,
    uint64_t content_epoch, uint64_t published_size, uint32_t limit, const struct efs_opid *session);
int efs_meta_apply_append_owned_top(struct efs_kv *kv, efs_ino_t ino, uint64_t generation,
    const struct efs_opid *session, uint64_t *offset);
/* *last: the offset the caller's previous call took (UINT64_MAX before the first); the same one again is BUSY. */
int efs_meta_give_back_append(struct efs_kv *kv, efs_ino_t ino, uint64_t generation, const struct efs_opid *close_id,
    uint64_t *last, const struct efs_txid *tx, const struct efs_meta_append_ops *ops, void *ctx, unsigned *wait);
int efs_meta_retire_append_barriers(struct efs_kv *, efs_ino_t,
    const struct efs_opid *session, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx);
int efs_meta_capture_append(struct efs_kv *kv, efs_ino_t ino, uint64_t len,
                             const struct efs_opid_req *q,
                             efs_txn_coord_fn coord, void *ctx,
                             struct efs_meta_append_plan *out);
int efs_meta_execute_append(const struct efs_meta_append_plan *plan,
                             const struct efs_txid *t,
                             const struct efs_meta_append_ops *ops, void *ctx);

/* Registered-session reservation: PREPARE the durable local session key
 * before inode effects, with the SAME transaction/participant set. */
int efs_meta_execute_append_owned(struct efs_kv *, const struct efs_meta_append_plan *,
    const struct efs_opid_req *, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx);

/* Bounded single-participant exact-image reservation. Caller serializes
 * participant apply; storage/conflict failure changes no rows. */
#define EFS_META_APPEND_ATOMIC_MAX (45u+(EFS_META_LANES+4u)*(9u+EFS_KV_KEY_MAX+2u*EFS_OPID_VAL_MAX))
int efs_meta_append_atomic_encode(const struct efs_meta_append_plan *,
    const struct efs_opid_req *,uint8_t *,uint32_t,uint32_t *);
int efs_meta_append_atomic_decode(const uint8_t *,uint32_t,
    struct efs_meta_append_plan *,struct efs_opid_req *);
int efs_meta_apply_append_atomic(struct efs_kv *,const struct efs_meta_append_plan *,
    const struct efs_opid_req *);

/* Capture the existing completion state machine without writing the KV,
 * then commit its exact images across all affected lane authorities. Caller
 * supplies fresh authoritative views and the normal transaction transport. */
int efs_meta_finish_append(struct efs_kv *kv, efs_ino_t ino, uint64_t offset,
                            int outcome, const struct efs_txid *t,
                            const struct efs_meta_append_ops *ops, void *ctx);

/* REPORT completion: freeze the reporting mount's established local session
 * row before any inode/cursor/lane images, in the same transaction. */
int efs_meta_finish_append_owned(struct efs_kv *, efs_ino_t, uint64_t offset,
    int outcome, const struct efs_opid *, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx);
int efs_meta_finish_append_batch(struct efs_kv *, efs_ino_t,
    const uint64_t *offsets, uint32_t count, int outcome, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx);
int efs_meta_finish_append_batch_owned(struct efs_kv *, efs_ino_t,
    const uint64_t *offsets, uint32_t count, int outcome, const struct efs_opid *,
    const struct efs_txid *, const struct efs_meta_append_ops *, void *ctx);

/* Single-shard completion only. Eligibility collects every EOF dependency;
 * serialized apply rechecks the domain, session floor, generation and guards.
 * Cross-shard changes return BUSY with no effect and use normal transactions. */
int efs_meta_append_completion_atomic_eligible(struct efs_kv *, efs_ino_t, uint64_t);
int efs_meta_apply_append_complete_atomic(struct efs_kv *, efs_ino_t, uint64_t generation,
    uint64_t offset, const struct efs_opid *, uint64_t content_epoch, const uint8_t reservation[48]);

/* Internal recording adapter: reads only, emits bounded replacement images
 * to a collector. Materialized KV mutation requires coordinated PREPARE. */
int efs_meta_collect_append_completion(struct efs_kv *kv, efs_ino_t ino,
                                        uint64_t offset, int outcome,
                                        int (*emit)(void *, const struct efs_kv_item *, uint32_t),
                                        void *ctx);
/* K191: as a hole completion (outcome ABORTED_HOLE or FENCED_HOLE), but an unpublished tail reservation is
 * released instead (*released 1, or 2 while a lower reservation stays OPEN). Only for an owner that can never publish
 * into it: an abandoned identity or a revoked session. `stored` is the KV behind a recording reader: its staged
 * publications are scanned, never recorded. While a lower reservation stays OPEN, a pin that claims past the start
 * keeps the range too (K211). A caller that commits a release must check efs_meta_pub_staged_past, and for 2
 * efs_meta_pub_claimed_past, again after its PREPAREs. */
/* wait_stage (the K625 give-back): a staged publication or a pin past the offset is EFS_ERR_BUSY, not a hole. */
int efs_meta_collect_append_discard(struct efs_kv *, struct efs_kv *stored, efs_ino_t, uint64_t offset, int outcome,
    int wait_stage, int (*emit)(void *,const struct efs_kv_item *,uint32_t),void *ctx,int *released);
int efs_meta_collect_append_barrier_retirement(struct efs_kv *, efs_ino_t,
    int (*emit)(void *,const struct efs_kv_item *,uint32_t),void *ctx);

/* Closed bursts retain DONE records until bounded cleanup. Pending returns
 * 0/1 or an error. Prune never removes records while an OPEN cursor exists. */
int efs_meta_append_prune_pending(struct efs_kv *kv, efs_ino_t ino);
/* New-burst admission may retain fewer than eight completed rows below the
 * inode base_size floor; shrink/reset ranges still demand cleanup. */
int efs_meta_append_prune_due(struct efs_kv *kv, efs_ino_t ino);
/* One bounded cleanup page, one shard and one atomic WAL batch. */
int efs_meta_apply_append_prune_atomic(struct efs_kv *, efs_ino_t,
    uint64_t generation, uint64_t content_epoch);
int efs_meta_prune_append(struct efs_kv *kv, efs_ino_t ino,
                           const struct efs_txid *t,
                           const struct efs_meta_append_ops *ops, void *ctx,
                           unsigned *removed);

/* Staged last-close successor. The exact 36-byte close identity is frozen
 * before any append image; live leases are rechecked after that PREPARE.
 * Deferred lease OPEN must honor that obligation's exclusive owner. Neither
 * helper removes the obligation or performs the legacy full-file drain. */
int efs_meta_finish_append_close(struct efs_kv *kv, efs_ino_t ino, uint64_t offset,
    const uint8_t identity[36], const struct efs_txid *t,
    const struct efs_meta_append_ops *ops, void *ctx);
int efs_meta_prune_append_close(struct efs_kv *kv, efs_ino_t ino,
    const uint8_t identity[36], const struct efs_txid *t,
    const struct efs_meta_append_ops *ops, void *ctx, unsigned *removed);

/* Atomic single-authority fence, for the future serialized TRUNCATE path.
 * Caller owns Raft apply serialization and cross-authority coordination.
 * This does not replace the current public truncate command by itself. */
int efs_meta_apply_content_fence(struct efs_kv *kv, efs_ino_t ino,
                                 uint64_t generation, uint8_t authority,
                                 uint64_t expected_epoch, uint64_t epoch,
                                 uint64_t size, uint64_t now);

/* Prepare one authority's logical shrink as an atomic stamp/history
 * EXCL pair. expected_active_lanes guards the inode's captured participant
 * set and expected_base_size guards shrink/extend classification; expected_seq
 * guards a lane against ordinary publication. Inode ignores expected_seq;
 * lanes ignore expected_active_lanes and expected_base_size. Full history is BUSY
 * before any intent is installed. Coordinate/decide/resolve through txn.h;
 * establish participant authority first and serialize on its apply log.
 * Committed-decision retries belong to the coordinator, not a fresh PREPARE. */
int efs_meta_prepare_content_fence(struct efs_kv *kv, const struct efs_txid *t,
                                   const struct efs_txn_parts *parts,
                                   efs_ino_t ino, uint64_t generation,
                                   uint8_t authority, uint64_t expected_epoch,
                                   uint64_t expected_seq,
                                   uint64_t expected_active_lanes,
                                   uint64_t expected_base_size,
                                   uint64_t epoch, uint64_t size, uint64_t now);

#define EFS_META_FENCE_PREPARE_BYTES 65u
struct efs_meta_fence_prepare {
    efs_ino_t ino;
    uint64_t generation;
    uint8_t authority;
    uint64_t expected_epoch;
    uint64_t expected_seq;
    uint64_t expected_active_lanes;
    uint64_t expected_base_size;
    uint64_t size;
    uint64_t now;
};
/* PREPARE subtype, shared by server/simulator; epoch is expected_epoch+1.
 * Encodes the authority's stamp key plus a fixed big-endian payload. */
int efs_meta_encode_fence_prepare(const struct efs_meta_fence_prepare *request,
                                  uint8_t *key, uint32_t *klen,
                                  uint8_t payload[EFS_META_FENCE_PREPARE_BYTES]);
int efs_meta_apply_fence_prepare(struct efs_kv *kv, const struct efs_txid *t,
                                 const struct efs_txn_parts *parts,
                                 const uint8_t *key, uint32_t klen,
                                 const uint8_t *payload, uint32_t plen);

#define EFS_META_PROFILE_K2F1 1u
/* 3 is a packed small file (W125): chunk zero's row carries the segment's
 * fragment placement and checksums plus a persisted packed reference. Only
 * the background packer's switch creates such rows. */
#define EFS_META_PROFILE_PACK 3u
/* 2 is reserved: such rows are refused, never read as a plain base. */
#define EFS_META_PROFILE_RESERVED 2u

#define EFS_META_LAYOUT_LOCAL     0
#define EFS_META_LAYOUT_SPLITTING 1
#define EFS_META_LAYOUT_HASHED    2
#define EFS_META_DENT_TOMBSTONE   0xFFFFFFFFu

/* Times are nanoseconds since the epoch. The `base_*` naming is load-bearing:
 * for a file being written, the authoritative mtime/ctime is the MAX of these
 * and the active lanes' stamps (§7.3), because routing every writer's
 * timestamp to the inode row would rebuild the per-file serialization point
 * the lanes exist to remove. base_size is the same idea, and is also what
 * survives a truncate once the lanes are epoch-fenced.
 *
 * mtime_gen guards only mtime, and only `utimens` bumps it — that is the one
 * operation that can move a timestamp BACKWARDS, so it is the only one that
 * needs to invalidate older lane stamps. Every other time source is a
 * monotone "now" where plain MAX is already correct, and guarding ctime would
 * create the backwards ctime it was meant to prevent. */
struct efs_meta_row {
    efs_ino_t ino;
    uint64_t generation;
    uint32_t mode;
    uint32_t nlink;
    efs_ino_t parent;
    uint64_t base_size;
    uint64_t active_lanes;
    uint64_t content_epoch;
    uint8_t layout;
    uint32_t nents; /* LOCAL immediate children; frozen after spread */
    uint64_t layout_epoch;
    uint64_t used_shards;
    uint32_t uid;
    uint32_t gid;
    uint64_t base_mtime;
    uint64_t base_atime;
    uint64_t base_ctime;
    uint64_t mtime_gen;
    uint64_t parent_version;
};

struct efs_meta_dentry {
    efs_ino_t ino;
    uint64_t generation;
    uint32_t type;
};

/* Leader-stamped inputs to a mutation.
 *
 * Apply must be a pure function of the Raft entry, so a timestamp or an
 * identity has to arrive IN the entry rather than be read at apply time: if
 * apply called clock_gettime() or looked at the process credentials, two
 * replicas applying the same committed entry would compute different state
 * and the KV replicas would silently diverge. The leader reads the clock
 * once, puts it in the entry, and every replica applies that same value.
 *
 * `now` is nanoseconds since the epoch. Implicit time updates MAX-clamp
 * against the stored value, because CLOCK_REALTIME can step backwards and a
 * file's mtime must not. */
struct efs_meta_attrs {
    uint32_t uid;
    uint32_t gid;
    uint64_t now;
};

struct efs_meta_chunk {
    uint64_t generation;
    uint32_t coding_profile_id;
    uint64_t content_epoch;
    /* D25 sweep clip: 0 = the base shows its whole chunk; otherwise it
     * shows only [0, base_clip). Only ever lowered; a new base resets it. */
    uint32_t base_clip;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    struct efs_pack_ref packed; /* profile PACK only; canonical persisted extension */
    /* K122: the lane's `seq` when this image was published (0: no image has
     * published a stamp), and the PUT identity that published it (all zero
     * when the image has no ticket or the server rebuilt it). A ticketed
     * record whose ticket was admitted before that stamp is a late copy. */
    uint64_t image_stamp;
    struct efs_opid image_owner;
    /* The publishing ticket's snapshot order (the client's per-chunk order of the bytes; 0 = unordered). */
    uint64_t image_order;
};

/* CAS publication: expected_gen 0 means the slot is empty. candidate_gen
 * is a unique identity, never G+1. Chunk CAS and lane MAX are one batch.
 *
 * `now` is the leader-stamped time the lane's mtime/ctime marks take, for
 * the same determinism reason struct efs_meta_attrs exists. */
struct efs_publication_locator {
    uint32_t group;
    uint64_t index, term;
};

struct efs_meta_pub {
    efs_ino_t ino;
    uint32_t chunk_index;
    uint64_t new_size;
    uint64_t now;
    uint64_t expected_gen;
    uint64_t candidate_gen;
    uint64_t delegation_grant;
    uint64_t content_epoch;
    uint32_t coding_profile_id;
    struct efs_meta_chunk ch;
    /* Lane-local mode: the entry is applied on the LANE's group, whose KV
     * does not hold the inode row (the row lives on the inode group). The
     * proposing host read the row under ReadIndex on the inode group and
     * carries the FileID fields here; the apply skips the inode row
     * entirely (no active_lanes/base_size touch — those are the inode
     * group's keys) and takes the truncate fence from the lane's own
     * fenced_epoch. inode_gen must be the row's generation (0 is INVAL);
     * mtime_gen is the row's mtime_gen for the lane mtime guard. */
    uint64_t inode_gen;
    uint64_t mtime_gen;
    uint8_t lane_local;
    uint8_t fresh_object; /* a new PUT, even when checksums match an older object */
    struct efs_publication_locator receipt_locator; /* assigned by replicated apply, excluded from intent digest */
    struct efs_opid publication_id; /* mount/session + unique snapshot sequence */
    struct efs_opid put_id; /* immutable PUT identity, separate from CAS retries */
    uint32_t put_member_mask; /* all configured members, not just EC placement */
    uint32_t put_fragment_len; /* ticket manifest: actual fragment payload length */
    uint8_t ticketed; /* require ticket and publish ownership atomically (K13) */
    /* W154: fragments of this object that were not durably acknowledged
     * (bit i = fragment i; at most one). Nonzero writes a degraded mark in
     * the same batch. Excluded from the intent digest: it describes the
     * object's state at PUT, not the publication intent. */
    uint8_t missing_mask;
    uint8_t durable_result; /* atomically record exact immutable publication result */
    /* A full image the writer sent EFS_CHUNK_BASE_UNCOND (aligned, last
     * writer wins): it contains none of the old bytes, so the apply replaces
     * whatever base and span list are committed. expected_gen and the delta
     * list are what the REPORT host read; a change between that read and
     * the apply (a D25 truncate sweep zeroing the row) is no conflict. A
     * CAS mode like expected_gen: not part of the intent digest (the
     * client computes the ticket body digest byte-identically), and the
     * durable publication path never carries it (it refuses UNCOND). */
    uint8_t unconditional;
    /* delta_len > 0 appends an immutable span instead of CAS-replacing
     * the chunk image. expected_gen is still the base image's generation
     * (0 if the chunk has no base object yet). A full CAS (delta_len == 0)
     * commits only when the live delta list is exactly (delta_base_n,
     * delta_base_seq) — the list the writer's merged image includes. */
    uint32_t delta_off;
    uint32_t delta_len;
    uint32_t delta_base_n;
    uint64_t delta_base_seq;
};

/* One delta stored in the chunk value's trailer. `seq` is the lane
 * sequence assigned at apply, so the list order is the Raft order. */
struct efs_meta_delta {
    uint32_t off;
    uint32_t len;
    uint64_t generation;
    uint64_t content_epoch;
    uint64_t seq;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
};

struct efs_meta_chunk_view {
    struct efs_meta_chunk base;
    struct efs_meta_delta deltas[EFS_FENCE_PART_MAX - 1];
    uint32_t ndelta;
    uint64_t delta_seq;
    uint64_t fence_epoch; /* exact lane stamp required by sweep/publication CAS */
    struct efs_fence_view bytes; /* captured masks, independent of history lifetime */
};
/* Caller establishes authority on the lane's Raft group first. This bounded
 * double collect rejects a row/history/stamp mixture from different applies.
 * It does not pin fragments; an object lost to GC requires fresh-view retry. */
int efs_meta_get_chunk_view(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            uint32_t chunk_index, uint32_t chunk_size,
                            struct efs_meta_chunk_view *out);
/* D25: capture the inode's content epoch and fence history coherently (the
 * read authority), then build chunk views against it. The lane stamp is
 * never the read authority. View: BUSY if a part is newer than `epoch`. */
int efs_meta_get_inode_authority_tx(struct efs_kv *kv, efs_ino_t ino,
                                    efs_txn_coord_fn coord, void *ctx,
                                    struct efs_meta_row *row,
                                    struct efs_fence_history *history);
int efs_meta_get_chunk_view_auth(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                 uint32_t ci, uint32_t cs, uint64_t epoch,
                                 const struct efs_fence_history *history,
                                 struct efs_meta_chunk_view *out);
/* D25 truncate sweep (protocol §4). TRUNC_SWEEP on the lane's group:
 * adopt `target`, examine at most 256 rows from the lane's cursor, delete
 * dead rows (GC records / packed ledger), clip partly visible ones, and set
 * swept_epoch when the lane end is reached. SWEEP_DONE and RETIRE run on
 * the inode's group. Obsolete or foreign commands are OK with no change. */
int efs_meta_apply_trunc_sweep(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                               uint8_t lane, uint64_t target, uint32_t cs,
                               const struct efs_fence_history *snap);
int efs_meta_apply_sweep_done(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                              uint64_t lanes, uint64_t target);
int efs_meta_apply_retire(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                          uint64_t target);
/* Sweep state of a lane stamp: swept_epoch; NOT_FOUND without a stamp. */
int efs_meta_get_lane_swept(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            uint8_t lane, uint64_t *swept_epoch);
/* The newest target a sweep command reached this lane with (swept_epoch trails it until the lane end); a command
 * for an older target changes nothing. NOT_FOUND without a stamp. */
int efs_meta_get_lane_sweep_target(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                   uint8_t lane, uint64_t *sweep_target);
/* The first chunk index the lane's current sweep has not examined. */
int efs_meta_get_lane_sweep_next(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                 uint8_t lane, uint64_t *next_ci);
/* A size ino's file already has, at least: the row's base_size and the EOF claims of the active lanes among `lanes`
 * that are at the row's content epoch, with the row's generation and epoch. Plain reads, row first: no collect, so it
 * never answers BUSY and may be below stat()'s size; it holds while the row stays at that epoch. */
int efs_meta_apply_size_floor(struct efs_kv *kv, efs_ino_t ino, uint64_t lanes,
                              uint64_t *generation, uint64_t *epoch, uint64_t *size);
/* The same from a row the caller already read: its base_size and the lanes at its content epoch. An older row of the
 * same epoch can only give a smaller size. */
int efs_meta_apply_row_floor(struct efs_kv *kv, efs_ino_t ino, const struct efs_meta_row *row,
                             uint64_t lanes, uint64_t *size);
/* The lane stamp's adopted epoch; NOT_FOUND when the lane has no stamp. */
int efs_meta_get_lane_epoch(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            uint8_t lane, uint64_t *epoch);
/* D25 BOOTSTRAP: create a cross-group lane stamp at `epoch`, or adopt it. */
int efs_meta_apply_bootstrap_lane(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                  uint8_t lane, uint64_t epoch);
/* Handler variant: committed EXCL stamp/history replacements are visible
 * before RESOLVE. Undecided decisions are validated across the whole collect.
 * NULL coordinator retains the plain apply-side behavior. */
int efs_meta_get_chunk_view_tx(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                               uint32_t chunk_index, uint32_t chunk_size,
                               efs_txn_coord_fn coord, void *ctx,
                               struct efs_meta_chunk_view *out);
/* Single-row bounded sweep CAS. replacement is a fully materialized/PUT
 * image from source; NULL requests DEL and is legal only if all parts are
 * fenced out. Exact row identities/masks and lane epoch are revalidated.
 * No fragment I/O occurs in apply. Caller serializes on the lane's log. */
int efs_meta_apply_sweep_chunk(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                               uint32_t chunk_index,
                               const struct efs_meta_chunk_view *source,
                               const struct efs_meta_chunk *replacement);

/* Creates the root inode if absent. `now` is the leader-stamped time it is
 * born with, for the same reason every other mutation takes one.
 * `init` is mkfs with salt 0. Salt is the per-export value MKDIR scatter
 * hashes with (architecture.md §7.4). */
int efs_meta_apply_init(struct efs_kv *kv, uint64_t now);
int efs_meta_apply_mkfs(struct efs_kv *kv, uint64_t now, uint64_t salt, uint32_t uid, uint32_t gid);
/* Salt read tries the ROOT-shard record first, then the even group's
 * anchor-shard record (EFS_MD_CMD_SALT) — a node hosting only the even
 * group never applied MKFS. EFS_ERR_NOT_FOUND when neither anchor carries
 * a record (never silently 0: placement is derived from this value). */
int efs_meta_apply_export_salt(struct efs_kv *kv, uint64_t *out);
int efs_meta_apply_salt_record(struct efs_kv *kv, uint32_t anchor,
                               uint64_t salt);
/* W153/K33: the committed membership record (efs/membership.h encoding,
 * validated by the caller) on a group's anchor shard, by mode:
 *   KEEP_FIRST  MKFS: install when absent; a later one is a no-op (W37).
 *   EXTEND_ONE  MEMBERS on group 0, the authority: install a record that
 *               extends the stored one by exactly one member; absent is
 *               EFS_ERR_UNFORMED.
 *   EXTEND_ANY  SALT on group 2, a copy: install when absent or a later
 *               revision of the stored one.
 * For the EXTEND modes a record the stored one already extends (the same or
 * an earlier revision) is EFS_OK and writes nothing; anything else
 * (another cluster, divergent members) is EFS_ERR_FENCED, nothing written.
 * Get: EFS_ERR_NOT_FOUND when absent. */
#define EFS_MEMBERSHIP_KEEP_FIRST 0
#define EFS_MEMBERSHIP_EXTEND_ONE 1
#define EFS_MEMBERSHIP_EXTEND_ANY 2
int efs_meta_apply_membership_record(struct efs_kv *kv, uint32_t anchor,
                                     const uint8_t *rec, uint32_t len, int mode);
int efs_meta_membership_get(struct efs_kv *kv, uint32_t anchor, uint8_t *out,
                            uint32_t cap, uint32_t *len);
int efs_meta_apply_get_inode(struct efs_kv *kv, efs_ino_t ino,
                             struct efs_meta_row *out);
/* K161: the row an apply or a directory-facing read uses. As the plain read, but an absent row that is an
 * exclusive intent (a directory whose cross-group MKDIR is not resolved yet) is BUSY, never NOT_FOUND. */
int efs_meta_apply_get_parent_row(struct efs_kv *kv, efs_ino_t ino,
                                  struct efs_meta_row *out);
/* Handler-side row read: a committed EXCL replacement is served even when
 * the old row exists (visibility at the decision, I17).
 * NULL coord = plain read. Never from the apply. */
int efs_meta_apply_get_inode_tx(struct efs_kv *kv, efs_ino_t ino,
                                efs_txn_coord_fn coord, void *ctx,
                                struct efs_meta_row *out);
/* Handler-side source snapshot for rename/unlink/rmdir. PREPARE must compare
 * each captured value (including absence), not only txn version sidecars. */
struct efs_meta_dentry_drop {
    uint32_t psh, hsh;
    uint8_t k_loc[EFS_KV_KEY_MAX];
    uint8_t k_hash[EFS_KV_KEY_MAX];
    uint8_t v_tomb[EFS_META_DENT_BYTES];
    uint32_t kl, kh;
    uint8_t loc_value[EFS_META_DENT_BYTES], hash_value[EFS_META_DENT_BYTES];
    uint32_t loc_len, hash_len;
    int del_loc, put_tomb, del_hash;
};

int efs_meta_capture_dentry_drop(struct efs_kv *kv,
                                  const struct efs_meta_row *parent_row,
                                  efs_ino_t parent, const char *name,
                                  const struct efs_meta_dentry *expected,
                                  struct efs_meta_dentry_drop *out);

/* The row an apply found missing or wrong when it answered EFS_ERR_IO from the rows themselves; 0: not named. */
extern __thread efs_ino_t efs_meta_apply_rows_ino;

int efs_meta_apply_lookup(struct efs_kv *kv, efs_ino_t parent, const char *name,
                          struct efs_meta_dentry *out);
/* Handler-side lookup: a COMMITted EXCL intent is the dentry. NULL coord
 * = plain lookup. Never from the apply. */
int efs_meta_apply_lookup_tx(struct efs_kv *kv, efs_ino_t parent,
                             const char *name, efs_txn_coord_fn coord,
                             void *ctx, struct efs_meta_dentry *out);
/* Batched handler lookup with an already transaction-aware parent row. The
 * caller MUST recheck generation, layout and layout_epoch before delivering
 * the batch, refusing it if any changed. Dentry reads still resolve committed
 * intents and respect split tombstones. Not a cross-request row cache. */
int efs_meta_apply_lookup_row_tx(struct efs_kv *kv,
                                 const struct efs_meta_row *parent_row,
                                 const char *name, efs_txn_coord_fn coord,
                                 void *ctx, struct efs_meta_dentry *out);
/* LOOKUP + inode fetch. Dentry miss = NOT_FOUND; inode miss = I9 (IO). */
int efs_meta_apply_resolve(struct efs_kv *kv, efs_ino_t parent, const char *name,
                           struct efs_meta_dentry *dent, struct efs_meta_row *row);
int efs_meta_apply_resolve_tx(struct efs_kv *kv, efs_ino_t parent,
                              const char *name, efs_txn_coord_fn coord,
                              void *ctx, struct efs_meta_dentry *dent,
                              struct efs_meta_row *row);

/* The same reads, also giving the stored row's EFS_META_INO_BYTES: a PREPARE that DELs the row compares exactly what
 * the decision was taken on (K681, K682). image may be NULL. */
int efs_meta_apply_get_inode_image(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *out, uint8_t *image);
int efs_meta_apply_resolve_tx_image(struct efs_kv *kv, efs_ino_t parent, const char *name, efs_txn_coord_fn coord,
                                    void *ctx, struct efs_meta_dentry *dent, struct efs_meta_row *row, uint8_t *image);

/* One hop of a LOOKUP_PATH walk: the inode the component resolved to, with
 * the fields the caller needs for the ancestor exec check. Size/mtime are
 * NOT here — those are a GETATTR. */
struct efs_meta_path_hop {
    efs_ino_t ino;
    uint64_t generation;
    uint32_t mode;
    uint32_t uid;
    uint32_t gid;
};

/* Same bound as the wire RPC: a path deeper than this is ceil(depth/64)
 * calls, each resuming from the previous terminal. */
#define EFS_META_PATH_MAX 64

/* Batched ancestor resolution. `path` is slash-separated and relative to
 * `start` (0 = root); a leading slash is ignored, empty components from
 * repeated slashes are skipped. At most `cap` components are resolved in
 * this call (cap is also bounded by EFS_META_PATH_MAX). hops[0..n-2] are
 * the intermediate directories; hops[n-1] is this batch's terminal. An
 * empty path returns `start` alone.
 *
 * This is a read: it does not check search permission (credentials are not
 * in the KV) and it is not a snapshot — a concurrent unlink may make a
 * later hop fail. Intermediate not-a-directory is INVAL. A live dentry
 * whose inode row cannot be resolved is I9 (IO), never a silent miss. */
int efs_meta_apply_lookup_path(struct efs_kv *kv, efs_ino_t start,
                               const char *path, struct efs_meta_path_hop *hops,
                               uint32_t cap, uint32_t *n);
/* Staged one-group CREATE: materialize effective fixed policy and index in
 * the namespace batch. Ordinary CREATE wrappers remain expiry-disabled. */
/* verdict: EFS_ERR_EXIST or EFS_ERR_STALE; a recorded receipt wins. */
int efs_meta_apply_create_refusal(struct efs_kv *,uint32_t shard,const struct efs_opid_req *,int verdict);
int efs_meta_apply_create_expiring(struct efs_kv *,const struct efs_meta_attrs *,
                                     efs_ino_t parent,uint32_t mode,
                                     const char *name,efs_ino_t *out);
/* Staged atomic symlink API. Production proposal/RPC/FUSE integration is
 * still required; target is never a separately published body. */
#define EFS_META_SYMLINK_MAX 4095u
struct efs_meta_create_parent;
int efs_meta_apply_create_symlink(struct efs_kv *, const struct efs_meta_attrs *,
    efs_ino_t parent, const char *name, const uint8_t *target, uint32_t target_len,
    const struct efs_opid_req *, efs_ino_t ino, int layout,
    const struct efs_meta_create_parent *, efs_ino_t *out);
/* Coordinator authority is required for committed, unresolved CREATE intents.
 * A missing/corrupt target or unavailable authority never becomes an empty link. */
int efs_meta_apply_readlink_tx(struct efs_kv *, efs_ino_t ino,
    efs_txn_coord_fn, void *ctx, uint8_t *target, uint32_t *length);
int efs_meta_apply_readlink(struct efs_kv *, efs_ino_t ino,
                            uint8_t *target, uint32_t *length);

int efs_meta_apply_create_file(struct efs_kv *kv, const struct efs_meta_attrs *at,
                               efs_ino_t parent, uint32_t mode,
                               const char *name, efs_ino_t *out);
int efs_meta_apply_create_file_op(struct efs_kv *kv, const struct efs_opid *op,
                                  const struct efs_meta_attrs *at,
                                  efs_ino_t parent, uint32_t mode, const char *name,
                                  efs_ino_t *out);
/* Raft apply of a committed CREATE. Always persist the child: a dual-host
 * LSM can see the parent row from another group, and a follower can miss
 * the parent row, but the log already decided the name. */
int efs_meta_apply_create_file_log(struct efs_kv *kv, const struct efs_meta_attrs *at,
                                   efs_ino_t parent, uint32_t mode,
                                   const char *name, efs_ino_t *out);
/* Same, but the leader already chose `ino` and the parent's layout. A
 * follower that cannot see the parent row must write those keys — guessing
 * HASHED vs LOCAL from a missing parent is how dual-host and g2-only
 * replicas diverged and APPEND then saw NOT_FOUND on one voter. */
int efs_meta_apply_create_file_log_at(struct efs_kv *kv, const struct efs_meta_attrs *at,
                                      efs_ino_t parent, uint32_t mode,
                                      const char *name, efs_ino_t ino,
                                      uint8_t layout, efs_ino_t *out);
/* Log apply with an op-id (I16): a replay of q returns the recorded
 * verdict and ino without touching the namespace; a first apply records
 * (OK, ino) in the window on the dentry shard in the same batch. ino 0 =
 * allocate here (layout ignored). q NULL or zero identity = unprotected. */
int efs_meta_apply_create_file_log_op(struct efs_kv *kv,
                                      const struct efs_meta_attrs *at,
                                      efs_ino_t parent, uint32_t mode,
                                      const char *name, efs_ino_t ino,
                                      int layout, const struct efs_opid_req *q,
                                      efs_ino_t *out);
/* Immutable parent input carried in a cross-group HASHED CREATE entry.
 * The applying group reads only its own dentry/lane/child/receipt keys. */
struct efs_meta_create_parent {
    uint64_t generation, mtime_gen;
    uint8_t group;
};
int efs_meta_apply_create_file_captured(struct efs_kv *,
                                      const struct efs_meta_attrs *,
                                      efs_ino_t parent, uint32_t mode,
                                      const char *name, efs_ino_t ino,
                                      const struct efs_meta_create_parent *,
                                      const struct efs_opid_req *,
                                      const uint8_t *uuid, uint32_t epoch,
                                      int pending, efs_ino_t *out);
/* Optional initial lease is part of the same atomic CREATE/op-id batch. */
int efs_meta_apply_create_file_log_lease(struct efs_kv *kv,
                                         const struct efs_meta_attrs *at,
                                         efs_ino_t parent, uint32_t mode,
                                         const char *name, efs_ino_t ino,
                                         int layout, const struct efs_opid_req *q,
                                         const uint8_t *uuid, uint32_t epoch,
                                         efs_ino_t *out);
/* Staged pending-CREATE variant. q identifies this exact lease session and
 * its sequence is the pending token. Serialized apply checks local admission
 * before replay/negative verdicts; caller must obtain authoritative global
 * ACTIVE/REGISTER admission. Cross-group intents also need the transaction
 * owner barrier. Not activated by production RPCs. */
int efs_meta_apply_create_file_log_pending(struct efs_kv *kv,
                                         const struct efs_meta_attrs *at,
                                         efs_ino_t parent, uint32_t mode,
                                         const char *name, efs_ino_t ino,
                                         int layout, const struct efs_opid_req *q,
                                         const uint8_t *uuid, uint32_t epoch,
                                         efs_ino_t *out);
int efs_meta_apply_mkdir_log_op(struct efs_kv *kv, const struct efs_meta_attrs *at,
                                efs_ino_t parent, uint32_t mode, const char *name,
                                efs_ino_t ino, int layout,
                                const struct efs_opid_req *q, efs_ino_t *out);
/* UNLINK / RMDIR with an op-id: replay answers the recorded OK (reply
 * ino = the removed inode; extra = nlink after, unlink only). */
/* Single-group policy/renewal applies. The root and file policy must be on
 * this participant's group; cross-group callers need guarded transactions. */
int efs_meta_apply_expiry_policy(struct efs_kv *, efs_ino_t root,
                                 uint64_t gen, uint32_t caller_uid,
                                 uint64_t expected,
                                 const struct efs_expiry_policy *);
int efs_meta_apply_expiry_renew(struct efs_kv *, efs_ino_t ino,
                                uint64_t gen, uint32_t caller_uid,
                                uint64_t expected, uint64_t committed_now,
                                uint64_t deadline);
/* Conditional one-group expiry apply; caller supplies a committed leader
 * clock decision. This never reads a replica wall clock or deletes fragments. */
int efs_meta_apply_expire(struct efs_kv *, efs_ino_t parent, const char *name,
                          uint64_t committed_now, const struct efs_expiry_due *);
/* K136: 1 when the single-entry UNLINK/RMDIR of `name` is one this group's log
 * orders: the parent's row is in `group` and, by the parent's layout NOW, so is
 * the name's dentry key. 0 after the directory left LOCAL (the name moved to a
 * hashed key of the other group): the apply answers BUSY and the caller retries
 * on the transaction path. Reads only the parent row. */
int efs_meta_apply_name_in_group(struct efs_kv *kv, efs_ino_t parent, const char *name, uint8_t group);
int efs_meta_apply_unlink_op(struct efs_kv *kv, efs_ino_t parent, const char *name,
                             uint64_t now, const struct efs_opid_req *q);
struct efs_meta_pin_guard;
/* K121 stage 4: UNLINK of a one-link regular file whose caller may give up on it. The
 * single entry in the group that holds the dentry, the parent and the inode row compares
 * the captured inode row bytes and own-group lane seqs (efs_meta_pin_compare) after the
 * opid replay probe and before any effect; with g->has_txn it writes the COMMIT decision
 * row for g->txid in the same KV batch as the unlink. A mismatch writes nothing (but the
 * ABORT decision when has_txn) and answers STALE. The dentry's inode must lie in the
 * dentry's group (INVAL otherwise: this apply never reads another group). */
int efs_meta_apply_unlink_guarded(struct efs_kv *kv, efs_ino_t parent, const char *name,
                                  uint64_t now, const struct efs_opid_req *q,
                                  efs_ino_t ino, const struct efs_meta_pin_guard *g);
/* The decision of an unlink transaction whose victim was pinned: DECIDE(COMMIT) for g->txid
 * on coordinator shard = the inode's shard, after efs_meta_pin_compare on the inode group's
 * own state. A mismatch decides ABORT and answers STALE; a transaction already decided answers
 * as efs_txn_decide_parts does (COMMIT: OK, ABORT: PROTO). Reads only the inode row, the
 * own-group lanes the guard names and the decision row, all in the inode's group. */
int efs_meta_apply_decide_guarded(struct efs_kv *kv, efs_ino_t ino,
                                  const struct efs_meta_pin_guard *g);
int efs_meta_apply_rmdir_op(struct efs_kv *kv, efs_ino_t parent, const char *name,
                            uint64_t now, const struct efs_opid_req *q);
/* Single-group log apply: validate parent/name, victim and used directory
 * lanes against group before reading victim state. Foreign placement is
 * BUSY for transaction retry. Completed receipts replay before victim lookup. */
int efs_meta_apply_rmdir_group(struct efs_kv *kv, efs_ino_t parent,
    const char *name, uint64_t now, const struct efs_opid_req *q, uint8_t group);
/* K138: the REMOVE entries of the hosted log carry the shard their gate admitted the session
 * on (UINT32_MAX = the current dentry shard). The receipt is recorded on that shard; the replay
 * probe tries it first, then the current dentry shard and the parent's inode shard when they lie
 * in its group (efs_meta_apply_remove_probe). The caller has validated admitted < EFS_SESSION_BITS
 * and its group. */
int efs_meta_apply_unlink_admitted(struct efs_kv *, efs_ino_t, const char *, uint64_t,
                                   const struct efs_opid_req *, uint32_t admitted);
int efs_meta_apply_unlink_guarded_admitted(struct efs_kv *, efs_ino_t, const char *, uint64_t,
                                           const struct efs_opid_req *, efs_ino_t,
                                           const struct efs_meta_pin_guard *, uint32_t admitted);
int efs_meta_apply_rmdir_group_admitted(struct efs_kv *, efs_ino_t, const char *, uint64_t,
                                        const struct efs_opid_req *, uint8_t group, uint32_t admitted);
int efs_meta_apply_remove_probe(struct efs_kv *kv, efs_ino_t parent, uint32_t dsh,
                                uint32_t admitted, const struct efs_opid *id,
                                struct efs_opid_reply *out);
/* Capture (not apply) each used HASHED directory lane for exact-image
 * retirement. fenced_epoch=UINT64_MAX is a retained removed-directory
 * generation marker; directory stamps refuse it. before length is ABSENT
 * for a lane that has not yet materialized. Never called for a missing parent. */
int efs_meta_capture_dir_retire_lane(struct efs_kv *, const struct efs_meta_row *,
    uint8_t lane, uint8_t *key, uint32_t *klen,
    uint8_t before[EFS_META_LANE_BYTES], uint32_t *before_len,
    uint8_t after[EFS_META_LANE_BYTES]);

/* Leader-side pre-check: 1 = id already completed in the window on
 * `shard` (out filled), 0 = new, negative = KV error. Zero identity = 0. */
int efs_meta_apply_opid_probe(struct efs_kv *kv, uint32_t shard,
                              const struct efs_opid *id,
                              struct efs_opid_reply *out);
/* The same probe against the blocking-WAIT window (own seq space, same session gate). */
int efs_meta_apply_opid_probe_wait(struct efs_kv *kv, uint32_t shard,
                                   const struct efs_opid *id,
                                   struct efs_opid_reply *out);
/* MKDIR. Child inode is scattered (mkdir_shard); dentry follows the
 * parent's layout. One atomic batch — the host only proposes this when
 * parent, dentry, and child shards share a Raft group (same log). Cross-
 * group mkdir stays a txn. Parent nlink++ (the child's `..`). */
int efs_meta_apply_mkdir(struct efs_kv *kv, const struct efs_meta_attrs *at,
                         efs_ino_t parent, uint32_t mode, const char *name,
                         efs_ino_t *out);
/* Same as mkdir, but the leader already chose `ino` and the parent's
 * layout. A follower that cannot see the parent must write those keys —
 * the same dual-host / g2-only split that broke file CREATE. */
int efs_meta_apply_mkdir_at(struct efs_kv *kv, const struct efs_meta_attrs *at,
                            efs_ino_t parent, uint32_t mode, const char *name,
                            efs_ino_t ino, uint8_t layout, efs_ino_t *out);
/* `now` is the leader-stamped directory mtime/ctime. LOCAL: parent row.
 * HASHED/SPLITTING: the dentry shard's dir lane (§7.4). */
int efs_meta_apply_unlink(struct efs_kv *kv, efs_ino_t parent, const char *name,
                          uint64_t now);
/* LINK: new dentry on the dest parent shard, nlink++ on the inode shard.
 * Hardlink of a directory is INVAL. Dest name must be absent. */
int efs_meta_apply_link(struct efs_kv *kv, efs_ino_t src_parent, const char *src_name,
                        efs_ino_t dst_parent, const char *dst_name, uint64_t now);
/* File or directory rename, no replace. Directory rename walks the
 * destination ancestry and bumps `parent_version` (cycle prevention).
 * Same-name is a no-op. */
int efs_meta_apply_rename(struct efs_kv *kv, efs_ino_t src_parent,
                          const char *src_name, efs_ino_t dst_parent,
                          const char *dst_name, uint64_t now);
/* RMDIR: dest must be a directory, empty, and not root. HASHED emptiness
 * is a scan of used dir lanes; SPLITTING returns BUSY. */
int efs_meta_apply_rmdir(struct efs_kv *kv, efs_ino_t parent, const char *name,
                         uint64_t now);

/* SETATTR, mode/owner class only (chmod, chown, chgrp).
 *
 * This is the single-shard class: the inode row alone, one Raft entry
 * (architecture.md §6). The other two SETATTR classes are NOT this call —
 * `utimens` can set mtime backwards and so needs the bounded inode fence
 * over the active lanes plus an `mtime_gen` bump, and SETATTR(size) is
 * truncate. Routing either through here would leave lane stamps that are
 * newer than the value just set.
 *
 * ctime, never mtime: POSIX says a metadata change touches ctime and leaves
 * mtime alone, and mtime for a file with active write lanes does not even
 * live in this row.
 *
 * Only the 07777 mode bits are taken from `mode`; the file type is part of
 * the inode's identity and cannot be reassigned. Clearing setuid/setgid on
 * chown is a policy decision left to the caller, which can set MODE in the
 * same call — this layer applies exactly what the entry asks for.
 *
 * `expect_gen` is the generation the caller's inode handle was resolved at;
 * a mismatch is a stale handle (EFS_ERR_STALE), never a silent no-op that
 * would apply someone's chmod to a different file that reused the ino.
 * Pass 0 to skip the check for a caller that read the row itself. */
#define EFS_META_SET_MODE 0x1u
#define EFS_META_SET_UID  0x2u
#define EFS_META_SET_GID  0x4u

struct efs_meta_setattr {
    uint64_t barrier_seq;
    /* Zero only for trusted internal apply. Client commands must carry the
     * complete request; effect and receipt share one atomic batch. */
    struct efs_opid_req request;
    uint32_t mask;
    uint32_t mode;
    uint32_t uid;
    uint32_t gid;
    uint64_t expect_gen;
};

int efs_meta_apply_setattr(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                           const struct efs_meta_setattr *sa);

/* One blob of extended attributes on the inode shard (EFS_KV_KIND_XATTR).
 * op is EFS_XATTR_SET or EFS_XATTR_REMOVE. flags is XATTR_CREATE/REPLACE.
 * The apply folds the op into the blob currently stored, so a later name
 * does not wipe an earlier one. An empty blob deletes the key. */
int efs_meta_apply_xattr(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                         uint8_t op, uint32_t flags, const uint8_t *name,
                         uint16_t nlen, const uint8_t *val, uint32_t vlen);
/* Client mutation: strict bounded receipt and effect in one batch. */
int efs_meta_apply_xattr_op(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                         uint8_t op, uint32_t flags, const uint8_t *name,
                         uint16_t nlen, const uint8_t *val, uint32_t vlen,
                         const struct efs_opid_req *q);
/* *vlen is the buffer size in and the value size out. A missing name is
 * EFS_ERR_NODATA; a missing inode is EFS_ERR_NOT_FOUND. */
int efs_meta_xattr_get(struct efs_kv *kv, efs_ino_t ino, const uint8_t *name,
                       uint16_t nlen, uint8_t *val, uint32_t *vlen);
/* Linux listxattr: names separated by NUL. *len is the buffer size in and
 * the byte count out. buf NULL reports the size only. */
int efs_meta_xattr_list(struct efs_kv *kv, efs_ino_t ino, uint8_t *buf,
                        uint32_t *len);

/* SETATTR utimens class: the bounded inode fence (§7.3 / §7.4).
 *
 * Only utimens can set a time backwards, so it is the only op that bumps
 * `mtime_gen` and pushes that generation onto every active write lane (a
 * file) or every used dir lane (a HASHED/SPLITTING directory). getattr then
 * ignores lane mtimes stamped under an older generation, which is how a
 * backwards mtime sticks instead of losing the MAX to a stale lane.
 *
 * `mtime_gen` in the entry is the absolute value the row takes, not an
 * increment — the leader reads the row, writes `row.mtime_gen + 1` into the
 * command, and apply is a pure assignment. Re-applying the same committed
 * entry is then a no-op on the generation (and a no-op on already-fenced
 * lanes). Pass 0 only when MTIME is not in the mask (atime-only does not
 * fence, because atime lives only on the row).
 *
 * mtime and atime are assigned exactly, not MAX-clamped. ctime still
 * MAX-clamps `now`, same as every other implicit time. A mask of only
 * ATIME does not bump `mtime_gen`. `expect_gen` is the stale-handle check,
 * same as mode/owner setattr. */
#define EFS_META_SET_MTIME 0x10u
#define EFS_META_SET_ATIME 0x20u

struct efs_meta_utimens {
    uint64_t barrier_seq;
    struct efs_opid_req request; /* mandatory on client home entries */
    int refusal; /* explicit replicated terminal NOT_FOUND/INVAL, no effect */
    uint32_t mask;
    uint64_t mtime;
    uint64_t atime;
    uint64_t expect_gen;
    uint64_t mtime_gen;
    /* Nonzero: this apply is the other group's lanes only (the inode
     * row is not in this KV). */
    uint64_t lane_bits;
    /* K136: the Raft group this entry is applied in. With group_set the apply
     * touches only rows of that group (lanes of the other group belong to
     * the lane_bits entry proposed there, and a lane_bits entry never reads
     * the inode row), so every member computes the same writes from the
     * entry and its own group. Unset: the single-KV unit tests. */
    uint8_t group_set;
    uint8_t group;
};

int efs_meta_apply_utimens(struct efs_kv *kv, efs_ino_t ino, uint64_t now,
                           const struct efs_meta_utimens *u);

/* What stat() returns. `lanes` and `attempts` are observability: `attempts`
 * above 1 means the collect had to retry against concurrent writers. */
struct efs_meta_stat {
    efs_ino_t ino;
    uint64_t generation;
    uint32_t mode;
    uint32_t nlink;
    uint32_t uid;
    uint32_t gid;
    uint64_t size;
    uint64_t mtime;
    uint64_t atime;
    uint64_t ctime;
    /* D17: present chunk rows, summed over the file's lanes (0 for dirs).
     * The client's st_blocks source for files it never wrote. */
    uint64_t alloc;
    uint32_t lanes;
    uint32_t attempts;
};

/* Bounded, because a continuously-written file could otherwise starve the
 * retry loop forever. */
#define EFS_META_STAT_TRIES 4
/* GETATTR collects of this process that gave up after that many tries (answered BUSY). */
uint64_t efs_meta_stat_exhausted(void);

/* K628: a file's lane at a higher epoch than the inode row this replica holds. efs_meta_apply_getattr* never answers a
 * size then: it asks fn to read the inode group's index anew and, on EFS_OK, reads row and lanes again. rises: how
 * often it did so for this call; refuse: the row is no newer than for the last ask, only say so. Without fn, or when fn
 * fails or refuse is set, the answer is EFS_ERR_BUSY. */
typedef int (*efs_meta_stat_above_fn)(struct efs_kv *kv, efs_ino_t ino, uint8_t lane, uint64_t lane_epoch,
                                      uint64_t row_epoch, unsigned rises, int refuse);
void efs_meta_stat_on_lane_above(efs_meta_stat_above_fn fn);
/* Same collect, also returning the K121 revision (1 + the sum of the lane
 * sequence numbers the validated collect saw, never zero) and the content
 * epoch of the row the size was reduced under (K185: a reply must not pair a
 * size with a later epoch). Either out pointer may be NULL. */
int efs_meta_apply_getattr_rev(struct efs_kv *kv, efs_ino_t ino,
                               efs_txn_coord_fn coord, void *ctx,
                               struct efs_meta_stat *out, uint64_t *revision,
                               uint64_t *content_epoch);

/* K269: getattr_rev, answered from this process's last reduction of a regular
 * file while rev_of(kv, ino) is unchanged. The caller takes its read proof
 * first, as for getattr_rev: reuse saves KV work, never a proof. Not for
 * apply-side callers. rev_of is efs_kv_lsm_ino_revision. */
int efs_meta_apply_getattr_cached(struct efs_kv *kv, efs_ino_t ino,
                                  uint64_t (*rev_of)(struct efs_kv *, efs_ino_t),
                                  efs_txn_coord_fn coord, void *ctx,
                                  struct efs_meta_stat *out, uint64_t *revision,
                                  uint64_t *content_epoch);
void efs_meta_stat_cache_counts(uint64_t *hits, uint64_t *misses);

/* GETATTR: the validated double collect (§7.3).
 *
 * Size and the write timestamps do not live on the inode row — they are
 * high-water marks spread over the file's active write lanes, so that
 * writers never serialize on the inode's leader. A HASHED directory is
 * the same shape: POSIX mtime/ctime of the directory live on per-dentry
 * shard dir lanes (`used_shards`), reduced the same way. Reducing with
 * MAX is commutative, but a MAX over several independently-linearizable
 * shards is NOT automatically an atomic snapshot: with two lanes at 100,
 * a reader that takes A=100, then sees writers commit A=1000 and B=500,
 * then takes B=500, returns 500 — a size (or a time) the object never had.
 *
 * So the lane vector has to be shown to have existed simultaneously: read
 * the inode row, collect the active lanes, collect their sequence numbers
 * again, re-check the transactions that were undecided, and re-read the
 * inode row. If nothing moved, every value held between the end of the first
 * collect and the start of the second, so their MAX is linearizable. If
 * anything moved, retry. The common path is 2·|lanes|+2 point reads, and
 * |lanes| is 1 for an ordinary file.
 *
 * `coord` resolves a transaction's decision; it is how the collect
 * distinguishes a committed reduction from a merely prepared one, and an
 * unreachable authority is a resource error rather than "absent" (I9).
 *
 * Returns EFS_ERR_BUSY when the retries are exhausted. The spec's escape
 * hatch for that case is a read-only multi-shard transaction over the lane
 * set, which is NOT built yet — BUSY is safe but less live than the design
 * calls for, and the fallback belongs with the rest of the read-only
 * transaction work. */
int efs_meta_apply_getattr(struct efs_kv *kv, efs_ino_t ino,
                           efs_txn_coord_fn coord, void *ctx,
                           struct efs_meta_stat *out);

/* Resumable readdir cursor. `src` is which source is being scanned (a dir
 * lane, or the pre-split local shard) and `name` is the last name already
 * returned from it, so a resume seeks instead of rescanning: a readdir that
 * restarts at the front of the directory each page is O(entries) per page.
 *
 * Zero it to start. It stays valid across a leader change because it
 * describes a position in the KV, not in any leader's memory. */
struct efs_meta_dir_cursor {
    uint32_t src;
    uint8_t done;
    char name[EFS_MAX_NAME];
};

struct efs_meta_dir_ent {
    char name[EFS_MAX_NAME];
    struct efs_meta_dentry d;
};

/* Fills up to max entries and advances cur. Only cur->done means the end;
 * a short page does not, so loop until done rather than until a partial
 * result.
 *
 * The guarantee is deliberately weak (architecture.md §3): every name
 * returned existed at some point during the scan, but this is NOT a snapshot:
 * a concurrent create or unlink may or may not be observed. Migration may
 * repeat a name across pages; the client collector deduplicates names. */
/* A page/cookie is published only after its layout and used-lane bitmap
 * remain stable across the scan. Monotonic migration permits bounded retries;
 * this is a weak listing, not a snapshot spanning separate page calls. */
int efs_meta_apply_readdir(struct efs_kv *kv, efs_ino_t dir,
                           struct efs_meta_dir_cursor *cur,
                           struct efs_meta_dir_ent *out, uint32_t max,
                           uint32_t *n);
/* RPC scan budget counts visited keys, including tombstones, and is shared
 * across retries/calls within a reply. Exhaustion may yield zero names with
 * a progressing cursor. A changed layout after exhaustion returns BUSY and
 * restores the request cursor rather than publishing an unsafe cut. */
int efs_meta_apply_readdir_bounded(struct efs_kv *kv, efs_ino_t dir,
                           struct efs_meta_dir_cursor *cur,
                           struct efs_meta_dir_ent *out, uint32_t max,
                           uint32_t *n, uint32_t *remaining);
/* Serve-side listing includes committed unresolved dentry intents. Each
 * call takes fresh coordinator authority; it never materializes an intent. */
int efs_meta_apply_readdir_tx_bounded(struct efs_kv *kv, efs_ino_t dir,
                           struct efs_meta_dir_cursor *cur,
                           struct efs_meta_dir_ent *out, uint32_t max,
                           uint32_t *n, uint32_t *remaining,
                           efs_txn_coord_fn coord, void *ctx);
/* Last-link reclaim: nlink==0 AND no open leases (I19, L6). Else BUSY.
 * Deletes the inode row and writes the reap marker (EFS_KV_KIND_REAP on the
 * inode group's anchor shard) in the same batch — the marker is what the
 * background reaper needs to sweep the dead file's lanes and GC its
 * fragments (L7), and it must be atomic with the row delete so a crash can
 * never strand the chunks. */
int efs_meta_apply_reclaim(struct efs_kv *kv, efs_ino_t ino);
int efs_meta_apply_orphan_reclaim(struct efs_kv *, efs_ino_t, uint64_t generation);
/* A ticketed non-durable pub is the K13 REPORT path: the ticket must be
 * ADMITTED (publish) or PUBLISHED (exact replay no-op); any other state is
 * STALE and never takes effect. Unticketed pubs remain only for the in-process
 * simulator and metadata unit tests; the host refuses them on the wire. */
int efs_meta_apply_publish(struct efs_kv *kv, const struct efs_meta_pub *p);
/* Host REPORT pack found the file deleted: reject an ADMITTED ticket and
 * return verdict (EFS_OK). A lost CAS never rejects a ticket. */
int efs_meta_apply_publish_reject(struct efs_kv *kv, const struct efs_meta_pub *p,
                                  int verdict);
/* NOT_FOUND means unknown, NEVER permission to rebase. Read under lane ReadIndex. */
/* Retired is a replay barrier, not evidence of commit or rejection. */
#define EFS_META_PUBLICATION_RETIRED 1
/* The immutable intent is durable; no mapping verdict exists yet. */
#define EFS_META_PUBLICATION_PENDING 2
#define EFS_META_PUBLICATION_MAX_RECEIPTS 64u
/* Durable publication submit/retire require an established, unfenced session
 * on the lane shard; apply checks admission before receipts or mutation. */
int efs_meta_apply_publication_retire(struct efs_kv *, const struct efs_meta_pub *);
int efs_meta_apply_publication_admit(struct efs_kv *, const struct efs_meta_pub *);
/* Internal durable inspection, NOT session admission. External callers must
 * gate the session under authoritative lane ReadIndex before returning it. */
int efs_meta_publication_result(struct efs_kv *, const struct efs_meta_pub *, int *verdict);
/* Legacy receipts have a zero locator. A locator alone never proves a mapping. */
int efs_meta_publication_receipt(struct efs_kv *, const struct efs_meta_pub *,
    int *verdict, struct efs_publication_locator *);
/* W77/K14 · request-wide publication (architecture §7.3, I24).
 *
 * One multi-chunk publication is ONE transaction (txn.h). Each chunk's
 * publication is PREPAREd (EFS_TXN_PUBLISH, chunk key) on its lane shard
 * as a staged record: the prepare runs the ordinary publish checks without
 * writing, then stores the immutable request. A stage blocks every other
 * writer of that chunk (BUSY) and is invisible to readers. The inode shard
 * is always a participant and the coordinator; its PREPARE (inode key)
 * checks the FileID and content epoch and leaves a pin that keeps
 * truncation and content fences BUSY until the decision is RETIREd, so the
 * epoch every stage was checked at cannot move under an undecided or
 * unresolved publication. The DECIDE record is the single request-wide
 * decision every stage is validated against.
 *
 * RESOLVE COMMIT applies each stage through the ordinary publish in the
 * same KV batch that deletes it; ABORT deletes it. A stage whose commit
 * cannot apply stays (fail closed: readers keep answering BUSY) and the
 * RESOLVE verdict reports why. Readers: an undecided or aborted stage
 * shows the previous mapping (and an undecided one is rechecked), a
 * committed one is BUSY until resolved, an unknown decision is BUSY. */
#define EFS_PUB_STAGE_VERSION 3u /* includes the captured delegation grant */
#define EFS_PUB_PIN_VERSION 5u /* includes session, grant and the staged reach (K208) */
#define EFS_PUB_STAGE_LEN (138u + EFS_NUM_FRAGMENTS * (4u + EFS_SUM_SIZE))
/* K136: the PREPARE payload of a stage is the record plus the txid of an owner the group's leader read as
 * ABORT-decided (zero: none). The apply reaps a stage only when its owner is that txid. */
#define EFS_PUB_STAGE_PREPARE_LEN (EFS_PUB_STAGE_LEN + 16u)
#define EFS_PUB_PIN_LEN 61u
/* K208: the end of the highest staged chunk, which a set captured before a shrink must find uncut. Written by the
 * host after efs_meta_pub_pin_encode; 0 judges the size claim alone. */
#define EFS_PUB_PIN_REACH_AT 53u
#define EFS_PUB_STAGE_PIN_LANE 0xFFu
/* Most stage records one RESOLVE applies on one shard. */
#define EFS_PUB_STAGE_RESOLVE_MAX 64u
int efs_meta_pub_stage_encode(const struct efs_meta_pub *p, const struct efs_opid *session,
                              uint8_t out[EFS_PUB_STAGE_LEN]);
/* The leader's read for that hint: the txid of the transaction holding a stage on `chunk_key` (not `self`)
 * when `coord` reports its ABORT, else zeros. Never called from an apply. */
int efs_meta_pub_stage_abort_hint(struct efs_kv *kv, const uint8_t *chunk_key, uint32_t klen,
                                  const struct efs_txid *self, efs_txn_coord_fn coord, void *ctx,
                                  uint8_t out[16]);
int efs_meta_pub_stage_decode(const uint8_t *in, uint32_t n, struct efs_meta_pub *p,
                              struct efs_opid *session);
/* claim: the largest size any stage of the publication claims. */
/* K208: 1 while transaction t's pin on the file stands (inode group only), 0 not, else an error. */
int efs_meta_pub_pin_held(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, const struct efs_txid *t);
/* K208: 1 while a stage of this file's lane captured below `target` waits for its RESOLVE, 0 none, else an error. */
int efs_meta_pub_staged_below(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint8_t lane, uint64_t target);
void efs_meta_pub_pin_encode(uint64_t inode_gen, uint64_t content_epoch, uint64_t claim,
                             uint8_t out[EFS_PUB_PIN_LEN]);
int efs_meta_apply_publication_stage(struct efs_kv *kv, const struct efs_txid *t,
                                     const struct efs_txn_parts *p, const uint8_t *key,
                                     uint32_t klen, const uint8_t *pay, uint32_t plen);
/* RESOLVE of one participant: staged publications first, then the generic
 * transaction records (efs_txn_resolve). Pins stay until RETIRE. */
int efs_meta_apply_txn_resolve(struct efs_kv *kv, const struct efs_txid *t,
                               uint32_t shard, int decision);
/* RETIRE at the coordinator, then the transaction's pins on that shard. */
int efs_meta_apply_txn_retire(struct efs_kv *kv, uint32_t coord_shard,
                              const struct efs_txid *t, uint64_t now_ns);
/* The staged publication on one chunk: OK with its txid/participants,
 * NOT_FOUND when none. */
int efs_meta_pub_stage_peek(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                            uint32_t chunk_index, struct efs_txid *t,
                            struct efs_txn_parts *parts);
/* BUSY while any publication pins this FileID. */
int efs_meta_pub_pinned(struct efs_kv *kv, efs_ino_t ino, uint64_t gen);
/* The owners of up to cap of this FileID's pins; *n of them. */
int efs_meta_pub_pins(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, struct efs_txid *t,
                      struct efs_txn_parts *parts, uint32_t cap, uint32_t *n);
/* BUSY while a staged publication of this FileID, on any lane, publishes a size past off (K191). */
int efs_meta_pub_staged_past(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint64_t off);
/* K211: BUSY while a pin of this FileID at content epoch `epoch` claims a size past off and its transaction is
 * undecided or committed and not retired. A pin outlives every unapplied stage of its transaction. */
int efs_meta_pub_claimed_past(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint64_t epoch, uint64_t off);
/* K211: may this new reservation record be created? BUSY under such a claim past its start: past an open
 * reservation's bound the publication could never be applied. */
int efs_meta_apply_append_new_check(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                                    const uint8_t *value, uint32_t vlen);
/* K205: 1 when this is a lane row whose new value raises `seq` or the append bar's counter over `expected`
 * (EFS_TXN_ABSENT: no row) and lowers neither, so once it applied no later copy of the image matches. */
int efs_meta_lane_value_raises(const uint8_t *key, uint32_t klen, const uint8_t *expected, uint32_t en,
                               const uint8_t *value, uint32_t vn);
/* Read validation of one chunk's stored mapping: OK when it is the visible
 * one (no stage, an aborted stage, or an undecided one, which `pend`
 * records for the collect's recheck); BUSY while a committed stage is not
 * yet resolved or its decision is unknown (reclaimed). Authority errors
 * from `coord` are returned (I9: never read as absence). */
int efs_meta_pub_stage_visible(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                               uint32_t chunk_index, efs_txn_coord_fn coord,
                               void *ctx, struct efs_txn_pending *pend);
/* Which rule STALEd the last efs_meta_apply_publish on this thread. */
enum {
    EFS_PUB_STALE_NONE = 0,
    EFS_PUB_STALE_ROW_EPOCH = 1,  /* content_epoch < row's (truncate) */
    EFS_PUB_STALE_BASE_CAS = 2,   /* full image: expected_gen != committed */
    EFS_PUB_STALE_LANE_EPOCH = 3, /* content_epoch < lane fenced_epoch */
    EFS_PUB_STALE_OVERLAP = 4,    /* span overlaps a live span */
    EFS_PUB_STALE_CHAIN_FULL = 5, /* EFS_CHUNK_DELTA_MAX live spans */
    EFS_PUB_STALE_FOLD_LIST = 6,  /* fold: delta_base_n/seq moved */
    EFS_PUB_STALE_LATE_IMAGE = 7, /* K122: a newer image already stands */
};
/* The lane's publish sequence for (ino, inode_gen, chunk lane); 0 if the lane
 * has no row. This is the stamp a PUT ticket takes at admission. */
int efs_meta_apply_lane_seq(struct efs_kv *kv, efs_ino_t ino, uint64_t inode_gen,
                            uint32_t chunk_index, uint64_t *seq);
int efs_meta_apply_publish_stale_why(void);
int efs_meta_apply_epoch_fence(struct efs_kv *kv, efs_ino_t ino);
/* SETATTR(size): content_epoch bump, base_size, per-lane epoch fence +
 * range-delete of chunk-map entries beyond the new size, optional tail
 * chunk CAS (§7.3). `expect_gen` is the stale-handle check (0 = skip).
 * `tail` is NULL when the new size is chunk-aligned or zero. */
/* D25 single-entry logical truncate (protocol §2.2). Applied on the inode
 * group only: no lane is fenced and no chunk row is deleted. kind 0 extends
 * (size only), kind 1 shrinks (new content epoch + pruned history entry +
 * TRUNC_PENDING). The opid receipt is checked before the preconditions and
 * written in the same batch; a full receipt window answers BUSY. */
#define EFS_META_TRUNCATE_EXTEND 0u
#define EFS_META_TRUNCATE_SHRINK 1u
struct efs_meta_truncate_lazy {
    efs_ino_t ino;
    uint64_t inode_gen;
    uint64_t expect_epoch;
    uint64_t expect_base_size;
    uint64_t barrier_seq;
    uint64_t size;
    uint64_t mtime_ns;
    uint8_t kind;
    struct efs_opid_req q;
};
/* OK (fresh or replayed success; *epoch_after set), STALE (precondition or
 * an acknowledged identity), BUSY (append reservations, full history, full
 * receipt window), INVAL. Nothing is written unless OK and fresh. */
int efs_meta_apply_truncate_lazy(struct efs_kv *kv,
                                 const struct efs_meta_truncate_lazy *t,
                                 uint64_t *epoch_after);
/* efs_meta_apply_truncate_lazy after the session check (K121). */
int efs_meta_apply_truncate_checked(struct efs_kv *kv,
                                    const struct efs_meta_truncate_lazy *t,
                                    uint64_t *epoch_after);

/* K121 stages 2 and 3: a mutation whose caller may give up on it must not take
 * effect later than the state the caller saw. The mutation's own entry (in the
 * inode's Raft group) is the transaction's DECISION: its apply compares the
 * captured inode row bytes and, for the lanes of its own group, their exact
 * `seq`, and writes the COMMIT decision row in the SAME KV batch as its effect
 * (a mismatch writes ABORT and no effect). Lanes of the OTHER group cannot be
 * compared from this group's apply, so before the entry they are pinned by one
 * batch of exact-value EXCL PREPAREs (EFS_TXN_EXCL_VALUE, value unchanged: no
 * writer or publication may touch a pinned row until the RESOLVE that follows
 * the entry), and the pins are resolved by one entry after it.
 * efs_meta_capture_lane_pins builds that plan from state the caller covered by
 * a ReadIndex of both groups; the coordinator is the inode's shard (the
 * decision row lives in the inode group, beside the inode row). */
#define EFS_META_PIN_DIGEST 16u
struct efs_meta_pin_cmp {
    uint8_t row[EFS_META_INO_BYTES];  /* the inode row as captured (host side only: not on the wire) */
    uint8_t digest[EFS_META_PIN_DIGEST]; /* BLAKE3 of `row`, first 16 bytes: what the entry compares */
    uint64_t own_mask;                /* active lanes of the inode's own group */
    uint64_t own_seq[EFS_META_LANES]; /* their `seq` (UINT64_MAX: row absent) */
};
struct efs_meta_pin_plan {
    struct efs_txn_parts parts;       /* the inode shard, then the pinned lanes' shards */
    uint32_t npins;
    struct efs_meta_mtime_image pins[EFS_META_LANES]; /* expected == value */
    struct efs_meta_pin_cmp cmp;
    /* K165, the rename only: the victim's own-group lanes as unchanged-value images (heap, EFS_META_LANES
     * long, filled when the capture is asked for them; unlink and truncate leave it NULL and 0). */
    uint32_t nown;
    struct efs_meta_mtime_image *own;
};
/* EFS_ERR_INVAL for a row that is not a regular file; BUSY when a row the
 * capture read is under another transaction's intent that moved meanwhile. */
int efs_meta_capture_lane_pins(struct efs_kv *kv, efs_ino_t ino,
                               efs_txn_coord_fn coord, void *ctx,
                               struct efs_meta_pin_plan *out);
int efs_meta_capture_lane_pins_own(struct efs_kv *kv, efs_ino_t ino,
                                   efs_txn_coord_fn coord, void *ctx,
                                   struct efs_meta_pin_plan *out, int want_own);
/* K121: a SHRINK's pins only: each pinned lane's new value is its captured one fenced at `epoch` (the row's
 * epoch + 1); an absent lane gets a row. Never lowers a fence. */
int efs_meta_pin_stamp(struct efs_meta_pin_plan *plan, uint64_t epoch);
/* 1 when `value` is, byte for byte, lane row `expected` adopted to a higher epoch: what the stamp writes over an
 * existing row. */
int efs_meta_pin_stamped(const uint8_t *expected, const uint8_t *value, uint32_t len);
/* The inode row the plan captured (so the entry is built from exactly what it will compare). */
int efs_meta_pin_row(const struct efs_meta_pin_cmp *cmp, struct efs_meta_row *out);
/* The decision entry's compare, on the inode group's own state: OK when the
 * row digest and every own-group lane `seq` equal the capture, else STALE. */
int efs_meta_pin_compare(struct efs_kv *kv, efs_ino_t ino,
                         const struct efs_meta_pin_cmp *cmp);
/* Wire form of the guard that rides the TRUNCATE entry after its 86-byte head:
 * [has_txn:1][txid:16 + nparts:1 + parts:4n when has_txn][row digest:16][own_mask:8]
 * [own_seq:8 per set bit]. Unpack refuses anything that is not exactly this. */
#define EFS_META_PIN_WIRE_MAX (1u + 16u + 1u + 4u * EFS_TXN_MAX_PART + \
                               EFS_META_PIN_DIGEST + 8u + 8u * EFS_META_LANES)
struct efs_meta_pin_guard {
    int has_txn;                      /* 0: no lane of the other group: compare only */
    struct efs_txid txid;
    struct efs_txn_parts parts;
    struct efs_meta_pin_cmp cmp;
};
int efs_meta_pin_guard_pack(const struct efs_meta_pin_guard *g, uint8_t *out,
                            uint32_t cap, uint32_t *len);
int efs_meta_pin_guard_unpack(const uint8_t *in, uint32_t n, struct efs_meta_pin_guard *g);
/* efs_meta_apply_truncate_checked with the guard: the K121 decision entry.
 * COMMIT (effect and decision row in one batch) or no effect with an ABORT
 * decision row (when the guard has a transaction). An entry whose transaction
 * is already decided: COMMIT replays the recorded result, ABORT is STALE with
 * no effect. OK/STALE/BUSY/INVAL as efs_meta_apply_truncate_lazy. */
int efs_meta_apply_truncate_guarded(struct efs_kv *kv,
                                    const struct efs_meta_truncate_lazy *t,
                                    const struct efs_meta_pin_guard *g,
                                    uint64_t *epoch_after);

/* K121: what the caller of a truncate observed (a getattr after its own
 * dirty data was flushed): the revision, the content epoch and the size. */
struct efs_meta_trunc_expect {
    uint64_t revision;
    uint64_t epoch;
    uint64_t size;
    uint64_t barrier_seq;
};
/* K121: the leader's check, run on the ReadIndex-covered state it will
 * propose from (`revision`/`epoch`/`size` from one getattr collect). OK when
 * the identity already has a receipt (the apply answers the recorded result)
 * or when all three still equal what the caller observed; otherwise STALE,
 * with nothing written, so the caller refreshes and resends under a new
 * identity. A zero revision is never a match. `*by_receipt` (may be NULL) is 1 when the OK
 * is the receipt's: the tuple was not compared, so nothing may be pinned on it. */
int efs_meta_apply_truncate_precond(struct efs_kv *kv, efs_ino_t ino,
                                    const struct efs_opid_req *q,
                                    const struct efs_meta_trunc_expect *e,
                                    uint64_t revision, uint64_t epoch,
                                    uint64_t size, int *by_receipt);
/* K510: the handler's receipt read before any pin or proposal: 1 when this identity has a receipt (*rep holds its
 * recorded result), 0 when none, negative on error. The apply itself is unchanged (1.0.1 order). */
int efs_meta_apply_truncate_receipt(struct efs_kv *kv, efs_ino_t ino, const struct efs_opid_req *q,
                                    struct efs_opid_reply *rep);

/* Same, but only while the row's content_epoch is still expected_epoch:
 * the epoch the publish that needs the lane was checked against. A lane
 * registered after a truncate the publish predates would accept that
 * publish under the old epoch (0a). Already-set bits stay OK. */
int efs_meta_apply_activate_lanes_at(struct efs_kv *kv, efs_ino_t ino,
                                     uint64_t mask, uint64_t expected_epoch);
/* EFS_MD_CMD_ACTIVATE_LANE: set one active_lanes bit on the inode row.
 * Idempotent and monotonic; NOT_FOUND (deleted inode) is a no-op OK (P3). */
int efs_meta_apply_activate_lane(struct efs_kv *kv, efs_ino_t ino,
                                 uint8_t lane);
/* Same, OR a mask of lanes in one inode PUT. */
int efs_meta_apply_activate_lanes(struct efs_kv *kv, efs_ino_t ino,
                                  uint64_t mask);

/* Data-plane GC (spec L7). A GC record (EFS_KV_KIND_GC on the lane group's
 * anchor shard) is written in the SAME batch as every chunk-key delete —
 * truncate range delete, publish CAS supersede, and lane sweep — so a dead
 * generation's fragment set (nodes + per-fragment checksums) survives the
 * chunk key it came from. The checksums are the conditional-delete token:
 * fragment paths do not carry the generation, so the executor deletes only
 * when the on-disk .sum sidecar matches the dead generation (a mismatch
 * means a newer generation occupies the slot; the dead bytes are already
 * gone and the record may be acked). */
#define EFS_META_GC_VAL (4 * EFS_NUM_FRAGMENTS + 4 + \
                         EFS_SUM_SIZE * EFS_NUM_FRAGMENTS) /* 40 */
/* W154 degraded mark value (EFS_KV_KIND_DEGRADED, key as the GC record):
 * [inode_generation:8][missing_mask:1][0:3][nodes:4*3][checksums:8*3].
 * A full-image publication over the chunk deletes the marks of the
 * objects it supersedes in its own batch; a pass on the group leader
 * rebuilds the rest (efs_meta_apply_degraded_clear retires them). */
#define EFS_META_DEGRADED_VAL (8 + 4 + 4 * EFS_NUM_FRAGMENTS + \
                               EFS_SUM_SIZE * EFS_NUM_FRAGMENTS) /* 48 */
struct efs_meta_degraded {
    efs_ino_t ino;
    uint64_t inode_gen;
    uint64_t object_gen;
    uint32_t chunk_index;
    uint8_t lane;
    uint8_t missing_mask;
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
};
void efs_meta_pack_degraded(uint8_t *p, const struct efs_meta_degraded *d);
/* Decode one mark from its key and value. PROTO on a malformed row or a
 * missing set the 2+1 code cannot rebuild (never exactly one fragment). */
int efs_meta_unpack_degraded(const uint8_t *key, uint32_t klen,
                             const uint8_t *val, uint32_t vlen,
                             struct efs_meta_degraded *out);
/* 1 when (ino, inode_gen, chunk_index) still references object_gen as its
 * base or as a live span, 0 when it does not (rewritten, truncated away,
 * packed, unlinked), else an error. Fragment files are named by object
 * generation, so a row that references another generation never reads
 * this object's files. */
int efs_meta_degraded_live(struct efs_kv *kv, const struct efs_meta_degraded *d);
/* EFS_MD_CMD_DEGRADED clear, serialized apply on the anchor's group.
 * Deletes the mark when it still names exactly this object and fragment
 * set (absent: idempotent OK). rebuilt=1 says the leader wrote the missing
 * fragment: when the object is no longer live, a GC record for that one
 * fragment is queued (or its ack bit reset) in the same batch, so a rebuild
 * that raced a rewrite never leaves an orphan behind. *outcome receives
 * EFS_META_DEGRADED_CLEARED, _ABSENT or _ORPHANED. */
#define EFS_META_DEGRADED_CLEARED 0
#define EFS_META_DEGRADED_ABSENT 1
#define EFS_META_DEGRADED_ORPHANED 2
int efs_meta_apply_degraded_clear(struct efs_kv *kv, const struct efs_meta_degraded *d,
                                  int rebuilt, int *outcome);
/* EFS_MD_CMD_DEGRADED_MARK apply (K35): mark fragment `fi` of object_gen
 * (the base or a live span of the chunk row) missing, nodes and checksums
 * taken from the row. OK when written or already present with the same
 * fragment; NOT_FOUND when the row no longer references the object; STALE
 * when the row names another node for `fi` or a mark names another
 * fragment (the stripe would rest on one fragment). *added is 1 when
 * this call wrote the mark. */
int efs_meta_apply_degraded_mark(struct efs_kv *kv, efs_ino_t ino, uint64_t inode_gen,
                                 uint64_t object_gen, uint32_t ci, uint32_t fi,
                                 efs_node_id_t node, int *added);
/* K36 EFS_MD_CMD_RECOVERY_MARK, serialized apply on the anchor's group: a
 * storage node's verified recovery found its fragment of a published object
 * missing or unprovable and dropped it. Writes the mark when the chunk row
 * still references exactly this object (efs_meta_degraded_live); OK when it
 * did or the same mark is already there, NOT_FOUND when the object is no
 * longer live (nothing to rebuild), STALE when a mark for another fragment
 * of the object exists (a second loss the 2+1 code cannot rebuild). */
int efs_meta_apply_recovery_mark(struct efs_kv *kv, const struct efs_meta_degraded *d);
/* K36 recovery inventory: every object (base, live span) of the chunk rows
 * of `shard` that places a fragment on `node`, in key order after `after`
 * (exclusive; alen 0 starts at the first row). The callback gets the mark
 * the object would carry if that fragment were lost (missing_mask = that
 * fragment) and the row key; a nonzero return stops the scan and is
 * returned. EFS_OK when the shard was exhausted; PROTO on a row that does
 * not decode (never skipped). */
typedef int (*efs_meta_chunk_ref_fn)(void *user, const struct efs_meta_degraded *ref,
                                     const uint8_t *key, uint32_t klen);
int efs_meta_chunk_refs_scan(struct efs_kv *kv, uint32_t shard, const uint8_t *after,
                             uint32_t alen, efs_node_id_t node, efs_meta_chunk_ref_fn cb,
                             void *user);
/* Reap marker value: [inode_generation:8][active_lanes:8]. */
#define EFS_META_REAP_VAL 16

void efs_meta_pack_gc(uint8_t *p, const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                      uint8_t ack_bits,
                      const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]);
int efs_meta_unpack_gc(const uint8_t *p, uint32_t n,
                       efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                       uint8_t *ack_bits,
                       uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]);
void efs_meta_pack_reap(uint8_t *p, uint64_t generation,
                        uint64_t active_lanes);
int efs_meta_unpack_reap(const uint8_t *p, uint32_t n, uint64_t *generation,
                         uint64_t *active_lanes);

/* Whole-lane sweep (simulator and tests; production applies
 * EFS_MD_CMD_LANE_SWEEP_MULTI): delete every chunk key of
 * (ino, gen, lane), emitting a GC record per chunk on this group's anchor
 * shard, then delete the lane key. Idempotent: a swept lane scans empty.
 * Loops in bounded batches internally, so one entry drains a whole lane. */
int efs_meta_apply_lane_sweep(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                              uint8_t lane);
/* Reap completion on the inode's group after every active lane was
 * swept: delete leftover append cursor/reservation records, then the reap
 * marker. Defensively deletes the inode row too if it somehow still exists
 * with nlink==0 and no leases; a live row (re-linked) just loses the
 * marker. Idempotent: a missing marker is a no-op OK. */
int efs_meta_apply_reap_done(struct efs_kv *kv, efs_ino_t ino, uint64_t gen);

/* Select at most eight exact keys. Selection may use a lagging view: apply
 * rechecks each key, and BUSY preserves the lane until a later proposal. */
#define EFS_META_SWEEP_BATCH_MAX 8u
int efs_meta_lane_sweep_select(struct efs_kv *, efs_ino_t, uint64_t, uint8_t,
                               uint32_t *, uint32_t *);
int efs_meta_apply_lane_sweep_batch(struct efs_kv *, efs_ino_t, uint64_t,
                                    uint8_t, const uint32_t *, uint32_t);
int efs_meta_apply_lane_sweep_reaped(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                                     uint8_t lane, const uint32_t *indices,
                                     uint32_t n);

/* Immutable, bounded append cleanup keys for replay-safe reap progress. */
#define EFS_META_REAP_BATCH_MAX 8u
#define EFS_META_REAP_KEY_MAX 31u
struct efs_meta_reap_key { uint8_t len; uint8_t key[EFS_META_REAP_KEY_MAX]; };
int efs_meta_reap_select(struct efs_kv *, efs_ino_t, uint64_t,
                          struct efs_meta_reap_key *, uint32_t *);
int efs_meta_apply_reap_batch(struct efs_kv *, efs_ino_t, uint64_t,
                               const struct efs_meta_reap_key *, uint32_t);

struct efs_gc_ack_item {
    efs_ino_t ino;
    uint64_t gen;
    uint32_t ci;
    uint8_t lane;
    uint8_t frag; /* index into the record's nodes[]/checksums[] */
};

/* EFS_MD_CMD_GC_ACK: fragment `frag` of each item was deleted (or was
 * already gone) on its target node. Sets the ack bit; when all
 * EFS_NUM_FRAGMENTS bits are set the GC record is deleted. Missing records
 * are skipped (replay after retirement). At most EFS_META_GC_ACK_MAX items
 * per entry (was 16; entries written before Sep 30 2026 are all under it). */
#define EFS_META_GC_ACK_MAX 128
int efs_meta_apply_gc_ack(struct efs_kv *kv, const struct efs_gc_ack_item *it,
                          uint32_t n);

/* D26: per-anchor pending-GC watermark. The apply bumps it where a GC
 * record is queued (gc_queue) and lowers it where one retires
 * (gc_ack_apply), so the leader's frag pass costs one peek when the
 * anchor has nothing to collect instead of a full prefix scan. The count
 * is in-memory and starts unknown (-1 from peek): the GC thread derives
 * it once from a prefix scan (recovery, snapshot import) and the apply
 * keeps it in step from then on. Deltas while unknown accumulate so the
 * derive can fold them in. Notes can lead staged rows; abort invalidates
 * both hints. After a successful apply, drift is upward (an extra bounded
 * scan), never below the live record count. */
void efs_meta_gc_pending_note(uint32_t anchor, int delta);
int64_t efs_meta_gc_pending_peek(uint32_t anchor);
void efs_meta_gc_pending_derived(uint32_t anchor, uint64_t n);
void efs_meta_gc_pending_invalidate(uint32_t anchor);
/* begin: just before the derive scan, drop inserts the scan counts itself
 * (all but the latest apply's). apply_start: each apply, under the KV
 * writers lock; it also marks the apply for the degraded count's begin. */
void efs_meta_gc_pending_begin(uint32_t anchor);
void efs_meta_gc_pending_apply_start(void);
/* After an LSM scope abort or failed commit, before the next apply: forget
 * both hints and reject any in-flight derive. One thread owns each
 * begin/scan/derived sequence; a cancelled derive requires a fresh begin.
 * A command-level refusal committed with its cursor is not an abort. */
void efs_meta_gc_pending_apply_abort(void);
/* W154: degraded-mark count per anchor, same rules as the GC watermark
 * (-1 unknown; overshoots only; zero_if clamps after an empty scan). */
int64_t efs_meta_degraded_count_peek(uint32_t anchor);
void efs_meta_degraded_count_derived(uint32_t anchor, uint64_t n);
void efs_meta_degraded_count_invalidate(uint32_t anchor);
void efs_meta_degraded_count_begin(uint32_t anchor);
int efs_meta_degraded_count_zero_if(uint32_t anchor, int64_t expect);
/* Clamp an upward drift: the GC thread calls this after a pass scanned
 * the anchor's whole prefix and found nothing. Fails (returns 0) if a
 * note raced the scans, so a live record is never zeroed away. */
int efs_meta_gc_pending_zero_if(uint32_t anchor, int64_t expect);

/* O_APPEND: serialized EOF reservation on the inode shard, then ordinary
 * distributed publish. `op` is required (I16: a retried reserve must recover
 * the same offset). `coord` is the same getattr collect so pending reductions
 * count as EOF. */
#define EFS_META_APPEND_COMPLETED    1
#define EFS_META_APPEND_ABORTED_HOLE 2
#define EFS_META_APPEND_FENCED_HOLE  3

int efs_meta_apply_append_reserve(struct efs_kv *kv, efs_ino_t ino, uint64_t len,
                                  const struct efs_opid *op,
                                  efs_txn_coord_fn coord, void *ctx,
                                  uint64_t *off_out);
/* Durable append path: receipt and reservation commit in one batch on the
 * inode shard. ACK retires only client-known results; retired retries fail
 * closed. Window exhaustion refuses admission before moving the cursor.
 * Production wiring must carry q unchanged across retries. */
int efs_meta_apply_append_reserve_durable(struct efs_kv *, efs_ino_t, uint64_t,
                                         const struct efs_opid_req *,
                                         efs_txn_coord_fn, void *, uint64_t *);
int efs_meta_append_result(struct efs_kv *, efs_ino_t, uint64_t,
                           const struct efs_opid_req *, uint64_t *);
int efs_meta_apply_append_resolve(struct efs_kv *kv, efs_ino_t ino, uint64_t off,
                                  int outcome);
/* Hosted path has no op-id yet (zero UUID). The reserved eof rides the
 * apply-result ring extra, not a post-wait watermark read. nopen==0
 * means no burst. */
int efs_meta_apply_append_state(struct efs_kv *kv, efs_ino_t ino,
                                uint64_t *watermark, uint64_t *frontier,
                                uint32_t *nopen);
/* OPEN reservations only. *n is capacity in, count out (capped). */
int efs_meta_apply_append_open(struct efs_kv *kv, efs_ino_t ino, uint64_t *offs,
                               uint64_t *lens, uint32_t *n);
/* The highest OPEN reservation of ino and its owner; *found 0: none. */
int efs_meta_append_last_open(struct efs_kv *, efs_ino_t, uint64_t *generation, uint64_t *offset,
    struct efs_opid *owner, unsigned *found);
/* K155: the distinct sessions with OPEN rows, at most *n (capacity in, count
 * out); *more=1 when others exist; *nopen = all OPEN rows. Read-only. */
int efs_meta_apply_append_holders(struct efs_kv *kv, efs_ino_t ino,
                                  struct efs_append_holder *out, uint32_t *n,
                                  uint8_t *more, uint32_t *nopen);
/* Select one exact old-session OPEN reservation (the highest of the first file that has one); requires durable
 * local floor.
 * Caller must prove global revocation and hold fresh authoritative views.
 * Fixed memory, streaming scan; not a whole-shard CPU deadline guarantee. */
int efs_meta_append_session_next(struct efs_kv *, uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch,
    efs_ino_t *ino, uint64_t *generation, uint64_t *offset, unsigned *found);
/* Bounded revoked append result retirement: at most eight DONE rows or one
 * exact receipt. Global revocation/fresh views are caller obligations. Local
 * rejection floor is retained. Foreign OPEN work defers, never gets discarded. */
/* Read-only (A11 finding 1): *idle=1 when neither efs_meta_append_session_next
 * nor efs_meta_retire_append_session has anything left for uuid/epoch on
 * shard, exactly the state in which the APPEND_NEXT cleanup step answers
 * empty. Same caller obligations as those two. */
int efs_meta_append_session_idle(struct efs_kv *, uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch, int *idle);
/* K42: why a revoked-session append cleanup step answered BUSY without
 * committing anything (*wait), so the caller may repeat the same step:
 * OPEN      another session's OPEN reservation on the inode (its close
 *           REPORT resolves it; foreign work is never discarded);
 * FRONTIER  a DONE row of this session is past the published size, which
 *           the earlier OPEN reservations' REPORTs advance;
 * ABORTED   a PREPARE lost its lock/guard to a concurrent append, so COMMIT
 *           was never proposed (nothing applies, even when the
 *           coordinator's own DECIDE ABORT failed and a finisher decides);
 * GONE      retired: the inode is gone and REAP_MULTI still owes its rows. The
 *           steps no longer wait for the reaper (one queue for every dead
 *           inode; they delete this session's rows themselves), so nothing
 *           produces it; the client still recognises the certificate.
 * NONE with BUSY is not definite (e.g. an unacknowledged COMMIT). */
enum {
    EFS_META_APPEND_WAIT_NONE = 0,
    EFS_META_APPEND_WAIT_OPEN,
    EFS_META_APPEND_WAIT_FRONTIER,
    EFS_META_APPEND_WAIT_ABORTED,
    EFS_META_APPEND_WAIT_GONE,
};
/* The stage of the last revoked-session append cleanup step on this thread
 * ("select", "floor", "capture", "barrier-collect", "prepare", "commit"),
 * for the server's line about a BUSY it cannot certify. */
extern __thread const char *efs_meta_append_cleanup_why;
int efs_meta_retire_append_session(struct efs_kv *, uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch,
    const struct efs_txid *, const struct efs_meta_append_ops *, void *ctx,
    unsigned *progress, unsigned *wait);
int efs_meta_finish_append_fenced(struct efs_kv *, efs_ino_t, uint64_t generation,
    uint64_t offset, const uint8_t uuid[EFS_OPID_UUID_LEN], uint32_t epoch,
    const struct efs_txid *, const struct efs_meta_append_ops *, void *ctx,
    unsigned *wait);
/* K15/W64 cleanup-append under a live owner: retire the exact identity q
 * whose reserve outcome the client never learned. Decide-once at the
 * receipt: the identity's result becomes STALE, so a delayed reserve or a
 * replay never allocates or learns an offset. A still-OPEN reservation of q
 * resolves ABORTED_HOLE (*retired = 1) and the frontier passes it; a
 * completion already in the log is left alone. Repeating it is a no-op.
 * The owner must be established on the inode shard (a fenced owner is
 * cleaned by efs_meta_finish_append_fenced). One exact-image transaction. */
int efs_meta_abandon_append(struct efs_kv *, efs_ino_t, uint64_t len,
    const struct efs_opid_req *q, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx, unsigned *retired);
/* K137 fence of a refused reserve: as the abandon, but an applied receipt of
 * the same length is left alone and reported (*retired = 2) so the caller can
 * replay the identity and learn the offset; no hole is made. */
int efs_meta_fence_append(struct efs_kv *, efs_ino_t, uint64_t len,
    const struct efs_opid_req *q, const struct efs_txid *,
    const struct efs_meta_append_ops *, void *ctx, unsigned *retired);
/* Resolve OPEN reservations of (uuid, epoch) on this shard as FENCED_HOLE
 * (I23 / §7.3). Called from LEASE_DROP after the revocation barrier. */
int efs_meta_apply_append_drop_session(struct efs_kv *kv, uint32_t shard,
                                       const uint8_t uuid[EFS_OPID_UUID_LEN],
                                       uint32_t epoch);
/* Resolve every OPEN reservation on ino as ABORTED_HOLE. Called on the
 * last-lease edge: the reserving writer is gone, so the range becomes a
 * committed zero hole and the append frontier can settle (§7.3). */
int efs_meta_apply_append_drain_file(struct efs_kv *kv, efs_ino_t ino);
int efs_meta_apply_get_chunk(struct efs_kv *kv, efs_ino_t ino, uint32_t chunk_index,
                             struct efs_meta_chunk *out);
/* Deltas layered on the base image. *n is the count (capped by `cap`).
 * *newest is the last delta's seq, or 0 when there are none. NOT_FOUND
 * when the chunk row itself is absent. */
/* One KV get: 1 when the row already holds this publish, 0 when it does
 * not, NOT_FOUND when the chunk row is absent. A full image
 * (span_len == 0) is held when `gen` is the base generation. A span is
 * held when a trailer entry has `gen` AND the same [off,len) (or is a
 * len-0 tombstone of it). Gen alone is not identity: the object name is
 * a content hash, and two clients that merge to the same image PUT one
 * object under two ranges (IOR hard 9x4, Sep 30: the second range was
 * "held" and never recorded). *committed (optional) gets the base
 * generation. The caller supplies the inode generation. */
int efs_meta_apply_chunk_holds(struct efs_kv *kv, efs_ino_t ino,
                               uint64_t inode_gen, uint32_t chunk_index,
                               uint64_t gen, uint32_t span_off,
                               uint32_t span_len, uint64_t *committed);
int efs_meta_apply_get_chunk_deltas(struct efs_kv *kv, efs_ino_t ino,
                                    uint32_t chunk_index,
                                    struct efs_meta_delta *out, uint32_t cap,
                                    uint32_t *n, uint64_t *newest);
int efs_meta_apply_get_chunk_row(struct efs_kv *kv, efs_ino_t ino,
                                 uint64_t inode_gen, uint32_t chunk_index,
                                 struct efs_meta_chunk *out,
                                 struct efs_meta_delta *ds, uint32_t cap,
                                 uint32_t *n, uint64_t *newest);
uint64_t efs_meta_candidate_gen(const uint8_t uuid[16], uint32_t session_epoch,
                                uint64_t seq, uint32_t chunk_index,
                                uint32_t retry);
int efs_meta_apply_check(struct efs_kv *kv);
int efs_meta_pack_inode(const struct efs_meta_row *r, uint8_t *out, uint32_t cap);
int efs_meta_unpack_inode(const uint8_t *p, uint32_t n, struct efs_meta_row *r);
int efs_meta_pack_dentry(const struct efs_meta_dentry *d, uint8_t *out,
                         uint32_t cap);
int efs_meta_unpack_dentry(const uint8_t *p, uint32_t n, struct efs_meta_dentry *d);
/* Called only under serialized transaction apply, before dependent rows.
 * Stores the ordinary EXCL allocator intent; host reads its owned watermark. */
int efs_meta_apply_alloc_prepare(struct efs_kv *, const struct efs_txid *,
                                  const struct efs_txn_parts *, const uint8_t *, uint32_t);
int efs_meta_apply_peek_alloc(struct efs_kv *kv, uint32_t shard, efs_ino_t *next);
/* HASHED/SPLITTING dest CREATE: pack the dir-lane MAX stamp that lives on
 * the dentry shard so the parent leader is not on the create path. */
int efs_meta_stamp_dir_lane(struct efs_kv *kv, const struct efs_meta_row *dir,
                            const char *name, uint64_t now, uint8_t *key,
                            uint32_t *klen, uint8_t *val, uint32_t cap);

#endif
