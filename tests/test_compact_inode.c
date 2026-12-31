/* Round-trip the metadata RPC bodies seen by the client and server. */
#include "efs/protocol.h"
#include "efs/compact_inode.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(cond) do {                                                       \
    if (!(cond)) {                                                             \
        fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #cond);             \
        exit(1);                                                               \
    }                                                                          \
} while (0)

static uint32_t round_trip(uint8_t type, const void *body, uint32_t bytes)
{
    uint8_t wire[EFS_INODE_WIRE_MAX + 1], decoded[EFS_INODE_WIRE_MAX];
    uint32_t n = 0, len = 0;
    CHECK(efs_inode_pack(type, body, bytes - 1, wire, &n) == EFS_ERR_PROTO);
    CHECK(efs_inode_pack(type, body, bytes, wire, &n) == EFS_OK);
    CHECK(n && n <= EFS_INODE_WIRE_MAX);
    CHECK(efs_inode_unpack(type, wire, n, NULL, &len) == EFS_OK && len == bytes);
    memset(decoded, 0xa5, sizeof(decoded));
    CHECK(efs_inode_unpack(type, wire, n, decoded, &len) == EFS_OK);
    CHECK(len == bytes && memcmp(decoded, body, bytes) == 0);

    for (uint32_t cut = 0; cut < n; ++cut)
        CHECK(efs_inode_unpack(type, wire, cut, decoded, &len) ==
              ((type == EFS_MSG_INODE_CREATE && cut + EFS_OPID_WIRE_LEN == n)
               ? EFS_ERR_UNREGISTERED : EFS_ERR_PROTO));
    wire[n] = 0;
    CHECK(efs_inode_unpack(type, wire, n + 1, decoded, &len) == EFS_ERR_PROTO);
    return n;
}

static void requests(void)
{
    struct efs_msg_inode_lookup lookup;
    struct {
        struct efs_msg_inode_create req;
        uint8_t opid[EFS_OPID_WIRE_LEN];
    } create;
    const uint32_t bytes = sizeof(create.req) + sizeof(create.opid);
    uint8_t wire[EFS_INODE_WIRE_MAX];
    uint32_t n = 0;

    memset(&lookup, 0, sizeof(lookup));
    CHECK(efs_inode_component("a..") && efs_inode_component(".file"));
    CHECK(!efs_inode_component("") && !efs_inode_component(".") && !efs_inode_component(".."));
    CHECK(!efs_inode_component("a/b") && !efs_inode_component("/"));
    lookup.export_id = 3;
    lookup.parent = UINT64_C(0x0123456789abcdef);
    round_trip(EFS_MSG_INODE_LOOKUP, &lookup, sizeof(lookup));
    memset(lookup.name, 'a', sizeof(lookup.name) - 1);
    round_trip(EFS_MSG_INODE_LOOKUP, &lookup, sizeof(lookup));
    memset((uint8_t *)&lookup + sizeof(lookup.export_id), 0xa5,
           offsetof(struct efs_msg_inode_lookup, parent) - sizeof(lookup.export_id));
    CHECK(efs_inode_pack(EFS_MSG_INODE_LOOKUP, &lookup, sizeof(lookup), wire, &n) == EFS_OK);
    for (size_t i = sizeof(lookup.export_id); i < offsetof(struct efs_msg_inode_lookup, parent); i++)
        CHECK(!wire[1+i]);
    lookup.name[sizeof(lookup.name) - 1] = 'x';
    CHECK(efs_inode_pack(EFS_MSG_INODE_LOOKUP, &lookup, sizeof(lookup), wire, &n) == EFS_ERR_PROTO);

    memset(&create, 0, sizeof(create));
    create.req.export_id = 4;
    create.req.parent = lookup.parent;
    create.req.mode = 0100640;
    create.req.uid = 1001;
    create.req.gid = 1002;
    create.req.flags = EFS_CREATE_F_HOLD;
    create.req.owner = UINT64_C(0xfedcba9876543210);
    for (size_t i = 0; i < sizeof(create.opid); ++i)
        create.opid[i] = (uint8_t)(0xff - i); /* ack below seq in either byte order */
    create.opid[1] = 0; /* The session identity is binary. */
    CHECK(efs_inode_pack(EFS_MSG_INODE_CREATE, &create, sizeof(create.req), wire, &n) == EFS_ERR_PROTO);
    round_trip(EFS_MSG_INODE_CREATE, &create, bytes);
    strcpy(create.req.name, "entry-507");
    CHECK(round_trip(EFS_MSG_INODE_CREATE, &create, bytes) < 200);

    create.req.mode = 0120777;
    create.req.flags = EFS_CREATE_F_SYMLINK;
    create.req.owner = 0;
    create.req.target_len = 4;
    memcpy(create.req.target, "leaf", create.req.target_len);
    round_trip(EFS_MSG_INODE_CREATE, &create, bytes);

    /* The wire name is counted. A NUL in it must not change the destination. */
    uint8_t decoded[EFS_INODE_WIRE_MAX];
    uint32_t len = 0, bad = EFS_MAX_PATH + 1;
    CHECK(efs_inode_pack(EFS_MSG_INODE_CREATE, &create, bytes, wire, &n) == EFS_OK);
    CHECK(wire[0] == strlen(create.req.name));
    CHECK(memcmp(wire + n - sizeof(create.opid), create.opid, sizeof(create.opid)) == 0);
    size_t name = 1 + offsetof(struct efs_msg_inode_create, name);
    wire[name + 2] = 0;
    CHECK(efs_inode_unpack(EFS_MSG_INODE_CREATE, wire, n, decoded, &len) == EFS_ERR_PROTO);
    wire[name + 2] = create.req.name[2];
    size_t target = n - sizeof(create.opid) - create.req.target_len;
    memcpy(wire + target - sizeof(bad), &bad, sizeof(bad));
    CHECK(efs_inode_unpack(EFS_MSG_INODE_CREATE, wire, n, decoded, &len) == EFS_ERR_PROTO);

    memset(create.req.name, 'b', sizeof(create.req.name) - 1);
    for (size_t i = 0; i < sizeof(create.req.target); ++i)
        create.req.target[i] = (uint8_t)('a' + i % 26);
    create.req.target_len = sizeof(create.req.target);
    round_trip(EFS_MSG_INODE_CREATE, &create, bytes);
    ++create.req.target_len;
    CHECK(efs_inode_pack(EFS_MSG_INODE_CREATE, &create, bytes, wire, &n) == EFS_ERR_PROTO);
}

