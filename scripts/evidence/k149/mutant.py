#!/usr/bin/env python3
"""K149 live mutants of the rename fix: patch a BUILT, disposable tree, rebuild the fault daemon, run the live test, expect it to fail.

  python3 scripts/evidence/k149/mutant.py TREE [remove|late]
    remove: the ReadIndex of the victim's group is deleted;
    late  : it is put back after host_victim_check (the devel order, with the K149 hold hook).
Needs a Linux host with FUSE and the tree built as for `make test` (EFS_FUSE_PREFIX in the environment if libfuse is private).
The source is restored and the daemon rebuilt at the end. Exit 0 = mutant killed (the test failed with the stale-row message),
1 = survived, 2 = setup problem."""
import subprocess, sys
from pathlib import Path

RI = ('    if (rc == EFS_OK && xist && !(rcov & (1u << efs_raft_shard_group(nsh))))\n'
      '        rc = host_read_index(h, efs_raft_shard_group(nsh), &hint);\n')
ANCHOR = '    if (rc == EFS_OK && xist && xdir) {\n        struct efs_meta_dir_cursor cur;'
MSG = 'older than the ReadIndex of its group'


def main():
    tree, mode = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else 'remove'
    src = tree / 'src/server/raft_host.c'
    orig = src.read_text()
    if mode not in ('remove', 'late') or RI not in orig or orig.count(ANCHOR) != 1:
        print('mutant: tree does not carry the fix (or bad mode)', file=sys.stderr)
        return 2
    mut = orig.replace(RI, '', 1)
    if mode == 'late':
        mut = mut.replace(ANCHOR, RI + ANCHOR)
    make = ['make', '-j8', 'all', 'tests/faults/efsd']
    try:
        src.write_text(mut)
        if subprocess.run(make, cwd=tree).returncode:
            print('mutant: build failed', file=sys.stderr)
            return 2
        r = subprocess.run(['python3', 'tests/test_k149_rename_stale_victim.py'], cwd=tree,
                           capture_output=True, text=True, timeout=600)
        out = r.stdout + r.stderr
        print(out[-1500:])
    finally:
        src.write_text(orig)
        subprocess.run(make, cwd=tree, capture_output=True)
    killed = r.returncode != 0 and MSG in out
    print(f'K149 mutant {mode}: ' + ('KILLED' if killed else 'SURVIVED (or failed for another reason)'))
    return 0 if killed else 1


sys.exit(main())
