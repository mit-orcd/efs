/* K493 red unit (from scripts/evidence/d166-c1b/k493_red_unit.patch):
 * When the root's directory is replaced under a running store (a mount gone),
 * a PUT and its COMMIT must not both be acknowledged for bytes that are not
 * on the root. Kept out of Makefile test lists (RED_C) because it is red
 * until open-by-path calls move to openat() below the root fd. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../src/server/storage_roots.c"
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/reclaim.c"
int server_raft_host_store_failed(void){return 0;}
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"

static void test_record(const uint8_t *data, uint8_t rec[EFS_FRAG_RECORD_BYTES])
{
    struct efs_frag_ident id = {.kind = EFS_FRAG_KIND_CHUNK, .space = 1, .object = 42, .generation = 7,
        .payload_len = 4096, .coding_profile = EFS_FRAG_PROFILE_K2F1};
    uint8_t d[EFS_SUM_SIZE];
    efs_sum(data, 4096, d);
    assert(!efs_frag_record_encode(&id, d, rec));
}

static int async_put(struct put_sync_root *r, const char *path, uint8_t *data)
{
    uint8_t rec[EFS_FRAG_RECORD_BYTES];
    test_record(data, rec);
    struct shard_io_arg a = {.buf = data, .len = 4096, .is_write = 1, .rec = rec, .sync_root = r};
    strcpy(a.path, path);
    shard_io_thread(&a);
    return a.result;
}

int main(void)
{
    uint8_t *data = NULL;
    assert(!posix_memalign((void **)&data, 4096, 4096));
    memset(data, 0x49, 4096);

    char dir[EFS_TEST_PATH], away[EFS_TEST_PATH + 8], path[EFS_TEST_PATH + 64], there[EFS_TEST_PATH + 64];
    efs_test_path(dir, sizeof(dir), "efs-k493-XXXXXX");
    assert(efs_test_mkdtemp(dir));
    struct efsd_server *s = calloc(1, sizeof(*s));
    assert(s);
    assert(!pthread_mutex_init(&s->lock, NULL));
    s->storage_path_count = 1;
    strcpy(s->storage_paths[0], dir);
    assert(!server_storage_roots_init(s));
    assert(!server_put_sync_init(s));
    snprintf(path, sizeof(path), "%s/data/a/f", s->storage_paths[0]);
    struct put_sync_root *r = put_sync_root_for(s, path);
    assert(r);
    snprintf(away, sizeof(away), "%s.away", dir);
    assert(!rename(dir, away));
    assert(!mkdir(dir, 0755));
    int put = async_put(r, path, data);
    uint32_t roots = 0;
    int commit = put == EFS_OK ? server_put_sync_commit(s, &roots) : put;
    snprintf(there, sizeof(there), "%s/data/a/f", away);
    fprintf(stderr, "K493: put=%d commit=%d file on the new directory=%d on the root=%d\n",
            put, commit, !access(path, F_OK), !access(there, F_OK));
    assert(put != EFS_OK || commit != EFS_OK || !access(there, F_OK));
    free(data);
    return 0;
}
