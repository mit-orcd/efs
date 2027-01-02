/* Durable Raft-store tests: the on-disk efs_raft_store must be observably
 * identical to the in-memory one, and must not lose an fsynced record.
 *
 * Two properties get their own hard cases, because they are the ones a
 * plausible-looking implementation gets wrong: a torn tail must be discarded
 * WITHOUT discarding good records behind it, and a real crash (a process that
 * _exits without flushing) must still find everything that was fsynced. */
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/raft_disk.h"
#include "../src/raft/raft_disk_internal.h"

#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <signal.h>
#include <sys/resource.h>
#include "test_tmpdir.h"

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

static char g_dir[512];

static void rmtree(const char *dir)
{
    DIR *d = opendir(dir);
    struct dirent *de;
    char p[1024];

    if (!d)
        return;
    while ((de = readdir(d))) {
        if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0)
            continue;
        snprintf(p, sizeof(p), "%s/%s", dir, de->d_name);
        unlink(p);
    }
    closedir(d);
    rmdir(dir);
}

static int st_append(struct efs_raft_store *s, uint64_t idx, uint64_t term,
                     const char *cmd)
{
    return s->append(s, idx, term, (const uint8_t *)cmd,
                     (uint32_t)strlen(cmd));
}

/* Reads index idx and compares term and payload. */
static int st_check(struct efs_raft_store *s, uint64_t idx, uint64_t term,
                    const char *cmd)
{
    uint8_t buf[512];
    uint32_t clen = sizeof(buf);
    uint64_t got_term = 0;

    if (s->get(s, idx, &got_term, buf, &clen) != EFS_OK)
        return 0;
    if (got_term != term)
        return 0;
    if (clen != strlen(cmd))
        return 0;
    return clen == 0 || memcmp(buf, cmd, clen) == 0;
}

/* get() of the snapshot's own index: the term must match; the payload is
 * the original command while the entry sits in a retained window, empty
 * once it has been compacted. */
static int st_snapped(struct efs_raft_store *s, uint64_t idx, uint64_t term,
                      const char *cmd)
{
    uint8_t buf[512];
    uint32_t clen = sizeof(buf);
    uint64_t got_term = 0;

    if (s->get(s, idx, &got_term, buf, &clen) != EFS_OK)
        return 0;
    if (got_term != term)
        return 0;
    if (clen == 0)
        return 1;
    return clen == strlen(cmd) && memcmp(buf, cmd, clen) == 0;
}

/* get() below the snapshot: NOT_FOUND, or exactly the original entry. */
static int st_below_snap(struct efs_raft_store *s, uint64_t idx,
                         uint64_t term, const char *cmd)
{
    uint8_t buf[512];
    uint32_t clen = sizeof(buf);
    uint64_t got_term = 0;
    int rc = s->get(s, idx, &got_term, buf, &clen);

    if (rc == EFS_ERR_NOT_FOUND)
        return 1;
    return rc == EFS_OK && got_term == term && clen == strlen(cmd) &&
           memcmp(buf, cmd, clen) == 0;
}

/* --- semantics: disk must match raft_mem ----------------------------- */

/* Runs the same script against both stores and compares every answer, so
 * the two implementations cannot drift. */
static void drive_pair(struct efs_raft_store *a, struct efs_raft_store *b)
{
    uint64_t ai, at, bi, bt;
    uint64_t t1, t2;
    uint8_t b1[64], b2[64];
    uint32_t c1, c2;
    int r1, r2, k;

    for (k = 1; k <= 6; k++) {
        char cmd[32];

        snprintf(cmd, sizeof(cmd), "cmd-%d", k);
        r1 = st_append(a, (uint64_t)k, 7, cmd);
        r2 = st_append(b, (uint64_t)k, 7, cmd);
        CHECK(r1 == r2 && r1 == EFS_OK, "append rc differs");
    }
    /* Gap must be rejected by both. */
    r1 = st_append(a, 99, 7, "gap");
    r2 = st_append(b, 99, 7, "gap");
    CHECK(r1 == r2 && r1 != EFS_OK, "gap append should fail on both");

    /* In-place overwrite of an existing slot. */
    r1 = st_append(a, 3, 9, "rewritten");
    r2 = st_append(b, 3, 9, "rewritten");
    CHECK(r1 == r2 && r1 == EFS_OK, "overwrite rc differs");
    CHECK(st_check(a, 3, 9, "rewritten") && st_check(b, 3, 9, "rewritten"),
          "overwrite not visible");

    a->last(a, &ai, &at);
    b->last(b, &bi, &bt);
    CHECK(ai == bi && at == bt && ai == 6, "last differs");

    r1 = a->truncate_from(a, 5);
    r2 = b->truncate_from(b, 5);
    CHECK(r1 == r2 && r1 == EFS_OK, "truncate rc differs");
    a->last(a, &ai, &at);
    b->last(b, &bi, &bt);
    CHECK(ai == bi && ai == 4, "last after truncate differs");
    c1 = sizeof(b1);
    c2 = sizeof(b2);
    r1 = a->get(a, 5, &t1, b1, &c1);
    r2 = b->get(b, 5, &t2, b2, &c2);
    CHECK(r1 == r2 && r1 == EFS_ERR_NOT_FOUND, "truncated index still there");

    /* Short buffer: same rc and same required length from both. */
    c1 = 2;
    c2 = 2;
    r1 = a->get(a, 1, &t1, b1, &c1);
    r2 = b->get(b, 1, &t2, b2, &c2);
    CHECK(r1 == r2 && c1 == c2 && c1 == 5, "short-buffer answer differs");

    r1 = a->save_snap(a, 2, 7);
    r2 = b->save_snap(b, 2, 7);
    CHECK(r1 == r2 && r1 == EFS_OK, "save_snap rc differs");
    /* The snapshot index itself still answers with its term. A store
     * that keeps a retained window (raft_disk, EFS_RAFT_SNAP_BYTES) still
     * holds the entry's payload; one that compacts at once (raft_mem)
     * answers with an empty command. Both are the contract (raft.h
     * log_floor). */
    CHECK(st_snapped(a, 2, 7, "cmd-2") && st_snapped(b, 2, 7, "cmd-2"),
          "snap index should report its term");
    /* Below the snapshot: gone, or still the original entry — never
     * anything else. */
    CHECK(st_below_snap(a, 1, 7, "cmd-1") && st_below_snap(b, 1, 7, "cmd-1"),
          "compacted prefix answers wrongly");
    a->last(a, &ai, &at);
    b->last(b, &bi, &bt);
    CHECK(ai == bi && ai == 4, "last after snap differs");
    CHECK(st_check(a, 3, 9, "rewritten") && st_check(b, 3, 9, "rewritten"),
          "entry above snap lost");

    r1 = a->truncate_from(a, 2);
    r2 = b->truncate_from(b, 2);
    CHECK(r1 == r2 && r1 != EFS_OK, "truncate into snapshot should fail");

    a->save_hard(a, 11, 3);
    b->save_hard(b, 11, 3);
    a->load_hard(a, &ai, (int32_t *)&at);
    b->load_hard(b, &bi, (int32_t *)&bt);
    CHECK(ai == bi && ai == 11, "hard state differs");

    /* InstallSnapshot past the log end (a follower whose log never held the
     * snapshotted prefix): raft_mem clamps the drop, disk must too — the
     * old disk guard rejected this with INVAL and wedged live catch-up. */
    r1 = a->save_snap(a, 100, 9);
    r2 = b->save_snap(b, 100, 9);
    CHECK(r1 == r2 && r1 == EFS_OK, "skip-ahead save_snap rc differs");
    a->last(a, &ai, &at);
    b->last(b, &bi, &bt);
    CHECK(ai == bi && ai == 100 && at == 9, "last after skip-ahead snap");
    c1 = sizeof(b1);
    c2 = sizeof(b2);
    r1 = a->get(a, 3, &t1, b1, &c1);
    r2 = b->get(b, 3, &t2, b2, &c2);
    CHECK(r1 == r2 && r1 == EFS_ERR_NOT_FOUND,
          "skip-ahead snap left old entries");
    /* A backwards snapshot is still invalid on both. */
    r1 = a->save_snap(a, 50, 9);
    r2 = b->save_snap(b, 50, 9);
    CHECK(r1 == r2 && r1 != EFS_OK, "backwards save_snap should fail");
}

