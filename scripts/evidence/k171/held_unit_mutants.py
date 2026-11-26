#!/usr/bin/env python3
"""K171 step 1: every mutant of report_dirty_ino_complete's held-unit deadlines must fail the unit test."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
source = (root / 'src/client/write.c').read_text()
test = root / 'tests/test_k171_held_unit_deadline.py'

MUTANTS = {
    'held leg stays under the REPORT 8 s': (
        '        else if (outer)\n            efs_client_rpc_set_deadline_ms(outer);\n', ''),
    'no new 8 s after the flush': (
        '                efs_client_rpc_set_deadline_ms(deadline < outer ? deadline : outer);\n', ''),
    'new 8 s not clipped': (
        'efs_client_rpc_set_deadline_ms(deadline < outer ? deadline : outer);',
        'efs_client_rpc_set_deadline_ms(deadline);'),
    'allowance not renewed with the new REPORT': (
        '                completion_deadline = deadline + efs_client_rpc_resolve_budget_ms();\n'
        '                if (outer < completion_deadline)',
        '                if (outer < completion_deadline)'),
    'allowance not clipped': (
        '                if (outer < completion_deadline)\n                    completion_deadline = outer;\n', ''),
    'receipt recovery put under the caller deadline': (
        '            efs_client_rpc_set_deadline_ms(completion_deadline);\n        else if (outer)',
        '            efs_client_rpc_set_deadline_ms(outer);\n        else if (outer)'),
    'a caller without a deadline is unbounded': (
        '        else if (outer)\n', '        else\n'),
}


def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-k171-mut-') as d:
        p = Path(d) / 'write.c'
        p.write_text(text)
        return subprocess.run([sys.executable, str(test)], env={**os.environ, 'K171_WRITE_SOURCE': str(p)},
                              capture_output=True, text=True)


assert run(source).returncode == 0, 'the unmutated source must pass'
survivors = 0
for name, (old, new) in MUTANTS.items():
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    r = run(source.replace(old, new))
    # Only a failed assertion counts: a build error would prove nothing.
    killed = r.returncode != 0 and 'ssert' in r.stderr and 'error:' not in r.stderr
    survivors += not killed
    print(f'{"KILLED " if killed else "SURVIVED"} {name}')
sys.exit(1 if survivors else 0)
