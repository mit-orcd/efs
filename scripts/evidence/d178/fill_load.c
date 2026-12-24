/* One fill loader: empty files f%012d in one directory, resumable. usage: fill_load HOST PORT PARENT_INO COUNT
 * PROGRESS STOP. On the first error it names the file and the code, creates STOP (which every loader obeys) and exits
 * 1: nothing is retried. A later run continues from PROGRESS; only the names since that checkpoint may already exist. */
#include "src/client/client_internal.h"
#include "efs/meta_apply.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define EVERY 1000

static void save(const char *path, long done)
{
    char tmp[512];
    snprintf(tmp, sizeof(tmp), "%s.tmp", path);
    FILE *f = fopen(tmp, "w");
    assert(f && fprintf(f, "%ld\n", done) > 0 && fclose(f) == 0 && rename(tmp, path) == 0);
}

int main(int argc, char **argv)
{
    assert(argc == 7);
    g_client.export_id = 1;
    g_client.node_count = 1;
    g_client.nodes[0].id = 1;
    snprintf(g_client.nodes[0].addr, sizeof(g_client.nodes[0].addr), "%s", argv[1]);
    g_client.nodes[0].port = (uint16_t)atoi(argv[2]);
    efs_client_conn_init();
    assert(efs_client_view_mount() == EFS_OK);
    assert(efs_client_session_start() == EFS_OK);
    long first = 0, count = atol(argv[4]);
    FILE *f = fopen(argv[5], "r");
    int resumed = f != NULL;
    if (f) {
        assert(fscanf(f, "%ld", &first) == 1);
        fclose(f);
    }
    save(argv[5], first);
    for (long i = first; i < count; i++) {
        char name[32];
        efs_ino_t ino = 0;
        struct efs_inode row;
        snprintf(name, sizeof(name), "f%012ld", i);
        int rc = efs_client_rpc_create(1, strtoull(argv[3], NULL, 10), name, S_IFREG | 0600, getuid(), getgid(), 0,
                                       &ino, &row);
        if (rc != EFS_OK && !(rc == EFS_ERR_EXIST && resumed && i < first + EVERY)) {
            fprintf(stderr, "ERROR parent=%s name=%s rc=%d\n", argv[3], name, rc);
            save(argv[5], i);
            f = fopen(argv[6], "a");
            if (f) {
                fprintf(f, "loader error: parent=%s name=%s rc=%d\n", argv[3], name, rc);
                fclose(f);
            }
            return 1;
        }
        if ((i + 1) % EVERY == 0 || i + 1 == count) {
            save(argv[5], i + 1);
            if (access(argv[6], F_OK) == 0)
                return 3;
        }
    }
    return 0;
}
