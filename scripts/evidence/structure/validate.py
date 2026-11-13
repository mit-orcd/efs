#!/usr/bin/env python3
"""Run three focused structure walkthroughs; never a blind-reader benchmark."""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
TASKS = {
    'read-proof': [
        ['tests/test_read_proof'],
        ['python3', 'scripts/check_group_view_privacy.py']],
    'put-completion': [
        ['tests/test_put_window_interface'],
        *[['python3', 'tests/test_put_window_callers.py', case]
          for case in ('ok', 'fail', 'retired', 'drain', 'nomem', 'fetch', 'fetch_retired', 'mixed', 'retry')]],
    'apply-visibility': [
        ['tests/test_meta_apply', 'gc_pending', 'degraded'],
        ['env', 'EFS_TEST_KV_APPLY_ONLY=1', 'tests/test_kv_lsm']],
}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path, help='new directory outside the repository')
    a = p.parse_args()
    out = a.output.resolve()
    if out == ROOT or ROOT in out.parents:
        p.error('keep raw output outside the repository')
    out.mkdir(parents=True, exist_ok=False)
    state = {'source': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
             'platform': platform.platform(),
             'scope': 'focused local interface tests; not live qualification or a reader trial',
             'results': []}
    for task, commands in TASKS.items():
        for i, command in enumerate(commands):
            log = out / f'{task}-{i}.log'
            started = time.monotonic()
            with log.open('w') as stream:
                try:
                    rc = subprocess.run(command, cwd=ROOT, stdout=stream,
                                        stderr=subprocess.STDOUT, timeout=180).returncode
                except subprocess.TimeoutExpired:
                    rc = 124
                except OSError as error:
                    stream.write(str(error) + '\n')
                    rc = 127
            state['results'].append({'task': task, 'command': command, 'rc': rc, 'verdict': 'PASS' if rc == 0 else ('NOTRUN' if rc == 127 else 'FAIL'),
                'seconds': round(time.monotonic() - started, 3),
                'sha256': hashlib.sha256(log.read_bytes()).hexdigest(), 'log': str(log)})
            (out / 'results.json').write_text(json.dumps(state, indent=2) + '\n')
            print(task, i, 'PASS' if rc == 0 else f'FAIL rc={rc}', flush=True)
    return int(any(r['rc'] for r in state['results']))

if __name__ == '__main__':
    raise SystemExit(main())
