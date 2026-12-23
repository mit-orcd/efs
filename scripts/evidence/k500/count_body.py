#!/usr/bin/env python3
"""Scratch-build counters for the K500 pairs, on 512497048c74 or the fix: count.py's "window" (and "moved" where the
tree still has that path), and dcache_image_current()'s answers, printed at unmount as
"efs: k500body calls=N current=N by_base=N refused=N". by_base: answered current only because the row is the body's
body_base (0 on a tree without it).  usage: count_body.py TREE"""
from pathlib import Path
import sys

tree = Path(sys.argv[1])
here = Path(__file__).resolve().parent
w = tree / 'src/client/write.c'
new = 'static int dcache_image_current(const struct dcache_ent *e, const struct efs_chunk_entry *m)\n{'
old = 'static int dcache_image_current(const struct dcache_ent *e, uint64_t tg)\n{'
fixed = new in w.read_text()
src = (here / 'count.py').read_text()
if fixed:  # the record takes its PUT's base there: count.py's "moved" sites do not exist
    a = '    assert s.count(old) == count, (old, s.count(old))\n'
    assert src.count(a) == 1
    src = src.replace(a, "    if s.count(old) != count:\n        print('skipped', old[:60]); return\n")
exec(compile(src, 'count.py', 'exec'), {'__name__': '__main__', '__file__': str(here / 'count.py')})
s = w.read_text()
assert s.count('__atomic_fetch_add(&g_k500_window') == 2
a = new if fixed else old
assert s.count(a) == 1
end = s.index('\n}\n', s.index(a)) + 3
body = s[s.index(a):end].replace('dcache_image_current(', 'dcache_image_current_(', 1)
arg = 'm' if fixed else 'tg'
by = '    if (ok && m && m->generation != e->body_gen && m->generation == e->body_base)\n' \
     '        __atomic_fetch_add(&g_body[1], 1, __ATOMIC_RELAXED);\n' if fixed else ''
wrap = ('uint64_t g_body[3]; /* current, by_base, refused */\n' + body + a + '\n    int ok = dcache_image_current_(e, ' + arg +
        ');\n    __atomic_fetch_add(&g_body[ok ? 0 : 2], 1, __ATOMIC_RELAXED);\n' + by + '    return ok;\n}\n')
w.write_text(s[:s.index(a)] + wrap + s[end:])
r = tree / 'src/client/inode_rpc.c'
s = r.read_text()
a = '    efs_degraded_totals_report(stderr);\n'
assert s.count(a) == 1
r.write_text(s.replace(a, a + '    {\n        extern uint64_t g_body[3];\n'
    '        fprintf(stderr, "efs: k500body calls=%llu current=%llu by_base=%llu refused=%llu\\n",\n'
    '                (unsigned long long)(g_body[0] + g_body[2]), (unsigned long long)g_body[0],\n'
    '                (unsigned long long)g_body[1], (unsigned long long)g_body[2]);\n    }\n'))
print('body counter in', tree)
