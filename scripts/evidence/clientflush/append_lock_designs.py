#!/usr/bin/env python3
"""clientflush piece 3: tests/test_append_lock_per_inode.py against devel and against design sketches.

Each sketch replaces append.c's lock section ('#define APPEND_MU_N' to '/* Close:') in a temporary
copy of the efs_fuse module handed to the test through EFS_FUSE_SOURCE; the tree is not changed.
A sketch is not the fix: it has no sweep and frees nothing. It shows the test turns green after a
fix that keeps append_lock(ino, op) and efs_buf_pressure_unlock(append_mu(ino)), and stays red
for a larger slot table alone.
Expected: devel FAIL, 'per-inode table' PASS, '4096 slots' FAIL, 'no exclusion' FAIL.
Usage: append_lock_designs.py   (EFS_TEST_TSAN=1 for a tsan build of each)
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc  # noqa: E402

TABLE = r'''#define APPEND_MU_N 64
/* sketch: one efs_qlock per inode, found in 64 buckets; takers keeps an entry while a thread takes it. */
struct append_ent { efs_ino_t ino; unsigned takers; struct efs_qlock q; struct append_ent *next; };
static struct { pthread_mutex_t mu; struct append_ent *head; } g_append_b[APPEND_MU_N];
static pthread_once_t g_append_mu_once = PTHREAD_ONCE_INIT;

static void append_mu_init(void)
{
    for (int i = 0; i < APPEND_MU_N; i++)
        if (pthread_mutex_init(&g_append_b[i].mu, NULL))
            abort();
}

static struct append_ent *append_find(efs_ino_t ino, int take)
{
    pthread_once(&g_append_mu_once, append_mu_init);
    unsigned b = efs_ino_lock_slot(ino, APPEND_MU_N);
    pthread_mutex_lock(&g_append_b[b].mu);
    struct append_ent *e = g_append_b[b].head;
    while (e && e->ino != ino)
        e = e->next;
    if (!e && take) {
        if (!(e = calloc(1, sizeof(*e))) || efs_qlock_init(&e->q) != EFS_OK)
            abort();
        e->ino = ino;
        e->next = g_append_b[b].head;
        g_append_b[b].head = e;
    }
    if (e && take)
        e->takers++;
    pthread_mutex_unlock(&g_append_b[b].mu);
    return e;
}

struct efs_qlock *append_mu(efs_ino_t ino)
{
    struct append_ent *e = append_find(ino, 0);
    if (!e)
        abort(); /* only a holder releases, so its entry exists */
    return &e->q;
}

int append_lock(efs_ino_t ino, const char *op)
{
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    struct append_ent *e = append_find(ino, 1);
    int rc = efs_qlock_lock(&e->q, ino, op);
    unsigned b = efs_ino_lock_slot(ino, APPEND_MU_N);
    pthread_mutex_lock(&g_append_b[b].mu);
    e->takers--;
    pthread_mutex_unlock(&g_append_b[b].mu);
    return rc;
}

'''
SKETCHES = {
    'devel': None,
    'per-inode table': ('replace', TABLE),
    '4096 slots': ('edit', '#define APPEND_MU_N 64', '#define APPEND_MU_N 4096'),
    'no exclusion': ('edit', '    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :\n'
                             '           efs_qlock_lock(append_mu(ino), ino, op);',
                     '    (void)op;\n    return efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :\n'
                     '           efs_qlock_trylock(append_mu(ino), ino, "x") ? EFS_OK : EFS_OK;'),
}
EXPECT = {'devel': 'FAIL', 'per-inode table': 'PASS', '4096 slots': 'FAIL', 'no exclusion': 'FAIL'}

src = csrc.module('efs_fuse')
a = src.index('#define APPEND_MU_N')
b = src.index('/* Close:', a)
bad = 0
for name, how in SKETCHES.items():
    text = src
    if how and how[0] == 'replace':
        text = src[:a] + how[1] + src[b:]
    elif how:
        assert src.count(how[1]) == 1, name
        text = src.replace(how[1], how[2])
    with tempfile.TemporaryDirectory(prefix='efs-append-design-') as d:
        f = Path(d) / 'efs_fuse.c'
        f.write_text(text)
        r = subprocess.run([sys.executable, str(root / 'tests/test_append_lock_per_inode.py')],
                           env=dict(os.environ, EFS_FUSE_SOURCE=str(f)), capture_output=True, text=True, timeout=300)
    got = 'PASS' if r.returncode == 0 else 'FAIL'
    lines = [x for x in (r.stdout + r.stderr).splitlines()
             if x.startswith(('other_inode_waits', 'program rc', 'AssertionError'))]
    bad += got != EXPECT[name]
    print('%-16s %s (expected %s) %s' % (name, got, EXPECT[name], ' | '.join(lines)), flush=True)
print('designs: %d of %d as expected' % (len(SKETCHES) - bad, len(SKETCHES)))
sys.exit(1 if bad else 0)
