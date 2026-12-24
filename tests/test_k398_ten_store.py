#!/usr/bin/env python3
"""1.0.2: a store a 1.0 server wrote (identity version 16) is refused, and left as it was.

tests/fixtures/k498-10-seed was written by v1.0.0-alpha (seed at 127.0.0.1:18111). 1.0.1 opens it; 1.0.2 moved the
identity to version 17 and nothing is migrated (not in production: no backward compatibility).
"""
import os, shutil, subprocess, tempfile
from pathlib import Path
import k33_daemons as k
IDENT = __import__('re').search(r'#define IDENT_VERSION (\d+)', (__import__('pathlib').Path(__file__).resolve().parents[1] / 'src/server/member_store.c').read_text())[1]

k.store_root()
work = Path(tempfile.mkdtemp(prefix='efs-k398-ten-', dir=os.environ.get('TMPDIR'))).resolve()
mdraft = work / 'n1' / 'mdraft'
shutil.copytree(Path(__file__).resolve().parent / 'fixtures' / 'k498-10-seed', mdraft)
before = {p.name: p.read_bytes() for p in mdraft.iterdir()}
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
p = subprocess.run([str(k.EFSD), '127.0.0.1:18111', str(work / 'n1'), '--writers', '2', '--discovery-port', '0'],
                   env=env, capture_output=True, text=True, timeout=30)
out = p.stdout + p.stderr
assert p.returncode == 1 and 'another version (16, this build reads %s)' % IDENT in out, (p.returncode, out[-1500:])
# owner.lock is the process's own empty lock file, taken before the identity is read
assert {q.name: q.read_bytes() for q in mdraft.iterdir()} == {**before, 'owner.lock': b''}, 'the refusal changed the store'
print('1.0.2: a 1.0 store is refused and left as it was PASS')
shutil.rmtree(work)
