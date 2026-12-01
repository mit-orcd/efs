#!/usr/bin/env python3
"""K190 piece A: twenty-two mutants of host_pub_narrow and its call, each of which tests/test_k190_cut.py must turn red.

Run from the top of the tree. Rewrites src/server/raft_host.c in place for each mutant and restores it; run it in a
tree nobody else is building. Prints one line a mutant and exits 1 if one survives.
"""
import subprocess, sys
from pathlib import Path
p = Path('src/server/raft_host.c'); orig = p.read_text()
M = {
 'no lowering':      ('                host_pub_cut_units(u, 1, size);\n', '                (void)0;\n'),
 'call removed':     ('            cut.rc = host_pub_narrow(h, units, cs);\n', '            (void)0;\n'),
 'verdict dropped':  ('cut.rc = host_pub_narrow(h, units, cs);', '(void)host_pub_narrow(h, units, cs);'),
 'no memory is fine': ('    if (!v)\n        return EFS_ERR_NOMEM;\n    for (u = units, n = 0;', '    if (!v)\n        return EFS_OK;\n    for (u = units, n = 0;'),
 'error proposes':   ('if (prc != EFS_OK) { /* an unlowered claim is never proposed */', 'if (prc != EFS_OK && 0) {'),
 'floor ignores row': ('efs_meta_apply_row_floor(h->kv, ino, row, lanes,', 'efs_meta_apply_row_floor(h->kv, ino, &(struct efs_meta_row){0}, lanes,'),
 'owed ignored':     ('if (next - f < 2 || owed)', 'if (next - f < 2 || (owed && 0))'),
 'owed first only':  ('owed |= v[next]->owed;', 'owed = v[f]->owed;'),
 'units lowered':    ('if (u->n == 1 && host_pub_far_end', 'if (host_pub_far_end'),
 'no past test':     ('if (!past || !inside)', 'if ((!past && 0) || !inside)'),
 'no inside test':   ('if (!past || !inside)', 'if (!past || (!inside && 0))'),
 'end exclusive':    ('host_pub_far_end(u->far, cs) <= size &&', 'host_pub_far_end(u->far, cs) < size &&'),
 'epoch unchecked':  ('rd64be(u->cmd[0] + HOST_PUB_EPOCH_AT) == row->content_epoch &&', '1 &&'),
 'gen unchecked':    ('rd64be(u->cmd[0] + HOST_PUB_INODE_GEN_AT) == row->generation)', '1)'),
 'open ignored':     ('EFS_ERR_NOT_FOUND) || open)', 'EFS_ERR_NOT_FOUND) || (open && 0))'),
 'append read error ignored': ('if ((rc != EFS_OK && rc != EFS_ERR_NOT_FOUND) || open)', 'if ((rc && 0) || open)'),
 'row read error ignored': ('&now) != EFS_OK)', '&now) != EFS_OK && 0)'),
 'floor error ignored': ('lanes, &size) != EFS_OK)\n            continue;\n        for', 'lanes, &size) != EFS_OK && 0)\n            continue;\n        for'),
 'not grouped by file': ('    qsort(v, n, sizeof(*v), host_pub_unit_by_ino);\n', '    (void)host_pub_unit_by_ino;\n'),
 'cached row unused': ('const struct efs_meta_row *row = v[f]->row;', 'const struct efs_meta_row *row = NULL;'),
 'all lanes':        ('uint64_t lanes = 0, size;', 'uint64_t lanes = ~0ull, size;'),
 'lanes of unit start': ('rd32be(v[next]->cmd[i] + 9) % EFS_META_LANES', 'v[next]->ci0 % EFS_META_LANES'),
}
lived = []
try:
    for name, (old, new) in M.items():
        assert orig.count(old) == 1, name
        p.write_text(orig.replace(old, new))
        r = subprocess.run([sys.executable, 'tests/test_k190_cut.py'], capture_output=True, text=True)
        tail = [l for l in (r.stderr or r.stdout).splitlines() if 'ssert' in l or 'error' in l][:1]
        print(f'{name}: {"KILLED" if r.returncode else "SURVIVED"} {tail[0][:120] if tail else ""}')
        lived += [] if r.returncode else [name]
finally:
    p.write_text(orig)
sys.exit(bool(lived))
