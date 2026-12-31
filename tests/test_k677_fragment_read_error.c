/* K677: when pread() of a fragment returns -1 with EIO, the server logs
 * "fragment read error" with path and errno, increments its own read-error
 * counter to 1, and leaves the plain-miss counter (put_lost_finds) at 0. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int fail_pread;
static ssize_t k677_pread(int fd, void *buf, size_t n, off_t off)
{
    if (fail_pread) {
        errno = EIO;
        return -1;
    }
    return pread(fd, buf, n, off);
}

#define EFS_BENCH_BUILD
#define pread k677_pread
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/server_health.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "test_tmpdir.h"
#undef pread

extern uint64_t server_fragment_read_errors(void) __attribute__((weak));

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
    efs_test_path(root, sizeof(root), "efs-k677-XXXXXX");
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
    memset(body, 0x67, EFS_FRAGMENT_SIZE);

    uint8_t good[EFS_SUM_SIZE], sum[EFS_SUM_SIZE];
    efs_sum(body, EFS_FRAGMENT_SIZE, good);

    efs_ino_t ino = 677;
    efs_tls_chunk_gen = 677;
    efs_tls_write_root = 0;
    efs_tls_path_hint = -1;
    assert(server_write_fragment_with_sum_sync(&s, &ex, ino, 0, 0, body,
                                               EFS_FRAGMENT_SIZE, good) == EFS_OK);

    char path[8192];
    fragment_path_at(&s, 0, &ex, ino, 0, 0, path, sizeof(path));

    uint64_t errs_before = server_fragment_read_errors ? server_fragment_read_errors() : 0;
    assert(s.put_lost_finds == 0);

    char logpath[EFS_TEST_PATH];
    efs_test_path(logpath, sizeof(logpath), "efs-k677-log-XXXXXX");
    int lfd = mkstemp(logpath);
    assert(lfd >= 0);
    fflush(stderr);
    int saved_err = dup(STDERR_FILENO);
    assert(saved_err >= 0);
    assert(dup2(lfd, STDERR_FILENO) >= 0);

    uint32_t len = EFS_FRAGMENT_SIZE;
    int ok = 0;
    fail_pread = 1;
    int rc = server_read_fragment_with_sum(&s, &ex, ino, 0, 0, out, &len, sum, &ok);
    fail_pread = 0;

    fflush(stderr);
    assert(dup2(saved_err, STDERR_FILENO) >= 0);
    close(saved_err);

    char logbuf[16384];
    ssize_t ln = pread(lfd, logbuf, sizeof(logbuf) - 1, 0);
    assert(ln >= 0);
    logbuf[ln] = '\0';
    close(lfd);
    unlink(logpath);

    if (rc != EFS_ERR_IO) {
        fprintf(stderr, "K677 FAIL: expected EFS_ERR_IO, got %d\n", rc);
        return 1;
    }
    if (!strstr(logbuf, "fragment read error")) {
        fprintf(stderr, "K677 FAIL: missing 'fragment read error' in server log (captured %zd bytes)\n", ln);
        return 1;
    }
    char err_tok[32];
    snprintf(err_tok, sizeof(err_tok), "errno=%d", EIO);
    if (!strstr(logbuf, path) || !strstr(logbuf, err_tok)) {
        fprintf(stderr, "K677 FAIL: log line missing path or %s: %s\n", err_tok, logbuf);
        return 1;
    }
    if (!server_fragment_read_errors) {
        fprintf(stderr, "K677 FAIL: server_fragment_read_errors counter not defined\n");
        return 1;
    }
    uint64_t errs_after = server_fragment_read_errors();
    if (errs_after - errs_before != 1) {
        fprintf(stderr, "K677 FAIL: read error counter delta=%llu, want 1\n",
                (unsigned long long)(errs_after - errs_before));
        return 1;
    }
    if (s.put_lost_finds != 0) {
        fprintf(stderr, "K677 FAIL: plain miss counter put_lost_finds=%llu, want 0\n",
                (unsigned long long)s.put_lost_finds);
        return 1;
    }

    /* Plain miss increments put_lost_finds, not fragment_read_errors. */
    len = EFS_FRAGMENT_SIZE;
    ok = 0;
    assert(server_read_fragment_with_sum(&s, &ex, 678, 0, 0, out, &len, sum, &ok) == EFS_ERR_NOT_FOUND);
    assert(s.put_lost_finds == 1);
    assert(server_fragment_read_errors() - errs_before == 1);

    free(body);
    free(out);
    printf("K677: fragment read error logged with path and %s, read_errors=1, put_lost_finds=0 (plain miss=1) PASS\n",
           err_tok);
    return 0;
}
