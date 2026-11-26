#!/usr/bin/env python3
"""Verify frozen-baseline observations; PASS here does not close the defect."""
from pathlib import Path
import subprocess
import sys

if len(sys.argv) != 2:
    raise SystemExit('Usage: check_baseline.py FROZEN_BASELINE_CHECKOUT (6c96f5458edc76b091ee23ce626094c4b10588c2)')
checkout = str(Path(sys.argv[1]).resolve())
probe = Path(__file__).with_name('repro.py')
for api in ('buf', 'scalar'):
    for case in ('success', 'partial', 'zero', 'unit'):
        result = subprocess.run(
            [sys.executable, str(probe), checkout, '--api', api, '--case', case],
            capture_output=True, text=True, timeout=30)
        expected = 0 if case == 'success' else 1
        marker = 'PASS:' if expected == 0 else 'FAIL/OPEN:'
        if result.returncode != expected or not result.stdout.startswith(marker):
            raise SystemExit(f'Unexpected {api}/{case}: exit={result.returncode}\n'
                             f'{result.stdout}{result.stderr}')
        print(f'{api}/{case}: {result.stdout.strip()}')
print('PASS: baseline observations verified; reservation-tail defect remains OPEN')
