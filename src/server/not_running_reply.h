#ifndef EFS_SERVER_NOT_RUNNING_REPLY_H
#define EFS_SERVER_NOT_RUNNING_REPLY_H
/* One answer for every host-backed request that reaches a member whose Raft
 * host is not running: NOT_PRIMARY, no hint, in the reply type and size the
 * client expects. The client re-resolves and never retries this member
 * because of a hint. A bad payload is not answered here: it reaches its
 * handler (INVAL) only on a running host. */
#include "efs/network.h"
#include "efs/protocol.h"
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct not_running_entry {
    uint8_t request, reply;
    uint32_t len;    /* bytes the running path sends */
    uint32_t status; /* offset of the status byte (or the int32 rc, MKFS) */
};
#define NR_INODE(req, rep, st, field) { req, rep, (uint32_t)sizeof(st), (uint32_t)offsetof(st, field) }
static const struct not_running_entry not_running_table[] = {
    { EFS_MSG_XATTR, EFS_MSG_XATTR_REPLY, (uint32_t)offsetof(struct efs_msg_xattr_reply, data),
      (uint32_t)offsetof(struct efs_msg_xattr_reply, status) },
    NR_INODE(EFS_MSG_INODE_READLINK, EFS_MSG_INODE_READLINK_REPLY, struct efs_msg_inode_readlink_reply, rpc.status),
    NR_INODE(EFS_MSG_INODE_APPEND_HOLDERS, EFS_MSG_INODE_APPEND_HOLDERS_REPLY, struct efs_msg_append_holders_reply, rpc.status),
    NR_INODE(EFS_MSG_CREATE_RETAINED, EFS_MSG_CREATE_RETAINED_REPLY, struct efs_msg_create_retained_reply, rpc.status),
    NR_INODE(EFS_MSG_RETAINED_ABANDON, EFS_MSG_RETAINED_ABANDON_REPLY, struct efs_msg_retained_abandon_reply, rpc.status),
    NR_INODE(EFS_MSG_INODE_LOOKUP, EFS_MSG_INODE_LOOKUP_REPLY, struct efs_msg_inode_lookup_reply, rpc.status),
    NR_INODE(EFS_MSG_INODE_CREATE, EFS_MSG_INODE_CREATE_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_GETATTR, EFS_MSG_INODE_GETATTR_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_UNLINK, EFS_MSG_INODE_UNLINK_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_RENAME_AT, EFS_MSG_INODE_RENAME_AT_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_SETATTR, EFS_MSG_INODE_SETATTR_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_APPEND, EFS_MSG_INODE_APPEND_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_LINK, EFS_MSG_INODE_LINK_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_HOLD, EFS_MSG_INODE_HOLD_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_FLOCK, EFS_MSG_INODE_FLOCK_REPLY, struct efs_msg_inode_reply, status),
    NR_INODE(EFS_MSG_INODE_LOOKUP_PATH, EFS_MSG_INODE_LOOKUP_PATH_REPLY, struct efs_msg_inode_lookup_path_reply, status),
    NR_INODE(EFS_MSG_REPORT_CHUNKS, EFS_MSG_REPORT_CHUNKS_REPLY, struct efs_msg_inode_reply, status),
    /* Variable-length replies: the header only (zero entries), in the format the validators demand. */
    { EFS_MSG_INODE_READDIR, EFS_MSG_INODE_READDIR_REPLY,
      (uint32_t)offsetof(struct efs_msg_inode_readdir_reply, ents),
      (uint32_t)offsetof(struct efs_msg_inode_readdir_reply, status) },
    NR_INODE(EFS_MSG_PUBLICATION, EFS_MSG_PUBLICATION_REPLY, struct efs_msg_publication_reply, rpc.status),
    NR_INODE(EFS_MSG_PUBLICATION_STATUS, EFS_MSG_PUBLICATION_STATUS_REPLY, struct efs_msg_publication_reply, rpc.status),
    NR_INODE(EFS_MSG_PUBLICATION_RETIRE, EFS_MSG_PUBLICATION_RETIRE_REPLY, struct efs_msg_publication_reply, rpc.status),
    NR_INODE(EFS_MSG_LANE_BOOTSTRAP, EFS_MSG_LANE_BOOTSTRAP_REPLY, struct efs_msg_lane_writer_view_reply, view.status),
    NR_INODE(EFS_MSG_LANE_WRITER_VIEW, EFS_MSG_LANE_WRITER_VIEW_REPLY, struct efs_msg_lane_writer_view_reply, view.status),
    NR_INODE(EFS_MSG_INODE_WRITER_VIEW, EFS_MSG_INODE_WRITER_VIEW_REPLY, struct efs_msg_inode_writer_view_reply, status),
    { EFS_MSG_INODE_GETCHUNKS, EFS_MSG_INODE_GETCHUNKS_REPLY, EFS_GETCHUNKS_REPLY_HDR_LEN,
      (uint32_t)offsetof(struct efs_msg_inode_getchunks_reply, status) },
    NR_INODE(EFS_MSG_RAFT_MKFS, EFS_MSG_RAFT_MKFS_REPLY, struct efs_msg_raft_mkfs_reply, rc),
};

