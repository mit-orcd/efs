#ifndef EFS_TXN_H
#define EFS_TXN_H

#include "efs/byteorder.h"
#include "efs/common.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/opid.h"
#include "efs/fence_view.h"
#include <string.h>

/* Cross-shard transaction SM (architecture.md §7.2 / §10 step 7).
 * Pure: one KV per participant, no sockets. PREPARE is no-wait
 * (conflict → BUSY). Visibility is at the coordinator's durable
 * decision (I17). cannot-establish-authority is EFS_ERR_IO, never
 * absence (I9). Re-prepare / re-decide / re-resolve are idempotent
 * (I16). */

#define EFS_TXN_ID_LEN   16
/* Namespace work can require 64 directory lanes, 64 ancestry shards,
 * and fixed parent/dentry/op-id participants. Preserve every predicate.
 * The one-byte wire count remains unchanged; older binaries must not
 * participate in transactions exceeding their 64-participant capacity. */
#define EFS_TXN_MAX_PART 144
#define EFS_TXN_DROP_ITEMS 32u /* one DROP batch; a longer DROP pages inside the same apply */
/* RESOLVE builds one batch, grown EFS_TXN_RESOLVE_BLOCK items at a time. One record costs it at most
 * EFS_TXN_RECORD_APPLY_KEYS keys (row, version, orphan, the record's delete). The coordinator refuses to stage more
 * than EFS_TXN_APPLY_RECORDS records of one transaction, so no entry of it outgrows the apply scope. */
#define EFS_TXN_RESOLVE_BLOCK 48u
#define EFS_TXN_RECORD_APPLY_KEYS 4u
#define EFS_TXN_APPLY_RECORDS (EFS_KV_APPLY_KEYS / EFS_TXN_RECORD_APPLY_KEYS)
#define EFS_TXN_NAMESPACE_MAX_PART EFS_TXN_MAX_PART
#define EFS_TXN_PARTS_BYTES (1u + 4u * EFS_TXN_MAX_PART)
#define EFS_TXN_BASE_VALUE_MAX (24u + 24u * EFS_FENCE_HISTORY_MAX) /* a full fence history */
/* Atomic symlink targets; larger intents require the SYMLINK reader bit. */
#define EFS_TXN_VALUE_MAX 4095u
#define EFS_TXN_RECORD_MAX (16u + EFS_TXN_PARTS_BYTES + 14u + EFS_TXN_VALUE_MAX)
/* Largest PREPARE: command/kind/txid, participants, key and exact CAS pair. */
#define EFS_TXN_PREPARE_MAX (18u + EFS_TXN_PARTS_BYTES + 2u + EFS_KV_KEY_MAX + 13u + 2u * EFS_TXN_VALUE_MAX)
#define EFS_TXN_ABSENT UINT32_MAX

#define EFS_TXN_EXCL       1
#define EFS_TXN_REDUCE     2 /* lane MAX triple (+ mtime_gen), seq++ */
#define EFS_TXN_GUARD      3
#define EFS_TXN_REDUCE_INO 4 /* inode-row delta: nlink/nents +-, times MAX,
                              * used_shards OR (§7.2 parent-row reductions) */
#define EFS_TXN_REDUCE_ADD 5 /* u64 add (dseq emptiness witness bump) */
#define EFS_TXN_REDUCE_OPID 6 /* op-id window: ack + record one verdict
                               * (I16 for the txn directory ops; the key
                               * is efs_kv_key_opid on a participant) */

/* Exact-byte CAS PREPARE for rows also mutated by unversioned applies.
 * The durable intent is the existing EXCL format. */
#define EFS_TXN_EXCL_VALUE 7
#define EFS_TXN_CONTENT_FENCE 8 /* atomic inode/lane stamp + history pair */
#define EFS_TXN_LANE_BOOTSTRAP 10 /* inode guard + lane authority adoption */
/* Shared exact-value GUARD (K129 round 3): the row must hold `expected` now and
 * no exclusive intent may be prepared over it until the decision. Guards of
 * different transactions coexist; any EXCL prepare on the key conflicts with
 * them (guards_conflict). A session fence is not an EXCL: it is a plain log
 * write of the row that efs_txn_key_guarded refuses (BUSY) until every holder
 * has resolved (src/meta/session.c store_local). */
