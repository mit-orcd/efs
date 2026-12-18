#!/usr/bin/env python3
"""K416: the fault-build units and harnesses (make test-fault-units, run by test-long and so test-all).

The required cases are derived from source: every `test_*` function defined inside an `#if EFS_FAULTS` block of
tests/test_raft.c. Each one runs alone (test_raft NAME) and must exit 0 and end with "test_raft: OK". A case that
is not registered in the build fails ("no case matches"); a failing case fails. Harnesses are listed in HARNESSES.
Needs EFS_STORE_ROOT (the run's store directory). Usage: test_fault_units.py [DIR] | --self-test  (DIR holds the fault test_raft; default $FAULT_UNITS_DIR or tests/faults/units)."""
import os, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = ['tests/test_startup_signal.py']   # K291: fault daemons, no FUSE


FAULT_IF = re.compile(r'#\s*(?:if\s+EFS_FAULTS\b|ifdef\s+EFS_FAULTS\b|if\s+defined\s*\(?\s*EFS_FAULTS\s*\)?(?:\s|$))')


def fault_cases(src):
    """Names of test_* functions defined where EFS_FAULTS is on: inside #if/#ifdef EFS_FAULTS or #if defined(EFS_FAULTS)
    blocks, and not in their #else/#elif branches. Nesting is tracked; 'fault' frames are the ones that turn it on."""
    names, stack = [], []   # each frame: 'fault' (this branch needs EFS_FAULTS) or 'plain'
    for line in src.splitlines():
        t = line.strip()
        if t.startswith('#'):
            d = t[1:].strip()
            if d.startswith(('if', 'ifdef', 'ifndef')):
                stack.append('fault' if FAULT_IF.match(t) else 'plain')
            elif d.startswith(('else', 'elif')) and stack:
                stack[-1] = 'plain'   # the other branch: not a fault case
            elif d.startswith('endif') and stack:
                stack.pop()
            continue
        if 'fault' in stack:
            m = re.match(r'(?:static\s+)?void\s+(test_\w+)\s*\(void\)', t)
            if m:
                names.append(m.group(1))
    return sorted(set(names))


def self_test():
    src = """#if EFS_FAULTS
static void test_a(void)
#else
static void test_b(void)
#endif
#ifdef EFS_FAULTS
void test_c(void)
#if defined(EFS_FAULTS)
void test_d(void)
#endif
#elif X
void test_e(void)
#endif
#ifndef EFS_FAULTS
void test_f(void)
#endif
void test_g(void)
"""
    got = fault_cases(src)
    assert got == ['test_a', 'test_c', 'test_d'], got
    return got


def main(argv):
    if argv == ['--self-test']:
        print('K416 fault units self-test: %s' % self_test()); return 0
    if not os.environ.get('EFS_STORE_ROOT'):
        print('K416 fault units: FAIL: EFS_STORE_ROOT is not set (the run store directory; no fallback)'); return 1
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
