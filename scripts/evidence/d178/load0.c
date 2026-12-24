/* N empty files in one directory. usage: load0 PORT PARENT_INO N */
#include "src/client/client_internal.h"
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
    assert(efs_client_view_mount() == EFS_OK);
    assert(efs_client_session_start() == EFS_OK);
    for (int i = 0; i < atoi(argv[3]); i++) {
        char name[32];
        efs_ino_t ino = 0;
        struct efs_inode row;
        snprintf(name, sizeof(name), "f%012d", i);
        assert(efs_client_rpc_create(1, strtoull(argv[2], NULL, 10), name, S_IFREG | 0600, getuid(), getgid(), 0, &ino, &row) == EFS_OK);
    }
    return 0;
}