#define EFS_TXN_GUARD_VALUE 13
#define EFS_TXN_RESERVED_9 9 /* reserved: PREPARE refuses it; never reuse */
/* K205: EXCL_VALUE and GUARD_VALUE that a late copy cannot apply after the verdict, for a coordinator that may send
 * a PREPARE twice. The coordinator shard is the inode's. A key in the coordinator's group is refused (STALE) once the
 * transaction has a verdict, live, retired or under the reclaim floor. A key of the other group, which cannot read
 * it, is accepted only as a lane row whose new bytes raise `seq` or the append bar's counter and lower neither (else
 * PROTO), so a copy after COMMIT never matches. */
#define EFS_TXN_EXCL_VALUE_ONCE 14
#define EFS_TXN_GUARD_VALUE_ONCE 15
/* K218: REDUCE_OPID that a late copy cannot apply after the verdict, as the kinds above: the utimens() receipt. Its
 * key must lie in the coordinator's group (else PROTO). Pending ones do not refuse each other. */
#define EFS_TXN_REDUCE_OPID_ONCE 16
/* W77: one chunk's publication staged under the request-wide decision
 * (chunk key), or the FileID truncate pin (inode key). meta_apply.h. */
#define EFS_TXN_ALLOC_INODE 12 /* apply selects and exclusively reserves one inode */
#define EFS_TXN_PUBLISH 11

#define EFS_TXN_UNDECIDED 0
#define EFS_TXN_COMMIT    1
#define EFS_TXN_ABORT     2

#define EFS_TXN_PUT 0
#define EFS_TXN_DEL 1

struct efs_txid {
    uint8_t bytes[EFS_TXN_ID_LEN];
};

struct efs_txn_parts {
    uint8_t n;
    uint32_t shard[EFS_TXN_MAX_PART];
};

/* A committed reduction carries times only (D25 §8.1): no reduction may move
 * an EOF, so a lane's max_end changes only through the lane's own entries,
 * which go through the epoch adoption rule. max_end is filled by the readers
 * from the materialized lane value; a reduction with max_end != 0 is refused. */
struct efs_txn_reduce {
    uint64_t max_end;
    uint64_t max_mtime;
    uint64_t max_ctime;
    uint64_t mtime_gen; /* MAX; a dir-lane stamp re-tags the lane after utimens */
};

/* Commutative parent-row update (§7.2). A directory's home row is written
 * by every create/unlink/mkdir/rmdir/link/rename under it, from the
 * same-group log path AND from cross-group transactions. As an EXCL part
 * the txn carried a full row image from its read snapshot and CAS'd the
 * row's version — but the log path writes the row unversioned, so a txn
 * that read before a log-path apply still prepared at the old version,
 * won, and overwrote the apply (IO-500 mdtest, Sep 20: parent nlink=2 with
 * three live subdirectories, every further rmdir EIO). Two txns on the same
 * parent also serialized on that CAS (one STALE, 50 ms × 2ⁿ retry). As a
 * REDUCE the txn carries only what it changes; resolve folds the delta into
 * the row as it is THEN, so it commutes with the log path and with every
 * other reduce, and nothing in one directory conflicts unless it is the
 * same name. */
struct efs_txn_ino_delta {
    int32_t d_nlink;
    int32_t d_nents;          /* LOCAL child count; may flip layout to SPLITTING */
    uint64_t max_mtime;
    uint64_t max_ctime;
    uint64_t or_used_shards;
    efs_ino_t set_parent;     /* 0 = unchanged (rename moves the inode) */
    int32_t d_pver;           /* directory parent_version counter (rename) */
};

