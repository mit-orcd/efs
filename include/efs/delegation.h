#ifndef EFS_DELEGATION_H
#define EFS_DELEGATION_H

#include "efs/session.h"
#include "efs/meta_cmd.h"
#include "efs/kv_key.h"
#include "efs/raft.h"

/* No expiry. Only EXCLUSIVE and its in-flight recall admit publications
 * under grant. OFFER is still uncached until its receiver drains and ACKs.
 * PAUSED spans the foreign metadata operation through its commit. */
enum efs_delegation_phase {
    EFS_DELEG_SHARED, EFS_DELEG_OFFER, EFS_DELEG_EXCLUSIVE,
    EFS_DELEG_RECALL, EFS_DELEG_PAUSING, EFS_DELEG_PAUSED
};

enum efs_delegation_action {
    EFS_DELEG_ACCESS = 1, EFS_DELEG_GRANT_ACK, EFS_DELEG_SURRENDER,
    EFS_DELEG_BARRIER_BEGIN, EFS_DELEG_BARRIER_END, EFS_DELEG_FLUSH_FAILED,
    EFS_DELEG_PROGRESS, EFS_DELEG_RECOVER_OWNER, EFS_DELEG_RECOVER_BARRIER,
    EFS_DELEG_BARRIER_CANCEL, EFS_DELEG_QUOTA_ATTRS
};

static inline int efs_delegation_command_valid(uint8_t group, const uint8_t *cmd, uint32_t len)
{
    return len == EFS_MD_DELEGATE_LEN && efs_load_be32(cmd + 18) && efs_load_be64(cmd + 22) &&
        efs_load_be64(cmd + 30) && efs_load_be64(cmd + 38) &&
        cmd[46] >= EFS_DELEG_ACCESS && cmd[46] <= EFS_DELEG_QUOTA_ATTRS &&
        (cmd[46] == EFS_DELEG_QUOTA_ATTRS ? efs_load_be32(cmd + 71) < 1000000000u :
         (!efs_load_be64(cmd + 63) && !efs_load_be32(cmd + 71))) &&
        group == efs_raft_shard_group(efs_kv_inode_shard(efs_load_be64(cmd + 30)));
}

struct efs_delegation {
    enum efs_delegation_phase phase;
    uint64_t revision, grant, published;
    int error, mirror_pending, has_quota_attrs, reclaimed;
    uint64_t quota_size, quota_mtime;
    uint32_t quota_nsec;
    struct efs_opid owner, barrier;
};

int efs_delegation_get(struct efs_kv *, efs_ino_t, uint64_t, struct efs_delegation *);
/* Serialized on the FileID's group. A reply lost after apply is recovered
 * by reading the current state. Never retry a transition with a guessed
 * revision. The barrier identity includes the operation sequence. */
int efs_delegation_apply(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                         enum efs_delegation_action, uint64_t expected, uint64_t detail);
int efs_delegation_apply_attrs(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                               enum efs_delegation_action, uint64_t, uint64_t, uint64_t, uint32_t);
/* File and callback rows added to a lease-close or inode-removal batch. */
struct efs_delegation_event_items {
    uint8_t file[EFS_KV_KEY_MAX], event[39], value[106];
};
int efs_delegation_offer(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                         struct efs_delegation_event_items *, struct efs_kv_item *, uint32_t *);
int efs_delegation_created(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                           struct efs_delegation_event_items *, struct efs_kv_item *, uint32_t *);
int efs_delegation_closed(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                          struct efs_delegation_event_items *, struct efs_kv_item *, uint32_t *);
int efs_delegation_reclaim(struct efs_kv *, efs_ino_t, uint64_t,
                           struct efs_delegation_event_items *, struct efs_kv_item *, uint32_t *);
struct efs_meta_mtime_image;
int efs_delegation_metadata(struct efs_kv *, efs_ino_t, uint64_t, const struct efs_opid *,
                            uint64_t seq, struct efs_meta_mtime_image *guard);
int efs_delegation_unbarred(struct efs_kv *, efs_ino_t, uint64_t);
int efs_delegation_publish(struct efs_kv *, efs_ino_t, uint64_t gen,
                           const struct efs_opid *, uint64_t grant);
/* The home freezes the new rights until the foreign group has applied the
 * same immutable revision. Its own group then records the acknowledgement. */
void efs_delegation_mirror_command(efs_ino_t, uint64_t, const struct efs_delegation *,
                                   uint8_t cmd[EFS_MD_DELEG_MIRROR_LEN]);
int efs_delegation_mirror_valid(uint8_t group, const uint8_t *cmd, uint32_t len);
int efs_delegation_mirror_proof(struct efs_kv *, const uint8_t *cmd);
int efs_delegation_mirror_apply(struct efs_kv *, const uint8_t *cmd);
int efs_delegation_publish_group(struct efs_kv *, uint8_t group, efs_ino_t, uint64_t,
                                 const struct efs_opid *, uint64_t grant);
int efs_delegation_next(struct efs_kv *, uint32_t anchor, const struct efs_opid *,
                        efs_ino_t *after_ino, uint64_t *after_gen);
uint64_t efs_delegation_changes(void);
#endif
