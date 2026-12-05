#!/usr/bin/env python3
"""Count raft log rotations and the waits behind their locked final step,
for the raftlogrotate page (docs/status/2026-12/raftlogrotate-lock-20261204.md, piece 1).

Usage: python3 scripts/evidence/raftlogrotate/count_patch.py TREE
Patches TREE/src/raft/raft_log.c, raft_disk.c and raft_disk_internal.h in place:
- every pthread_mutex_lock(&d->mu) in raft_log.c and raft_disk.c is a trylock first; on EBUSY the
  wait is timed. A wait that began while the rotation thread held d->mu is logged:
  raftlogrotate-wait: fn=<caller> us=<wait> phase=final|other bt=<return offsets in the binary>
  (rotate_load.py resolves bt with addr2line against TREE/tests/faults/efsd)
- a thread that waited behind a final step logs its next disk_append, raft_log_defer_end or
  efs_raft_disk_sync_release_wait: raftlogrotate-after: fn= gap_us=<from the end of that wait to this call>
  waited_us=<that wait> own_wait_us=<this call's own wait for d->mu>
  (final: the rotation's last tail copy, fdatasync, rename and directory fsync; other: its capture
  and chunk scans). Waits behind anything else are not logged.
- one line per rotation that reached the final step:
  raftlogrotate-rot: ok=<0|1> x=<bytes captured> tail=<bytes copied under the lock> copy_us= fdatasync_us=
  rename_us= dirsync_us= final_us=<lock held in the final step> hold_max_us=<longest hold of the rotation>
Waits of threads woken from pthread_cond_wait(&d->cv) are not counted (they reacquire inside the wait).
Evidence only: apply in a host tree, never commit the result into src/.
"""
import re
import sys
from pathlib import Path

tree = Path(sys.argv[1])
log = tree / 'src/raft/raft_log.c'
disk = tree / 'src/raft/raft_disk.c'
hdr = tree / 'src/raft/raft_disk_internal.h'
s = log.read_text()
assert 'raftlogrotate-' not in s, 'already patched'


def rep(a, b, count=1):
    global s
    assert s.count(a) == count, 'patch point count %d != %d: %s' % (s.count(a), count, a[:60])
    s = s.replace(a, b)


h = hdr.read_text()
assert h.rstrip().endswith('#endif')
h = h.rstrip()[:-len('#endif')] + 'void rlr_lock(pthread_mutex_t *m, const char *fn);\n\n#endif\n'
hdr.write_text(h)

rep('#include "efs/telemetry.h"\n', '''#include "efs/telemetry.h"
#include <time.h>
#include <dlfcn.h>
#include <execinfo.h>
/* raftlogrotate evidence counters (count_patch.py) */
static int rlr_final, rlr_other;
static __thread uint64_t rlr_mark, rlr_mark_wait; /* end and length of this thread's last final-step wait */
static uint64_t rlr_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
}
/* The next append or sync of a thread that waited behind a final step: was the wait on its way to one? */
static void rlr_after(const char *fn, uint64_t w)
{
    if (!rlr_mark || (strcmp(fn, "disk_append") && strcmp(fn, "raft_log_defer_end") &&
                      strcmp(fn, "efs_raft_disk_sync_release_wait")))
        return;
    efs_telemetry_log(0, "raftlogrotate-after: fn=%s gap_us=%llu waited_us=%llu own_wait_us=%llu\\n", fn,
                      (unsigned long long)(rlr_now() - w - rlr_mark), (unsigned long long)rlr_mark_wait,
                      (unsigned long long)w);
    rlr_mark = 0;
}
void rlr_lock(pthread_mutex_t *m, const char *fn)
{
    uint64_t t, w;
    int fin, oth;

    if (pthread_mutex_trylock(m) == 0) {
        rlr_after(fn, 0);
        return;
    }
    fin = __atomic_load_n(&rlr_final, __ATOMIC_RELAXED);
    oth = __atomic_load_n(&rlr_other, __ATOMIC_RELAXED);
    t = rlr_now();
    pthread_mutex_lock(m);
    w = rlr_now() - t;
    rlr_after(fn, w);
    if (fin) {
        rlr_mark = rlr_now();
        rlr_mark_wait = w;
    }
    if (fin || oth) {
        void *bt[10];
        char where[256];
        int nb = backtrace(bt, 10), o = 0;

        where[0] = 0;
        for (int i = 1; i < nb && o < 200; i++) {
            Dl_info di;
            if (dladdr(bt[i], &di) && di.dli_fbase)
                o += snprintf(where + o, sizeof(where) - o, "%s0x%lx", i > 1 ? "," : "",
                              (unsigned long)((char *)bt[i] - (char *)di.dli_fbase - 1));
        }
        efs_telemetry_log(0, "raftlogrotate-wait: fn=%s us=%llu phase=%s bt=%s\\n", fn,
                          (unsigned long long)w, fin ? "final" : "other", where);
    }
}
#define RLR_SET(v, x) __atomic_store_n(&(v), (x), __ATOMIC_RELAXED)
''')
# Every caller-side lock of d->mu (rot_relock is the rotation's own and stays plain).
n = len(re.findall(r'pthread_mutex_lock\(&d->mu\)', s))
s = s.replace('pthread_mutex_lock(&d->mu)', 'rlr_lock(&d->mu, __func__)')
assert n >= 8, n
# The rotation's own lock state (drop=1, the rotation thread).
rep('''    pthread_mutex_lock(&l->d->mu);
    l->held = 1;''', '''    pthread_mutex_lock(&l->d->mu);
    if (l->drop) RLR_SET(rlr_other, 1);
    l->held = 1;''')
