#!/usr/bin/env python3
"""Scratch-build counter: how often dcache_image_current() trusts or refuses a cached body; printed at unmount as
"efs: k500body current=N refused=N".
usage: refetch_count.py TREE"""
from pathlib import Path
import sys

tree = Path(sys.argv[1])
w = tree / 'src/client/write.c'
s = w.read_text()
a = 'static int dcache_image_current(const struct dcache_ent *e, const struct efs_chunk_entry *m)\n{'
assert s.count(a) == 1
end = s.index('\n}\n', s.index(a)) + 3
body = s[s.index(a):end].replace('dcache_image_current(', 'dcache_image_current_(', 1)
wrap = ('uint64_t g_body_current, g_body_refused;\n' + body +
        a + '\n    int ok = dcache_image_current_(e, m);\n'
        '    __atomic_fetch_add(ok ? &g_body_current : &g_body_refused, 1, __ATOMIC_RELAXED);\n'
        '    return ok;\n}\n')
w.write_text(s[:s.index(a)] + wrap + s[end:])
r = tree / 'src/client/inode_rpc.c'
s = r.read_text()
a = '    efs_degraded_totals_report(stderr);\n'
assert s.count(a) == 1
r.write_text(s.replace(a, a + '    {\n        extern uint64_t g_body_current, g_body_refused;\n'
                       '        fprintf(stderr, "efs: k500body current=%llu refused=%llu\\n", (unsigned long long)g_body_current,\n'
                       '                (unsigned long long)g_body_refused);\n    }\n'))
print('body counter in', tree)
