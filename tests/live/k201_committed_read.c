/* K201's fault parks a private writer. Observe the actual committed EOF and
 * bytes on the members while the ordinary mounted peer is waiting for recall. */
#include "../../src/client/client_internal.h"
#include "efs/kv_key.h"
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static int snapshot(efs_ino_t ino, const char *path, char *bytes, size_t capacity)
{
    int rc;
    struct efs_inode row, after;
    size_t got = 0;
    /* The size and the bytes come from two requests: when a publication lands between them, look again. */
    for (int looks = 0; looks < 100; ++looks) {
        rc = efs_client_rpc_getattr(1, ino, &row);
        got = 0;
        if (rc == EFS_OK) {
            efs_client_strict_ino = ino;
            rc = efs_client_read(ino, 0, capacity, bytes, &got);
        }
        if (rc == EFS_OK)
            rc = efs_client_rpc_getattr(1, ino, &after);
        if (rc != EFS_OK || after.size == row.size)
            break;
    }
    if (rc != EFS_OK || got != row.size || after.size != row.size) {
        fprintf(stderr, "committed observation failed ino=%llu rc=%d bytes=%zu size=%llu\n",
                (unsigned long long)ino, rc, got, rc == EFS_OK ? (unsigned long long)row.size : 0ull);
        return 1;
    }
    FILE *out = fopen(path, "wb");
    if (!out || fwrite(bytes, 1, got, out) != got || fclose(out))
        return 1;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 3)
        return 2;
    /* Library diagnostics may use stdout. Give the control pipe one
     * writer and route all ordinary client output to the case log. */
    FILE *replies = fdopen(dup(STDOUT_FILENO), "w");
    if (!replies || dup2(STDERR_FILENO, STDOUT_FILENO) < 0)
        return 1;
    const char *nodes[EFS_MAX_NODES] = {argv[1]};
    const size_t capacity = 8 * EFS_DEFAULT_CHUNK_SIZE + 2;
    char *bytes = malloc(capacity);
    if (!bytes)
        return 1;
    pthread_mutex_init(&g_client.lock, NULL);
    efs_client_init_nodes(&g_client, nodes, 1);
    g_client.export_id = 1;
    efs_export_init(&g_client.export, 1, "default");
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    g_client.export.chunk_size = EFS_DEFAULT_CHUNK_SIZE;
    if (efs_client_view_mount() != EFS_OK)
        return 1;
    /* The harness starts this process before creating a writer descriptor.
     * Fork/exec during the hold would close an inherited FUSE fd and issue
     * a FLUSH before the observer could read a single byte. */
    fputs("observer ready\n", replies);
    fflush(replies);
    unsigned long long ino;
    while (scanf("%llu", &ino) == 1) {
        if (!ino || snapshot(ino, argv[2], bytes, capacity))
            return 1;
        fputs("read complete\n", replies);
        fflush(replies);
    }
    fclose(replies);
    free(bytes);
    return feof(stdin) ? 0 : 1;
}