static void replies(void)
{
    struct efs_msg_inode_lookup_reply lookup;
    struct efs_msg_inode_reply *r = &lookup.rpc;
    memset(&lookup, 0, sizeof(lookup));
    r->status = EFS_INODE_RPC_OK;
    r->read_node_id = 2;
    r->uncached = 1;
    r->primary_id = 3;
    r->inode.ino = UINT64_C(0xfedcba9876543210);
    r->inode.parent = 17;
    r->inode.mode = 0100644;
    r->inode.mtime_nsec = 123456789;
    strcpy(r->inode.name, "leaf");
    r->inode.content_epoch = 11;
    r->inode.revision = 12;
    r->inode.alloc_chunks = 13;
    r->inode.generation = 14;
    round_trip(EFS_MSG_INODE_GETATTR_REPLY, r, sizeof(*r));
    lookup.parent.ino = r->inode.parent;
    lookup.parent.uid = 501;
    lookup.parent.gid = 502;
    lookup.parent.mode = 0040750;
    lookup.parent_state = EFS_LOOKUP_PARENT_PRESENT;
    uint32_t small = round_trip(EFS_MSG_INODE_LOOKUP_REPLY, &lookup, sizeof(lookup));
    CHECK(small + 5 + 32 < 256);
    r->inode.tree_tmax = UINT64_MAX;
    CHECK(round_trip(EFS_MSG_INODE_LOOKUP_REPLY, &lookup, sizeof(lookup)) == small + 80);
    r->inode.imm_files = 3;
    memset(r->inode.name, 'c', sizeof(r->inode.name) - 1);
    round_trip(EFS_MSG_INODE_CREATE_REPLY, r, sizeof(*r));
    round_trip(EFS_MSG_INODE_LOOKUP_REPLY, &lookup, sizeof(lookup));
    uint8_t wire[EFS_INODE_WIRE_MAX], dst[EFS_INODE_WIRE_MAX];
    uint32_t n = 0, len = 0;
    size_t pos = offsetof(struct efs_msg_inode_reply, inode.gid) + sizeof(gid_t);
    memset((uint8_t *)r + pos, 0xa5, offsetof(struct efs_msg_inode_reply, inode.size) - pos);
    CHECK(efs_inode_pack(EFS_MSG_INODE_LOOKUP_REPLY, &lookup, sizeof(lookup), wire, &n) == EFS_OK);
    for (; pos < offsetof(struct efs_msg_inode_reply, inode.size); pos++)
        CHECK(!wire[1+pos]);
    pos = 1 + offsetof(struct efs_msg_inode_reply, inode.name) + wire[0];
    CHECK(wire[pos] == 1 && wire[n-1] == lookup.parent_state);
    wire[pos] = 2;
    CHECK(efs_inode_unpack(EFS_MSG_INODE_LOOKUP_REPLY, wire, n, dst, &len) == EFS_ERR_PROTO);
    wire[pos] = 0;
    CHECK(efs_inode_unpack(EFS_MSG_INODE_LOOKUP_REPLY, wire, n, dst, &len) == EFS_ERR_PROTO);

    memset(&lookup, 0, sizeof(lookup));
    r->status = EFS_INODE_RPC_NOT_FOUND;
    lookup.parent_state = EFS_LOOKUP_PARENT_ABSENT;
    round_trip(EFS_MSG_INODE_LOOKUP_REPLY, &lookup, sizeof(lookup));
    r->status = EFS_INODE_RPC_NOT_PRIMARY;
    r->uncached = 1; /* A stopping member may have applied this create. */
    round_trip(EFS_MSG_INODE_CREATE_REPLY, r, sizeof(*r));
    r->status = EFS_INODE_RPC_BUSY;
    r->uncached = 0;
    r->file_held = 1;
    round_trip(EFS_MSG_INODE_GETATTR_REPLY, r, sizeof(*r));
}

int main(void)
{
    requests();
    replies();
    puts("compact inode requests and replies PASS");
    return 0;
}
