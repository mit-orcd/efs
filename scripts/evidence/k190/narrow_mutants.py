#!/usr/bin/env python3
"""K190 piece A: ten mutants of host_pub_narrow and its call, each of which tests/test_k190_cut.py must turn red.

Run from the top of the tree. Rewrites src/server/raft_host.c in place for each mutant and restores it; run it in a
tree nobody else is building. Prints one line a mutant and exits 1 if one survives.
"""
import subprocess, sys
from pathlib import Path
p = Path('src/server/raft_host.c'); orig = p.read_text()
M = {
 'no lowering':      ('                host_pub_cut_units(x, 1, size);\n    }\n}', '                (void)0;\n    }\n}'),
 'call removed':     ('            host_pub_narrow(h, units, cs);\n', '            (void)0;\n'),
 'owed ignored':     ('        if (u->next == next || owed)\n', '        if (u->next == next || (owed && 0))\n'),
 'owed first only':  ('            owed |= next->owed;\n', '            owed |= 0;\n'),
 'units lowered':    ('            if (x->n == 1 && host_pub_far_end', '            if (host_pub_far_end'),
 'no past test':     ('        for (x = u; past && x != next; x = x->next)', '        for (x = u; (past || 1) && x != next; x = x->next)'),
 'end exclusive':    ('host_pub_far_end(x->far, cs) <= size &&', 'host_pub_far_end(x->far, cs) < size &&'),
 'epoch unchecked':  ('rd64be(x->cmd[0] + HOST_PUB_EPOCH_AT) == epoch && ', ''),
 'gen unchecked':    (' && rd64be(x->cmd[0] + HOST_PUB_INODE_GEN_AT) == gen)\n                host', ')\n                host'),
 'open ignored':     ('EFS_ERR_NOT_FOUND) || open ||\n            efs_meta', 'EFS_ERR_NOT_FOUND) || (open && 0) ||\n            efs_meta'),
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
