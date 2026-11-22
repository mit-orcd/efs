#!/usr/bin/env python3
"""K154 mutant, one command: the gate does not probe the parent's shard when it lies in the other group (the pre-K154 rule).

Run from the root of a tree on a build host (node9900): python3 scripts/evidence/k138/p_probe_mutant.py [LOG]
It copies the tree to a disposable directory (without .git and graphify-out), applies the mutation to src/server/raft_host.c,
builds tests/faults/symlink-replay-client and tests/faults/efsd there, runs tests/test_k154_foreign_retry.py cross unlink and
removes the copy. Output goes to stdout and to LOG (default: $HOME/efs-artifacts/x3-k138-20261121/k154-p-probe-mutant.log).
Exit 0: KILLED (the test exited 1: the re-created name was removed). Exit 1: SURVIVED (test passed: a gap).
Exit 2: build or setup failure, which is not a kill.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
SRC = 'src/server/raft_host.c'
OLD = '    if (!hit && old != shard) {\n        hit = host_opid_replay(h, old, q, rep);'
NEW = ('    if (!hit && old != shard && efs_raft_shard_group(old) == efs_raft_shard_group(shard)) {\n'
       '        hit = host_opid_replay(h, old, q, rep);')


def run(cmd, cwd, log, env=None):
    log.write(f'$ {" ".join(cmd)}\n')
    log.flush()
    return subprocess.run(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, env=env).returncode


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / 'efs-artifacts/x3-k138-20261121/k154-p-probe-mutant.log'
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='efs-k154-mutant-', dir=os.environ.get('TMPDIR')))
    tree = tmp / 'tree'
    try:
        with out.open('w') as log:
            shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns('.git', 'graphify-out'))
            p = tree / SRC
            s = p.read_text()
            assert s.count(OLD) == 1, 'the mutation site changed: update OLD'
            p.write_text(s.replace(OLD, NEW))
            log.write('K154 mutant: the parent shard in a foreign group is not probed\n')
            if run(['make', '-j8', 'tests/faults/symlink-replay-client', 'tests/faults/efsd'], tree, log):
                verdict, rc = 'BUILD FAILED (not a kill)', 2
            else:
                # the failing test keeps its work directory: keep it inside the disposable copy
                scratch = tmp / 'scratch'
                scratch.mkdir()
                t = run(['python3', 'tests/test_k154_foreign_retry.py', 'cross', 'unlink'], tree, log, dict(os.environ, TMPDIR=str(scratch)))
                verdict, rc = {1: ('KILLED', 0), 0: ('SURVIVED (gap)', 1)}.get(t, (f'TEST ERROR rc={t} (not a kill)', 2))
            log.write(f'K154 mutant {verdict}\n')
        print(out.read_text()[-400:], f'\nK154 mutant {verdict}; log {out}')
        return rc
    finally:
        edel = Path.home() / 'bin/edelete'
        if edel.exists():
            subprocess.run([str(edel), '--force', '--delete', str(tmp)], stdout=subprocess.DEVNULL)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(main())
