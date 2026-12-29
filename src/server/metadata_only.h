#ifndef EFS_SERVER_METADATA_ONLY_H
#define EFS_SERVER_METADATA_ONLY_H

#include "efs/protocol.h"
#include "efs/txn.h"

/* PREPARE is generic; its command tag alone cannot distinguish a
 * namespace transaction from a write to a fragment or publication row. */
/* The row kinds a metadata-only member never holds: one list for a proposed, delivered or applied PREPARE and for a
 * snapshot image. */
static inline int metadata_only_kind_refused(uint8_t kind)
{
    switch (kind) {
    case EFS_KV_KIND_CHUNK:
    case EFS_KV_KIND_LANE:
    case EFS_KV_KIND_LANE_AUTHORITY:
    case EFS_KV_KIND_CONTENT_FENCE:
    case EFS_KV_KIND_PUB_STAGE:
    case EFS_KV_KIND_PUBLICATION:
    case EFS_KV_KIND_PUBLICATION_FLOOR:
    case EFS_KV_KIND_PUT_TICKET:
    case EFS_KV_KIND_DELEGATION:
    case EFS_KV_KIND_DELEGATION_MIRROR:
    case EFS_KV_KIND_DELEGATION_EVENT:
    case EFS_KV_KIND_PUT_FLOOR:
    case EFS_KV_KIND_PUT_ORPHAN:
    case EFS_KV_KIND_PUT_COUNT:
    case EFS_KV_KIND_PUT_STREAM:
    case EFS_KV_KIND_APPEND_CUR:
    case EFS_KV_KIND_APPEND_RSV:
    case EFS_KV_KIND_APPEND_RECEIPT:
    case EFS_KV_KIND_TRUNCATE_RECEIPT:
    case EFS_KV_KIND_TRUNC_PENDING:
    case EFS_KV_KIND_TRUNC_REQ:
    case EFS_KV_KIND_CLOSE_CLEANUP: /* no writer: the direct command is retired */
    case EFS_KV_KIND_GC:
    case EFS_KV_KIND_DEGRADED:
    case EFS_KV_KIND_PACK_DEGRADED:
    case EFS_KV_KIND_PACK_SEGMENT:
    case EFS_KV_KIND_PACK_CANDIDATE:
        return 1;
    default:
        return 0;
    }
}

/* The two predicates below answer 0 (allowed), 1 (a metadata-only member never holds it) or
 * METADATA_ONLY_UNDECODABLE (cannot be read, so refused: the log may be damaged, which is no mode error). */
#define METADATA_ONLY_UNDECODABLE 2
static inline int metadata_only_prepare_refused(const uint8_t *cmd, uint32_t len)
{
    struct efs_txn_prepare_cmd prep;
    if (efs_txn_prepare_decode(cmd, len, &prep) != EFS_OK || prep.klen < 3)
        return METADATA_ONLY_UNDECODABLE;
    return metadata_only_kind_refused(prep.key[2]);
}

