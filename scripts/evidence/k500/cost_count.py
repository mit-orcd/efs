#!/usr/bin/env python3
"""Scratch-build counters for cost.py: PUTs and STALE replays, printed at unmount as "efs: k500cost puts=N replays=N".
usage: cost_count.py TREE"""
from pathlib import Path
import re
import sys

tree = Path(sys.argv[1])
w = tree / 'src/client/write.c'
s = w.read_text()
for name, var in (('dcache_put_now_budgeted', 'g_cost_puts'), ('dcache_replay_stale_ex_budgeted', 'g_cost_replays')):
    m = [x for x in re.finditer(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{\n', s, re.M)]
    assert len(m) == 1, name
    s = s[:m[0].end()] + f'    __atomic_fetch_add(&{var}, 1, __ATOMIC_RELAXED);\n' + s[m[0].end():]
at = s.index('struct put_id {\n')
w.write_text(s[:at] + 'uint64_t g_cost_puts, g_cost_replays;\n' + s[at:])
r = tree / 'src/client/inode_rpc.c'
s = r.read_text()
a = '    efs_degraded_totals_report(stderr);\n'
assert s.count(a) == 1
r.write_text(s.replace(a, a + '    {\n        extern uint64_t g_cost_puts, g_cost_replays;\n'
                       '        fprintf(stderr, "efs: k500cost puts=%llu replays=%llu\\n", (unsigned long long)g_cost_puts,\n'
                       '                (unsigned long long)g_cost_replays);\n    }\n'))
print('cost counters in', tree)
