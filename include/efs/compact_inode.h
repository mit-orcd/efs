#ifndef EFS_COMPACT_INODE_H
#define EFS_COMPACT_INODE_H

#include "efs/protocol.h"

/* Protocol 35. Only the RPC boundary sees this representation. Neither
 * replicated commands nor replay receipts use it. A byte count precedes the
 * fixed prefix and the name, without its terminator. Preserve every field
 * after the name, including the proof on a LOOKUP. CREATE ends with the
 * counted target and the mandatory, opaque operation identity. No struct
 * casts on wire bytes: even the prefix is unaligned. */
#define EFS_INODE_WIRE_MAX (sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN)

static inline uint32_t efs_inode_body_size(uint8_t type)
{
    switch (type) {
    case EFS_MSG_INODE_LOOKUP: return sizeof(struct efs_msg_inode_lookup);
    case EFS_MSG_INODE_CREATE: return EFS_INODE_WIRE_MAX;
    case EFS_MSG_INODE_LOOKUP_REPLY: return sizeof(struct efs_msg_inode_lookup_reply);
    case EFS_MSG_INODE_GETATTR_REPLY:
    case EFS_MSG_INODE_CREATE_REPLY: return sizeof(struct efs_msg_inode_reply);
    default: return 0;
    }
}

static inline size_t efs_inode_name_offset(uint8_t type)
{
    _Static_assert(EFS_MAX_NAME == 256, "wire name length is one byte");
    _Static_assert(offsetof(struct efs_msg_inode_create, name) ==
                   offsetof(struct efs_msg_inode_lookup, name), "request name position");
    _Static_assert(offsetof(struct efs_msg_inode_lookup_reply, rpc) == 0, "reply prefix");
    _Static_assert(sizeof(struct efs_msg_inode_lookup_reply) <= EFS_INODE_WIRE_MAX, "scratch size");
    if (type == EFS_MSG_INODE_LOOKUP || type == EFS_MSG_INODE_CREATE)
        return offsetof(struct efs_msg_inode_lookup, name);
    return offsetof(struct efs_msg_inode_reply, inode.name);
}

/* The reply has one byte after its counted name. 1 carries the ten
 * directory totals, 0 reconstructs them as zero. A LOOKUP ends with four
 * parent fields and its proof byte. Do not transmit their alignment gaps. */
enum {
    EFS_ROLLUP_BEGIN = offsetof(struct efs_msg_inode_reply, inode.imm_files),
    EFS_ROLLUP_END = offsetof(struct efs_msg_inode_reply, inode.content_epoch),
    EFS_ROLLUP_BYTES = EFS_ROLLUP_END - EFS_ROLLUP_BEGIN,
    EFS_PARENT_BYTES = offsetof(struct efs_lookup_path_anc, gid) + sizeof(uint32_t)
};
_Static_assert(EFS_ROLLUP_BEGIN == offsetof(struct efs_msg_inode_reply, inode.name) + EFS_MAX_NAME &&
               EFS_ROLLUP_BYTES == 10 * sizeof(uint64_t), "directory totals layout");
_Static_assert(offsetof(struct efs_msg_inode_lookup_reply, parent) == sizeof(struct efs_msg_inode_reply),
               "parent proof follows the reply");

static inline int efs_inode_component(const char *name)
{
    return name && *name && !strchr(name, '/') && strcmp(name, ".") && strcmp(name, "..");
}