/* Returns a calloc'd reply for TYPE (caller frees) with its reply type and
 * length, or NULL: *LEN 0 when TYPE is not host-backed, UINT32_MAX when
 * memory ran out. A receipt query of REPORT_CHUNKS gets the receipt reply. */
static inline uint8_t *server_not_running_reply(uint8_t type, const void *payload, uint32_t plen,
                                                uint8_t *rtype, uint32_t *len)
{
    *len = 0;
    for (size_t i = 0; i < sizeof(not_running_table) / sizeof(not_running_table[0]); i++) {
        const struct not_running_entry *e = &not_running_table[i];
        if (e->request != type)
            continue;
        uint32_t n = e->len;
        if (type == EFS_MSG_REPORT_CHUNKS && plen >= sizeof(struct efs_msg_report_chunks) &&
            (((const struct efs_msg_report_chunks *)payload)->sync & EFS_REPORT_F_RECEIPT))
            n = (uint32_t)sizeof(struct efs_msg_report_receipt_reply);
        uint8_t *r = calloc(1, n);
        if (!r) {
            *len = UINT32_MAX;
            return NULL;
        }
        if (type == EFS_MSG_RAFT_MKFS) {
            struct efs_msg_raft_mkfs_reply m;
            memset(&m, 0, sizeof(m));
            m.rc = EFS_ERR_NOT_PRIMARY;
            m.leader_hint = -1;
            memcpy(r, &m, sizeof(m));
        } else {
            r[e->status] = EFS_INODE_RPC_NOT_PRIMARY;
            if (type == EFS_MSG_INODE_READDIR)
                ((struct efs_msg_inode_readdir_reply *)r)->format = EFS_READDIR_FORMAT;
        }
        *rtype = e->reply;
        *len = n;
        return r;
    }
    return NULL;
}

/* The dispatcher's one step: when the host is not running, answer a host-backed request here.
 * Returns 0 when the request must go on to its handler (host running, or not host-backed),
 * 1 when it was answered, -1 when it cannot be answered (out of memory: close the connection). */
static inline int server_answer_not_running(struct efs_conn *conn, uint8_t type, const void *payload,
                                            uint32_t plen)
{
    if (server_raft_host_active())
        return 0;
    uint8_t rtype = 0;
    uint32_t len = 0;
    uint8_t *r = server_not_running_reply(type, payload, plen, &rtype, &len);
    if (len == UINT32_MAX)
        return -1;
    if (!r)
        return 0;
    efs_conn_send_msg(conn, rtype, r, len);
    free(r);
    return 1;
}
#endif