static void test_matches_mem(void)
{
    struct efs_raft_store *mem = efs_raft_mem_create();
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_NOSYNC);
    struct efs_raft_store *disk;
    uint32_t o = 0, n = 0;

    CHECK(mem != NULL && d != NULL, "open failed");
    if (!mem || !d)
        return;
    disk = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(disk != NULL, "group failed");
    if (!disk)
        return;
    /* Never saved: both must say NOT_FOUND, not "zero". */
    CHECK(mem->load_cfg(mem, &o, &n) == EFS_ERR_NOT_FOUND &&
              disk->load_cfg(disk, &o, &n) == EFS_ERR_NOT_FOUND,
          "unsaved cfg should be NOT_FOUND");
    drive_pair(mem, disk);
    efs_raft_mem_free(mem);
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* One hold, several appends: the fsync covers every record written
 * before the release, and not a record written under the next hold. */
static void test_hold_covers_batch(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    struct efs_raft_store *s;
    uint64_t synced, covered;

    CHECK(d != NULL, "open failed");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "hold");
    CHECK(st_append(s, 1, 1, "a") == EFS_OK, "append 1");
    CHECK(st_append(s, 2, 1, "b") == EFS_OK, "append 2");
    CHECK(st_append(s, 3, 1, "c") == EFS_OK, "append 3");
    synced = efs_raft_disk_synced_bytes(d);
    covered = efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD, synced);
    CHECK(covered == 0, "unsynced batch must not be covered");
    CHECK(efs_raft_disk_sync_release_wait(d) == EFS_OK, "release");
    synced = efs_raft_disk_synced_bytes(d);
    covered = efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD, synced);
    CHECK(covered == 3, "fsync covers the whole hold");
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "hold 2");
    CHECK(st_append(s, 4, 1, "d") == EFS_OK, "append 4");
    covered = efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD, synced);
    CHECK(covered == 3, "a later hold is not covered by the previous fsync");
    CHECK(s->durable_index(s) == 3, "apply may not pass the synced tail");
    CHECK(efs_raft_disk_sync_release_wait(d) == EFS_OK, "release 2");
    synced = efs_raft_disk_synced_bytes(d);
    covered = efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD, synced);
    CHECK(covered == 4, "second fsync covers the new record");
    CHECK(s->durable_index(s) == 4, "the fsync releases apply");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* A REPORT releases its own shared hold, but must wait for another owner
 * before advertising either group's deferred log bytes. */
struct release_wait_test {
    struct efs_raft_disk *disk;
    int done, rc;
};
static void *release_wait_thread(void *arg)
{
    struct release_wait_test *t = arg;
    t->rc = efs_raft_disk_sync_release_wait(t->disk);
    __atomic_store_n(&t->done, 1, __ATOMIC_RELEASE);
    return NULL;
}
static void test_nested_hold_wait(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "nested hold disk opens");
    if (!d) return;
    struct efs_raft_store *s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "REPORT hold");
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "concurrent hold");
    CHECK(st_append(s, 1, 1, "shared") == EFS_OK, "deferred REPORT append");
    struct release_wait_test t = { .disk = d };
    pthread_t thread;
    int created = pthread_create(&thread, NULL, release_wait_thread, &t);
    CHECK(!created, "start REPORT release waiter");
    if (!created) {
        unsigned spin;
        for (spin = 0; spin < 1000 && efs_raft_disk_sync_depth(d) != 1; spin++)
            usleep(1000);
        CHECK(efs_raft_disk_sync_depth(d) == 1, "waiter drops only its hold");
        CHECK(!__atomic_load_n(&t.done, __ATOMIC_ACQUIRE), "REPORT cannot finish before shared sync");
        CHECK(efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD,
              efs_raft_disk_synced_bytes(d)) == 0, "deferred suffix remains uncovered");
        CHECK(efs_raft_disk_sync_release(d) == EFS_OK, "other owner synchronizes shared log");
        pthread_join(thread, NULL);
        CHECK(t.rc == EFS_OK && t.done, "REPORT waiter completes after sync");
        CHECK(efs_raft_disk_covered_index(d, EFS_RAFT_GROUP_SHARD,
              efs_raft_disk_synced_bytes(d)) == 1, "released suffix covered");
    } else {
        (void)efs_raft_disk_sync_release(d);
        (void)efs_raft_disk_sync_release(d);
    }
    efs_raft_disk_close(d);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "cold reopen shared sync");
    if (d) {
        s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
        CHECK(st_check(s, 1, 1, "shared"), "shared synchronized bytes survive cold reopen");
        efs_raft_disk_close(d);
    }
    rmtree(g_dir);
}

/* No sync runs if the final owner fails to write. Earlier waiters must
 * still see the failure and must never publish their deferred entries. */
static void test_nested_hold_append_error(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "open failed-append test log");
    if (!d) return;
    struct efs_raft_store *s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "first hold");
    CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "last hold");
    CHECK(st_append(s, 1, 1, "pending") == EFS_OK, "append under hold");
    struct release_wait_test t = { .disk = d };
    pthread_t thread;
    int created = pthread_create(&thread, NULL, release_wait_thread, &t);
    CHECK(!created, "start deferred waiter");
    if (!created) {
        unsigned i;
        for (i = 0; i < 1000 && efs_raft_disk_sync_depth(d) != 1; i++)
            usleep(1000);
        CHECK(efs_raft_disk_sync_depth(d) == 1, "first owner is waiting");
        pthread_mutex_lock(&d->mu);
        int fd = d->fd;
        d->fd = -1;
        pthread_mutex_unlock(&d->mu);
        int rc = st_append(s, 2, 1, "refused");
        pthread_mutex_lock(&d->mu);
        d->fd = fd;
        pthread_mutex_unlock(&d->mu);
        CHECK(rc == EFS_ERR_IO, "last append fails");
        CHECK(efs_raft_disk_sync_release(d) == EFS_ERR_IO, "last release sees failed log");
        for (i = 0; i < 1000 && !__atomic_load_n(&t.done, __ATOMIC_ACQUIRE); i++)
            usleep(1000);
        if (!__atomic_load_n(&t.done, __ATOMIC_ACQUIRE)) {
            CHECK(0, "append failure did not wake the deferred waiter");
            pthread_mutex_lock(&d->mu);
            pthread_cond_broadcast(&d->cv); /* let a failing test finish */
            pthread_mutex_unlock(&d->mu);
        }
        pthread_join(thread, NULL);
        CHECK(t.rc == EFS_ERR_IO, "earlier waiter sees failed log");
        CHECK(efs_raft_disk_sync_depth(d) == 0, "both holds released");
        CHECK(s->durable_index(s) == 0, "neither entry is durable");
    } else {
        (void)efs_raft_disk_sync_release(d);
        (void)efs_raft_disk_sync_release(d);
    }
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* --- durability ------------------------------------------------------ */

static void test_reopen(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    struct efs_raft_store *s;
    uint64_t idx = 0, term = 0;
    int32_t vote = 0;
    uint32_t o = 0, n = 0;

    CHECK(d != NULL, "open failed");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(st_append(s, 1, 4, "alpha") == EFS_OK, "append 1");
    CHECK(st_append(s, 2, 4, "beta") == EFS_OK, "append 2");
    CHECK(st_append(s, 3, 5, "gamma") == EFS_OK, "append 3");
    CHECK(s->save_hard(s, 5, 2) == EFS_OK, "save_hard");
    CHECK(s->save_cfg(s, 7, 0) == EFS_OK, "save_cfg");
    /* A second group on the SAME log, to prove the multiplexing survives. */
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_CTRL);
    CHECK(st_append(s, 1, 2, "ctrl-one") == EFS_OK, "ctrl append");
    CHECK(s->save_hard(s, 2, 1) == EFS_OK, "ctrl save_hard");
    efs_raft_disk_close(d);

    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "reopen failed");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(st_check(s, 1, 4, "alpha"), "entry 1 lost");
    CHECK(st_check(s, 2, 4, "beta"), "entry 2 lost");
    CHECK(st_check(s, 3, 5, "gamma"), "entry 3 lost");
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 3 && term == 5,
          "last wrong after reopen");
    CHECK(s->load_hard(s, &term, &vote) == EFS_OK && term == 5 && vote == 2,
          "hard state lost");
    CHECK(s->load_cfg(s, &o, &n) == EFS_OK && o == 7 && n == 0, "cfg lost");
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_CTRL);
    CHECK(st_check(s, 1, 2, "ctrl-one"), "ctrl entry lost");
    CHECK(s->load_hard(s, &term, &vote) == EFS_OK && term == 2 && vote == 1,
          "ctrl hard state lost or crossed with the other group");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* A truncate must survive a restart: if it does not, a follower that removed
 * conflicting entries gets them back and diverges from the leader. */