/* Source and destination are disjoint. Destination capacity is EFS_INODE_WIRE_MAX. */
static inline int efs_inode_pack(uint8_t type, const void *in, uint32_t len,
                                 void *out, uint32_t *n)
{
    const uint8_t *src = in;
    uint8_t *dst = out;
    size_t off = efs_inode_name_offset(type), after = off + EFS_MAX_NAME;
    if (!src || !dst || !n || !len || len != efs_inode_body_size(type))
        return EFS_ERR_PROTO;
    const uint8_t *end = memchr(src + off, 0, EFS_MAX_NAME);
    if (!end)
        return EFS_ERR_PROTO;
    size_t namesz = end - (src + off);
    size_t stop = len;
    if (type == EFS_MSG_INODE_CREATE) {
        uint32_t target;
        memcpy(&target, src + offsetof(struct efs_msg_inode_create, target_len), sizeof(target));
        if (target > EFS_MAX_PATH)
            return EFS_ERR_PROTO;
        stop = offsetof(struct efs_msg_inode_create, target) + target;
    }
    dst[0] = (uint8_t)namesz;
    memcpy(dst + 1, src, off + namesz);
    size_t pos = 1 + off + namesz;
    if (type == EFS_MSG_INODE_LOOKUP || type == EFS_MSG_INODE_CREATE) {
        memset(dst + 1 + sizeof(efs_export_id_t), 0,
               offsetof(struct efs_msg_inode_lookup, parent) - sizeof(efs_export_id_t));
    } else {
        static const uint8_t empty[EFS_ROLLUP_BYTES] = {0};
        const size_t gid_end = offsetof(struct efs_msg_inode_reply, inode.gid) + sizeof(gid_t);
        memset(dst + 1 + gid_end, 0, offsetof(struct efs_msg_inode_reply, inode.size) - gid_end);
        int totals = memcmp(src + after, empty, sizeof(empty)) != 0;
        dst[pos++] = (uint8_t)totals;
        if (!totals)
            after = EFS_ROLLUP_END;
        stop = sizeof(struct efs_msg_inode_reply);
        if (type == EFS_MSG_INODE_LOOKUP_REPLY)
            stop += EFS_PARENT_BYTES;
    }
    memcpy(dst + pos, src + after, stop - after);
    pos += stop - after;
    if (type == EFS_MSG_INODE_LOOKUP_REPLY)
        dst[pos++] = src[offsetof(struct efs_msg_inode_lookup_reply, parent_state)];
    if (type == EFS_MSG_INODE_CREATE) {
        memcpy(dst + pos, src + sizeof(struct efs_msg_inode_create), EFS_OPID_WIRE_LEN);
        pos += EFS_OPID_WIRE_LEN;
    }
    *n = (uint32_t)pos;
    return EFS_OK;
}

/* With out == NULL, validate and report the size without materializing a body. */
static inline int efs_inode_unpack(uint8_t type, const void *in, uint32_t len,
                                   void *out, uint32_t *n)
{
    const uint8_t *src = in;
    uint8_t *dst = out;
    size_t full = efs_inode_body_size(type);
    if (!src || !n || !full || !len || len > full + 1)
        return EFS_ERR_PROTO;
    size_t off = efs_inode_name_offset(type), after = off + EFS_MAX_NAME;
    size_t namesz = src[0], pos = 1 + off + namesz;
    if (pos > len || memchr(src + 1 + off, 0, namesz))
        return EFS_ERR_PROTO;
    size_t stop = full, tail = 0;
    if (type == EFS_MSG_INODE_CREATE) {
        uint32_t target;
        stop = offsetof(struct efs_msg_inode_create, target);
        tail = EFS_OPID_WIRE_LEN;
        if (pos + (stop - after) > len)
            return EFS_ERR_PROTO;
        memcpy(&target, src + pos + (offsetof(struct efs_msg_inode_create, target_len) - after),
               sizeof(target));
        if (target > EFS_MAX_PATH)
            return EFS_ERR_PROTO;
        stop += target;
        /* Distinguish a complete request without an identity from a
         * malformed body. Neither can reach the mutation path. */
        if (pos + (stop - after) == len)
            return EFS_ERR_UNREGISTERED;
    } else if (type != EFS_MSG_INODE_LOOKUP) {
        if (pos == len || src[pos] > 1)
            return EFS_ERR_PROTO;
        if (!src[pos++])
            after = EFS_ROLLUP_END;
        stop = sizeof(struct efs_msg_inode_reply);
        if (type == EFS_MSG_INODE_LOOKUP_REPLY) {
            stop += EFS_PARENT_BYTES;
            tail = 1;
        }
    }
    if (pos + (stop - after) + tail != len)
        return EFS_ERR_PROTO;
    *n = (uint32_t)full;
    if (!dst)
        return EFS_OK;
    memcpy(dst, src + 1, off + namesz);
    memset(dst + off + namesz, 0, after - (off + namesz));
    memcpy(dst + after, src + pos, stop - after);
    if (type == EFS_MSG_INODE_LOOKUP_REPLY) {
        memset(dst + stop, 0, full - stop);
        dst[offsetof(struct efs_msg_inode_lookup_reply, parent_state)] = src[len - 1];
    } else if (tail) {
        memset(dst + stop, 0, sizeof(struct efs_msg_inode_create) - stop);
        memcpy(dst + sizeof(struct efs_msg_inode_create), src + len - tail, tail);
    }
    return EFS_OK;
}
#endif
