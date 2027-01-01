/* K592: a fragment file longer on disk than written is still served with the
 * right bytes, and the server logs "fragment longer than written" once per
 * file with the path and both sizes. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define EFS_BENCH_BUILD
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/server_health.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"

void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}

int main(void)
{
    char root[EFS_TEST_PATH];
    efs_test_path(root, sizeof(root), "efs-k592-XXXXXX");
    assert(efs_test_mkdtemp(root));

    struct efsd_server s = {.id = 1, .node_count = 1, .storage_path_count = 1, .quota = 1ull << 30};
    pthread_mutex_init(&s.lock, NULL);
    s.nodes[0].id = 1;
    strcpy(s.storage_paths[0], root);
    strcpy(s.storage_path, root);

    struct efs_export ex = {.id = 1, .chunk_size = EFS_DEFAULT_CHUNK_SIZE};
    uint8_t *body = NULL, *out = NULL;
    assert(!posix_memalign((void **)&body, 4096, EFS_FRAGMENT_SIZE));
    assert(!posix_memalign((void **)&out, 4096, EFS_FRAGMENT_SIZE));
    for (size_t i = 0; i < EFS_FRAGMENT_SIZE; i++)
        body[i] = (uint8_t)((i * 37u + 13u) & 0xffu);

    uint8_t good[EFS_SUM_SIZE], sum[EFS_SUM_SIZE];
    efs_sum(body, EFS_FRAGMENT_SIZE, good);

    efs_ino_t ino = 592;
    efs_tls_chunk_gen = 592;
    efs_tls_write_root = 0;
    efs_tls_path_hint = -1;
    assert(server_write_fragment_with_sum_sync(&s, &ex, ino, 0, 0, body,
                                               EFS_FRAGMENT_SIZE, good) == EFS_OK);

    char path[8192];
    fragment_path_at(&s, 0, &ex, ino, 0, 0, path, sizeof(path));

    uint8_t extra[100];
    memset(extra, 0xee, sizeof(extra));
    int wfd = open(path, O_WRONLY | O_APPEND);
    assert(wfd >= 0);
    assert(write(wfd, extra, sizeof(extra)) == (ssize_t)sizeof(extra));
    assert(close(wfd) == 0);

    char logpath[EFS_TEST_PATH];
    efs_test_path(logpath, sizeof(logpath), "efs-k592-log-XXXXXX");
    int lfd = efs_test_mkstemp(logpath);
    assert(lfd >= 0);
    fflush(stderr);
    int saved_err = dup(STDERR_FILENO);
    assert(saved_err >= 0);
    assert(dup2(lfd, STDERR_FILENO) >= 0);

    for (int pass = 0; pass < 2; pass++) {
        uint32_t len = EFS_FRAGMENT_SIZE;
        int ok = 0;
        memset(out, 0, EFS_FRAGMENT_SIZE);
        memset(sum, 0, sizeof(sum));
        assert(server_read_fragment_with_sum(&s, &ex, ino, 0, 0, out, &len, sum, &ok) == EFS_OK);
        assert(ok == EFS_STORE_SUM_PRESENT && len == EFS_FRAGMENT_SIZE);
        assert(memcmp(out, body, EFS_FRAGMENT_SIZE) == 0);
        assert(memcmp(sum, good, EFS_SUM_SIZE) == 0);
    }

    fflush(stderr);
    assert(dup2(saved_err, STDERR_FILENO) >= 0);
    close(saved_err);

    char logbuf[16384];
    ssize_t ln = pread(lfd, logbuf, sizeof(logbuf) - 1, 0);
    assert(ln >= 0);
    logbuf[ln] = '\0';
    close(lfd);

    const char *hit = strstr(logbuf, "fragment longer than written");
    if (!hit) {
        fprintf(stderr, "K592 FAIL: missing 'fragment longer than written' in server log (captured %zd bytes)\n", ln);
        return 1;
    }
    if (strstr(hit + 1, "fragment longer than written")) {
        fprintf(stderr, "K592 FAIL: logged more than once for the same file:\n%s\n", logbuf);
        return 1;
    }
    char expect_sz[32], actual_sz[32];
    size_t want_sz = (size_t)EFS_FRAGMENT_SIZE + 4096u;
    snprintf(expect_sz, sizeof(expect_sz), "%zu", want_sz);
    snprintf(actual_sz, sizeof(actual_sz), "%zu", want_sz + sizeof(extra));
    assert(strstr(hit, "long_reads=1\n"));
    assert(!strstr(logbuf, "further over-length files are only counted"));
    assert(strstr(logbuf, path) != NULL);
    assert(strstr(logbuf, expect_sz) != NULL);
    assert(strstr(logbuf, actual_sz) != NULL);

    /* Exceed the diagnostic capacity, then revisit the first file. The
     * small sparse fixtures exercise the reader below record verification. */
    saved_err = dup(STDERR_FILENO);
    lfd = open(logpath, O_RDWR | O_TRUNC);
    assert(lfd >= 0 && saved_err >= 0 && dup2(lfd, STDERR_FILENO) >= 0);
    for (int i = 0; i < 257; i++) {
        char name[8192];
        snprintf(name, sizeof(name), "%s/tail-%d", root, i);
        int fd = open(name, O_WRONLY | O_CREAT | O_EXCL, 0600);
        assert(fd >= 0 && !ftruncate(fd, 8193));
        close(fd);
        uint8_t rec[EFS_FRAG_RECORD_BYTES];
        uint32_t got = 0;
        int present = 0;
        assert(!read_file_bytes(0, name, out, 4096, &got, rec, &present));
        assert(got == 4096 && present);
    }
    uint32_t len = EFS_FRAGMENT_SIZE;
    int ok = 0;
    assert(!server_read_fragment_with_sum(&s, &ex, ino, 0, 0, out, &len, sum, &ok));
    assert(ok && !memcmp(out, body, EFS_FRAGMENT_SIZE));
    fflush(stderr);
    assert(dup2(saved_err, STDERR_FILENO) >= 0);
    close(saved_err);
    assert(!lseek(lfd, 0, SEEK_SET));
    FILE *lines = fdopen(lfd, "r");
    assert(lines);
    unsigned reports = 0, limits = 0;
    while (fgets(logbuf, sizeof(logbuf), lines)) {
        assert(!strstr(logbuf, path));
        if (strstr(logbuf, "fragment longer than written")) {
            char count[64];
            /* The first file was read twice before this log was opened. */
            snprintf(count, sizeof(count), "long_reads=%u\n", ++reports + 2);
            assert(strstr(logbuf, count));
        }
        if (strstr(logbuf, "further over-length files are only counted")) {
            assert(reports == 255 && strstr(logbuf, "long_reads=257\n"));
            limits++;
        }
    }
    fclose(lines);
    assert(reports == 255 && limits == 1 && fragment_long_reads == 260);
    free(body);
    free(out);
    printf("K592: fragment longer than written logged once with path and both sizes (%s vs %s), data intact PASS\n",
           actual_sz, expect_sz);
    return 0;
}