struct efs_meta_row;
void efs_txn_ino_fold(struct efs_meta_row *r, const struct efs_txn_ino_delta *d);

/* Wire payload sizes of the PREPARE kinds (after the key). */
#define EFS_TXN_REDUCE_WIRE     24 /* max_mtime, max_ctime, mtime_gen (BE) */
/* Record bytes one reduction read collects from a key before it answers
 * EFS_ERR_BUSY and logs reduce-collect-over (1699 records at the largest, 21399
 * at two participants). Only name operations in a spread directory leave these
 * records, one per lane each, gone when the operation resolves or drops. */
#define EFS_TXN_RED_COLLECT_MAX (1u << 20)
#define EFS_TXN_REDUCE_INO_WIRE 48
#define EFS_TXN_REDUCE_ADD_WIRE 8
#define EFS_TXN_REDUCE_OPID_WIRE 36 /* seq, rc, ino, extra, ack (BE) */
#define EFS_TXN_GUARD_WIRE      8

/* Coordinator = parts.shard[hash(txid) % n] (§7.2). */
uint32_t efs_txn_hash(const struct efs_txid *t);
uint32_t efs_txn_coordinator(const struct efs_txid *t,
                             const struct efs_txn_parts *p);

int efs_txn_ver_get(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                    uint64_t *ver);

int efs_txn_prepare_excl(struct efs_kv *kv, const struct efs_txid *t,
                         const struct efs_txn_parts *p, const uint8_t *key,
                         uint32_t klen, uint64_t expected_ver, int op,
                         const uint8_t *new_val, uint32_t nlen);
/* expected_len == EFS_TXN_ABSENT means the key must be absent; zero
 * means an existing empty value. Caller serializes on the participant log.
 * A matching outstanding intent is idempotent; a changed replacement or
 * participant list for that intent is STALE. The coordinator
 * must not reuse a completed txid for a different operation. Writers must
 * honor EXCL intents before mutating any protected key. */
int efs_txn_prepare_excl_value(struct efs_kv *kv, const struct efs_txid *t,
                               const struct efs_txn_parts *p, const uint8_t *key,
                               uint32_t klen, const uint8_t *expected_value,
                               uint32_t expected_len, int op,
                               const uint8_t *new_value, uint32_t new_len);
/* Read only this transaction's exact EXCL PUT intent; another owner is BUSY.
 * NOT_FOUND means no intent, never a transaction decision. */
int efs_txn_owned_excl(struct efs_kv *, const struct efs_txid *,
                        const struct efs_txn_parts *, const uint8_t *, uint32_t,
                        uint8_t *, uint32_t *);
/* Wire: op:u8, expected_len:u32, new_len:u32, expected bytes, new bytes;
 * lengths are big-endian; ABSENT contributes no expected bytes. */
int efs_txn_encode_excl_value(uint8_t *out, uint32_t cap, uint32_t *len,
                              const uint8_t *expected_value,
                              uint32_t expected_len, int op,
                              const uint8_t *new_value, uint32_t new_len);

struct efs_txn_value_cas {
    const uint8_t *key;
    uint32_t klen;
    const uint8_t *expected_value;
    uint32_t expected_len;
    int op;
    const uint8_t *new_value;
    uint32_t new_len;
};
/* One authority's stamp/history pair: at most two distinct keys on the
 * same participant shard. Validation/conflict failure installs neither;
 * storage failure leaves the KV unchanged. Existing matching intents are
 * retained. Caller owns participant-log serialization. */
int efs_txn_prepare_excl_pair(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p,
                              const struct efs_txn_value_cas *requests,
                              uint32_t count);
/* Same atomic validation, up to three distinct keys on one shard. */
int efs_txn_prepare_excl_batch(struct efs_kv *kv, const struct efs_txid *t,
                               const struct efs_txn_parts *p,
                               const struct efs_txn_value_cas *requests,
                               uint32_t count);

