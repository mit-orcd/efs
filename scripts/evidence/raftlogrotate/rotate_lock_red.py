#!/usr/bin/env python3
"""raftlogrotate red test: a log append must not wait behind the rotation's syscalls.

The rotation thread's fdatasync(), rename() and fsync() are hooked. While the
rotation thread is inside each one, a second thread appends one entry (under
batch_begin, as a follower batch does; its sync comes after the rotation).
The hook does not let the syscall go on until that append has returned or is
seen blocked in pthread_mutex_lock(&d->mu): a count, not a clock.
On devel c79a587b9 the final fdatasync, the rename and the directory fsync
run under d->mu, so the count of blocked appends is 3. The fix must make it 0.
Page: docs/status/2026-12/raftlogrotate-lock-20261204.md. Evidence for the page (piece dropped), not a gate test.
Usage: python3 scripts/evidence/raftlogrotate/rotate_lock_red.py   (Linux; EFS_TEST_TSAN=1 for tsan)
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from sanitize_env import cflags, timeout
if not sys.platform.startswith('linux'):
    print('raftlogrotate lock: Linux linker-wrap gate NOTRUN on this platform')
    raise SystemExit(0)
root = Path(__file__).resolve().parents[3]
code = r'''
#include "efs/raft.h"
#include "efs/raft_disk.h"
#include "raft_disk_internal.h"
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"

static struct efs_raft_disk *D;
static struct efs_raft_store *S;
static __thread int is_rot, is_app;
static int on;                 /* gate armed (atomic) */
static int go, done_seq, blocked; /* appender handshake (atomic) */
static int issued;             /* appends handed to the appender */
static int calls[3], waited[3]; /* fdatasync, rename, fsync */
static int app_rc[64];
static const char *names[3] = {"fdatasync", "rename", "fsync"};

int __real_fdatasync(int fd);
int __real_fsync(int fd);
int __real_rename(const char *a, const char *b);
int __real_pthread_mutex_lock(pthread_mutex_t *m);

static int ld(int *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
static void st(int *p, int v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }

int __wrap_pthread_mutex_lock(pthread_mutex_t *m)
{
    if (is_app && D && m == &D->mu) {
        int rc = pthread_mutex_trylock(m);
        if (rc != EBUSY)
            return rc;
        st(&blocked, 1);
        rc = __real_pthread_mutex_lock(m);
        st(&blocked, 0);
        return rc;
    }
    return __real_pthread_mutex_lock(m);
}

/* Rotation thread inside syscall k: make sure one append is in flight,
 * then wait until it has returned or is blocked on d->mu. */
static void gate(int k)
{
    if (!is_rot || !ld(&on))
        return;
    calls[k]++;
    if (ld(&done_seq) == issued) { /* previous append finished: issue one */
        issued++;
        st(&go, issued);
    }
    while (ld(&done_seq) != issued && !ld(&blocked))
        sched_yield();
    if (ld(&done_seq) != issued)
        waited[k]++;
}

int __wrap_fdatasync(int fd) { gate(0); return __real_fdatasync(fd); }
int __wrap_rename(const char *a, const char *b) { gate(1); return __real_rename(a, b); }
int __wrap_fsync(int fd) { gate(2); return __real_fsync(fd); }

static uint64_t next_index;
static int end_rc = -1;
static void *appender(void *p)
{
    (void)p;
    is_app = 1;
    assert(!S->batch_begin(S)); /* writes only; the sync is batch_end's */
    for (int seen = 0;;) {
        int g;
        while ((g = ld(&go)) == seen)
            sched_yield();
        if (g < 0) {
            end_rc = S->batch_end(S); /* the appends' own sync, after the rotation */
            return NULL;
        }
        seen = g;
        app_rc[seen & 63] = S->append(S, next_index, 2, (const uint8_t *)"during", 6);
        next_index++;
        st(&done_seq, seen);
    }
}

static void *rotator(void *p)
{
    (void)p;
    is_rot = 1;
    return (void *)(intptr_t)efs_raft_disk_rotate(D);
}

int main(void)
{
    char dir[EFS_TEST_PATH], path[EFS_TEST_PATH + 256];
    uint8_t payload[200];
    pthread_t at, rt;
    void *rrc;

    memset(payload, 'p', sizeof(payload));
    efs_test_path(dir, sizeof(dir), "efs-raftlogrotate-XXXXXX");
    assert(efs_test_mkdtemp(dir));
    D = efs_raft_disk_open(dir, EFS_RAFT_DISK_SYNC);
    assert(D);
    S = efs_raft_disk_group(D, 0);
    assert(S);
    for (next_index = 1; next_index <= 64; next_index++)
        assert(S->append(S, next_index, 2, payload, sizeof(payload)) == EFS_OK);
    assert(!pthread_create(&at, NULL, appender, NULL));
    st(&on, 1);
    assert(!pthread_create(&rt, NULL, rotator, NULL));
    assert(!pthread_join(rt, &rrc));
    st(&on, 0);
    assert((intptr_t)rrc == EFS_OK);
    while (ld(&done_seq) != issued)
        sched_yield();
    st(&go, -1);
    assert(!pthread_join(at, NULL));
    for (int i = 1; i <= issued; i++)
        assert(app_rc[i & 63] == EFS_OK);
    assert(end_rc == EFS_OK);
    assert(D->rotations == 1);
    /* Every acknowledged entry is back after reopen. */
    efs_raft_disk_close(D);
    D = efs_raft_disk_open(dir, EFS_RAFT_DISK_SYNC);
    assert(D);
    S = efs_raft_disk_group(D, 0);
    {
        uint64_t last = 0, term = 0;
        assert(S->last(S, &last, &term) == EFS_OK);
        assert(last == next_index - 1);
    }
    efs_raft_disk_close(D);
    {
        DIR *dp = opendir(dir);
        struct dirent *e;
        assert(dp);
        while ((e = readdir(dp))) {
            if (e->d_name[0] == '.')
                continue;
            snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
            assert(!unlink(path));
        }
        closedir(dp);
        assert(!rmdir(dir));
    }
    int total = 0;
    printf("raftlogrotate lock: appends issued %d;", issued);
    for (int k = 0; k < 3; k++) {
        printf(" %s calls=%d append_blocked=%d;", names[k], calls[k], waited[k]);
        total += waited[k];
    }
    printf(" blocked total %d\n", total);
    /* The gate must have seen each of the three calls, or the test is vacuous. */
    assert(calls[0] >= 2 && calls[1] == 1 && calls[2] == 1);
    if (total) {
        printf("raftlogrotate lock: FAIL, an append waited for %d rotation syscalls under d->mu\n", total);
        return 1;
    }
    puts("raftlogrotate lock: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-raftlogrotate-build-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    log = Path(os.environ.get('EFS_RAFT_LOG_SOURCE', root / 'src/raft/raft_log.c'))
    cmd = shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu99', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-g',
        '-I' + str(root / 'include'), '-I' + str(root / 'tests'),
        '-I' + str(root / 'src/raft'), '-I' + str(root / 'deps/blake3'),
        '-ffunction-sections', '-fdata-sections', str(p),
        str(root / 'src/raft/raft_disk.c'), str(log),
        str(root / 'src/common/checksum.c'), str(root / 'src/common/batch_obs.c'),
        str(root / 'src/common/telemetry.c'), str(root / 'src/common/metrics.c'),
        str(root / 'src/common/log_ts.c'), '-pthread', '-Wl,--gc-sections',
        '-Wl,--wrap=fdatasync', '-Wl,--wrap=fsync', '-Wl,--wrap=rename',
        '-Wl,--wrap=pthread_mutex_lock', '-o', str(p.with_suffix(''))]
    print(' '.join(cmd[:3]), '...', flush=True)
    subprocess.run(cmd, check=True)
    r = subprocess.run([str(p.with_suffix(''))], timeout=timeout(15))
    raise SystemExit(r.returncode)