static void test_truncate_persists(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    struct efs_raft_store *s;
    uint64_t idx = 0, term = 0;

    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    st_append(s, 1, 1, "keep");
    st_append(s, 2, 1, "drop-me");
    st_append(s, 3, 1, "drop-me-too");
    CHECK(s->truncate_from(s, 2) == EFS_OK, "truncate");
    st_append(s, 2, 9, "replacement");
    efs_raft_disk_close(d);

    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 2 && term == 9,
          "truncate did not persist");
    CHECK(st_check(s, 1, 1, "keep"), "entry below truncate lost");
    CHECK(st_check(s, 2, 9, "replacement"), "replacement lost");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* --- crash recovery -------------------------------------------------- */

static void test_torn_tail(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    struct efs_raft_store *s;
    char path[600];
    uint64_t idx = 0, term = 0, end;
    int fd;

    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    st_append(s, 1, 1, "one");
    st_append(s, 2, 1, "two");
    end = efs_raft_disk_bytes(d);
    efs_raft_disk_close(d);

    /* Append a half-written record, the way a crash mid-write leaves one. */
    snprintf(path, sizeof(path), "%s/raft.log", g_dir);
    fd = open(path, O_WRONLY);
    CHECK(fd >= 0, "open log");
    if (fd >= 0) {
        const char junk[] = "\x00\x00\x01\x00\x00\x00\x00\x40partial";
        CHECK(pwrite(fd, junk, sizeof(junk) - 1, (off_t)end) > 0,
              "write partial at valid tail, before reserved zeros");
        close(fd);
    }
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "open must recover, not refuse, a torn tail");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 2,
          "good records behind the torn tail were lost");
    CHECK(st_check(s, 2, 1, "two"), "entry 2 lost");
    /* The tail must be gone, so the next append lands at a clean boundary. */
    CHECK(st_append(s, 3, 1, "three") == EFS_OK, "append after torn tail");
    efs_raft_disk_close(d);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(st_check(s, 3, 1, "three"), "post-recovery append did not persist");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* _exit() in a child: no atexit, no stdio flush, no clean close. Anything
 * that comes back was on the device because fsync put it there. */
static void test_crash_durability(void)
{
    struct efs_raft_disk *d;
    struct efs_raft_store *s;
    uint64_t idx = 0, term = 0;
    pid_t pid = fork();
    int status = 0;

    CHECK(pid >= 0, "fork");
    if (pid < 0)
        return;
    if (pid == 0) {
        d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
        if (!d)
            _exit(2);
        s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
        if (st_append(s, 1, 3, "survives") != EFS_OK)
            _exit(3);
        if (s->save_hard(s, 3, 1) != EFS_OK)
            _exit(4);
        _exit(0);
    }
    waitpid(pid, &status, 0);
    CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0, "child failed");
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "open after crash");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 1 && term == 3,
          "fsynced entry did not survive a crash");
    CHECK(st_check(s, 1, 3, "survives"), "fsynced payload lost");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* Cross multiple allocation chunks, rotate, then crash with a zero-filled
 * reserved tail. The durable watermark must count only actual records and
 * recovery must append at that boundary, not behind the reserved zeros. */
static void test_reserved_tail(void)
{
    struct efs_raft_disk *d;
    struct efs_raft_store *s;
    char cmd[401], path[600];
    uint64_t idx = 0, term = 0;
    int status = 0;
    pid_t pid;

    memset(cmd, 'p', sizeof(cmd) - 1);
    cmd[sizeof(cmd) - 1] = 0;
    snprintf(path, sizeof(path), "%s/raft.log", g_dir);
    pid = fork();
    CHECK(pid >= 0, "reserved tail fork");
    if (pid < 0) return;
    if (pid == 0) {
        struct stat st;
        d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
        if (!d) _exit(2);
        s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
        if (efs_raft_disk_sync_hold(d) != EFS_OK) _exit(3);
        for (uint64_t i = 1; i <= 5000; i++)
            if (st_append(s, i, 3, cmd) != EFS_OK) _exit(4);
        if (efs_raft_disk_sync_release_wait(d) != EFS_OK) _exit(5);
        if (efs_raft_disk_synced_bytes(d) != efs_raft_disk_bytes(d)) _exit(6);
        if (stat(path, &st) || (uint64_t)st.st_size < efs_raft_disk_bytes(d))
            _exit(7);
        if (efs_raft_disk_rotate(d) != EFS_OK) _exit(8);
        if (st_append(s, 5001, 3, "after rotation") != EFS_OK) _exit(9);
        if (efs_raft_disk_synced_bytes(d) != efs_raft_disk_bytes(d)) _exit(10);
        _exit(0);
    }
    waitpid(pid, &status, 0);
    CHECK(WIFEXITED(status) && WEXITSTATUS(status) == 0,
          "reserved tail child failed");
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "reserved tail reopen");
    if (!d) return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 5001,
          "reserved tail must not hide records across allocation boundaries");
    CHECK(st_check(s, 1, 3, cmd) && st_check(s, 5000, 3, cmd) &&
          st_check(s, 5001, 3, "after rotation"), "reserved payloads survive");
    CHECK(st_append(s, 5002, 3, "after recovery") == EFS_OK,
          "append after reserved tail recovery");
    efs_raft_disk_close(d);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "reserved tail second reopen");
    if (!d) return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(st_check(s, 5002, 3, "after recovery"), "post-recovery append survives");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* --- rotation -------------------------------------------------------- */

/* The log must not grow without bound as truncation makes records dead,
 * and rotation must preserve the live state exactly — including a
 * snapshot whose retained window (EFS_RAFT_SNAP_BYTES) still starts at
 * index 1. That case is the first 512 MiB of every group's life: the
 * rotated SNAP record carries log_base 0, and replay must read 0 as "the
 * window starts at 1", not as "no window, compact everything" — which is
 * what it did until Oct 1 2026 (reopen after rotation returned NULL). */
static void test_rotation(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_NOSYNC);
    struct efs_raft_store *s;
    uint64_t before, after, idx = 0, term = 0;
    uint32_t clen;
    char cmd[256];
    int k;

    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    memset(cmd, 'x', sizeof(cmd) - 1);
    cmd[sizeof(cmd) - 1] = '\0';
    for (k = 1; k <= 400; k++)
        CHECK(st_append(s, (uint64_t)k, 1, cmd) == EFS_OK, "bulk append");
    /* Truncate half: 200 records in the file are dead. Rotation must
     * shrink the file to the live 200 and nothing else. */
    CHECK(s->truncate_from(s, 201) == EFS_OK, "truncate");
    before = efs_raft_disk_bytes(d);
    CHECK(efs_raft_disk_rotate(d) == EFS_OK, "rotate");
    after = efs_raft_disk_bytes(d);
    CHECK(after < before, "rotation did not shrink the log");
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 200,
          "rotation lost the live tail");
    CHECK(st_check(s, 1, 1, cmd) && st_check(s, 200, 1, cmd),
          "rotation lost a live payload");
    /* Snapshot through 150. 200 × 255 B is far inside the window, so
     * every entry stays, log_base stays 0, and a rotation writes a SNAP
     * record with base 0 followed by entries from index 1. */
    CHECK(s->save_snap(s, 150, 1) == EFS_OK, "save_snap");
    CHECK(efs_raft_disk_rotate(d) == EFS_OK, "rotate after snapshot");
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 200,
          "snapshot rotation lost the tail");
    efs_raft_disk_close(d);

    /* And the rotated file must be what a restart reads. */
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_NOSYNC);
    CHECK(d != NULL, "reopen after rotation");
    if (!d)
        return;
    s = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    CHECK(s->last(s, &idx, &term) == EFS_OK && idx == 200,
          "rotated log did not replay");
    CHECK(s->load_snap(s, &idx, &term) == EFS_OK && idx == 150 && term == 1,
          "snapshot did not replay");
    CHECK(st_check(s, 200, 1, cmd), "rotated payload did not replay");
    CHECK(st_check(s, 1, 1, cmd) && st_check(s, 150, 1, cmd),
          "retained window did not replay");
    clen = 0;
    CHECK(s->get(s, 201, &term, NULL, &clen) == EFS_ERR_NOT_FOUND,
          "truncated entry came back");
    /* A follower inside the window is served from the log: 1 is the floor. */
    CHECK(s->log_floor == NULL || s->log_floor(s) == 1,
          "log_floor is not the window start");
    efs_raft_disk_close(d);
    rmtree(g_dir);
}

/* --- the real state machine on the durable store --------------------- */

/* A single-node group must elect itself, commit, and — after a restart that
 * keeps only the store — still know its term, its vote and its log. */