rep('''    rot_note_hold(l);
    l->held = 0;
    pthread_mutex_unlock(&l->d->mu);''', '''    rot_note_hold(l);
    l->held = 0;
    RLR_SET(rlr_other, 0);
    RLR_SET(rlr_final, 0);
    pthread_mutex_unlock(&l->d->mu);''')
rep('''    d->rotating = 1;
    d->rot_hold_max_us = 0;''', '''    d->rotating = 1;
    if (drop) RLR_SET(rlr_other, 1);
    d->rot_hold_max_us = 0;''')
rep('''            rot_note_hold(&l);
            pthread_cond_wait(&d->cv, &d->mu);''', '''            rot_note_hold(&l);
            RLR_SET(rlr_other, 0);
            pthread_cond_wait(&d->cv, &d->mu);
            RLR_SET(rlr_other, 1);''')
rep('''        rot_note_hold(&l);
        pthread_cond_wait(&d->cv, &d->mu);''', '''        rot_note_hold(&l);
        RLR_SET(rlr_other, 0);
        pthread_cond_wait(&d->cv, &d->mu);
        RLR_SET(rlr_other, 1);''')
rep('''    end = d->bytes;
    rc = rot_copy(&in, out.fd, copied, end, image_len + copied - x);
    if (rc == EFS_OK && fdatasync(out.fd) != 0)
        rc = EFS_ERR_IO;
    if (rc == EFS_OK && rename(tmp, final) != 0)
        rc = EFS_ERR_IO;
    if (rc != EFS_OK)
        goto done;
    renamed = 1;
    {
        int dfd = open(d->dir, O_RDONLY | O_CLOEXEC);

        /* Appends after the swap land only in the new inode. If the rename
         * is not durable they could vanish behind the old name: fence. */
        if (dfd < 0 || fsync(dfd) != 0)
            d->io_failed = 1;
        if (dfd >= 0)
            close(dfd);
    }''', '''    end = d->bytes;
    uint64_t rlr_t[5] = {0};
    if (drop) RLR_SET(rlr_final, 1);
    rlr_t[0] = rlr_now();
    rc = rot_copy(&in, out.fd, copied, end, image_len + copied - x);
    rlr_t[1] = rlr_now();
    if (rc == EFS_OK && fdatasync(out.fd) != 0)
        rc = EFS_ERR_IO;
    rlr_t[2] = rlr_now();
    if (rc == EFS_OK && rename(tmp, final) != 0)
        rc = EFS_ERR_IO;
    rlr_t[3] = rlr_t[4] = rlr_now();
    if (rc != EFS_OK) {
        efs_telemetry_log(0, "raftlogrotate-rot: ok=0 x=%llu tail=%llu rc=%d\\n",
                          (unsigned long long)x, (unsigned long long)(end - copied), rc);
        goto done;
    }
    renamed = 1;
    {
        int dfd = open(d->dir, O_RDONLY | O_CLOEXEC);

        /* Appends after the swap land only in the new inode. If the rename
         * is not durable they could vanish behind the old name: fence. */
        if (dfd < 0 || fsync(dfd) != 0)
            d->io_failed = 1;
        if (dfd >= 0)
            close(dfd);
    }
    rlr_t[4] = rlr_now();''')
rep('''    d->rot_final_us = efs_batch_obs_now_us() - final_start;
''', '''    d->rot_final_us = efs_batch_obs_now_us() - final_start;
    efs_telemetry_log(0, "raftlogrotate-rot: ok=1 x=%llu tail=%llu copy_us=%llu fdatasync_us=%llu "
                      "rename_us=%llu dirsync_us=%llu final_us=%llu hold_max_us=%llu\\n",
                      (unsigned long long)x, (unsigned long long)(end - copied),
                      (unsigned long long)(rlr_t[1] - rlr_t[0]), (unsigned long long)(rlr_t[2] - rlr_t[1]),
                      (unsigned long long)(rlr_t[3] - rlr_t[2]), (unsigned long long)(rlr_t[4] - rlr_t[3]),
                      (unsigned long long)d->rot_final_us, (unsigned long long)d->rot_hold_max_us);
''')
rep('''    d->rotating = 0;
    pthread_cond_broadcast(&d->cv);''', '''    d->rotating = 0;
    RLR_SET(rlr_other, 0);
    RLR_SET(rlr_final, 0);
    pthread_cond_broadcast(&d->cv);''')
log.write_text(s)

t = disk.read_text()
n = t.count('pthread_mutex_lock(&g->d->mu)') + t.count('pthread_mutex_lock(&d->mu)')
assert n >= 15, n
t = t.replace('pthread_mutex_lock(&g->d->mu)', 'rlr_lock(&g->d->mu, __func__)')
t = t.replace('pthread_mutex_lock(&d->mu)', 'rlr_lock(&d->mu, __func__)')
disk.write_text(t)
print('raftlogrotate count patch applied: %d lock sites in raft_log.c, %d in raft_disk.c' % (
    s.count('rlr_lock(&'), n))
