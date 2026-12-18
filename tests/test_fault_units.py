#!/usr/bin/env python3
"""K416: the fault-build units and harnesses (make test-fault-units, run by test-long and so test-all).

The required cases are the test_* functions that cc -E produces with EFS_FAULTS defined and not without it, so every
#if form (#if, #ifdef, #if defined, #else, #elif, #ifndef) is decided by the compiler. Each case runs alone
(test_raft NAME) and must exit 0 with a stdout line "test_raft: OK". Harnesses are listed in HARNESSES. The target needs
EFS_STORE_ROOT (the run's store directory, no fallback). Usage: test_fault_units.py [DIR] | --self-test; DIR holds the
fault test_raft (default $FAULT_UNITS_DIR or tests/faults/units); K416_CC and K416_INCLUDES give the compiler and the
include flags as the Makefile passes them."""
import os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = ['tests/test_startup_signal.py']   # K291: fault daemons, no FUSE


DEFS_RE = re.compile(r'\bvoid\s+(test_\w+)\s*\(void\)')


def preprocessed(src, cpp, fault):
    """The compiler's own view of test_raft.c: `cc -E` with the build's include flags, EFS_FAULTS defined (fault) or
    left undefined (plain, as the Makefile builds it without EFS_FAULTS). Every #if form is decided by cc."""
    cmd = cpp + (['-DEFS_FAULTS=1'] if fault else []) + ['-E', '-P', str(src)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError('cc -E failed: ' + r.stderr[-400:])
    return r.stdout


def fault_cases(src_path, cpp=None):
    """test_* functions in the fault preprocessing and absent from the plain one: the cases that need EFS_FAULTS."""
    cpp = cpp or cpp_flags()
    fault = set(DEFS_RE.findall(preprocessed(src_path, cpp, True)))
    plain = set(DEFS_RE.findall(preprocessed(src_path, cpp, False)))
    return sorted(fault - plain)


def cpp_flags():
    cc = os.environ.get('K416_CC', 'gcc').split()
    inc = os.environ.get('K416_INCLUDES', '-Iinclude -Isrc/common -Ideps/blake3').split()
    return cc + inc


def self_test():
    """Lane 3's two forms plus the plain/ifdef/defined samples; each must classify as the compiler does."""
    src = """#if !EFS_FAULTS
void test_p(void)
#else
void test_f1(void)
#endif
#if FOO
void test_q(void)
#elif EFS_FAULTS
void test_f2(void)
#endif
#if EFS_FAULTS
void test_a(void)
#endif
#ifdef EFS_FAULTS
void test_c(void)
#endif
#if defined(EFS_FAULTS)
void test_d(void)
#endif
#ifndef EFS_FAULTS
void test_n(void)
#endif
void test_g(void)
{
}
"""
    with tempfile.TemporaryDirectory(prefix='k416-selftest-') as d:
        f = Path(d) / 'sample.c'
        f.write_text(src)
        got = fault_cases(f)
    want = ['test_a', 'test_c', 'test_d', 'test_f1', 'test_f2']
    assert got == want, 'self-test: got %s, want %s' % (got, want)
    return got


def main(argv):
    if argv == ['--self-test']:
        print('K416 fault units self-test PASS: %s' % self_test()); return 0
    self_test()
    if not os.environ.get('EFS_STORE_ROOT'):
        print('K416 fault units: FAIL: EFS_STORE_ROOT is not set (the run store directory; no fallback)'); return 1
    d = Path(argv[0]) if argv else Path(os.environ.get('FAULT_UNITS_DIR', ROOT / 'tests/faults/units'))
    raft = d / 'test_raft'
    if not raft.is_file():
        print(f'K416 fault units: FAIL: missing {raft}; run make test-fault-units'); return 1
    cases = fault_cases(ROOT / 'tests/test_raft.c')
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
