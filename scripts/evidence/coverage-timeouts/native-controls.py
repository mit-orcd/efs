#!/usr/bin/env python3
"""One native control per recurring case. Never accepts a mount or remote host."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
CASES = ('concurrent_creates_same_dir', 'dir_many_files',
         'mtime_monotonic_many_writes', 'names_crazy_dirs',
         'names_crazy_roundtrip', 'dir_readdir_listing')

def main():
    suite = ROOT / 'tests/posix/posix_suite.py'
    env = dict(os.environ)
    for key in tuple(env):
        if key == 'PYTHONPATH' or key.startswith('EFS_'):
            del env[key]
    rows = []
    for case in CASES:
        with tempfile.TemporaryDirectory(prefix='efs-coverage-native-') as tmp:
            root = Path(tmp)
            mount = root / 'native'
            mount.mkdir()
            result = root / 'result.tsv'
            start = time.monotonic()
            proc = subprocess.run([sys.executable, str(suite), str(mount),
                '--filter', case, '--jobs', '1', '--results', str(result)],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=90 if case == 'dir_many_files' else 30)
            lines = result.read_text().splitlines()
            verdicts = [line.split('\t')[:2] for line in lines
                        if not line.startswith('#') and line != 'test\tresult\tdetail']
            rows.append(dict(case=case, seconds=round(time.monotonic()-start, 3),
                exit=proc.returncode, verdicts=verdicts,
                complete='# complete' in lines,
                selected=[line for line in lines if line.startswith('# select\t')],
                original_deadline_s=75 if case == 'dir_many_files' else 15,
                cleanup_empty=not any(mount.iterdir())))
    print(json.dumps(dict(purpose='Native harness control only; no EFS causality or acceptance',
        source=subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip(),
        suite_sha256=hashlib.sha256(suite.read_bytes()).hexdigest(),
        environment=platform.platform(), python=sys.version, rows=rows), indent=2))
    return 0 if all(r['exit']==0 and r['verdicts']==[[r['case'],'PASS']]
                    and r['complete'] and r['selected']==['# select\t'+r['case']]
                    and r['cleanup_empty'] for r in rows) else 1

if __name__ == '__main__':
    raise SystemExit(main())
