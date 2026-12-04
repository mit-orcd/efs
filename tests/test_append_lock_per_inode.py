#!/usr/bin/env python3
"""clientflush piece 3 (red on devel): the append lock of one inode never waits for another inode's holder.

fsync()/close() of file B hold append_mu(B) across B's PUTs and REPORT. On devel append_mu()
is one of 64 qlocks picked by efs_ino_lock_slot(ino, 64), so fsync(B) also waits while an
unrelated file A in the same slot is flushed (nuc: fsync(B) median 177 ms against 101 ms,
scripts/evidence/clientflush/fsync_slot_pair.py).

Real progress.c (efs_qlock) and append.c's lock section (from '#define APPEND_MU_N' to
'/* Close:') are compiled; only the clock, the deadline and efs_buf_pressure_unlock (bufpool.c:
efs_qlock_unlock) are stubbed. The test uses only what a fix of either design keeps:
append_lock(ino, op) to take, efs_buf_pressure_unlock(append_mu(ino)) to release a held lock.
  case 1, other inode: a thread holds append_lock(a); the main thread calls append_lock(b),
          b != a and efs_ino_lock_slot(b, 65536) == efs_ino_lock_slot(a, 65536) (so in one slot
          of any power-of-two table up to 65536, not only of devel's 64), under a 30 ms
          deadline. Counted: did it wait (BUSY, or a sleep ran)? 8 pairs from 8 slots.
          devel 8/8; required 0/8, the lock taken at once.
  case 2, same inode: the same with b == a. Required 8/8 BUSY (exclusion kept).
Not in the Makefile test target and no budgets.tsv row: it is red until the fix.
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1 (sanitize_env); the C program exits 0 unless
an assertion of its own fails, so a tsan run on devel reports its warnings before the red count.
Source override: EFS_FUSE_SOURCE (csrc).
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import csrc  # noqa: E402
import sanitize_env  # noqa: E402

root = Path(__file__).resolve().parents[1]
s = csrc.module('efs_fuse')
a = s.index('#define APPEND_MU_N')
b = s.index('/* Close:', a)
code = r'''
#include "client_internal.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void efs_buf_pressure_unlock(struct efs_qlock *l) { efs_qlock_unlock(l); } /* bufpool.c, minus its waiter list */
static uint64_t now = 100;                 /* atomic: the clock every thread reads */
static __thread uint64_t t_deadline;       /* this thread's call deadline; the holder has none */
static unsigned waits;                     /* atomic: sleeps that ran */
static uint64_t ld(uint64_t *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
uint64_t efs_client_rpc_deadline_ms(void) { return t_deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { t_deadline = d; }
int efs_client_rpc_past_deadline(void) { return t_deadline && ld(&now) >= t_deadline; }
uint64_t efs_net_deadline_ms(void) { return t_deadline; } /* progress.c */
uint64_t efs_wait_now_ms(void) { return ld(&now); }
/* A wait for a held lock moves the clock to its end, at once. */
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{
    (void)c; (void)m;
    __atomic_add_fetch(&waits, 1, __ATOMIC_ACQ_REL);
    uint64_t was = ld(&now);
    while (was < until && !__atomic_compare_exchange_n(&now, &was, until, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        ;
    return ETIMEDOUT;
}
''' + s[a:b] + r'''
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_cv = PTHREAD_COND_INITIALIZER;
static int held, release_it;
static efs_ino_t held_ino;
static void *holder(void *arg)
{
    (void)arg;
    assert(append_lock(held_ino, "holder") == EFS_OK);
    pthread_mutex_lock(&gate);
    held = 1;
    pthread_cond_broadcast(&gate_cv);
    while (!release_it)
        pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    efs_buf_pressure_unlock(append_mu(held_ino));
    return NULL;
}
/* 1 if append_lock(other) waited while another thread held append_lock(ino). */
static int waited_behind(efs_ino_t ino, efs_ino_t other)
{
    pthread_t t;
    held = release_it = 0;
    held_ino = ino;
    assert(!pthread_create(&t, NULL, holder, NULL));
    pthread_mutex_lock(&gate);
    while (!held)
        pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    unsigned w0 = __atomic_load_n(&waits, __ATOMIC_ACQUIRE);
    t_deadline = ld(&now) + 30;
    int rc = append_lock(other, "flush");
    int waited = rc != EFS_OK || __atomic_load_n(&waits, __ATOMIC_ACQUIRE) != w0;
    assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
    if (rc == EFS_OK)
        efs_buf_pressure_unlock(append_mu(other));
    pthread_mutex_lock(&gate);
    release_it = 1;
    pthread_cond_broadcast(&gate_cv);
    pthread_mutex_unlock(&gate);
    assert(!pthread_join(t, NULL));
    /* Both released: each inode's lock is free again. */
    t_deadline = ld(&now) + 30;
    assert(append_lock(ino, "after") == EFS_OK);
    efs_buf_pressure_unlock(append_mu(ino));
    if (other != ino) {
        assert(append_lock(other, "after") == EFS_OK);
        efs_buf_pressure_unlock(append_mu(other));
    }
    t_deadline = 0;
    return waited;
}
int main(void)
{
    enum { PAIRS = 8 };
    unsigned other_waits = 0, same_waits = 0, used = 0;
    uint64_t seen = 0;
    efs_ino_t ino = 41755;
    for (unsigned n = 0; n < PAIRS; n++, ino++) {
        while (seen >> efs_ino_lock_slot(ino, 64) & 1)
            ino++;
        unsigned slot = efs_ino_lock_slot(ino, 64);
        seen |= UINT64_C(1) << slot;
        efs_ino_t other = ino + 1;
        /* Equal modulo 65536, so a larger power-of-two slot table alone does not pass. */
        while (efs_ino_lock_slot(other, 65536) != efs_ino_lock_slot(ino, 65536))
            other++;
        other_waits += (unsigned)waited_behind(ino, other);
        same_waits += (unsigned)waited_behind(ino, ino);
        printf("pair ino=%llu other=%llu slot=%u\n", (unsigned long long)ino, (unsigned long long)other, slot);
        used++;
    }
    printf("other_inode_waits=%u/%u same_inode_waits=%u/%u\n", other_waits, used, same_waits, used);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-per-inode-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + sanitize_env.cflags() +
                   ['-DEFS_WAIT_HOOKS', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-g',
                    '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(root / 'src/client/progress.c'), str(p), '-o', str(exe)], check=True)
    r = subprocess.run(sanitize_env.wrap() + [str(exe)], capture_output=True, text=True,
                       timeout=sanitize_env.timeout(30))
sys.stdout.write(r.stdout)
tsan = r.stderr.count('WARNING: ThreadSanitizer')
print('program rc=%d tsan_warnings=%d' % (r.returncode, tsan))
assert r.returncode == 0 and not tsan, r.stderr[-4000:]
m = re.search(r'other_inode_waits=(\d+)/(\d+) same_inode_waits=(\d+)/(\d+)', r.stdout)
other, n, same, n2 = (int(x) for x in m.groups())
assert same == n2 == n, 'the same inode must still wait: %d of %d' % (same, n2)
assert other == 0, 'append_lock of another inode waited for a holder in its slot: %d of %d' % (other, n)
print('append lock per inode: another inode never waits (0/%d), the same inode always does (%d/%d) PASS' % (n, same, n))
