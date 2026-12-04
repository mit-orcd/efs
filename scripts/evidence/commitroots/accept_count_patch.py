#!/usr/bin/env python3
"""Count reclaim acceptance cost and rj.mu waits, for the commit-roots page
(docs/status/2026-12/commit-roots-20261204.md, piece 3).

Usage: python3 scripts/evidence/commitroots/accept_count_patch.py TREE [--fdatasync]
Patches TREE/src/server/reclaim.c in place (after retire_k_patch.py or alone):
- every pthread_mutex_lock(&rj.mu) is timed; the wait is summed per caller
  (acceptance, deleters, reclaim_undeleted, other);
- one line per acceptance call, under rj.mu:
  commitroots-acc: items=N segs=S fsync_us=F opens=O open_us=P fence_us=G overlap=V
  (V=1: another acceptance call was already inside accept_internal when
  this one entered);
- one cumulative line per second from the background thread:
  commitroots-acc-total: t_us=<CLOCK_MONOTONIC us> accepts= overlap= items=
  fsync_us= opens= open_us= fence_us= retire_segs= retire_io_us=
  wait_accept_us= wait_deleter_us= wait_undeleted_us= wait_other_us=
  (retire_io_us: state_write + unlink + directory fsync per retired segment).
--fdatasync: the record append uses fdatasync instead of fsync (the option 1
A/B arm); the segment header and the state file keep fsync.
Evidence only: apply in a host tree, never commit the result into src/.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1]) / 'src/server/reclaim.c'
s = p.read_text()
assert 'commitroots-acc' not in s, 'already patched'


def rep(a, b, count=1):
    global s
    assert s.count(a) == count, 'patch point count %d != %d: %s' % (s.count(a), count, a[:60])
    s = s.replace(a, b)


helpers = r'''
/* commitroots evidence counters (accept_count_patch.py) */
#define KA(x) __atomic_fetch_add(&(x), 1, __ATOMIC_RELAXED)
#define KADD(x, v) __atomic_fetch_add(&(x), (v), __ATOMIC_RELAXED)
#define KL(x) __atomic_load_n(&(x), __ATOMIC_RELAXED)
static uint64_t ka_accepts, ka_overlap, ka_items, ka_fsync_us, ka_opens, ka_open_us, ka_fence_us,
    ka_retire_segs, ka_retire_io_us, ka_wait_us[4];
static int ka_inside;
static __thread int ka_over;
static __thread uint64_t ka_call_fsync_us, ka_call_open_us, ka_call_opens, ka_call_segs;
static void ka_lock(const char *fn)
{
    int b = !strcmp(fn, "accept_internal_k") ? 0 : !strcmp(fn, "deleter_main") ? 1
          : !strcmp(fn, "reclaim_undeleted") ? 2 : 3;
    uint64_t t = now_us();
    pthread_mutex_lock(&rj.mu);
    KADD(ka_wait_us[b], now_us() - t);
}
static uint64_t ka_last_dump;
static void ka_dump(void)
{
    uint64_t t = now_us();
    if (t - ka_last_dump < 1000000) return;
    ka_last_dump = t;
    efs_telemetry_log(0, "commitroots-acc-total: t_us=%llu accepts=%llu overlap=%llu items=%llu fsync_us=%llu "
                      "opens=%llu open_us=%llu fence_us=%llu retire_segs=%llu retire_io_us=%llu "
                      "wait_accept_us=%llu wait_deleter_us=%llu wait_undeleted_us=%llu wait_other_us=%llu\n",
                      (unsigned long long)t, (unsigned long long)KL(ka_accepts), (unsigned long long)KL(ka_overlap),
                      (unsigned long long)KL(ka_items), (unsigned long long)KL(ka_fsync_us),
                      (unsigned long long)KL(ka_opens), (unsigned long long)KL(ka_open_us),
                      (unsigned long long)KL(ka_fence_us), (unsigned long long)KL(ka_retire_segs),
                      (unsigned long long)KL(ka_retire_io_us), (unsigned long long)KL(ka_wait_us[0]),
                      (unsigned long long)KL(ka_wait_us[1]), (unsigned long long)KL(ka_wait_us[2]),
                      (unsigned long long)KL(ka_wait_us[3]));
}
'''
anchor = '''static uint64_t mix64(uint64_t x)'''
rep(anchor, helpers + '\n' + anchor)
# every lock of rj.mu after the helper is timed (the helper's own lock stays)
head, tail = s.split(helpers, 1)
n = tail.count('pthread_mutex_lock(&rj.mu);')
assert n >= 15, n
tail = tail.replace('pthread_mutex_lock(&rj.mu);', 'ka_lock(__func__);')
s = head + helpers + tail

# append: fsync time, segments touched, opens
rep('''            int rc = seg_open_locked();
            if (rc != EFS_OK) return rc;''', '''            uint64_t ka_o0 = now_us();
            int rc = seg_open_locked();
            ka_call_open_us += now_us() - ka_o0;
            ka_call_opens++;
            if (rc != EFS_OK) return rc;''')
sync = 'fdatasync(rj.seg_fd) ? EFS_ERR_IO : EFS_OK' if '--fdatasync' in sys.argv[2:] else 'fsync_fd(rj.seg_fd)'
rep('''        if (rc == EFS_OK) rc = fsync_fd(rj.seg_fd);
        if (rc != EFS_OK) {
            /* Nothing of this write was acknowledged.''', '''        uint64_t ka_f0 = now_us();
        if (rc == EFS_OK) rc = %s;
        ka_call_fsync_us += now_us() - ka_f0;
        ka_call_segs++;
        if (rc != EFS_OK) {
            /* Nothing of this write was acknowledged.''' % sync)

# acceptance: wrapper for overlap, per-call line under rj.mu
rep('''static int accept_internal(const struct efs_reclaim_item *items, uint32_t n, int32_t *rc_out,
                           int bypass)
{''', '''static int accept_internal_k(const struct efs_reclaim_item *items, uint32_t n, int32_t *rc_out,
                             int bypass);
static int accept_internal(const struct efs_reclaim_item *items, uint32_t n, int32_t *rc_out,
                           int bypass)
{
    ka_over = __atomic_fetch_add(&ka_inside, 1, __ATOMIC_ACQ_REL) > 0;
    ka_call_fsync_us = ka_call_open_us = ka_call_opens = ka_call_segs = 0;
    int r = accept_internal_k(items, n, rc_out, bypass);
    __atomic_fetch_sub(&ka_inside, 1, __ATOMIC_ACQ_REL);
    return r;
}
static int accept_internal_k(const struct efs_reclaim_item *items, uint32_t n, int32_t *rc_out,
                             int bypass)
{''')
rep('''    /* Fences: under each inode's write guard, after the journal is durable.''',
    '''    uint64_t ka_g0 = now_us();
    /* Fences: under each inode's write guard, after the journal is durable.''')
rep('''    pthread_mutex_unlock(&rj.mu);
    /* Credit after the fence: no PUT can change the inode's bytes now. */''',
    '''    {
        uint64_t g = now_us() - ka_g0;
        KA(ka_accepts); KADD(ka_items, np); KADD(ka_fsync_us, ka_call_fsync_us);
        KADD(ka_opens, ka_call_opens); KADD(ka_open_us, ka_call_open_us); KADD(ka_fence_us, g);
        if (ka_over) KA(ka_overlap);
        efs_telemetry_log(0, "commitroots-acc: items=%u segs=%llu fsync_us=%llu opens=%llu open_us=%llu "
                          "fence_us=%llu overlap=%d\\n", np, (unsigned long long)ka_call_segs,
                          (unsigned long long)ka_call_fsync_us, (unsigned long long)ka_call_opens,
                          (unsigned long long)ka_call_open_us, (unsigned long long)g, ka_over);
    }
    pthread_mutex_unlock(&rj.mu);
    /* Credit after the fence: no PUT can change the inode's bytes now. */''')

# retirement: state_write + unlink + directory fsync per segment
rep('''        if (state_write(rj.epoch, seq + 1, rj.next) != EFS_OK) break;''',
    '''        uint64_t ka_r0 = now_us();
        if (state_write(rj.epoch, seq + 1, rj.next) != EFS_OK) break;''')
rep('''        (void)fsync_dir(rj.dir);
        pthread_rwlock_wrlock(&fence_mu);''', '''        (void)fsync_dir(rj.dir);
        KADD(ka_retire_io_us, now_us() - ka_r0);
        KA(ka_retire_segs);
        pthread_rwlock_wrlock(&fence_mu);''')

# cumulative line from the background thread
rep('''        checkpoint_some();
        retire_some();''', '''        checkpoint_some();
        retire_some();
        ka_dump();''')
p.write_text(s)
print('patched', p, '(fdatasync arm)' if '--fdatasync' in sys.argv[2:] else '')
