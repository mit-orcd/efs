"""Run the non-mount, non-listening subset of both Make recipes in a fresh checkout.

Run as python3 scripts/evidence/d173-night/checks.py [prior-results.tsv].
For comparisons use this same driver from the original checkout, in the base tree.
Each filtered line remains visible, including commands absent from the base.
"""
import csv
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

out = Path.cwd().parent
assert os.environ['EFS_TEST_KEEP_WORK'] == '1'
assert Path(os.environ['TMPDIR']).parent == out
assert Path(os.environ['EFS_STORE_ROOT']).parent == out
logs = out / 'checks'
logs.mkdir()
prior = {}
if len(sys.argv) > 1:
    for line in Path(sys.argv[1]).read_text().splitlines():
        target, cmd, status, why = line.split('\t')
        if status != 'PASS':
            prior[cmd] = (target, status, why)


def run(argv, name, limit):
    # Preserve even the implicit cleanup of Python's private compiler scratch.
    if argv[0] == 'python3' and 'TemporaryDirectory' in Path(argv[1]).read_text():
        argv = ['python3', '-c', RETAIN] + argv[1:]
    scratch = out / 'tmp' / name
    scratch.mkdir()
    with (logs / name).open('xb') as stream:
        try:
            code = subprocess.run(argv, stdout=stream, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, TMPDIR=str(scratch)), timeout=limit).returncode
        except subprocess.TimeoutExpired:
            return 'FAIL', 'timeout'
        except OSError as err:
            return 'NOTRUN', str(err)
    if code:
        return ('NOTRUN' if code in (77, 3) else 'FAIL'), 'exit ' + str(code)
    text = (logs / name).read_text(errors='replace')
    if re.search(r'(?im)^\s*(?:NOTRUN|SKIP(?:PED)?)\b', text):
        return 'NOTRUN', 'see subtest skips'
    return 'PASS', '-'


def excluded(cmd):
    if not cmd.startswith(('python3 ', './tests/test_', 'make docs-check')):
        return 'compound Make recipe'
    args = shlex.split(cmd)
    if cmd in ('make docs-check', 'python3 tests/test_env_inventory.py',
               'python3 scripts/gen_settings.py --check'):
        return ''
    if args[0] == 'python3' and args[1].startswith('tests/test_'):
        source = Path(args[1])
    elif args[0].startswith('./tests/test_'):
        source = Path(args[0] + '.c')
    else:
        return 'custom recipe outside private unit set'
    if any(x in cmd for x in ('test_soak_', 'test_qualify_', 'test_rdma_xprt', 'test_k475_silent')):
        return 'external harness or device'
    if not source.is_file():
        return 'no standalone source'
    text = source.read_text(errors='replace')
    if 'test_d173_' in cmd and ('direct.py' in cmd or 'interrupt.py' in cmd):
        return 'live trial already requested once'
    if re.search(r'/dev/fuse|fusermount|\.mount\(|mounted_cluster|mount_client|mount_efs', text):
        return 'mount or mount helper'
    if re.search(r'\b(?:bind|listen|connect|socket|efs_listen|efs_connect|kill|killpg|fork)\s*\('
                 r'|127\.0\.|\befsd\b|localhost|k33_daemons|from test_|import test_|run_fault_gate|\bsocket\b|\bssh\b|multiprocessing|/dev/|/data[0-9]', text):
        return 'daemon, port, device or process scope'
    if re.search(r'\b(?:rmtree|rmdir|unlink|remove|system|NamedTemporaryFile)\s*\('
                 r'|\brm\s+-|/tmp/|\.cleanup\(', text):
        return 'temporary cleanup or unconfined path'
    if re.search(r'\b(?:bench|perf)\b|throughput|[Mm][Ii]?[Bb]/s', text):
        return 'benchmark or rate output'
    return ''


RETAIN = '''
import runpy, sys, tempfile
from pathlib import Path
sys.argv = sys.argv[1:]
sys.path[0] = str(Path(sys.argv[0]).resolve().parent)
class PrivateDirectory:
    def __init__(self, *args, **opts):
        self.name = tempfile.mkdtemp(*args, **opts)
    def __enter__(self):
        return self.name
    def __exit__(self, *exc):
        pass
tempfile.TemporaryDirectory = PrivateDirectory
runpy.run_path(sys.argv[0], run_name='__main__')
'''

plans = {}
for target in ('test', 'test-long'):
    run(['make', '-n', target], target + '.plan', 120)
    plans[target] = set((logs / (target + '.plan')).read_text().splitlines())
rows = {}
with open('tests/budgets.tsv') as f:
    for r in csv.reader(f, delimiter='\t'):
        if len(r) > 4 and r[4] in plans:
            rows[r[0]] = r[4]
for extra in ('make docs-check', 'python3 tests/test_env_inventory.py', 'python3 scripts/gen_settings.py --check'):
    rows[extra] = 'explicit'
result = (out / 'results.tsv').open('x', buffering=1)
def check(item):
    j, cmd = item
    target = rows.get(cmd)
    if target is None:
        target, status, why = prior[cmd][0], 'NOTRUN', 'absent on base'
    elif target in plans and cmd not in plans[target]:
        status, why = 'NOTRUN', 'not a single Make recipe line'
    elif (why := excluded(cmd)):
        status = 'NOTRUN'
    else:
        status, why = run(shlex.split(cmd), str(j) + '.log', 300)
    return target, cmd, status, why + ' [' + str(j) + ']'
def save(row):
    print(*row, sep='\t', file=result)
    target, cmd, status, why = row
    if status == 'FAIL':
        print(status, cmd, why, flush=True)
items = list(enumerate(prior if len(sys.argv) > 1 else rows))
for item in items:
    if rows.get(item[1]) == 'explicit':
        save(check(item))
with ThreadPoolExecutor(max_workers=3) as pool:
    for row in pool.map(check, (i for i in items if rows.get(i[1]) != 'explicit')):
        save(row)
result.close()
