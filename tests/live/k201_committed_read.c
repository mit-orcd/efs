/* K201's fault parks a private writer. Observe the actual committed EOF and
 * bytes on the members while the ordinary mounted peer is waiting for recall. */
#include "../../src/client/client_internal.h"
#include "efs/kv_key.h"
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    const char *nodes[EFS_MAX_NODES] = {argv[1]};
    const efs_ino_t ino = strtoull(argv[2], NULL, 10);
    const size_t capacity = 8 * EFS_DEFAULT_CHUNK_SIZE + 2;
    char *bytes = malloc(capacity);
    if (!ino || !bytes)
        return 1;
    pthread_mutex_init(&g_client.lock, NULL);
    efs_client_init_nodes(&g_client, nodes, 1);
    g_client.export_id = 1;
    efs_export_init(&g_client.export, 1, "default");
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    g_client.export.chunk_size = EFS_DEFAULT_CHUNK_SIZE;
    int rc = efs_client_view_mount();
    struct efs_inode row;
    if (rc == EFS_OK)
        rc = efs_client_rpc_getattr(1, ino, &row);
    size_t got = 0;
    if (rc == EFS_OK) {
        efs_client_strict_ino = ino;
        rc = efs_client_read(ino, 0, capacity, bytes, &got);
    }
    if (rc != EFS_OK || got != row.size) {
        fprintf(stderr, "committed observation failed ino=%llu rc=%d bytes=%zu\n",
                (unsigned long long)ino, rc, got);
        return 1;
    }
    FILE *out = fopen(argv[3], "wb");
    if (!out || fwrite(bytes, 1, got, out) != got || fclose(out))
        return 1;
    free(bytes);
    return 0;
}
