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
    # No source-text inference. A short wrapper can hand all its work to
    # a different driver. Never run a new command by default.
    allowed = {
        'make docs-check',
        'python3 tests/test_env_inventory.py',
        'python3 scripts/gen_settings.py --check',
        'python3 tests/test_live_protocol_version.py',
        'python3 tests/test_k_register.py',
        'python3 tests/test_stage3_gh_capture.py',
        'python3 tests/test_fuse_worker_options.py',
        'python3 tests/test_d173_lifecycle.py',
        'python3 tests/test_d173_refusal_table.py',
        'python3 tests/test_d173_full_member_only.py',
        './tests/test_d173_discovery_mode',
        './tests/test_d173_data_gate',
        './tests/test_d173_hello',
        './tests/test_d173_tool_refusal',
        './tests/test_d173_wire',
    }
    return '' if cmd in allowed else 'not explicitly reviewed for this host'


RETAIN = '''
import runpy, sys, tempfile
from pathlib import Path
sys.argv = sys.argv[1:]
sys.path[0] = str(Path(sys.argv[0]).resolve().parent)
class PrivateDirectory:
    def __init__(self, *args, **opts):
        self.name = tempfile.mkdtemp(*args, **opts)
    def cleanup(self):
        pass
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