/* A single-voter group never sends, but efs_raft_new still requires a sink. */
static int drop_send(void *net, const struct efs_raft_msg *msg)
{
    (void)net;
    (void)msg;
    return EFS_OK;
}

static int count_apply(void *app, uint64_t index, uint64_t term,
                       const uint8_t *cmd, uint32_t clen)
{
    (void)index;
    (void)term;
    (void)cmd;
    (void)clen;
    (*(int *)app)++;
    return EFS_OK;
}

static void test_raft_on_disk_store(void)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_NOSYNC);
    struct efs_raft_store *store;
    struct efs_raft_cfg cfg;
    struct efs_raft *r;
    int applied = 0, i;
    uint64_t commit;

    if (!d)
        return;
    store = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    memset(&cfg, 0, sizeof(cfg));
    cfg.id = 0;
    cfg.n = 1;
    cfg.voters = 1;
    cfg.election_ticks = 2;
    cfg.heartbeat_ticks = 1;
    cfg.boot_id = 1;
    cfg.group = EFS_RAFT_GROUP_SHARD;
    cfg.store = store;
    cfg.store_ctx = store;
    cfg.send = drop_send;
    cfg.apply = count_apply;
    cfg.app = &applied;
    r = efs_raft_new(&cfg);
    CHECK(r != NULL, "raft_new on the disk store");
    if (!r) {
        efs_raft_disk_close(d);
        return;
    }
    for (i = 0; i < 8 && efs_raft_role(r) != EFS_RAFT_LEADER; i++)
        efs_raft_tick(r);
    CHECK(efs_raft_role(r) == EFS_RAFT_LEADER, "single node did not lead");
    for (i = 0; i < 5; i++) {
        uint8_t cmd[8] = { 'o', 'p', (uint8_t)('0' + i), 0, 0, 0, 0, 0 };

        CHECK(efs_raft_propose(r, cmd, 3, NULL) == EFS_OK, "propose");
    }
    for (i = 0; i < 8; i++)
        efs_raft_tick(r);
    commit = efs_raft_commit(r);
    CHECK(commit >= 5, "commands did not commit");
    CHECK(applied >= 5, "commands did not apply");
    efs_raft_free(r);

    /* Restart: same store, new boot_id, nothing else carried over. */
    applied = 0;
    cfg.boot_id = 2;
    r = efs_raft_new(&cfg);
    CHECK(r != NULL, "raft_new after restart");
    if (!r) {
        efs_raft_disk_close(d);
        return;
    }
    CHECK(efs_raft_term(r) > 0, "term lost across restart");
    for (i = 0; i < 8 && efs_raft_role(r) != EFS_RAFT_LEADER; i++)
        efs_raft_tick(r);
    for (i = 0; i < 8; i++)
        efs_raft_tick(r);
    /* The log survived, so the same commands re-apply from the snapshot
     * point — which is exactly why apply must be idempotent. */
    CHECK(efs_raft_commit(r) >= commit, "commit index went backwards");
    CHECK(applied >= 5, "log did not replay into the state machine");
    efs_raft_free(r);
    efs_raft_disk_close(d);
    rmtree(g_dir);
}


static struct efs_raft_disk *recv_disk;
static unsigned recv_acks, recv_applies;
static int recv_crash_at_ack;
static unsigned recv_ack_target,recv_apply_at_ack;
static int durable_recv_send(void *ctx,const struct efs_raft_msg *m)
{
    (void)ctx;
    if(m->success && m->match_index) {
        uint64_t covered=efs_raft_disk_covered_index(recv_disk,EFS_RAFT_GROUP_SHARD,
                                                   efs_raft_disk_synced_bytes(recv_disk));
        CHECK(m->match_index<=covered,"follower ACK covered despite another group's shared hold");
        recv_acks++;
        if (recv_crash_at_ack && recv_acks==recv_ack_target) {
            CHECK(recv_applies==recv_apply_at_ack,"ACK crash preserves path-specific durable apply ordering");
            CHECK(efs_raft_disk_sync_depth(recv_disk)==1,"ACK crash retains unrelated hold ownership");
            _exit(failures?1:0);
        }
    }
    return EFS_OK;
}
static int durable_recv_apply(void *ctx,uint64_t index,uint64_t term,
                              const uint8_t *cmd,uint32_t len)
{
    (void)ctx;(void)term;(void)cmd;(void)len;
    CHECK(index<=efs_raft_disk_covered_index(recv_disk,EFS_RAFT_GROUP_SHARD,
                        efs_raft_disk_synced_bytes(recv_disk)),"follower applies durable bytes");
    recv_applies++;return EFS_OK;
}
static void test_recv_batch_crash(int at_ack,int mode)
{
    recv_crash_at_ack=at_ack;recv_ack_target=mode==2?1:3;recv_apply_at_ack=mode?3:0;
    pid_t child=fork();CHECK(child>=0,"fork receive crash");
    if(child==0) {
        recv_disk=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);
        CHECK(recv_disk!=NULL,"open receive crash disk");if(!recv_disk)_exit(1);
        struct efs_raft_store *store=efs_raft_disk_group(recv_disk,EFS_RAFT_GROUP_SHARD);
        struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.election_ticks=10;cfg.heartbeat_ticks=1;
        cfg.store=store;cfg.store_ctx=store;cfg.send=durable_recv_send;cfg.apply=durable_recv_apply;
        struct efs_raft *r=efs_raft_new(&cfg);CHECK(r!=NULL,"new receive crash follower");
        if(!r)_exit(1);
        struct efs_raft_msg msgs[3];memset(msgs,0,sizeof(msgs));
        msgs[0].type=EFS_RAFT_MSG_AE_REQ;msgs[0].from=0;msgs[0].to=1;msgs[0].term=2;
        CHECK(efs_raft_recv(r,&msgs[0])==EFS_OK,"establish disk follower leader");
        CHECK(efs_raft_disk_sync_hold(recv_disk)==EFS_OK,"other group's shared hold");
        struct efs_raft_store *other=efs_raft_disk_group(recv_disk,EFS_RAFT_GROUP_CTRL);
        CHECK(st_append(other,1,2,"other")==EFS_OK,"other group's deferred append");
        for(unsigned i=0;i<3;i++) {
            msgs[i]=msgs[0];msgs[i].prev_index=i;msgs[i].prev_term=i?2:0;
            msgs[i].nentries=1;msgs[i].entries[0].term=2;
            msgs[i].entries[0].cmd=(const uint8_t*)"new";msgs[i].entries[0].clen=3;
            msgs[i].leader_commit=i+1;
        }
        if(mode==0)CHECK(efs_raft_recv_batch(r,msgs,3)==EFS_OK,"receive durable cohort");
        else if(mode==1){for(unsigned i=0;i<3;i++)CHECK(efs_raft_recv(r,&msgs[i])==EFS_OK,"single fallback durable despite foreign hold");}
        else {msgs[0].nentries=3;msgs[0].entries[1]=msgs[0].entries[2]=msgs[0].entries[0];msgs[0].leader_commit=3;CHECK(efs_raft_recv(r,msgs)==EFS_OK,"multi-entry fallback durable despite foreign hold");}
        CHECK(recv_acks==recv_ack_target && recv_applies==3,"every successful ACK/apply issued");
        CHECK(efs_raft_disk_sync_depth(recv_disk)==1,"does not consume another group's hold");
        _exit(failures?1:0); /* No destructor or shared-hold release can mask the boundary. */
    }
    int status=0;if(child>0){waitpid(child,&status,0);CHECK(WIFEXITED(status)&&WEXITSTATUS(status)==0,"child ACK/apply gate");}
    struct efs_raft_disk *disk=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);
    CHECK(disk!=NULL,"cold reopen after receive crash");
    if(disk) {
        struct efs_raft_store *store=efs_raft_disk_group(disk,EFS_RAFT_GROUP_SHARD);
        for(unsigned i=1;i<=3;i++)CHECK(st_check(store,i,2,"new"),"ACKed batch bytes survive cold crash");
        store=efs_raft_disk_group(disk,EFS_RAFT_GROUP_CTRL);
        CHECK(st_check(store,1,2,"other"),"shared barrier retains other group bytes");
        efs_raft_disk_close(disk);
    }
    rmtree(g_dir);
}

/* Two already decoded data frames share one disk barrier. Check the
 * durable prefix at the first ACK, since cold reopen alone could also see
 * unflushed data in the page cache. */
