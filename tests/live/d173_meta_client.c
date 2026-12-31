/* D173: the first libefs client of a metadata-only cluster (the 100M rung grows from here): membership from one
 * member, a session, a file, and its extended attributes.
 * usage: d173_meta_client PORT MEMBERS NAME   (seed member on 127.0.0.1:PORT) */
#include "../../src/client/client_internal.h"
#include "efs/meta_apply.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    assert(argc == 4);
    g_client.export_id = 1;
    g_client.node_count = 1;
    g_client.nodes[0].id = 1;
    strcpy(g_client.nodes[0].addr, "127.0.0.1");
    g_client.nodes[0].port = (uint16_t)atoi(argv[1]);
    efs_client_conn_init();
    assert(efs_client_view_mount() == EFS_OK); /* MEMBERSHIP_READ */
    printf("members: %u\n", g_client.node_count);
    assert(g_client.node_count == (uint32_t)atoi(argv[2]));
    assert(efs_client_session_start() == EFS_OK);
    efs_ino_t ino = 0;
    struct efs_inode row;
    assert(efs_client_rpc_create(1, 1, argv[3], S_IFREG | 0600, getuid(), getgid(), 0, &ino, &row) == EFS_OK);
    char got[64];
    uint32_t len = sizeof(got);
    assert(efs_client_rpc_xattr(1, ino, EFS_XATTR_SET, 0, "user.d173", 9, "value", 5, NULL, NULL) == EFS_OK);
    assert(efs_client_rpc_xattr(1, ino, EFS_XATTR_GET, 0, "user.d173", 9, NULL, 0, got, &len) == EFS_OK);
    assert(len == 5 && !memcmp(got, "value", 5));
    len = sizeof(got);
    assert(efs_client_rpc_xattr(1, ino, EFS_XATTR_LIST, 0, NULL, 0, NULL, 0, got, &len) == EFS_OK);
    assert(len == 10 && !memcmp(got, "user.d173", 10));
    assert(efs_client_rpc_xattr(1, ino, EFS_XATTR_REMOVE, 0, "user.d173", 9, NULL, 0, NULL, NULL) == EFS_OK);
    len = sizeof(got);
    assert(efs_client_rpc_xattr(1, ino, EFS_XATTR_GET, 0, "user.d173", 9, NULL, 0, got, &len) != EFS_OK);
    puts("libefs membership and xattr PASS");

    /* A create that keeps the file open, its first open, then a chmod by the same mount. The file stays open, so a
     * member that made the create a delegation still has the row when the cell scans its stores. */
    char kept[256];
    snprintf(kept, sizeof(kept), "%s-kept", argv[3]);
    struct efs_client_create_request made = {0};
    assert(efs_client_create_begin(&made, 1, kept, S_IFREG | 0600, getuid(), getgid()) == EFS_OK);
    assert(efs_client_create_resume(&made, 0) == EFS_OK && made.complete);
    struct efs_client_lease_request open = {0};
    assert(efs_client_lease_begin(&open, made.inode.ino, made.generation,
                                  EFS_LEASE_EDGE_OPEN | EFS_LEASE_EDGE_CLEAR_PENDING, made.wire.q.id.seq) == EFS_OK);
    assert(efs_client_lease_resume(&open, 0) == EFS_OK && open.complete);
    int rc = efs_client_rpc_setattr(1, made.inode.ino, EFS_META_SET_MODE, 0640, 0, 0, 0, 0, 0, 0, 0, NULL, &row);
    printf("chmod after create-open: rc=%d granted=%d\n", rc, open.granted);
    fflush(stdout); /* the red run aborts on the next line */
    assert(rc == EFS_OK && !open.granted);
    return 0;
}
