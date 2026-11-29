#!/usr/bin/env python3
"""reclaim_lost_kick_probe.py [--proposed]: does the reclaim sweep lose a whole chunk filled while it walks?

The harness of tests/test_k176_flush_park.py around the real dcache_reclaim_main and dcache_kick_complete of
src/client/write.c: one chunk is stored, and kicked, as the walk unlocks its last dirty list. PASS: the chunk was
taken. FAIL: the threads parked with it dirty. --proposed applies a change that is NOT in the tree to the sliced
source first. Needs a C compiler; no daemons, no FUSE."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path
root = str(Path(__file__).resolve().parents[3])
sys.path.insert(0, root + '/tests')
import csrc
s = csrc.module('write')
if sys.argv[1:] == ['--proposed']:  # empty the count only if no chunk was kicked since before the walk
    def change(a, b):
        global s
        assert s.count(a) == 1, a
        s = s.replace(a, b)
    change('    uint64_t complete;\n    /* Workers inside', '    uint64_t complete;\n    uint64_t full_kicks; /* never decreases */\n    /* Workers inside')
    change('                int st;\n\n                if (comp == 0 && dirty <= low)', '                int st;\n                uint64_t kicked = __atomic_load_n(&g_reclaim.full_kicks, __ATOMIC_SEQ_CST);\n\n                if (comp == 0 && dirty <= low)')
    change('                    __atomic_store_n(&g_reclaim.complete, 0, __ATOMIC_RELAXED);\n                    break;',
           '                    uint64_t left = __atomic_exchange_n(&g_reclaim.complete, 0, __ATOMIC_SEQ_CST);\n                    if (__atomic_load_n(&g_reclaim.full_kicks, __ATOMIC_SEQ_CST) != kicked)\n                        __atomic_add_fetch(&g_reclaim.complete, left, __ATOMIC_SEQ_CST);\n                    break;')
    change('    __atomic_add_fetch(&g_reclaim.complete, 1, __ATOMIC_SEQ_CST);\n    reclaim_kick();', '    __atomic_add_fetch(&g_reclaim.full_kicks, 1, __ATOMIC_SEQ_CST);\n    __atomic_add_fetch(&g_reclaim.complete, 1, __ATOMIC_SEQ_CST);\n    reclaim_kick();')
a = s.index('#define DCACHE_RECLAIM_THREADS'); b = s.index('static void dcache_reclaim_start(void)\n{')
t = Path(root + '/tests/test_k176_flush_park.py').read_text()
head = t[t.index("code = r'''\n") + len("code = r'''\n"):t.index("#define pthread_cond_wait(c, m) parked_wait(c, m)")]
kick = s[s.index('static void dcache_kick_complete(void)\n{'):s.index('void efs_dcache_maybe_reclaim(void)\n{')]
# the stolen chunk leaves the dirty list, as the real steal does
head = head.replace('g_dcache.e[0].reclaim_claimed = 0;   /* a refused chunk is dirty and eligible again */\n    return 1;',
 'struct dcache_ent *e = &g_dcache.e[0]; e->dirty = 0; g_dcache.dirty_head[0] = NULL; g_dcache.dirty_bytes = 0; stolen++;\n    return 1;')
head = head.replace('static int parks, sweeps, answer, room_after, full_chunk;',
 'static int parks, sweeps, answer, room_after, full_chunk, arm, stolen;\nstatic int walk_unlock(pthread_mutex_t *m);')
head += '#define pthread_cond_wait(c, m) parked_wait(c, m)\n#define pthread_mutex_unlock(m) walk_unlock(m)\n'
tail = r'''
#undef pthread_cond_wait
#undef pthread_mutex_unlock
/* A writer stores a whole chunk into a shard the walk has passed, then kicks as dcache_kick_complete does. */
static int walk_unlock(pthread_mutex_t *m) {
    int rc = pthread_mutex_unlock(m);
    if (m == &g_dcache.shard[DCACHE_SHARDS - 1] && arm) {
        arm = 0;
        pthread_mutex_lock(&g_dcache.shard[0]);
        g_dcache.e[0] = (struct dcache_ent){ .ino = 2, .data = (uint8_t *)"", .dirty = 1, .have_base = 1 };
        g_dcache.dirty_head[0] = &g_dcache.e[0];
        g_dcache.dirty_bytes = 131072;
        pthread_mutex_unlock(&g_dcache.shard[0]);
        dcache_kick_complete();
    }
    return rc;
}
static void until_parked(int n) {
    pthread_mutex_lock(&ev_mu);
    while (parks < n) pthread_cond_wait(&ev, &ev_mu);
    pthread_mutex_unlock(&ev_mu);
}
int main(void) {
    (void)g_reclaim_once;
    setenv("EFS_DCACHE_BYTES", "1048576", 1);
    g_reclaim.lim = dcache_reclaim_limit();
    for (int i = 0; i < DCACHE_SHARDS; i++) pthread_mutex_init(&g_dcache.shard[i], NULL);
    pthread_t t;
    assert(!pthread_create(&t, NULL, dcache_reclaim_main, NULL));
    until_parked(1);
    full_chunk = 1; answer = EFS_OK; room_after = 1000;
    int p = parks;
    arm = 1;
    __atomic_add_fetch(&g_reclaim.complete, 1, __ATOMIC_SEQ_CST);  /* an earlier chunk's kick, already taken by another worker */
    reclaim_kick();
    until_parked(p + 1);
    printf("after the park: stored-during-walk chunk stolen=%d dirty=%d complete=%llu\n", stolen,
           g_dcache.e[0].dirty, (unsigned long long)g_reclaim.complete);
    return stolen == 1 ? 0 : 1;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k171-lost-') as td:
    p = Path(td) / 't.c'; p.write_text(head + s[a:b] + 'static void dcache_reclaim_start(void) {}\n' + kick + tail)
    subprocess.run([*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-w',
                    '-I' + str(csrc.root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    rc = subprocess.run([str(p.with_suffix(''))], timeout=30).returncode
    print('PASS' if rc == 0 else f'FAIL rc={rc}')
    raise SystemExit(rc)
