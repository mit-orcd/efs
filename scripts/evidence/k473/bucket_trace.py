#!/usr/bin/env python3
"""K473 trace, not for landing: how often put_win_opened_since() says yes only because chunks share a bucket.
Run in a scratch copy of the tree: keeps the exact last open per (ino, ci) beside the 256 buckets and prints
'efs: trace bucket asks=A yes=Y shared=S' at asks 1, 2, 4, 8, ...; S is the yes answers the exact table refuses."""
from pathlib import Path

p = Path('src/client/put_window.c')
s = p.read_text()


def rep(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)


rep('static uint64_t put_win_last[256];\n', '''static uint64_t put_win_last[256];
static struct { efs_ino_t ino; uint32_t ci; uint64_t order; } t_exact[65536]; /* under put_win_mu */
static uint64_t t_asks, t_yes, t_shared;
#include <stdio.h>
static unsigned t_slot(efs_ino_t ino, uint32_t ci) { return (unsigned)(ino * 2654435761u + ci) % 65536u; }
''')
rep('put_win_last[put_win_bucket(ino, ci)] = w->order;\n',
    '''put_win_last[put_win_bucket(ino, ci)] = w->order;
    t_exact[t_slot(ino, ci)].ino = ino, t_exact[t_slot(ino, ci)].ci = ci, t_exact[t_slot(ino, ci)].order = w->order;
''')
rep('''    const int since = put_win_last[put_win_bucket(ino, ci)] > mark;
''', '''    const int since = put_win_last[put_win_bucket(ino, ci)] > mark;
    const unsigned x = t_slot(ino, ci);
    t_yes += since;
    t_shared += since && !(t_exact[x].ino == ino && t_exact[x].ci == ci && t_exact[x].order > mark);
    if (!(++t_asks & (t_asks - 1)))
        fprintf(stderr, "efs: trace bucket asks=%llu yes=%llu shared=%llu\\n", (unsigned long long)t_asks,
                (unsigned long long)t_yes, (unsigned long long)t_shared);
''')
p.write_text(s)