/* Shared guard on the exact bytes of `key` (see EFS_TXN_GUARD_VALUE): STALE if
 * the row differs, BUSY while another transaction holds an exclusive intent or
 * a pending reduce on it. Many transactions may hold it at once. */
int efs_txn_prepare_guard_value(struct efs_kv *kv, const struct efs_txid *t,
                                const struct efs_txn_parts *p, const uint8_t *key,
                                uint32_t klen, const uint8_t *expected, uint32_t en);
int efs_txn_prepare_guard(struct efs_kv *kv, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, uint64_t observed_ver);
int efs_txn_prepare_reduce(struct efs_kv *kv, const struct efs_txid *t,
                           const struct efs_txn_parts *p, const uint8_t *key,
                           uint32_t klen, const struct efs_txn_reduce *red);
int efs_txn_prepare_ino_delta(struct efs_kv *kv, const struct efs_txid *t,
                              const struct efs_txn_parts *p, const uint8_t *key,
                              uint32_t klen, const struct efs_txn_ino_delta *d);
int efs_txn_prepare_add(struct efs_kv *kv, const struct efs_txid *t,
                        const struct efs_txn_parts *p, const uint8_t *key,
                        uint32_t klen, uint64_t add);
/* Op-id window record (key = efs_kv_key_opid on a participant shard):
 * COMMIT folds `ack` and the verdict for q->id.seq into the window as it
 * is then (efs_opid_fold); ABORT drops the record, nothing committed. */
int efs_txn_prepare_opid(struct efs_kv *kv, const struct efs_txid *t,
                         const struct efs_txn_parts *p, const uint8_t *key,
                         uint32_t klen, const struct efs_opid_req *q,
                         const struct efs_opid_reply *reply);
int efs_txn_drop(struct efs_kv *kv, const struct efs_txid *t, uint32_t shard);
/* Every transaction record value starts with [txid:16][n:1][shard:4 BE]*n.
 * Pack returns the head length or a negative error; parse sets *used. */
int efs_txn_record_head_pack(uint8_t *out, uint32_t cap, const struct efs_txid *t,
                             const struct efs_txn_parts *p);
int efs_txn_record_head_parse(const uint8_t *in, uint32_t n, struct efs_txid *t,
                              struct efs_txn_parts *p, uint32_t *used);

/* BUSY if any transaction holds an EXCL intent or a pending reduce on
 * `key`; EFS_OK when the key is free. The log path calls this before it
 * DELETEs a row (rmdir / last unlink) or otherwise depends on a row no
 * transaction is in the middle of changing — the same rule the txn layer
 * applies to itself ("PREPARE is no-wait, conflict → BUSY"). */
/* Only an EXCL intent blocks ordinary applied writes; namespace REDUCEs
 * intentionally commute with them. Does not consult a remote coordinator. */
/* BUSY while any shared predicate guard protects this key. */
int efs_txn_key_guarded(struct efs_kv *,const uint8_t *,uint32_t);
int efs_txn_key_exclusive(struct efs_kv *kv, const uint8_t *key, uint32_t klen);

int efs_txn_key_busy(struct efs_kv *kv, const uint8_t *key, uint32_t klen);
/* A stored exclusive intent's operation: 1 PUT, 0 DEL, EFS_ERR_PROTO when it does not decode. */
int efs_txn_intent_is_put(const uint8_t *val, uint32_t vlen);
/* Receipt-window probe: an EXCL intent, this sequence's pending verdict,
 * or a pending ACK covering it is BUSY. Other sequences commute and cannot
 * answer or reclaim this identity. Malformed/overfull scans fail closed. */
int efs_txn_opid_busy(struct efs_kv *, const uint8_t *, uint32_t, uint64_t seq);

/* Current value of a dseq witness (0 when absent). GUARDs on a DSEQ key
 * compare this value, not the version sidecar: the witness is bumped by
 * log-path applies and REDUCE_ADD folds, neither of which is versioned. */
int efs_txn_dseq_observe(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                         uint64_t *seq);

