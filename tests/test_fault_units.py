#!/usr/bin/env python3
"""K416: the fault-build units and harnesses run in test-all, from their own fault libefs.a (make test-fault-units).

Fails if a required case is not in the build (a plain build has no fault cases: the case names do not match and
test_raft reports 'no case matches'), if a case fails, or if a harness fails. Usage: test_fault_units.py [DIR]
where DIR holds the fault test_raft (default $FAULT_UNITS_DIR or tests/faults/units). The make target builds DIR first."""
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Every case that proves a fix only in a fault build. A case missing from the build fails the run.
REQUIRED_CASES = ['test_fault_build_asserted', 'test_k389_hold_once']
# Fault harnesses run as their own programs; each prints its own PASS line.
HARNESSES = []   # run as their own make lines (test-fault-units): tests/test_startup_signal.py (K291)


def main(argv):
    d = Path(argv[0]) if argv else Path(os.environ.get('FAULT_UNITS_DIR', ROOT / 'tests/faults/units'))
    raft = d / 'test_raft'
    if not raft.is_file():
        print(f'K416 fault units: missing {raft}; run make test-fault-units'); return 1
    bad = []
    r = subprocess.run([str(raft), *REQUIRED_CASES], capture_output=True, text=True, timeout=600, cwd=ROOT)
    out = r.stdout + r.stderr
    print(out.strip()[-2000:])
    if r.returncode != 0 or 'no case matches' in out or 'FAIL' in out:
        bad.append('test_raft: required fault cases did not all run and pass (rc %d)' % r.returncode)
    for h in HARNESSES:
        p = subprocess.run([sys.executable, str(ROOT / h)], capture_output=True, text=True, timeout=1200, cwd=ROOT)
        print((p.stdout + p.stderr).strip()[-800:])
        if p.returncode != 0:
            bad.append(f'{h}: rc {p.returncode}')
    if bad:
        print('K416 fault units: FAIL: ' + '; '.join(bad)); return 1
    print('K416 fault units: PASS (%d cases, %d harnesses)' % (len(REQUIRED_CASES), len(HARNESSES)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
