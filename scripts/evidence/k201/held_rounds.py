#!/usr/bin/env python3
"""Throwaway trace for a copy of the tree (run from the copy's root, then build): log how many held rounds the sync
REPORT loop ran when it ends on a held round (report_dirty_ino_complete, src/client/write.c)."""
from pathlib import Path

p = Path('src/client/write.c')
s = p.read_text()
old = '''    for (unsigned round = 0; sync &&
         ((wait_held && rc == EFS_ERR_AGAIN) || resolved_stale) && round < 16; round++) {
        if (resolved_stale)'''
new = '''    unsigned trace_rounds = 0;
    for (unsigned round = 0; sync &&
         ((wait_held && rc == EFS_ERR_AGAIN) || resolved_stale) && round < 16; round++) {
        trace_rounds = round + 1;
        if (resolved_stale)'''
assert s.count(old) == 1
s = s.replace(old, new)
old = '''    unit_gate_drop(&gate);
    if (applied)
        efs_wait_end(applied, NULL);
'''
new = old + '''    if (sync && wait_held && (rc == EFS_ERR_AGAIN || trace_rounds > 8))
        fprintf(stderr, "k201-rounds ino=%llu rounds=%u rc=%d ms=%llu\\n", (unsigned long long)only_ino,
                trace_rounds, rc, (unsigned long long)(report_clock_ms() - started));
'''
assert s.count(old) == 1
p.write_text(s.replace(old, new))
print('patched')