enum pair_case { PAIR_COMPLETE, PAIR_FIRST_ACK, PAIR_NOMEM_B, PAIR_SYNC_ERROR };
static const uint8_t pair_group[2] = { EFS_RAFT_GROUP_SHARD, EFS_RAFT_GROUP_SHARD2 };
static const char *const pair_data[2][2] = { {"a1","a2"}, {"b1",NULL} };
struct pair_run {
    struct efs_raft_disk *disk;
    struct efs_raft *r[2];
    enum pair_case mode;
    int active, barriers, acks, applies;
    uint64_t initial_round;
};

static int pair_persist(void *net, int (*persist)(void *), void *ctx)
{
    struct pair_run *p = net;
    if (!p->active) return persist(ctx); /* establish the leaders first */
    p->barriers++;
    CHECK(!p->acks && !p->applies, "both replies and applies wait for the barrier");
    for (int i = 0; i < 2; i++) {
        CHECK(efs_raft_tick(p->r[i]) == EFS_ERR_BUSY, "both followers frozen");
        CHECK(!efs_raft_commit(p->r[i]) && !efs_raft_applied(p->r[i]),
              "neither group's new commit is observable at handoff");
        CHECK(!efs_raft_read_ready(p->r[i]) && !efs_raft_read_quorum(p->r[i]),
              "no local read authority while the pair persists");
    }
    /* No concurrent users in this test. Force the real fdatasync to fail
     * after the writes, leaving the test disk's descriptor open. */
    int fd = p->disk->fd;
    if (p->mode == PAIR_SYNC_ERROR) p->disk->fd = -1;
    int rc = persist(ctx);
    p->disk->fd = fd;
    CHECK(!p->acks && !p->applies, "no reply or apply inside the store callback");
    CHECK(rc == (p->mode == PAIR_SYNC_ERROR ? EFS_ERR_IO : EFS_OK),
          "shared disk barrier result");
    return rc;
}

static void pair_covered(struct pair_run *p)
{
    uint64_t bytes = efs_raft_disk_synced_bytes(p->disk);
    CHECK(p->barriers == 1 && p->disk->sync_done == p->initial_round + 1,
          "one shared persistence round");
    CHECK(efs_raft_disk_covered_index(p->disk, pair_group[0], bytes) == 2 &&
          efs_raft_disk_covered_index(p->disk, pair_group[1], bytes) == (p->mode != PAIR_NOMEM_B),
          "both groups durable before either ACK or apply");
    CHECK(efs_raft_disk_sync_depth(p->disk) == 1, "foreign hold still owned");
}

static int pair_send(void *net, const struct efs_raft_msg *m)
{
    struct pair_run *p = net;
    if (!p->active) return EFS_OK;
    pair_covered(p);
    CHECK(p->acks < 2 && m->group == pair_group[p->acks] &&
          m->type == EFS_RAFT_MSG_AE_REP && m->success &&
          m->match_index == (uint64_t)(2 - p->acks),
          "one ACK per group in input order with its own match index");
    p->acks++;
    if (p->mode == PAIR_FIRST_ACK) _exit(failures ? 1 : 0);
    return EFS_OK;
}

static int pair_apply(void *app, uint64_t index, uint64_t term,
                      const uint8_t *cmd, uint32_t len)
{
    struct pair_run *p = app;
    pair_covered(p);
    int group = p->applies < 2 ? 0 : 1;
    int entry = group ? 0 : p->applies;
    CHECK(p->applies < 3 && index == (uint64_t)entry + 1 && term == 2 &&
          len == 2 && !memcmp(cmd, pair_data[group][entry], len),
          "pair commands applied once, in order");
    p->applies++;
    return EFS_OK;
}

static int pair_no_memory(void *ctx, uint64_t idx, uint64_t term, const uint8_t *cmd, uint32_t len)
{
    (void)ctx; (void)idx; (void)term; (void)cmd; (void)len;
    return EFS_ERR_NOMEM;
}

static void test_recv_pair_disk(void)
{
    for (int mode = PAIR_COMPLETE; mode <= PAIR_SYNC_ERROR; mode++) {
        pid_t child = fork();
        CHECK(child >= 0, "fork paired receive");
        if (child < 0) return;
        if (!child) {
            struct pair_run p = {.mode = mode};
            struct efs_raft_msg m[2] = {0};
            p.disk = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
            if (!p.disk) _exit(2);
            for (int i = 0; i < 2; i++) {
                struct efs_raft_cfg cfg = {.id = 1, .n = 3, .election_ticks = 10,
                    .heartbeat_ticks = 1, .boot_id = 1, .group = pair_group[i],
                    .net = &p, .send = pair_send, .recv_persist = pair_persist,
                    .app = &p, .apply = pair_apply};
                cfg.store = efs_raft_disk_group(p.disk, cfg.group);
                cfg.store_ctx = cfg.store;
                if (!cfg.store || !(p.r[i] = efs_raft_new(&cfg))) _exit(3);
                m[i].type = EFS_RAFT_MSG_AE_REQ;
                m[i].group = cfg.group;
                m[i].from = i ? 2 : 0;
                m[i].to = cfg.id;
                m[i].term = 2;
                m[i].boot_id = 1;
                CHECK(efs_raft_recv(p.r[i], &m[i]) == EFS_OK, "known group leader");
                m[i].nentries = 2 - i;
                m[i].leader_commit = m[i].nentries;
                for (uint32_t j = 0; j < m[i].nentries; j++) {
                    m[i].entries[j].cmd = (const uint8_t *)pair_data[i][j];
                    m[i].entries[j].clen = 2;
                    m[i].entries[j].term = 2;
                }
            }
            CHECK(efs_raft_disk_sync_hold(p.disk) == EFS_OK, "unrelated hold");
            p.initial_round = p.disk->sync_done;
            p.active = 1;
            uint64_t before = efs_raft_disk_bytes(p.disk);
            m[1].term++;
            CHECK(!efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]) &&
                  !p.barriers && !p.acks && !p.applies &&
                  efs_raft_disk_bytes(p.disk) == before && efs_raft_term(p.r[1]) == 2,
                  "ineligible second frame leaves both for normal receive");
            m[1].term--;
            m[1].last_log_index = 9;
            CHECK(!efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]), "read round stays separate");
            m[1].last_log_index = 0;
            m[0].boot_id++;
            CHECK(!efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]), "new peer incarnation");
            m[0].boot_id--;
            m[1].prev_index++;
            CHECK(!efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]), "not the exact tail");
            m[1].prev_index--;
            raft_log_defer_begin();
            CHECK(!efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]), "already inside a defer scope");
            CHECK(raft_log_defer_end(p.disk) == EFS_OK, "balance outer scope");
            CHECK(efs_raft_disk_bytes(p.disk) == before && !p.acks && !p.applies && !p.barriers,
                  "no work consumed by lookahead");
            if (mode == PAIR_NOMEM_B)
                efs_raft_disk_group(p.disk, pair_group[1])->append = pair_no_memory;
            CHECK(efs_raft_try_recv_pair(p.r[0], &m[0], p.r[1], &m[1]) == 1,
                  "eligible pair consumed even on barrier failure");
            if (mode == PAIR_FIRST_ACK) _exit(4); /* first ACK must exit above */
            if (mode == PAIR_SYNC_ERROR) {
                CHECK(p.barriers == 1 && p.disk->io_failed && !p.acks && !p.applies,
                      "failed sync produces no ACK or apply");
                for (int i = 0; i < 2; i++)
                    CHECK(!efs_raft_commit(p.r[i]) && efs_raft_tick(p.r[i]) == EFS_ERR_IO,
                          "failed barrier fences both groups");
            } else if (mode == PAIR_NOMEM_B) {
                CHECK(p.acks == 1 && p.applies == 2 && efs_raft_commit(p.r[0]) == 2 &&
                      efs_raft_tick(p.r[1]) == EFS_ERR_IO, "private error leaves durable A available");
            } else {
                CHECK(p.acks == 2 && p.applies == 3, "complete paired receive");
                pair_covered(&p);
            }
            _exit(failures ? 1 : 0); /* no close or hold release before reopen */
        }
        int status = 0;
        CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0, "paired receive child");
        if (mode != PAIR_SYNC_ERROR) {
            struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
            CHECK(d != NULL, "cold reopen after paired receive");
            if (d) {
                for (int i = 0; i < 2; i++) {
                    struct efs_raft_store *s = efs_raft_disk_group(d, pair_group[i]);
                    if (mode == PAIR_NOMEM_B && i == 1) {
                        uint64_t idx, term;
                        CHECK(s && s->last(s, &idx, &term) == EFS_OK && !idx, "no B record to replay");
                        continue;
                    }
                    for (int j = 0; j < 2 - i; j++)
                        CHECK(s && st_check(s, j + 1, 2, pair_data[i][j]),
                              "paired log term and bytes survive reopen");
                }
                efs_raft_disk_close(d);
            }
        }
        rmtree(g_dir);
    }
}

