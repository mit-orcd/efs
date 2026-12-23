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
# overlap: a PUT stored an object over one of this chunk that is not yet committed (the state K500 needs)
a = '            if (de->object_gen != obj) superseded = de->object_gen;\n'
assert s.count(a) == 1
s = s.replace(a, a + '            if (superseded && (de->committed_object != superseded))\n'
              '                __atomic_fetch_add(&g_cost_overlap, 1, __ATOMIC_RELAXED);\n')
at = s.index('struct put_id {\n')
w.write_text(s[:at] + 'uint64_t g_cost_puts, g_cost_replays, g_cost_overlap;\n' + s[at:])
r = tree / 'src/client/inode_rpc.c'
s = r.read_text()
a = '    efs_degraded_totals_report(stderr);\n'
assert s.count(a) == 1
r.write_text(s.replace(a, a + '    {\n        extern uint64_t g_cost_puts, g_cost_replays;\n'
                       '        extern uint64_t g_cost_overlap;\n        fprintf(stderr, "efs: k500cost puts=%llu replays=%llu overlap=%llu\\n",\n'
                       '                (unsigned long long)g_cost_puts, (unsigned long long)g_cost_replays,\n'
                       '                (unsigned long long)g_cost_overlap);\n    }\n'))
print('cost counters in', tree)
