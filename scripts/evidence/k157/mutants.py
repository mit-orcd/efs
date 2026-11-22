#!/usr/bin/env python3
"""K157 mutants of alive() in scripts/client_processes.py, one command, on a Linux host:
python3 scripts/evidence/k157/mutants.py [LOG]
Each mutant is applied to a disposable copy of the tree and tests/test_client_processes.py must fail on it (the client.sh lock probe has a mutant in MUTANTS_SH, run against tests/test_client_stop.py).
Exit 0: every mutant killed. Exit 1: one survived. Exit 2: setup failure (not a kill)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
SRC = 'scripts/client_processes.py'
MUTANTS = {
    'zombie leader is gone (the pre-fix rule)':
        ("    if fields[0] not in ('Z', 'X'):\n        return True\n", "    return fields[0] not in ('Z', 'X')\n"),
    'PID reuse is not checked':
        ("    if fields[19] != stamp:\n        return False\n", ""),
    'a thread gone before its stat is read ends the check (the review finding)':
        ("not in ('Z', 'X'):\n                return True\n        except (FileNotFoundError, ProcessLookupError):\n            continue\n",
         "not in ('Z', 'X'):\n                return True\n        except (FileNotFoundError, ProcessLookupError):\n            return False\n"),
    'a zombie thread counts as running':
        ("[0] not in ('Z', 'X'):\n                return True", "[0] != 'X':\n                return True"),
}

MUTANTS_SH = {
    'no lock probe after the retire': ('        if [ -e "$lock" ] && ! flock -n "$lock" true; then', '        if false; then'),
}


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / 'efs-artifacts/x3-k157-20261122/k157-mutants.log'
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='efs-k157-mutant-', dir=os.environ.get('TMPDIR')))
    rc = 0
    try:
        with out.open('w') as log:
            cases = [(n, SRC, o, w, 'tests/test_client_processes.py') for n, (o, w) in MUTANTS.items()] + \
                    [(n, 'scripts/client.sh', o, w, 'tests/test_client_stop.py') for n, (o, w) in MUTANTS_SH.items()]
            for name, src, old, new, test in cases:
                tree = tmp / 'tree'
                if tree.exists():
                    shutil.rmtree(tree)
                shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns('.git', 'graphify-out', '*.o', 'tests/faults'))
                p = tree / src
                s = p.read_text()
                if s.count(old) != 1:
                    log.write(f'SETUP FAILED: {name}: site not found\n')
                    rc = 2
                    break
                p.write_text(s.replace(old, new))
                t = subprocess.run([sys.executable, test], cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                verdict = 'KILLED' if t.returncode == 1 else 'SURVIVED' if t.returncode == 0 else f'TEST ERROR rc={t.returncode}'
                log.write(f'{verdict}: {name}\n{t.stdout[-300:]}\n')
                if verdict != 'KILLED':
                    rc = rc or (1 if verdict == 'SURVIVED' else 2)
        print(out.read_text())
        return rc
    finally:
        edel = Path.home() / 'bin/edelete'
        if edel.exists():
            subprocess.run([str(edel), '--force', '--delete', str(tmp)], stdout=subprocess.DEVNULL)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(main())