/* Is `kind` a PREPARE kind efs_txn_apply_prepare has a case for? Any other stops the group at apply (W127). */
static inline int efs_txn_kind_known(int kind)
{
    return kind >= EFS_TXN_EXCL && kind <= EFS_TXN_REDUCE_OPID_ONCE;
}

/* A shard's allocator row, the only key an ALLOC_INODE PREPARE may name. */
static inline int efs_txn_alloc_key_ok(const uint8_t *key, uint32_t klen)
{
    return key && klen == 3 && key[2] == EFS_KV_KIND_ALLOC &&
           (((uint32_t)key[0] << 8) | key[1]) <= EFS_KV_SHARD_MASK;
}

struct efs_txn_prepare_cmd {
    struct efs_txid t;
    struct efs_txn_parts p;
    const uint8_t *key, *pay;
    uint32_t klen, plen;
    int kind;
};

/* The PREPARE command [tag][kind][txid:16][n:1][shard:4]*n[klen:2][key][payload], decoded for the apply and the
 * proposal gate alike, so a command whose bytes would stop the group at apply (W127) is refused before the log:
 * EFS_ERR_UNSUPPORTED for a short frame, a participant count or key length out of range, an unknown kind, or an
 * ALLOC_INODE with a payload or another key than an allocator row. A payload another kind rejects is a verdict
 * (PROTO), not a stop. */
static inline int efs_txn_prepare_decode(const uint8_t *cmd, uint32_t clen, struct efs_txn_prepare_cmd *c)
{
    uint32_t off = 19, i;

    memset(c, 0, sizeof(*c));
    if (clen < off || !cmd[18] || cmd[18] > EFS_TXN_MAX_PART || clen < off + 4u * cmd[18] + 2u)
        return EFS_ERR_UNSUPPORTED;
    c->kind = cmd[1];
    memcpy(c->t.bytes, cmd + 2, 16);
    c->p.n = cmd[18];
    for (i = 0; i < c->p.n; i++, off += 4)
        c->p.shard[i] = efs_load_be32(cmd + off);
    c->klen = ((uint32_t)cmd[off] << 8) | cmd[off + 1];
    off += 2;
    if (c->klen > EFS_KV_KEY_MAX || clen - off < c->klen)
        return EFS_ERR_UNSUPPORTED;
    c->key = cmd + off;
    c->pay = c->key + c->klen;
    c->plen = clen - off - c->klen;
    if (!efs_txn_kind_known(c->kind) ||
        (c->kind == EFS_TXN_ALLOC_INODE && (c->plen || !efs_txn_alloc_key_ok(c->key, c->klen))))
        return EFS_ERR_UNSUPPORTED;
    return EFS_OK;
}

/* Wire encoders for the reduce PREPARE payloads (big-endian; the sizes are
 * EFS_TXN_*_WIRE) and the shared decoder both the server and the simulator
 * apply through, so the format lives in one place. `pay`/`plen` is the
 * PREPARE command after the key. */
void efs_txn_encode_reduce(uint8_t out[EFS_TXN_REDUCE_WIRE],
                           const struct efs_txn_reduce *red);
void efs_txn_encode_ino_delta(uint8_t out[EFS_TXN_REDUCE_INO_WIRE],
                              const struct efs_txn_ino_delta *d);
void efs_txn_encode_add(uint8_t out[EFS_TXN_REDUCE_ADD_WIRE], uint64_t add);
void efs_txn_encode_opid(uint8_t out[EFS_TXN_REDUCE_OPID_WIRE],
                         const struct efs_opid_req *q,
                         const struct efs_opid_reply *reply);
int efs_txn_apply_prepare(struct efs_kv *kv, int kind, const struct efs_txid *t,
                          const struct efs_txn_parts *p, const uint8_t *key,
                          uint32_t klen, const uint8_t *pay, uint32_t plen);