/* Vote/term persistence cannot borrow another submitter's unclosed hold. */
static int hard_vote_reply(void *ctx,const struct efs_raft_msg *m)
{
    struct efs_raft_disk *disk=ctx;
    if(m->type==EFS_RAFT_MSG_VOTE_REP && m->vote_granted){
        CHECK(m->term==3,"vote has persisted current term");
        CHECK(efs_raft_disk_synced_bytes(disk)==efs_raft_disk_bytes(disk),"vote ACK follows its own durable hard-state boundary");
        CHECK(efs_raft_disk_sync_depth(disk)==1,"vote does not consume foreign hold");
        _exit(failures?1:0);
    }
    return EFS_OK;
}
static void test_hard_state_foreign_hold(void)
{
    pid_t child=fork();CHECK(child>=0,"fork held hard-state test");
    if(child==0){
        struct efs_raft_disk*d=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);if(!d)_exit(1);
        struct efs_raft_store*st=efs_raft_disk_group(d,EFS_RAFT_GROUP_SHARD);
        struct efs_raft_cfg cfg={0};cfg.id=1;cfg.n=3;cfg.store=st;cfg.store_ctx=st;cfg.send=hard_vote_reply;cfg.net=d;
        struct efs_raft*r=efs_raft_new(&cfg);if(!r)_exit(2);
        CHECK(efs_raft_disk_sync_hold(d)==EFS_OK,"foreign hard-state hold");
        struct efs_raft_store*other=efs_raft_disk_group(d,EFS_RAFT_GROUP_CTRL);
        CHECK(st_append(other,1,2,"other")==EFS_OK,"foreign pending bytes before vote");
        struct efs_raft_msg m={0};m.type=EFS_RAFT_MSG_VOTE_REQ;m.from=2;m.to=1;m.term=3;m.boot_id=2;
        (void)efs_raft_recv(r,&m);_exit(3); /* successful reply must crash first */
    }
    int status=0;if(child>0){waitpid(child,&status,0);CHECK(WIFEXITED(status)&&WEXITSTATUS(status)==0,"hard-state ACK proof child");}
    struct efs_raft_disk*d=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);CHECK(d!=NULL,"cold vote reopen");
    if(d){uint64_t term=0;int32_t vote=-1;struct efs_raft_store*st=efs_raft_disk_group(d,EFS_RAFT_GROUP_SHARD);
        CHECK(st->load_hard(st,&term,&vote)==EFS_OK&&term==3&&vote==2,"ACKed term/vote survive crash without releasing other hold");efs_raft_disk_close(d);}
    rmtree(g_dir);
}


/* K119: a host deletes its durable import mark right after an install, so the
 * snapshot record must be on disk when the install returns, even while
 * another thread holds the shared sync. The pump path (efs_raft_snap_imported
 * after a BUSY closing chunk) and the one-call path both count. */
static int snapdur_busy;
static int snapdur_chunk(void *app, uint64_t incl, uint64_t term, uint64_t off,
                         const uint8_t *data, uint32_t len, int done)
{
    (void)app;(void)incl;(void)term;(void)off;(void)data;(void)len;(void)done;
    return snapdur_busy ? EFS_ERR_BUSY : EFS_OK;
}
static int snapdur_send(void *ctx, const struct efs_raft_msg *m)
{
    (void)ctx;(void)m;
    return EFS_OK;
}
static int snapdur_fail;   /* 1: batch_begin fails, 2: batch_end fails */
static int snapdur_begin(void *ctx)
{
    struct efs_raft_store *st = ctx;
    return snapdur_fail == 1 ? EFS_ERR_IO : st->batch_begin(st);
}
static int snapdur_end(void *ctx)
{
    struct efs_raft_store *st = ctx;
    int rc = st->batch_end(st);   /* balance the real scope even when failing */
    return snapdur_fail == 2 ? EFS_ERR_IO : rc;
}
static struct efs_raft_store snapdur_wrapped;
static void snapdur_case(int hold, int busy, int fail)
{
    struct efs_raft_disk *d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "open snapshot durability disk");
    if (!d) return;
    struct efs_raft_store *st = efs_raft_disk_group(d, EFS_RAFT_GROUP_SHARD);
    struct efs_raft_cfg cfg = {0};
    uint8_t hdr[8] = {0,0,0,7,0,0,0,0};
    cfg.id = 1; cfg.n = 3; cfg.store = st; cfg.store_ctx = st;
    snapdur_fail = fail;
    if (fail) {
        snapdur_wrapped = *st;
        snapdur_wrapped.batch_begin = snapdur_begin;
        snapdur_wrapped.batch_end = snapdur_end;
        cfg.store = &snapdur_wrapped;
    }
    cfg.send = snapdur_send; cfg.snap_chunk = snapdur_chunk; cfg.snap_chunk_bytes = 64;
    struct efs_raft *r = efs_raft_new(&cfg);
    CHECK(r != NULL, "new snapshot durability follower");
    if (!r) { efs_raft_disk_close(d); return; }
    struct efs_raft_msg m = {0};
    m.type = EFS_RAFT_MSG_SNAP_REQ; m.from = 0; m.to = 1; m.term = 2;
    m.last_log_index = 5; m.last_log_term = 2; m.prev_index = 0; m.success = 1;
    m.nentries = 1; m.entries[0].cmd = hdr; m.entries[0].clen = sizeof(hdr);
    snapdur_busy = busy;
    if (fail) {
        /* establish the term first: the term change itself persists hard state
         * through the same (failing) batch scope */
        struct efs_raft_msg hb = {0};
        snapdur_fail = 0;
        hb.type = EFS_RAFT_MSG_AE_REQ; hb.from = 0; hb.to = 1; hb.term = 2;
        CHECK(efs_raft_recv(r, &hb) == EFS_OK, "heartbeat");
        snapdur_fail = fail;
    }
    if (hold) CHECK(efs_raft_disk_sync_hold(d) == EFS_OK, "foreign hold");
    struct efs_raft_store *other = efs_raft_disk_group(d, EFS_RAFT_GROUP_CTRL);
    CHECK(st_append(other, 1, 2, "other") == EFS_OK, "foreign pending bytes");
    if (fail) {
        /* batch_begin or batch_end fails: the install fails and storage is fenced */
        int rc = efs_raft_recv(r, &m);
        if (busy) {
            CHECK(rc == EFS_OK, "BUSY closing chunk acked");
            rc = efs_raft_snap_imported(r, 5, 2);
        }
        CHECK(rc != EFS_OK, "a failing batch scope fails the install");
        CHECK(efs_raft_snap_index(r) == 0, "nothing installed");
        CHECK(efs_raft_recv(r, &m) == EFS_ERR_IO, "storage is fenced");
        if (hold) CHECK(efs_raft_disk_sync_release(d) == EFS_OK, "release");
        efs_raft_free(r);
        efs_raft_disk_close(d);
        rmtree(g_dir);
        return;
    }
    CHECK(efs_raft_recv(r, &m) == EFS_OK, "snapshot request");
    if (busy) {
        CHECK(efs_raft_snap_index(r) == 0, "BUSY closing chunk installs nothing yet");
        CHECK(efs_raft_snap_imported(r, 5, 2) == EFS_OK, "snap_imported");
    }
    CHECK(efs_raft_snap_index(r) == 5, "snapshot installed");
    CHECK(efs_raft_disk_synced_bytes(d) == efs_raft_disk_bytes(d),
          "installed snapshot record is durable when the install returns");
    CHECK(efs_raft_disk_sync_depth(d) == (hold ? 1 : 0), "hold untouched");
    if (hold) CHECK(efs_raft_disk_sync_release(d) == EFS_OK, "release");
    efs_raft_free(r);
    efs_raft_disk_close(d);
    rmtree(g_dir);
}
static void test_snapshot_install_durable(void)
{
    snapdur_case(1, 0, 0);
    snapdur_case(1, 1, 0);
    snapdur_case(0, 0, 0);
    snapdur_case(0, 1, 0);
    for (int fail = 1; fail <= 2; fail++) {
        snapdur_case(1, 0, fail);
        snapdur_case(0, 1, fail);
    }
}

/* Engine foundation only: fsynced command copies survive permanent removal
 * of any two directories. This does not make an unmarked WAL tail an
 * authoritative committed history, or authorize reads with two survivors. */
