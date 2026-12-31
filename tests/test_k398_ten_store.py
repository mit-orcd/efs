#!/usr/bin/env python3
"""D265: a store of identity version 16 (1.0.0 to 1.0.4) is declined at start and nothing in it is changed.

tests/fixtures/k498-10-seed was written by v1.0.0-alpha (seed at 127.0.0.1:18111). 1.0.5.0 stores directory stamps
under another key kind, so it would read such a store wrong; there is no take-over.
"""
import os, shutil, subprocess, tempfile
from pathlib import Path
import k33_daemons as k


def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in sorted(root.rglob('*'))}


work = Path(tempfile.mkdtemp(prefix='efs-k398-ten-', dir=k.store_root())).resolve()
shutil.copytree(Path(__file__).resolve().parent / 'fixtures' / 'k498-10-seed', work / 'n1' / 'mdraft')
before = tree(work / 'n1')
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
store = str(work / 'n1')
arms = (('plain start', ['127.0.0.1:18111', store]),
        ('--init-cluster', ['--init-cluster', '127.0.0.1:18111', store]),
        ('--join', ['--join', '127.0.0.1:18112', store, '--listen', '127.0.0.1:18111']),
        ('--metadata-only', ['--metadata-only', '127.0.0.1:18111', store]),
        ('--rebuild-kv', ['--rebuild-kv', store]))
for name, args in arms:
    p = subprocess.run([str(k.EFSD), *args, *(() if name in ('--metadata-only', '--rebuild-kv') else ('--writers', '2', '--discovery-port', '0'))],
                       env=env, capture_output=True, text=True, timeout=30)
    out = p.stdout + p.stderr
    assert p.returncode == 1 and 'identity.bin is of another version (16, this build reads 19)' in out, (name, p.returncode, out[-2000:])
    assert 'format a new cluster' in out, (name, out[-2000:])
    assert tree(work / 'n1') == before, (name, sorted(set(tree(work / 'n1')) ^ set(before)))
    print(f'D265: {name}: declined, unchanged')
shutil.rmtree(work)
print('D265: a version 16 store is declined and left unchanged PASS')
