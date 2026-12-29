"""Check framing, membership refusal and unchanged files on stopped sources."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from d173_missing_membership import hashes, store_root, ROOT

parser = argparse.ArgumentParser()
parser.add_argument('--larger', action='store_true')
args = parser.parse_args()
work = Path(tempfile.mkdtemp(prefix='inspect-', dir=store_root()))
print('kept', work, flush=True)
tool = work / 'input'
subprocess.run(['cc', '-Iinclude', 'tests/live/d173_inspect_input.c', 'libefs.a',
                '-pthread', '-lm', '-ldl', '-libverbs', '-o', tool], check=True)


def inspect(path, *opts, refused=False, count=1):
    before = hashes(path)
    result = subprocess.run([ROOT / 'efs-meta-inspect', *opts, path], capture_output=True, text=True)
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

if args.larger:
    sets = {}
    for label in ('largeA', 'largeB', 'largeC'):
        subprocess.run([tool, work / label, label], check=True)
        sets[label] = inspect(work / label, count=10000)
        print(label, sets[label], flush=True)
    assert sets['largeA'] == sets['largeB']
    assert sets['largeA']['0'] == sets['largeC']['0']
    assert sets['largeA']['2'] != sets['largeC']['2']
    print('inspection rows g0=10000 g2=10000 digests equal source unchanged')
    print('D173 larger inspection PASS')