static inline int metadata_only_command_refused(const uint8_t *cmd, uint32_t len)
{
    if (!cmd || !len)
        return 0;
    switch (cmd[0]) {
    case EFS_MD_CMD_PREPARE:
        return metadata_only_prepare_refused(cmd, len);
    case EFS_MD_CMD_SESSION: /* a mount's own delegation calls: its ACCESS can offer one */
        return len > 1 && cmd[1] >= EFS_MD_SESS_DELEGATE && cmd[1] <= EFS_MD_SESS_DELEG_SYNC;
    case EFS_MD_CMD_TXN_BATCH:
        if (len < 4)
            return METADATA_ONLY_UNDECODABLE;
        if (cmd[1] != EFS_MD_CMD_PREPARE)
            /* txn_batch_frame_check() (raft_host.c), at propose and at apply, admits only one tag per
                           * batch, the same as cmd[1]: PREPARE, DECIDE, RESOLVE, DROP or TXN_RETIRE, and
                           * apply_txn_batch_cmd() applies each through apply_txn_cmd() alone. */
            return 0;
        {
            uint32_t count = ((uint32_t)cmd[2] << 8) | cmd[3], at = 4;
            for (uint32_t i = 0; i < count; i++) {
                if (len - at < 2)
                    return METADATA_ONLY_UNDECODABLE;
                uint32_t size = ((uint32_t)cmd[at] << 8) | cmd[at + 1];
                at += 2;
                if (!size || size > len - at || cmd[at] != EFS_MD_CMD_PREPARE)
                    return METADATA_ONLY_UNDECODABLE;
                int member = metadata_only_prepare_refused(cmd + at, size);
                if (member)
                    return member;
                at += size;
            }
            return at != len ? METADATA_ONLY_UNDECODABLE : 0;
        }
    case EFS_MD_CMD_SETATTR:
        /* SETATTR log encoding (meta_setattr_command.h), mask at +25. */
        if (len < 29)
            return METADATA_ONLY_UNDECODABLE;
        return (efs_load_be32(cmd + 25) & EFS_SETATTR_SIZE) != 0;
    case EFS_MD_CMD_APPEND_ATOMIC:
    case EFS_MD_CMD_APPEND_COMPLETE_ATOMIC:
    case EFS_MD_CMD_APPEND_PRUNE_ATOMIC:
    case EFS_MD_CMD_APPEND_CATCHUP:
    case EFS_MD_REQ_SESSION_APPEND_NEXT:
    case EFS_MD_REQ_CLOSE_APPEND_NEXT:
    case EFS_MD_CMD_PUBLISH:
    case EFS_MD_CMD_REPORT_PUBLISH:
    case EFS_MD_CMD_REPORT_APPEND:
    case EFS_MD_CMD_PUBLICATION:
    case EFS_MD_CMD_PUBLICATION_ADMIT:
    case EFS_MD_CMD_PUBLICATION_RETIRE:
    case EFS_MD_CMD_PUT_TICKET_ADMIT:
    case EFS_MD_CMD_PUT_TICKET_SETTLE:
    case EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH:
    case EFS_MD_CMD_PUT_TICKET_SETTLE_BATCH:
    case EFS_MD_CMD_PUT_TICKET_DRAIN:
    case EFS_MD_CMD_PUT_ORPHAN_ACK:
    case EFS_MD_REQ_PUT_TICKET_STATUS:
    case EFS_MD_REQ_PUT_TICKET_STATUS_BATCH:
    case EFS_MD_REQ_DELEG_PROOF: /* delegations: none is offered or made here */
    case EFS_MD_REQ_DELEGATION:
    case EFS_MD_REQ_DELEGATION_ATTRS:
    case EFS_MD_REQ_DELEGATION_NEXT:
    case EFS_MD_REQ_SESSION_ADMIT_LIST: /* sent only by that status batch */
    case EFS_MD_CMD_UTIMENS: /* proposed only for a file with data lanes */
    case EFS_MD_REQ_PUT_ORPHAN_PROOF:
    case EFS_MD_CMD_TRUNCATE:
    case EFS_MD_CMD_ACTIVATE_LANE:
    case EFS_MD_CMD_BOOTSTRAP_LANE:
    case EFS_MD_CMD_TRUNC_SWEEP:
    case EFS_MD_CMD_SWEEP_DONE:
    case EFS_MD_CMD_LANE_SWEEP_MULTI:
    case EFS_MD_CMD_RETIRE:
    case EFS_MD_REQ_SWEEP_NEXT:
    case EFS_MD_REQ_TRUNC_STAMPS:
    case EFS_MD_CMD_GC_ACK:
    case EFS_MD_CMD_PACK_ADMIT:
    case EFS_MD_CMD_PACK_SWITCH:
    case EFS_MD_CMD_PACK_CANCEL:
    case EFS_MD_CMD_PACK_RETIRE:
    case EFS_MD_CMD_PACK_UNINDEX:
    case EFS_MD_CMD_PACK_INDEX:
    case EFS_MD_CMD_PACK_DEGRADED:
    case EFS_MD_CMD_DEGRADED_MARK:
    case EFS_MD_CMD_DEGRADED_CLEAR:
    case EFS_MD_REQ_DEGRADED_CHECK:
    case EFS_MD_CMD_RECOVERY_MARK:
        return 1;
    default:
        return 0;
    }
}

static inline int metadata_only_rpc_refused(uint8_t type, const void *payload, uint32_t len)
{
    switch (type) {
    case EFS_MSG_GET_CHUNK:
    case EFS_MSG_PUT_CHUNK:
    case EFS_MSG_REBUILD_PUT:
    case EFS_MSG_PUT_ORPHAN_DELETE:
    case EFS_MSG_GC_INODE_BATCH:
    case EFS_MSG_PUT_SEGMENT:
    case EFS_MSG_SEGMENT_AUDIT:
    case EFS_MSG_GET_SEGMENT:
    case EFS_MSG_GC_SEGMENT_BATCH:
    case EFS_MSG_GC_FRAG_BATCH:
    case EFS_MSG_STORAGE_SESSION_FENCE:
    case EFS_MSG_PACK_OBJECT_READ:
    case EFS_MSG_RECOVERY_SCAN:
    case EFS_MSG_PACK_COMPACT:
    case EFS_MSG_GC_STATUS:
    case EFS_MSG_BENCH_PUT:
    case EFS_MSG_DATA_COMMIT:
    case EFS_MSG_DATA_PROVE:
    case EFS_MSG_SYNC_STATS:
    case EFS_MSG_SHRINK_QUOTA:
    case EFS_MSG_QUERY_STATS: /* nothing in the tree sends it */
    case EFS_MSG_GET_FEATURES: /* only a mount asks */
    case EFS_MSG_QUERY_SNAPSHOT: /* only a mount asks; its thread is not started */
    case EFS_MSG_REPORT_CHUNKS:
    case EFS_MSG_PUBLICATION:
    case EFS_MSG_PUBLICATION_STATUS:
    case EFS_MSG_PUBLICATION_RETIRE:
    case EFS_MSG_LANE_BOOTSTRAP:
    case EFS_MSG_LANE_WRITER_VIEW:
    case EFS_MSG_INODE_WRITER_VIEW:
    case EFS_MSG_INODE_GETCHUNKS:
    case EFS_MSG_INODE_APPEND:
    case EFS_MSG_INODE_APPEND_HOLDERS:
        return 1;
    case EFS_MSG_INODE_SETATTR:
        if (payload && len >= sizeof(struct efs_msg_inode_setattr)) {
            struct efs_msg_inode_setattr req;
            memcpy(&req, payload, sizeof(req));
            return (req.mask & EFS_SETATTR_SIZE) != 0;
        }
        return 0;
    case EFS_MSG_RAFT_MKFS:
        return payload && len > 1 &&
               metadata_only_command_refused((const uint8_t *)payload + 1, len - 1);
    default:
        return 0;
    }
}

#endif
