#!/usr/bin/env python3
"""clientflush piece 3: the append lock is per inode; another inode never waits for its holder.

fsync()/close() of file B hold B's append lock across B's PUTs and REPORT. Before, the lock was
one of 64 stripes picked by efs_ino_lock_slot(ino, 64), so fsync(B) also waited while an
unrelated file A of the same stripe was flushed (nuc: fsync(B) median 177 ms against 101 ms,
scripts/evidence/clientflush/fsync_slot_pair.py).

Real progress.c (efs_qlock) and append.c's lock section (from '#define APPEND_MU_N' to
'/* Close:') are compiled; only the clock, the deadline and efs_buf_pressure_unlock/_watch
(bufpool.c) are stubbed. Cases:
  1 other inode: a thread holds append_lock(a); the main thread calls append_lock(b) under a 30 ms
    deadline, b != a and efs_ino_lock_slot equal modulo 65536 (one bucket of any power-of-two
    table up to 65536). Counted: did it wait (BUSY, or a sleep ran)? 8 pairs: required 0/8.
  2 same inode: the same with b == a: required 8/8 BUSY.
  3 two at once: the holder of a takes b of its bucket with append_lock_try (allowed: append.h);
    another thread's append_lock_try(a) and (b) are refused while held.
  4 threads: 4 threads x 400 takes of 3 inodes of one bucket (append_lock with and without a
    deadline, append_lock_try), each checking it is alone in its inode's section.
After every case no entry is left (append_lock_entries() == 0): a share not dropped leaks one.
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1 (sanitize_env). Source: EFS_FUSE_SOURCE (csrc).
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
void efs_buf_pressure_watch(struct efs_qlock *l, int on) { (void)l; (void)on; }
static uint64_t now = 100;                 /* atomic: the clock every thread reads */
static __thread uint64_t t_deadline;       /* this thread's call deadline; 0: none */
static unsigned waits;                     /* atomic: bounded sleeps that ran */
static uint64_t ld(uint64_t *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
uint64_t efs_client_rpc_deadline_ms(void) { return t_deadline; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { t_deadline = d; }
int efs_client_rpc_past_deadline(void) { return t_deadline && ld(&now) >= t_deadline; }
uint64_t efs_net_deadline_ms(void) { return t_deadline; } /* progress.c */
uint64_t efs_wait_now_ms(void) { return ld(&now); }
/* A bounded wait moves the clock to its end at once; an unbounded one really sleeps. */
int efs_wait_sleep(pthread_cond_t *c, pthread_mutex_t *m, uint64_t until)
{
    if (!until)
        return pthread_cond_wait(c, m);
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
    append_unlock(held_ino);
    return NULL;
}
static pthread_t hold(efs_ino_t ino)
{
    pthread_t t;
    held = release_it = 0;
    held_ino = ino;
    assert(!pthread_create(&t, NULL, holder, NULL));
    pthread_mutex_lock(&gate);
    while (!held)
        pthread_cond_wait(&gate_cv, &gate);
    pthread_mutex_unlock(&gate);
    return t;
}
static void let_go(pthread_t t)
{
    pthread_mutex_lock(&gate);
    release_it = 1;
    pthread_cond_broadcast(&gate_cv);
    pthread_mutex_unlock(&gate);
    assert(!pthread_join(t, NULL));
}
/* 1 if append_lock(other) waited while another thread held append_lock(ino). */
static int waited_behind(efs_ino_t ino, efs_ino_t other)
{
    pthread_t t = hold(ino);
    unsigned w0 = __atomic_load_n(&waits, __ATOMIC_ACQUIRE);
    t_deadline = ld(&now) + 30;
    int rc = append_lock(other, "flush");
    int waited = rc != EFS_OK || __atomic_load_n(&waits, __ATOMIC_ACQUIRE) != w0;
    assert(rc == EFS_OK || rc == EFS_ERR_BUSY);
    if (rc == EFS_OK)
        append_unlock(other);
    let_go(t);
    t_deadline = 0;
    assert(append_lock_entries() == 0);
    return waited;
}
/* case 3: the holder of a also takes b (one bucket) by trylock; nobody else gets either. */
static efs_ino_t two_a, two_b;
static void *try_both(void *arg)
{
    (void)arg;
    assert(append_lock_try(two_a, "other", 0) == EFS_ERR_BUSY);
    assert(append_lock_try(two_b, "other", 0) == EFS_ERR_BUSY);
    return NULL;
}
static int two_at_once(efs_ino_t a, efs_ino_t b)
{
    pthread_t t;
    two_a = a;
    two_b = b;
    assert(append_lock(a, "flush") == EFS_OK);
    int rc = append_lock_try(b, "pressure", 1);
    if (rc == EFS_OK) {
        assert(append_lock_entries() == 2);
        assert(!pthread_create(&t, NULL, try_both, NULL));
        assert(!pthread_join(t, NULL));
        append_unlock(b);
    }
    append_unlock(a);
    assert(append_lock_entries() == 0);
    return rc == EFS_OK;
}
/* case 4 */
enum { THREADS = 4, ROUNDS = 400 };
static efs_ino_t pool[3];
static unsigned inside[3], taken, refused; /* atomic */
static void *worker(void *arg)
{
    unsigned id = (unsigned)(uintptr_t)arg;
    for (unsigned i = 0; i < ROUNDS; i++) {
        unsigned k = (id + i) % 3, how = (id * 7 + i) % 3;
        int rc;
        if (how == 0) {
            t_deadline = ld(&now) + 5;
            rc = append_lock(pool[k], "bounded");
            t_deadline = 0;
        } else if (how == 1) {
            rc = append_lock_try(pool[k], "try", (int)(i & 1));
        } else {
            rc = append_lock(pool[k], "wait");
        }
        if (rc != EFS_OK) {
            assert(rc == EFS_ERR_BUSY);
            __atomic_add_fetch(&refused, 1, __ATOMIC_RELAXED);
            continue;
        }
        assert(__atomic_add_fetch(&inside[k], 1, __ATOMIC_ACQ_REL) == 1);
        __atomic_sub_fetch(&inside[k], 1, __ATOMIC_ACQ_REL);
        __atomic_add_fetch(&taken, 1, __ATOMIC_RELAXED);
        append_unlock(pool[k]);
    }
    return NULL;
}
static efs_ino_t next_in(efs_ino_t ino, efs_ino_t from)
{
    while (efs_ino_lock_slot(from, 65536) != efs_ino_lock_slot(ino, 65536))
        from++;
    return from;
}
int main(void)
{
    enum { PAIRS = 8 };
    unsigned other_waits = 0, same_waits = 0, used = 0, twos = 0;
    uint64_t seen = 0;
    efs_ino_t ino = 41755;
    for (unsigned n = 0; n < PAIRS; n++, ino++) {
        while (seen >> efs_ino_lock_slot(ino, 64) & 1)
            ino++;
        unsigned slot = efs_ino_lock_slot(ino, 64);
        seen |= UINT64_C(1) << slot;
        efs_ino_t other = next_in(ino, ino + 1);
        other_waits += (unsigned)waited_behind(ino, other);
        same_waits += (unsigned)waited_behind(ino, ino);
        twos += (unsigned)two_at_once(ino, other);
        printf("pair ino=%llu other=%llu slot=%u\n", (unsigned long long)ino, (unsigned long long)other, slot);
        used++;
    }
    pool[0] = 41755;
    pool[1] = next_in(pool[0], pool[0] + 1);
    pool[2] = next_in(pool[0], pool[1] + 1);
    pthread_t t[THREADS];
    for (unsigned i = 0; i < THREADS; i++)
        assert(!pthread_create(&t[i], NULL, worker, (void *)(uintptr_t)i));
    for (unsigned i = 0; i < THREADS; i++)
        assert(!pthread_join(t[i], NULL));
    assert(taken + refused == THREADS * ROUNDS && taken > 0);
    printf("other_inode_waits=%u/%u same_inode_waits=%u/%u two_at_once=%u/%u threads_taken=%u refused=%u entries=%llu\n",
           other_waits, used, same_waits, used, twos, used, taken, refused,
           (unsigned long long)append_lock_entries());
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
                       timeout=sanitize_env.timeout(60))
sys.stdout.write(r.stdout)
tsan = r.stderr.count('WARNING: ThreadSanitizer')
print('program rc=%d tsan_warnings=%d' % (r.returncode, tsan))
assert r.returncode == 0 and not tsan, r.stderr[-4000:]
m = re.search(r'other_inode_waits=(\d+)/(\d+) same_inode_waits=(\d+)/(\d+) two_at_once=(\d+)/(\d+) '
              r'threads_taken=(\d+) refused=(\d+) entries=(\d+)', r.stdout)
other, n, same, _, twos, _, taken, refused, entries = (int(x) for x in m.groups())
assert same == n, 'the same inode must still wait: %d of %d' % (same, n)
assert other == 0, 'append_lock of another inode waited for a holder in its bucket: %d of %d' % (other, n)
assert twos == n and entries == 0, (twos, entries)
print('append lock per inode: another inode never waits (0/%d), the same inode always does (%d/%d), '
      'two at once by trylock, %d threaded takes alone in their inode, no entry left PASS' % (n, same, n, taken))