struct four_disk_net { struct efs_raft *r[4]; int omitted; };
static int four_disk_send(void *arg, const struct efs_raft_msg *msg)
{
    struct four_disk_net *n = arg;
    if (msg->to < 0 || msg->to >= 4) return EFS_ERR_INVAL;
    if (msg->to == n->omitted || !n->r[msg->to]) return EFS_OK;
    return efs_raft_recv(n->r[msg->to], msg);
}
static void test_four_voter_permanent_loss(void)
{
    int omitted, a, b;
    for (omitted = 0; omitted < 4; omitted++) {
        for (a = 0; a < 4; a++) {
            for (b = a + 1; b < 4; b++) {
                char dirs[4][640];
                int pipefd[2], status = 0, i, copies = 0;
                uint64_t evidence[2] = {0,0}; /* Test oracle, never recovery authority. */
                pid_t pid;
                for (i = 0; i < 4; i++) {
                    snprintf(dirs[i], sizeof(dirs[i]), "%s-four-%d", g_dir, i);
                    rmtree(dirs[i]);
                }
                if (pipe(pipefd) != 0) {
                    CHECK(0, "four-voter evidence pipe");
                    return;
                }
                pid = fork();
                CHECK(pid >= 0, "fork four-voter disk writer");
                if (pid < 0) { close(pipefd[0]); close(pipefd[1]); return; }
                if (pid == 0) {
                    struct four_disk_net net = {{0}, omitted};
                    struct efs_raft_disk *disk[4];
                    struct efs_raft_cfg cfg = {0};
                    uint8_t cmd = 'P';
                    int applied[4] = {0}, t, lid = -1;
                    close(pipefd[0]);
                    cfg.n = 4; cfg.voters = 0xf; cfg.boot_id = 1;
                    cfg.heartbeat_ticks = 1; cfg.send = four_disk_send;
                    cfg.net = &net; cfg.apply = count_apply;
                    for (i = 0; i < 4; i++) {
                        disk[i] = efs_raft_disk_open(dirs[i], EFS_RAFT_DISK_SYNC);
                        if (!disk[i]) _exit(2);
                        cfg.id = i; cfg.election_ticks = (uint32_t)(4+i*4);
                        cfg.store = efs_raft_disk_group(disk[i], EFS_RAFT_GROUP_SHARD);
                        cfg.store_ctx = cfg.store; cfg.app = &applied[i];
                        net.r[i] = efs_raft_new(&cfg);
                        if (!net.r[i]) _exit(3);
                    }
                    for (t = 0; t < 40; t++) {
                        for (i = 0; i < 4; i++) {
                            if (i != omitted && efs_raft_tick(net.r[i]) != EFS_OK)
                                _exit(4);
                        }
                    }
                    for (i = 0; i < 4; i++) {
                        if (i != omitted && efs_raft_role(net.r[i]) == EFS_RAFT_LEADER)
                            lid = i;
                    }
                    if (lid < 0) _exit(5);
                    if (efs_raft_propose(net.r[lid], &cmd, 1, &evidence[0]) != EFS_OK)
                        _exit(6);
                    for (t = 0; t < 8; t++) for (i = 0; i < 4; i++)
                        if (i != omitted && efs_raft_tick(net.r[i]) != EFS_OK) _exit(7);
                    if (efs_raft_commit(net.r[lid]) < evidence[0]) _exit(8);
                    evidence[1] = efs_raft_term(net.r[lid]);
                    if (write(pipefd[1], evidence, sizeof(evidence)) != sizeof(evidence))
                        _exit(9);
                    _exit(0); /* No graceful store close/flush. */
                }
                close(pipefd[1]);
                CHECK(read(pipefd[0], evidence, sizeof(evidence)) == sizeof(evidence),
                      "receive acknowledged index and term oracle");
                close(pipefd[0]);
                CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) &&
                      WEXITSTATUS(status) == 0, "fsynced four-voter child committed");
                rmtree(dirs[a]); rmtree(dirs[b]); /* Permanent loss, not a partition. */
                for (i = 0; i < 4; i++) {
                    struct efs_raft_disk *disk;
                    struct efs_raft_store *store;
                    if (i == a || i == b) continue;
                    disk = efs_raft_disk_open(dirs[i], EFS_RAFT_DISK_SYNC);
                    CHECK(disk != NULL, "cold reopen surviving directory");
                    if (!disk) continue;
                    store = efs_raft_disk_group(disk, EFS_RAFT_GROUP_SHARD);
                    if (st_check(store, evidence[0], evidence[1], "P")) copies++;
                    efs_raft_disk_close(disk);
                }
                CHECK(copies >= 1, "all six permanent-loss pairs retain fsynced command");
                for (i = 0; i < 4; i++) rmtree(dirs[i]);
            }
        }
    }
}

/* A large record must bypass the rotation buffer without reordering the
 * small buffered prefix/suffix. Compare every byte after a cold reopen. */
static void test_rotation_mixed_record_sizes(void)
{
    const uint32_t lengths[] = {17, 1048543, 17, 2097152, 31};
    uint8_t *payload = malloc(2097152), *actual = malloc(2097152);
    struct efs_raft_disk *d;
    struct efs_raft_store *store;
    unsigned i;
    CHECK(payload && actual, "mixed rotation buffers allocated");
    if (!payload || !actual) { free(payload); free(actual); return; }
    rmtree(g_dir);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "mixed rotation disk opens");
    if (!d) goto out;
    store = efs_raft_disk_group(d, 0);
    for (i = 0; i < 5; i++) {
        memset(payload, (int)i + 1, lengths[i]);
        CHECK(store->append(store, i + 1, 7, payload, lengths[i]) == EFS_OK,
              "append mixed record sizes");
    }
    CHECK(efs_raft_disk_rotate(d) == EFS_OK, "rotate mixed record sizes");
    efs_raft_disk_close(d);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "mixed rotation cold reopen");
    if (!d) goto out;
    CHECK(efs_raft_disk_rotate(d) == EFS_OK, "rotate replayed mixed record sizes");
    store = efs_raft_disk_group(d, 0);
    for (i = 0; i < 5; i++) {
        uint32_t length = 2097152;
        uint64_t term = 0;
        memset(payload, (int)i + 1, lengths[i]);
        int rc = store->get(store, i + 1, &term, actual, &length);
        CHECK(rc == EFS_OK && term == 7 && length == lengths[i] &&
              !memcmp(payload, actual, lengths[i]), "mixed rotation exact replay");
    }
    CHECK(st_append(store, 6, 8, "post-rotation") == EFS_OK,
          "append after mixed rotation");
    efs_raft_disk_close(d);
    d = efs_raft_disk_open(g_dir, EFS_RAFT_DISK_SYNC);
    CHECK(d != NULL, "mixed rotation second cold reopen");
    if (d) {
        CHECK(st_check(efs_raft_disk_group(d, 0), 6, 8, "post-rotation"),
              "mixed rotation append remains durable");
        efs_raft_disk_close(d);
    }
out:
    free(payload); free(actual); rmtree(g_dir);
}

static void test_index_reserve_failure(void)
{
#if defined(__linux__)
    rmtree(g_dir);pid_t pid=fork();CHECK(pid>=0,"fork index reservation failure");
    if(pid==0) {
        signal(SIGXFSZ,SIG_IGN);struct rlimit limit={10,10};
        if(setrlimit(RLIMIT_FSIZE,&limit))_exit(2);
        struct efs_raft_disk *d=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);
        if(!d)_exit(3);
        struct efs_raft_store *s=efs_raft_disk_group(d,0);
        struct raft_disk_group *g=(struct raft_disk_group *)s;
        uint8_t b=42;int rc=s->append(s,1,1,&b,1);uint64_t index=99,term=99;
        int ok=rc!=EFS_OK && g->index_fd>=0 && g->cap==0 &&
               s->last(s,&index,&term)==EFS_OK && index==0 && efs_raft_disk_bytes(d)==8;
        efs_raft_disk_close(d);_exit(ok?0:4);
    }
    int status=0;if(pid>0){waitpid(pid,&status,0);CHECK(WIFEXITED(status)&&WEXITSTATUS(status)==0,"index space failure precedes durable append");}
    rmtree(g_dir);
#endif
}

/* Cache eviction must preserve the entire retained log across replay,
 * rotation and conflicting suffix replacement. Cold reads validate frames. */
