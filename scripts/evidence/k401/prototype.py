#!/usr/bin/env python3
"""K401 design sketch, not product code: writes a copy of src/client/read.c with the proposed stream cursors, for
tests/test_k401_prefetch.py. From the repository root:
  python3 scripts/evidence/k401/prototype.py OUT.c [--window 8] [--cursors 64] [--any] [--twice]
  EFS_K401_SOURCE=OUT.c python3 tests/test_k401_prefetch.py
--any: the window applies to unconfirmed cursors too. --twice: every read() calls seq_note twice (a repeated round)."""
import argparse
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('out')
ap.add_argument('--window', type=int, default=8)
ap.add_argument('--cursors', type=int, default=64)
ap.add_argument('--any', action='store_true')
ap.add_argument('--twice', action='store_true')
a = ap.parse_args()
s = (Path(__file__).resolve().parents[3] / 'src/client/read.c').read_text()

FUNC = r'''static __thread efs_ino_t t_seq_ino;
static struct { efs_ino_t ino; uint64_t next, used; int confirmed; } g_seq[@N@];
static uint64_t g_seq_tick;
static pthread_mutex_t g_seq_mu = PTHREAD_MUTEX_INITIALIZER;
static int seq_note(efs_ino_t ino, uint64_t off, size_t size)
{
    uint64_t w = (uint64_t)@W@u * data_chunk_size(), end = off + size;
    int i, hit = -1, old = 0;
    pthread_mutex_lock(&g_seq_mu);
    for (i = 0; i < @N@; i++) {
        uint64_t r = g_seq[i].confirmed || @ANY@ ? w : 0;
        if (g_seq[i].ino == ino && off <= g_seq[i].next + r && off + r >= g_seq[i].next) { hit = i; break; }
        if (g_seq[i].used < g_seq[old].used) old = i;
    }
    i = hit >= 0 ? hit : old;
    if (hit < 0 || end > g_seq[i].next) g_seq[i].next = end;
    g_seq[i].ino = ino;
    g_seq[i].confirmed = hit >= 0;
    g_seq[i].used = ++g_seq_tick;
    pthread_mutex_unlock(&g_seq_mu);
    return hit >= 0 || off == 0;
}
'''
for k, v in (('@N@', a.cursors), ('@W@', a.window), ('@ANY@', int(a.any))):
    FUNC = FUNC.replace(k, str(v))
x = s.index('static __thread efs_ino_t t_seq_ino;')
s = s[:x] + FUNC + s[s.index('/* End of the mapping refresh'):]
call = 'seq_note(ino, offset, size)'
if a.twice:
    call = '(seq_note(ino, offset, size), seq_note(ino, offset, size))'
x = s.index('    if (t_seq_ino == ino && offset == t_seq_next)')
y = s.index('    return got;\n}', x)
s = s[:x] + '    maybe_prefetch(%s, ino, offset + size,\n                   inode.size);\n' % call + s[y:]
x = s.index('    if (t_seq_ino == ino && offset == t_seq_next)')
y = s.index('    size_t total = 0;', x)
s = s[:x] + '    chunk_size = data_chunk_size();\n    want_pf = %s;\n\n' % call + s[y:]
Path(a.out).write_text(s)
