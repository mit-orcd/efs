/* A member whose KV WAL has failed for good halts its groups, on a quiet group too. A failed fdatasync is sticky
 * (kv_wal.c, io_failed): the member can apply nothing until it restarts, but with nothing to apply it stayed leader and
 * served. The real host: server_raft_host_start, one voter, its real pump. The KV's fdatasync fails once, one put
 * reaches it, then nothing is proposed. Expected: both groups stop leading, are marked halted and say so once. No efsd,
 * no mount. */
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"

#define MUST(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(2); } } while (0)

static _Atomic int fail_kv;

static int barrier(int fd, int (*real)(int))
{
    char link[64], path[EFS_MAX_PATH] = {0};
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    if (fail_kv && readlink(link, path, sizeof(path) - 1) > 0 && strstr(path, "/kv/")) {
        errno = EIO;
        return -1;
    }
    return real(fd);
}
int __real_fsync(int);
int __real_fdatasync(int);
int __wrap_fsync(int fd) { return barrier(fd, __real_fsync); }
int __wrap_fdatasync(int fd) { return barrier(fd, __real_fdatasync); }

/* groups leading and not halted / halted and not leading, as the pump left them */
static void look(struct efs_raft_host *h, int *serving, int *halted, int say)
{
    *serving = *halted = 0;
    pthread_mutex_lock(&h->mu);
    for (int i = 0; i < HOST_NGROUPS; i++) {
        int lead = efs_raft_role(h->g[i].r) == EFS_RAFT_LEADER;
        int bad = host_group_incompatible(h, h->g[i].group);
        *serving += lead && !bad;
        *halted += !lead && bad;
    }
    if (say) /* K545's predicates: they see a failed apply, and nothing is applied after the failure here */
        printf("apply_failed %d %d, store_failed %d\n", efs_raft_apply_failed(h->g[0].r),
               efs_raft_apply_failed(h->g[1].r), host_store_failed(h));
    pthread_mutex_unlock(&h->mu);
}

/* up to 5 s for *what to reach both groups */
static int await(struct efs_raft_host *h, int want_halted)
{
    int serving = 0, halted = 0;
    for (int n = 0; n < 500; n++) {
        look(h, &serving, &halted, 0);
        if ((want_halted ? halted : serving) == HOST_NGROUPS)
            break;
        nanosleep(&(struct timespec){0, 10 * 1000 * 1000}, NULL);
    }
    look(h, &serving, &halted, 1);
    printf("leading and served %d, halted %d of %d\n", serving, halted, HOST_NGROUPS);
    return (want_halted ? halted : serving) == HOST_NGROUPS;
}

int main(void)
{
    static struct efsd_server s;
    char dir[EFS_TEST_PATH];

    efs_test_path(dir, sizeof(dir), "efs-walhalt-XXXXXX");
    MUST(efs_test_mkdtemp(dir));
    s.id = 1;
    s.incarnation = 1;
    s.mstore.state = EFS_MEMBER_FORMED;
    s.mstore.members.count = 1;
    s.mstore.members.formed = 1;
    s.mstore.members.cluster = 1;
    s.mstore.members.m[0].id = 1;
    s.mstore.members.m[0].port = 1;
    s.mstore.members.m[0].token = 1;
    strcpy(s.mstore.members.m[0].addr, "127.0.0.1");
    snprintf(s.storage_path, sizeof(s.storage_path), "%s", dir);
    MUST(server_raft_host_start(&s) == EFS_OK);
    struct efs_raft_host *h = g_host;
    MUST(await(h, 0)); /* control: both groups lead and serve on a sound store */

    fail_kv = 1;
    uint8_t key[7] = {0xff, 0xff, 't', 'e', 's', 't', 0}, one = 1;
    int rc = efs_kv_put(h->kv, key, sizeof(key), &one, 1), covered;
    if (rc == EFS_OK) /* written under the pump's hold: its release failed, or this sync does */
        rc = efs_kv_lsm_sync_now(h->kv);
    MUST(rc != EFS_OK && efs_kv_lsm_sync_covered(h->kv, 0, &covered) == EFS_ERR_IO);

    int ok = await(h, 1);
    printf(ok ? "PASS a failed KV WAL halts the member's groups\n" :
                "FAIL a member whose KV WAL has failed still leads or serves\n");
    fflush(stdout);
    _exit(ok ? 0 : 1); /* the host's threads are not torn down: the verdict is out */
}
