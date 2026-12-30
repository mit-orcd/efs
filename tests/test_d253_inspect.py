#!/usr/bin/env python3
"""D253: efs-meta-inspect counts a stopped store's rows, refuses a former member and a torn log, and changes no file.
Offline: it compiles the tool and its small sources itself (from astra/meta-102 tests/live/d173_inspect.py)."""
import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from sanitize_env import cflags, libefs

ROOT = Path(__file__).resolve().parents[1]
work = Path(tempfile.mkdtemp(prefix='d253-inspect-'))
tool, inspector = work / 'input', work / 'inspect'
for source, output in (('tests/d253_inspect_input.c', tool), ('src/bench/meta_inspect.c', inspector)):
    subprocess.run(['cc', *cflags(), '-D_GNU_SOURCE', '-Iinclude', '-Ideps/blake3', source, libefs(), '-pthread',
                    '-lm', '-ldl', '-libverbs', '-o', str(output)], cwd=ROOT, check=True)


def hashes(path):
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob('*')) if p.is_file()}


def inspect(path, *opts, refused=False, count=1):
    before = hashes(path)
    result = subprocess.run([inspector, *opts, path], capture_output=True, text=True)
    assert hashes(path) == before, path
    if refused:
        assert result.returncode == 1 and 'already a member' in result.stderr and not result.stdout, result
        return
    assert result.returncode == 0, result
    rows = re.findall(r'^group=(\d+) kind=(\d+) rows=(\d+) blake3=([a-f0-9]{64})$', result.stdout, re.M)
    assert len(rows) == 2 and {g for g, k, n, h in rows} == {'0', '2'}, result
    assert all(int(n) == count for g, k, n, h in rows), rows
    return {g: h for g, k, n, h in rows}


for value in ('A', 'B', 'former'):
    subprocess.run([tool, work / value, value], check=True)
a = inspect(work / 'A')
b = inspect(work / 'B')
assert a['0'] != b['0'] and a['2'] == b['2']
inspect(work / 'former', refused=True)
# A deliberate segment-only fixture, not a recovery of the original.
bulk = work / 'segments'
bulk.mkdir()
for p in (work / 'A').iterdir():
    if p.name == 'MANIFEST' or p.suffix == '.sst':
        shutil.copyfile(p, bulk / p.name)
base = inspect(bulk, '--unopened-bulk')
assert base['0'] != a['0'] and base['2'] == a['2']
owned = work / 'owned'
owned.mkdir()
(owned / 'identity.bin').write_bytes(b'fixture')
inspect(owned, refused=True)
print('D184 inspection PASS')

# A log that needs recovery is refused, not repaired.
torn = work / 'torn'
shutil.copytree(work / 'A', torn)
wal = max(torn.glob('wal.*'), key=lambda p: p.stat().st_size)
data = wal.read_bytes().rstrip(b'\0')
wal.write_bytes(data[:-3])
before = hashes(torn)
result = subprocess.run([inspector, torn], capture_output=True, text=True)
assert result.returncode == 1 and not result.stdout and hashes(torn) == before, result
shutil.rmtree(work)
print('D253 inspection PASS')