/* Decision record lifecycle (transactions.md "GC", W83).
 *
 * DECIDE writes the live record [dec:1][n:1][shard:4]*n under
 * EFS_KV_KIND_DECISION on the coordinator shard; it carries the
 * participant set so the sweeper can re-drive RESOLVEs for a decision
 * whose proposer died before retiring it. A live record is never deleted
 * by age or by locally visible state.
 *
 * RETIRE is a Raft command proposed only after every participant's
 * RESOLVE returned an OK verdict from its group's apply. Its apply
 * compacts the live record into a retired tombstone [dec:1][retire_ns:8]
 * (EFS_KV_KIND_DECISION_RETIRED) that still answers with the verdict, and
 * reclaims at most EFS_TXN_RETIRE_SCAN tombstones retired at least
 * EFS_TXN_DECISION_RETAIN_NS before the command's own clock, resuming from
 * a per-shard cursor in the KV (EFS_KV_KIND_DECISION_CURSOR). Every
 * replica evaluates the same command against the same applied state at the
 * same log index, so all delete the same keys at the same position.
 *
 * The same state record keeps the shard's reclaim floor: the largest txid
 * creation time (efs_txid_ns, bytes 0..7 as the host mints them) of any
 * reclaimed tombstone. A decision that is neither live nor retired and
 * whose txid is not newer than the floor is UNKNOWN: lookups return
 * EFS_ERR_STALE, which readers refuse as retryable BUSY (never the old
 * value), and DECIDE refuses STALE so a reclaimed verdict is never
 * re-minted with the opposite outcome. The rule reads only replicated
 * state, so it is deterministic inside apply. A transaction whose txid
 * time trails the floor (clock skew beyond the retention) cannot decide
 * and is aborted by recovery: fail-closed. */
#define EFS_TXN_DECISION_RETAIN_NS (60ull * 1000000000ull)
#define EFS_TXN_RETIRE_SCAN 32u
#define EFS_TXN_DECISION_LIVE_MAX (2u + 4u * EFS_TXN_MAX_PART)

uint64_t efs_txid_ns(const struct efs_txid *t);
/* 1 when 1 <= n <= EFS_TXN_MAX_PART, every shard id is in range and none
 * repeats: the structural rule for a logged participant list. */
int efs_txn_parts_valid(const struct efs_txn_parts *p);

/* Idempotent for the same verdict (live or retired); PROTO for a different
 * one; STALE when the decision is unknown (see above). The replicated
 * DECIDE carries the participants; efs_txn_decide records none (n = 0:
 * never swept, retired only by an explicit RETIRE). */
int efs_txn_decide_parts(struct efs_kv *kv, uint32_t coord_shard,
                         const struct efs_txid *t,
                         const struct efs_txn_parts *parts, int decision);
int efs_txn_decide(struct efs_kv *kv, uint32_t coord_shard,
                   const struct efs_txid *t, int decision);
/* K121 stage 2: the decision record of t as ONE KV item, so that a state-machine
 * entry which is itself the decision writes it in the same batch as its effect
 * (the transaction's COMMIT is then exactly "that entry applied"). `key` holds
 * KV key bytes and `val` EFS_TXN_DECISION_LIVE_MAX bytes of caller storage. OK:
 * *present = 0 and *it is the item to write, or *present = EFS_TXN_COMMIT or
 * EFS_TXN_ABORT (the verdict already recorded, no item: the caller compares it
 * with what it wants; efs_txn_decide_parts answers PROTO for a different one).
 * STALE: the verdict was reclaimed and is never minted again. */
int efs_txn_decision_item(struct efs_kv *kv, uint32_t coord_shard,
                          const struct efs_txid *t,
                          const struct efs_txn_parts *parts, int decision,
                          struct efs_kv_item *it, uint8_t *key, uint8_t *val,
                          int *present);
/* The verdict of a live or retired record; NOT_FOUND when undecided;
 * STALE when unknown (retired and reclaimed). */
int efs_txn_decision_get(struct efs_kv *kv, uint32_t coord_shard,
                         const struct efs_txid *t, int *decision);