static void test_bounded_history_cache(void)
{
    rmtree(g_dir);
    struct efs_raft_disk *d=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_NOSYNC);
    CHECK(d!=NULL,"cache store open");if(!d)return;
    struct efs_raft_store *s=efs_raft_disk_group(d,0);
    struct raft_disk_group *g=(struct raft_disk_group *)s;
    uint8_t value[256],out[256];memset(value,0x5a,sizeof(value));
    CHECK(s->save_hard(s,5,0)==EFS_OK,"cache hard state");
    CHECK(s->save_cfg(s,3,15)==EFS_OK,"cache cfg");
    for(uint64_t i=1;i<=100000;i++) {
        memcpy(value,&i,sizeof(i));
        if(s->append(s,i,3,value,sizeof(value))!=EFS_OK){CHECK(0,"cache append");goto done;}
    }
    CHECK(g->cache_bytes<=RAFT_COMMAND_CACHE_BYTES,"history payload cache bounded");
    CHECK(g->log[0].cmd==NULL,"old payload evicted");
    for(uint64_t i=1;i<=100000;i+=2501) {
        uint64_t term=0,number=0;uint32_t n=sizeof(out);
        CHECK(s->get(s,i,&term,out,&n)==EFS_OK,"evicted get");memcpy(&number,out,sizeof(number));
        CHECK(n==sizeof(value) && term==3 && number==i,"evicted exact bytes");
    }
    CHECK(s->save_snap(s,50000,3)==EFS_OK,"cache snapshot");
    CHECK(efs_raft_disk_rotate(d)==EFS_OK,"cache rotation");
    uint64_t term=0,number=0;uint32_t n=sizeof(out);
    CHECK(s->get(s,1,&term,out,&n)==EFS_OK,"old command after rotation");memcpy(&number,out,sizeof(number));
    CHECK(number==1 && term==3,"rotation preserves evicted payload");
    CHECK(s->truncate_from(s,75000)==EFS_OK,"cache suffix truncate");
    uint64_t replace=75000;memcpy(value,&replace,sizeof(replace));
    CHECK(s->append(s,replace,7,value,sizeof(value))==EFS_OK,"cache replacement append");
    CHECK(efs_raft_disk_rotate(d)==EFS_OK,"cache replacement rotation");
    CHECK(efs_raft_disk_covered_index(d,0,efs_raft_disk_synced_bytes(d))==75000,"rotation durable floor");
    efs_raft_disk_close(d);d=efs_raft_disk_open(g_dir,EFS_RAFT_DISK_SYNC);
    CHECK(d!=NULL,"cache cold open");if(!d)return;
    s=efs_raft_disk_group(d,0);g=(struct raft_disk_group *)s;
    CHECK(g->cache_bytes<=RAFT_COMMAND_CACHE_BYTES,"cold cache bounded");
    n=sizeof(out);CHECK(s->get(s,1,&term,out,&n)==EFS_OK,"cold oldest command");
    memcpy(&number,out,sizeof(number));CHECK(number==1 && term==3,"cold oldest exact");
    n=sizeof(out);CHECK(s->get(s,75000,&term,out,&n)==EFS_OK && term==7,"cold replaced term");
    n=sizeof(out);CHECK(s->get(s,75001,&term,out,&n)==EFS_ERR_NOT_FOUND,"cold truncated tail absent");
    CHECK(g->log[0].cmd==NULL,"corruption test uses disk miss");
    uint8_t saved=0,bad=0;
    CHECK(pread(d->fd,&saved,1,(off_t)g->log[0].payload_off)==1,"cache frame read");bad=saved^0xff;
    CHECK(pwrite(d->fd,&bad,1,(off_t)g->log[0].payload_off)==1,"cache frame corrupt");
    n=sizeof(out);CHECK(s->get(s,1,&term,out,&n)==EFS_ERR_PROTO,"corrupt evicted frame refuses");
    CHECK(pwrite(d->fd,&saved,1,(off_t)g->log[0].payload_off)==1 && fsync(d->fd)==0,"cache frame restore");
    uint64_t floor=efs_raft_disk_synced_bytes(d);
    CHECK(efs_raft_disk_sync_hold(d)==EFS_OK,"cache held append");
    CHECK(s->append(s,75001,7,value,sizeof(value))==EFS_OK,"cache held write");
    CHECK(efs_raft_disk_covered_index(d,0,floor)==75000,"cache offsets do not certify unsynced write");
    CHECK(efs_raft_disk_sync_release(d)==EFS_OK,"cache held durability");
    CHECK(efs_raft_disk_covered_index(d,0,efs_raft_disk_synced_bytes(d))==75001,"cache synced floor advances");
done:
    efs_raft_disk_close(d);rmtree(g_dir);
}

/* Lookup/mutation bounds must be checked before narrowing a 64-bit index.
 * Also prove that legitimate indices above 2^32 still work after a snapshot. */
static void index64_backend(struct efs_raft_store *s)
{
    const uint64_t high=UINT64_C(1)<<32;
    uint8_t buf[8];uint64_t term=0,last=0;uint32_t len=sizeof(buf);
    CHECK(s->append(s,1,7,(const uint8_t*)"A",1)==EFS_OK,"index64 seed");
    CHECK(s->get(s,high+1,&term,buf,&len)==EFS_ERR_NOT_FOUND,"index64 get cannot alias");
    CHECK(s->append(s,high+1,8,(const uint8_t*)"B",1)==EFS_ERR_INVAL,"index64 append cannot alias");
    CHECK(s->truncate_from(s,high+1)==EFS_OK,"index64 beyond-end truncate noop");
    CHECK(s->last(s,&last,&term)==EFS_OK && last==1 && term==7,"index64 original survives");
    CHECK(s->save_snap(s,high,9)==EFS_OK,"index64 large snapshot");
    CHECK(s->last(s,&last,&term)==EFS_OK && last==high && term==9,"index64 snapshot drops prefix");
    CHECK(s->append(s,high+1,10,(const uint8_t*)"C",1)==EFS_OK,"index64 real high append");
    len=sizeof(buf);
    CHECK(s->get(s,high+1,&term,buf,&len)==EFS_OK && term==10 && len==1 && buf[0]=='C',"index64 real high get");
    len=sizeof(buf);
    CHECK(s->get(s,2*high+1,&term,buf,&len)==EFS_ERR_NOT_FOUND,"index64 high window cannot alias");
}
static void test_index64_bounds(void)
{
    struct efs_raft_store *m=efs_raft_mem_create();
    CHECK(m!=NULL,"index64 memory open");if(!m)return;
    index64_backend(m);efs_raft_mem_free(m);
    char dir[1024];snprintf(dir,sizeof(dir),"%s-index64",g_dir);rmtree(dir);
    struct efs_raft_disk *d=efs_raft_disk_open(dir,EFS_RAFT_DISK_NOSYNC);
    CHECK(d!=NULL,"index64 disk open");if(!d)return;
    index64_backend(efs_raft_disk_group(d,0));efs_raft_disk_close(d);
    d=efs_raft_disk_open(dir,EFS_RAFT_DISK_NOSYNC);
    CHECK(d!=NULL,"index64 disk reopen");
    if(d){
        uint8_t buf[8];uint32_t len=sizeof(buf);uint64_t term=0;
        struct efs_raft_store *s=efs_raft_disk_group(d,0);
        CHECK(s->get(s,(UINT64_C(2)<<32)+1,&term,buf,&len)==EFS_ERR_NOT_FOUND,"index64 reopened bounds");
        efs_raft_disk_close(d);
    }
    rmtree(dir);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    efs_test_own(efs_test_path(g_dir,sizeof(g_dir),"efs-raftstore-test-%d",(int)getpid()));
    rmtree(g_dir);

    RUN(test_index64_bounds);
    RUN(test_index_reserve_failure);
    RUN(test_bounded_history_cache);
    RUN(test_four_voter_permanent_loss);
    if(run_case("test_recv_batch_crash"))
        for(int mode=0;mode<3;mode++){test_recv_batch_crash(0,mode);test_recv_batch_crash(1,mode);}
    RUN(test_recv_pair_disk);
    RUN(test_hard_state_foreign_hold);
    RUN(test_snapshot_install_durable);
    RUN(test_matches_mem);
    RUN(test_hold_covers_batch);
    RUN(test_nested_hold_wait);
    RUN(test_nested_hold_append_error);
    RUN(test_reopen);
    RUN(test_truncate_persists);
    RUN(test_torn_tail);
    RUN(test_crash_durability);
    RUN(test_reserved_tail);
    RUN(test_rotation);
    RUN(test_rotation_mixed_record_sizes);
    RUN(test_raft_on_disk_store);

    rmtree(g_dir);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_raft_store: %d FAILURES\n", failures);
        return 1;
    }
    printf("test_raft_store: OK\n");
    return 0;
}
