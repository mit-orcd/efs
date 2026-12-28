#!/usr/bin/env python3
"""K401 design sketch, not product code: writes a copy of src/client/read.c with the proposed cursors on the open
file, for tests/test_k401_prefetch.py. From the repository root:
  python3 scripts/evidence/k401/prototype.py OUT.c [--cursors 4] [--window 8] [--unconfirmed 8] [--replace two|never-first|lru]
  EFS_K401_SOURCE=OUT.c python3 tests/test_k401_prefetch.py
--window: how many request sizes either side of a confirmed cursor's end continue it (never under 128 KiB, never
over 8 MiB). --unconfirmed: the same before a cursor's first continuation; 0 = only the exact next offset.
--replace: which cursor a new position takes when none is free. two (proposed): the oldest never-continued one if
there are two or more, else the oldest of all; never-first: any never-continued one first; lru: the oldest of all."""
import argparse
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('out')
ap.add_argument('--cursors', type=int, default=4)
ap.add_argument('--window', type=int, default=8)
ap.add_argument('--unconfirmed', type=int, default=8)
ap.add_argument('--replace', choices=('two', 'never-first', 'lru'), default='two')
a = ap.parse_args()
s = (Path(__file__).resolve().parents[3] / 'src/client/read.c').read_text()

# In the product the struct sits in struct efs_file_handle (fuse_internal.h) and ll_read_body sets the pointer.
FUNC = r'''#define EFS_READ_SEQ_CURSORS @N@
struct efs_read_seq {
    pthread_mutex_t mu; /* of the open file */
    efs_ino_t ino;
    uint64_t tick;
    struct { uint64_t end, used; int confirmed; uint32_t last; } c[EFS_READ_SEQ_CURSORS];
};
__thread struct efs_read_seq *efs_read_seq_current; /* the open file of the request being served, or NULL */
static __thread struct efs_read_seq t_seq_local = { .mu = PTHREAD_MUTEX_INITIALIZER }; /* callers with no open file */

/* 1 to read ahead: the request starts a file or continues one of its cursors. */
static int seq_note(efs_ino_t ino, uint64_t off, size_t size)
{
    struct efs_read_seq *q = efs_read_seq_current ? efs_read_seq_current : &t_seq_local;
    uint64_t end = off + size;
    int i, hit = -1, old = 0;

    pthread_mutex_lock(&q->mu);
    if (q->ino != ino) {
        q->ino = ino;
        memset(q->c, 0, sizeof(q->c));
    }
    /* A 1 MiB read() into an unaligned buffer is two READs: the pages fill up, the rest follows in under a page. The
     * rest moves the cursor and decides nothing. */
    for (i = 0; size < 4096 && i < EFS_READ_SEQ_CURSORS; i++)
        if (q->c[i].used && off == q->c[i].end && q->c[i].last > (1u << 20) - 4096) {
            q->c[i].end = end;
            q->c[i].last = (uint32_t)size;
            pthread_mutex_unlock(&q->mu);
            return 0;
        }
    for (i = 0; i < EFS_READ_SEQ_CURSORS && hit < 0; i++) {
        uint64_t w = (uint64_t)(q->c[i].confirmed ? @W@u : @U@u) * size;
        if (w && w < (128u << 10))
            w = 128u << 10; /* the kernel's default read-ahead size */
        if (w > (8u << 20))
            w = 8u << 20;
        if (q->c[i].used && off <= q->c[i].end + w && off + w >= q->c[i].end)
            hit = i;
    }
    if (hit < 0) {
        /* A free cursor (used 0 is the smallest); else the oldest never-continued one, if at least @KEEP@ are such;
         * else the oldest of all. */
        int fresh = -1, nfresh = 0;
        for (i = 0; i < EFS_READ_SEQ_CURSORS; i++) {
            if (q->c[i].used < q->c[old].used)
                old = i;
            if (q->c[i].used && !q->c[i].confirmed) {
                nfresh++;
                if (fresh < 0 || q->c[i].used < q->c[fresh].used)
                    fresh = i;
            }
        }
        if (q->c[old].used && nfresh >= @KEEP@)
            old = fresh;
    }
    i = hit >= 0 ? hit : old;
    if (hit < 0 || end > q->c[i].end)
        q->c[i].end = end;
    q->c[i].confirmed = hit >= 0;
    q->c[i].used = ++q->tick;
    q->c[i].last = (uint32_t)size;
    pthread_mutex_unlock(&q->mu);
    return hit >= 0 || off == 0;
}

'''
for k, v in (('@KEEP@', {'two': 2, 'never-first': 1, 'lru': 99}[a.replace]), ('@N@', a.cursors), ('@W@', a.window), ('@U@', a.unconfirmed)):
    FUNC = FUNC.replace(k, str(v))


def cut(begin, stop, new):
    global s
    x = s.index(begin)
    s = s[:x] + new + s[s.index(stop, x):]


cut('static __thread efs_ino_t t_seq_ino;', '/* End of the mapping refresh', FUNC)
# cached-chunk path
cut('    if (t_seq_ino == ino && offset == t_seq_next)', '    return got;\n}',
    '    maybe_prefetch(seq_note(ino, offset, size), ino, offset + size,\n                   inode.size);\n')
# copying path
cut('    if (t_seq_ino == ino && offset == t_seq_next)', '    size_t total = 0;',
    '    chunk_size = data_chunk_size();\n    want_pf = seq_note(ino, offset, size);\n\n')
# shared-file path: the same function instead of its own size test
assert s.count('if (size >= cs && last + 1 < end_ci) {') == 1
s = s.replace('if (size >= cs && last + 1 < end_ci) {', 'if (seq_note(ino, offset, size) && last + 1 < end_ci) {')
Path(a.out).write_text(s)
