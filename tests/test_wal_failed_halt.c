/* A member whose KV WAL has failed for good halts its groups, on a quiet group too. A failed fdatasync is sticky
 * (kv_wal.c, io_failed): the member can apply nothing until it restarts, but with nothing to apply it stayed leader and
 * served. The real host: server_raft_host_start, one voter, its real pump, then nothing is proposed. Expected: both
 * groups stop leading, are marked halted and name the way back, in three arms: the KV's fdatasync fails with EIO or with
 * ENOSPC (only the latter leaves the store unmarked, so a restart is the way back), or a merge cannot read a segment.
 * No efsd, no mount. link with -Wl,--wrap=pread */
#include "../src/server/raft_host.c"
#include "efs/kv_lsm.h"
#include "test_tmpdir.h"
#include <stdarg.h>
#include <sys/wait.h>

#define MUST(c) do { if (!(c)) { fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #c); exit(2); } } while (0)

static _Atomic int fail_kv;
static _Atomic int named; /* a halt line said the way back */
static int fail_errno = EIO, unreadable; /* the arm */
static pthread_t merger;
static _Atomic int fail_read;

/* The host's lines, seen here before the reporter's thread has them. */
void __wrap_efs_telemetry_log(int critical, const char *fmt, ...)
{
    char line[1024];
    va_list ap;
    (void)critical;
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    if (strstr(line, "INCOMPATIBLE")) {
        if (fail_errno == ENOSPC)
            named |= strstr(line, EFS_HALT_STORE_WHY) != NULL;
        else
            named |= strstr(line, EFS_HALT_REBUILD_WHY) != NULL && !strstr(line, "restart");
    }
    fputs(line, stderr);
}

static int barrier(int fd, int (*real)(int))
{
    char link[64], path[EFS_MAX_PATH] = {0};
    snprintf(link, sizeof(link), "/proc/self/fd/%d", fd);
    if (fail_kv && readlink(link, path, sizeof(path) - 1) > 0 && strstr(path, "/kv/")) {
        errno = fail_errno;
        return -1;
    }
    return real(fd);
}
ssize_t __real_pread(int, void *, size_t, off_t);
ssize_t __wrap_pread(int fd, void *p, size_t n, off_t off)
{
    if (fail_read && pthread_equal(pthread_self(), merger)) {
        errno = EIO;
        return -1;
    }
    return __real_pread(fd, p, n, off);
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

static int arm(void)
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

    uint8_t key[7] = {0xff, 0xff, 't', 'e', 's', 't', 0}, one = 1;
    int covered;
    if (unreadable) { /* two flushed segments, and the merge of them cannot read */
        for (int i = 0; i < 2; i++) {
            key[6] = (uint8_t)i;
            MUST(efs_kv_put(h->kv, key, sizeof(key), &one, 1) == EFS_OK && efs_kv_lsm_flush(h->kv) == EFS_OK);
        }
        merger = pthread_self();
        fail_read = 1;
        int rc = efs_kv_lsm_compact(h->kv);
        fail_read = 0;
        MUST(rc != EFS_OK && efs_kv_lsm_store_bad(h->kv));
    } else {
        fail_kv = 1;
        int rc = efs_kv_put(h->kv, key, sizeof(key), &one, 1);
        if (rc == EFS_OK) /* written under the pump's hold: its release failed, or this sync does */
            rc = efs_kv_lsm_sync_now(h->kv);
        MUST(rc != EFS_OK && efs_kv_lsm_sync_covered(h->kv, 0, &covered) == EFS_ERR_IO);
    }

    int ok = await(h, 1);
    printf("halt line names the way back %d\n", (int)named);
    ok = ok && named;
    char why[160] = ""; /* a halted group is not hosted: recovery skips it, and no cause is worded */
    ok = ok && server_raft_host_recovery_prove(0, why, sizeof(why)) == EFS_ERR_NOT_FOUND && !why[0];
    struct efs_msg_raft_status_reply st;
    server_raft_host_status(&st);
    for (int i = 0; i < HOST_NGROUPS; i++) {
        printf("status halted=%u\n", st.groups[i].halted);
        ok = ok && st.groups[i].halted == (fail_errno == ENOSPC ? 4 : 3); /* 3 is bad: status says --rebuild-kv */
    }
    printf("%s arm %s: a failed KV store halts the member's groups and names the way back\n", ok ? "PASS" : "FAIL",
           unreadable ? "unreadable segment" : fail_errno == ENOSPC ? "full drive" : "WAL EIO");
    fflush(stdout);
    _exit(ok ? 0 : 1); /* the host's threads are not torn down: the verdict is out */
}

int main(void)
{
    int red = 0;

    for (int a = 0; a < 3; a++) { /* one process per arm: a store that failed stays failed */
        fail_errno = a == 1 ? ENOSPC : EIO;
        unreadable = a == 2;
        fflush(stdout);
        pid_t pid = fork();
        MUST(pid >= 0);
        if (!pid)
            return arm();
        int st = 0;
        MUST(waitpid(pid, &st, 0) == pid);
        red |= !WIFEXITED(st) || WEXITSTATUS(st);
    }
    return red;
}