/* RETIRE apply. OK when the record is now retired (idempotent), NOT_FOUND
 * when no live or retired record exists (nothing is minted). */
int efs_txn_retire(struct efs_kv *kv, uint32_t coord_shard,
                   const struct efs_txid *t, uint64_t now_ns);

/* Live (unretired) decisions of one coordinator shard with their
 * participant sets: the sweeper re-drives RESOLVE for the old ones, then
 * RETIRE.
 *
 * The scan is resumable (R2): one call examines at most `work` keys of
 * the shard's live-decision prefix (on an LSM store merged keys count,
 * deletion tombstones included, so retired history cannot make a call
 * unbounded), starting strictly after sc->cursor, and returns at most
 * `cap` well-formed records. It resumes after the last key it consumed;
 * reaching the end of the prefix resets the cursor (wraparound), so every
 * live decision is returned within a bounded number of calls however many
 * of the earlier ones stay live. A record the caller fails to retire is
 * simply met again on a later round. The cursor is a caller-owned hint
 * (the leader's sweep state, not replicated): a fresh one (zeroed) starts
 * at the prefix beginning, after a restart or a leadership change. */
struct efs_txn_decision_rec {
    struct efs_txid t;
    struct efs_txn_parts parts;
    int decision;
};
struct efs_txn_decision_scan {
    uint8_t cursor[EFS_KV_KEY_MAX];
    uint32_t cursor_len;      /* 0: the next call starts at the beginning */
    uint64_t visited, wraps;  /* totals over calls */
};
/* What one call saw. complete: it started at the prefix beginning and
 * reached its end, so `live` counts every live decision of the shard. */
struct efs_txn_decision_page {
    uint32_t live, visited;
    int from_start, complete;
};
int efs_txn_scan_decisions(struct efs_kv *kv, uint32_t shard,
                           struct efs_txn_decision_scan *sc, uint32_t work,
                           struct efs_txn_decision_rec *out, uint32_t cap,
                           uint32_t *n, struct efs_txn_decision_page *pg);
/* Diagnostics and tests: live and retired record counts on one shard. */
int efs_txn_decision_count(struct efs_kv *kv, uint32_t shard,
                           uint32_t *live, uint32_t *retired);

/* coord returns EFS_OK and sets *decision, NOT_FOUND for no record
 * (treated as UNDECIDED), EFS_ERR_STALE for a retired-and-reclaimed
 * decision (the read is refused as BUSY: retry from a fresh view), or a
 * resource error (I9). A first UNDECIDED is re-checked before the old
 * value is returned. */
typedef int (*efs_txn_coord_fn)(void *ctx, const struct efs_txid *t,
                                uint32_t coord_shard, int *decision);

/* Exact pending receipt: 1 plus reply only after fresh coordinator COMMIT
 * authority; 0 when no relevant reduction exists; uncertainty stays BUSY.
 * Read-only: never materializes, acknowledges, or authorizes a new mutation. */
int efs_txn_opid_replay(struct efs_kv *, const uint8_t *, uint32_t, uint64_t,
                         efs_txn_coord_fn, void *, struct efs_opid_reply *);

int efs_txn_read(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                 efs_txn_coord_fn coord, void *ctx, uint8_t *val,
                 uint32_t *vlen);
int efs_txn_reduce_read(struct efs_kv *kv, const uint8_t *lane_key,
                        uint32_t klen, efs_txn_coord_fn coord, void *ctx,
                        struct efs_txn_reduce *out);

/* The transactions a read resolved as UNDECIDED.
 *
 * A validated collect cannot rely on version checks alone. Intents are
 * written at PREPARE, so they are already present in the keys the reader
 * inspects; what moves afterwards is the DECISION, which lives at the
 * coordinator. A reader that resolved lane A's intent as undecided (and
 * excluded it) and then, after the commit, resolved lane B's as committed
 * (and included it) has mixed two states of one atomic transaction — and
 * every version it checks is unchanged, because no intent changed. Only
 * decisions moved.
 *
 * A decision is final, so re-checking just the undecided ones closes it;
 * anything already decided is stable by construction. That keeps the cost
 * proportional to the transactions the read actually met, usually none. */
