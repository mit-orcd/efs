#ifndef EFS_LOCK_H
#define EFS_LOCK_H

#include "efs/common.h"
#include "efs/kv.h"
#include "efs/opid.h"

/* POSIX lock SM (architecture.md §7.6 / §10 step 10). Pure: one KV, no
 * sockets. Grant/release are Raft-applied records. The wait queue is
 * leader memory (simulator), not KV. Two conflict domains: record-lock
 * (classic+OFD fcntl) and flock. */

#define EFS_LOCK_FCNTL 0
#define EFS_LOCK_FLOCK 1
#define EFS_LOCK_SH    1
#define EFS_LOCK_EX    2
#define EFS_LOCK_PROC  1
#define EFS_LOCK_OFD   2
#define EFS_LOCK_CAP   32
#define EFS_LOCK_VAL   9 /* type byte + the 8-byte (big-endian) sequence of the request that wrote it */
#define EFS_LOCK_EXC_MAX 16

/* K226 order of a mount's lock requests. `seq` is drawn by the mount from one counter per mount start (the owner
 * names that start: uuid + epoch), for every lock request. A grant stores it in its record. A release names what
 * it covers: the records of its owner with seq <= `seq`, except the `nexc` requests listed in `exc` (that owner's
 * F_SETLKW that were still waiting when the release was made: a later grant of those is a new lock). A later
 * grant (larger seq) survives any copy of an older release, in any arrival order. seq 0: no order (the release
 * covers every record of the owner). */
struct efs_lock_order {
    uint64_t seq;
    uint32_t nexc, pad;
    uint64_t exc[EFS_LOCK_EXC_MAX];
};

struct efs_lock_owner {
    uint8_t uuid[EFS_OPID_UUID_LEN];
    uint32_t epoch;
    uint8_t kind;
    uint64_t id;
};

struct efs_lock_req {
    /* Full identity for nonblocking client mutations; zero for trusted
     * internal/unchanged WAIT apply. No cut is implied by this field. */
    struct efs_opid_req request;
    efs_ino_t ino;
    uint64_t generation;
    uint8_t domain;
    uint8_t type;
    uint64_t start;
    uint64_t end;
    struct efs_lock_owner owner;
    struct efs_lock_order order;
};

struct efs_lock_rec {
    struct efs_lock_req req;
};

int efs_lock_grant(struct efs_kv *kv, const struct efs_lock_req *req);
/* Preparatory state-machine primitives; not yet enabled on the WAIT wire.
 * Conflict leaves WAIT pending. CANCEL stores AGAIN unless GRANT already won.
 * Caller must retain the identity/ACK slot until a terminal proof is received. */
int efs_lock_wait_grant(struct efs_kv *, const struct efs_lock_req *);
int efs_lock_wait_cancel(struct efs_kv *, const struct efs_lock_req *);
int efs_lock_release(struct efs_kv *kv, const struct efs_lock_req *req);
/* Persist a leader-observed FIFO refusal without granting a lock. */
int efs_lock_refuse(struct efs_kv *, const struct efs_lock_req *);
int efs_lock_blocked(struct efs_kv *kv, const struct efs_lock_req *req,
                     struct efs_lock_owner *by);
/* F_GETLK: no KV write. On OK, out->type is 0 (F_UNLCK) or the first
 * conflicting record (type/start/end/owner). Same-owner does not
 * conflict. out is cleared first, so it must not alias req. */
int efs_lock_getlk(struct efs_kv *kv, const struct efs_lock_req *req,
                   struct efs_lock_req *out);
int efs_lock_owner_blocks(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                          uint8_t domain, const struct efs_lock_owner *owner,
                          uint64_t start, uint64_t end, uint8_t type);
int efs_lock_drop_session(struct efs_kv *kv, uint32_t shard,
                          const uint8_t uuid[EFS_OPID_UUID_LEN],
                          uint32_t epoch);
/* Drop every lock record for one (ino, gen) — the last-close release. */
int efs_lock_drop_file(struct efs_kv *kv, efs_ino_t ino, uint64_t gen);
int efs_lock_count(struct efs_kv *kv, efs_ino_t ino, uint64_t gen);

#endif
