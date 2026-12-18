#!/usr/bin/env python3
"""K416: the fault-build units and harnesses (make test-fault-units, run by test-long and so test-all).

The required cases are the test_* functions that cc -E produces with EFS_FAULTS defined and not without it, so every
#if form (#if, #ifdef, #if defined, #else, #elif, #ifndef) is decided by the compiler. Each case runs alone
(test_raft NAME) and must exit 0 with a stdout line "test_raft: OK". Harnesses are listed in HARNESSES. The target needs
EFS_STORE_ROOT (the run's store directory, no fallback). Usage: test_fault_units.py [DIR] | --self-test; DIR holds the
fault test_raft (default $FAULT_UNITS_DIR or tests/faults/units). K416_CC and K416_CPPFLAGS (environment, set by the
Makefile) give the compiler and the build's flags."""
import argparse, os, re, shlex, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = ['tests/test_startup_signal.py']   # K291: fault daemons, no FUSE


DEFS_RE = re.compile(r'\bvoid\s+(test_\w+)\s*\(void\)')


class Fail(Exception):
    """A setup or preprocessing failure: reported as one FAIL line naming the command."""


def preprocessed(src, cpp, fault):
    """The compiler's own view of test_raft.c: `cc -E` with the build's include flags, EFS_FAULTS defined (fault) or
    left undefined (plain, as the Makefile builds it without EFS_FAULTS). Every #if form is decided by cc."""
    cmd = cpp + (['-DEFS_FAULTS=1'] if fault else []) + ['-E', '-P', str(src)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=ROOT)
    except OSError as e:
        raise Fail('cannot run %s: %s' % (' '.join(cmd[:1]), e))
    if r.returncode != 0:
        raise Fail('preprocessing failed (rc %d): %s -E ... : %s' % (r.returncode, cpp[0], r.stderr.strip()[-300:]))
    return r.stdout


def fault_cases(src_path, cpp):
    """test_* functions in the fault preprocessing and absent from the plain one: the cases that need EFS_FAULTS."""
    fault = set(DEFS_RE.findall(preprocessed(src_path, cpp, True)))
    plain = set(DEFS_RE.findall(preprocessed(src_path, cpp, False)))
    return sorted(fault - plain)


def self_test(cpp):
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
        got = fault_cases(f, cpp)
    want = ['test_a', 'test_c', 'test_d', 'test_f1', 'test_f2']
    assert got == want, 'self-test: got %s, want %s' % (got, want)
    return got


def main(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('dir', nargs='?', help='directory of the fault test_raft (default $FAULT_UNITS_DIR or tests/faults/units)')
    p.add_argument('--self-test', action='store_true', help='check the classification on the samples and exit')
    a = p.parse_args(argv)
    cc, flags = os.environ.get('K416_CC', ''), os.environ.get('K416_CPPFLAGS')
    if not cc.strip() or not (flags or '').strip():
        print('K416 fault units: FAIL: K416_CC and K416_CPPFLAGS must be set in the environment (make test-fault-units sets them)')
        return 1
    cpp = [cc] + shlex.split(flags)
    try:
        if a.self_test:
            print('K416 fault units self-test PASS: %s' % self_test(cpp)); return 0
        self_test(cpp)
    except Fail as e:
        print('K416 fault units: FAIL: ' + str(e)); return 1
    except AssertionError as e:
        print('K416 fault units: FAIL: ' + str(e)); return 1
    if not os.environ.get('EFS_STORE_ROOT'):
        print('K416 fault units: FAIL: EFS_STORE_ROOT is not set (the run store directory; no fallback)'); return 1
    d = Path(a.dir) if a.dir else Path(os.environ.get('FAULT_UNITS_DIR', ROOT / 'tests/faults/units'))
    raft = d / 'test_raft'
    if not raft.is_file():
        print(f'K416 fault units: FAIL: missing {raft}; run make test-fault-units'); return 1
    try:
        cases = fault_cases(ROOT / 'tests/test_raft.c', cpp)
    except Fail as e:
        print('K416 fault units: FAIL: ' + str(e)); return 1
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
