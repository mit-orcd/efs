#!/usr/bin/env python3
"""K416: the fault-build units and harnesses (make test-fault-units, run by test-long and so test-all).

The required cases are derived from source: every `test_*` function defined inside an `#if EFS_FAULTS` block of
tests/test_raft.c. Each one runs alone (test_raft NAME) and must exit 0 and end with "test_raft: OK". A case that
is not registered in the build fails ("no case matches"); a failing case fails. Harnesses are listed in HARNESSES.
Usage: test_fault_units.py [DIR]  (DIR holds the fault test_raft; default $FAULT_UNITS_DIR or tests/faults/units)."""
import os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = ['tests/test_startup_signal.py']   # K291: fault daemons, no FUSE


def fault_cases(src):
    """Names of test_* functions defined inside #if EFS_FAULTS blocks (nesting tracked)."""
    names, depth, fault = [], [], 0  # stack of booleans: is this #if a fault block
    for line in src.splitlines():
        t = line.strip()
        if t.startswith(('#if', '#ifdef', '#ifndef')):
            is_fault = bool(re.match(r'#if\s+EFS_FAULTS\b', t))
            depth.append(is_fault)
            fault += is_fault
        elif t.startswith('#endif') and depth:
            fault -= depth.pop()
        elif fault:
            m = re.match(r'(?:static\s+)?void\s+(test_\w+)\s*\(void\)', t)
            if m:
                names.append(m.group(1))
    return sorted(set(names))


def main(argv):
    d = Path(argv[0]) if argv else Path(os.environ.get('FAULT_UNITS_DIR', ROOT / 'tests/faults/units'))
    raft = d / 'test_raft'
    if not raft.is_file():
        print(f'K416 fault units: FAIL: missing {raft}; run make test-fault-units'); return 1
    cases = fault_cases((ROOT / 'tests/test_raft.c').read_text())
    if not cases:
        print('K416 fault units: FAIL: no #if EFS_FAULTS cases found in tests/test_raft.c'); return 1
    bad, ran = [], 0
    for c in cases:
        r = subprocess.run([str(raft), c], capture_output=True, text=True, timeout=600, cwd=ROOT)
        out = r.stdout + r.stderr
        if r.returncode != 0 or 'test_raft: OK' not in r.stdout.splitlines() or 'no case matches' in out:
            bad.append(f'{c} (rc {r.returncode}: {out.strip()[-160:]})')
            print(out[-600:])
        else:
            ran += 1
    hran = 0
    for h in HARNESSES:
        p = subprocess.run([sys.executable, str(ROOT / h)], capture_output=True, text=True, timeout=1200, cwd=ROOT)
        print((p.stdout + p.stderr).strip()[-600:])
        if p.returncode != 0:
            bad.append(f'{h}: rc {p.returncode}')
        else:
            hran += 1
    if bad:
        print(f'K416 fault units: FAIL: {ran} of {len(cases)} derived cases ran and reported OK; {hran} of {len(HARNESSES)} harnesses ran and passed; failed: ' + '; '.join(bad))
        return 1
    print(f'K416 fault units: PASS: {ran} of {len(cases)} derived cases ran and reported OK; {hran} of {len(HARNESSES)} harnesses ran and passed')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