#define EFS_TXN_MAX_PENDING 16

struct efs_txn_pending {
    uint8_t n;
    /* More undecided transactions than can be tracked, or a collected record
     * whose decision was reclaimed before it was asked. The read cannot be
     * validated, so the caller must retry rather than trust it. */
    uint8_t overflow;
    struct efs_txid txid[EFS_TXN_MAX_PENDING];
    struct efs_txn_parts parts[EFS_TXN_MAX_PENDING];
};

/* EXCL-aware read with the same undecided-set validation as reductions.
 * Accumulate across every key in a collect, then recheck after its final read. */
int efs_txn_read_ex(struct efs_kv *kv, const uint8_t *key, uint32_t klen,
                    efs_txn_coord_fn coord, void *ctx, uint8_t *val,
                    uint32_t *vlen, struct efs_txn_pending *pend);

/* As efs_txn_reduce_read, and records the undecided set. `pend` accumulates
 * across calls so one collect over many lanes builds a single set; zero it
 * before the collect, not between lanes. */
int efs_txn_reduce_read_ex(struct efs_kv *kv, const uint8_t *lane_key,
                           uint32_t klen, efs_txn_coord_fn coord, void *ctx,
                           struct efs_txn_reduce *out,
                           struct efs_txn_pending *pend);

/* Same reduction, also returning the transactionally visible lane used as
 * its base. On success *value_rc is OK or NOT_FOUND (then *vlen is zero).
 * val must fit the whole lane; short-buffer/authority/storage errors fail
 * the operation. The value belongs only to this first collect: callers must
 * still perform their independent sequence/fence and pending-set checks. */
int efs_txn_reduce_read_value_ex(struct efs_kv *kv, const uint8_t *lane_key,
                                 uint32_t klen, efs_txn_coord_fn coord, void *ctx,
                                 struct efs_txn_reduce *out,
                                 struct efs_txn_pending *pend, uint8_t *val,
                                 uint32_t *vlen, int *value_rc);

/* *moved = 0 iff every recorded txid is STILL undecided, which is what lets
 * a collect claim the values it assembled belong to one instant. Overflow
 * reports moved, because it cannot report otherwise. */
int efs_txn_pending_recheck(const struct efs_txn_pending *pend,
                            efs_txn_coord_fn coord, void *ctx, int *moved);
/* Record one undecided transaction a collect met (deduplicated; overflow
 * makes the recheck report moved). */
void efs_txn_pending_note(struct efs_txn_pending *pend, const struct efs_txid *t,
                          const struct efs_txn_parts *parts);

int efs_txn_resolve(struct efs_kv *kv, const struct efs_txid *t, uint32_t shard,
                    int decision);

/* Stranded-transaction recovery (architecture §7.2, L5: "recovery drives
 * every prepared transaction to COMMIT or ABORT"). The distinct transactions
 * that still hold an INTENT, GUARD or REDUCE record on `shard`, each with
 * the participant set its record carries — enough for a host to locate the
 * coordinator, read (or, for an undecided old one, write ABORT as) the
 * decision, and RESOLVE every participant. Records are transient by design,
 * so this is a short scan of three kind prefixes, never of the shard. */
struct efs_txn_pending_rec {
    struct efs_txid t;
    struct efs_txn_parts parts;
    /* In-memory scan classification, never a stored encoding. A pin alone
     * retains a publication decision until RETIRE; it is not an unresolved
     * publication payload. An undecided pin still requires recovery. */
    uint8_t pin_only;
};
int efs_txn_scan_pending(struct efs_kv *kv, uint32_t shard,
                         struct efs_txn_pending_rec *out, uint32_t cap,
                         uint32_t *n);

#endif
