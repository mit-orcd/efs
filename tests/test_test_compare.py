#!/usr/bin/env python3
"""scripts/test_compare.py: one fixture test of each kind, and the arm difference."""
import contextlib, io, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import test_compare as T

LOG = """\
gcc -O3 -o tests/test_build tests/test_build.c
make: [Makefile:1: tests/test_build] Error 1 (ignored)
python3 tests/test_good.py
K1 mutant read killed: A FAIL: wanted
expected_rc=1 actual_rc=1: FAIL wanted
watchdog FAIL as expected; injected timeout 15s
Killed mutants: 3
efs: RDMA send type=42 FAILED (segmented send failed)
good: PASS
python3 tests/test_exit.py
checking PASS
make[1]: [Makefile:319: test-report-pressure] Error 2 (ignored)
python3 tests/test_star.py
PASS
make: *** [Makefile:5: test] Error 1
./tests/test_abort
test_abort: x.c:1: Assertion `0' failed.
make: [Makefile:1201: test] Aborted (core dumped) (ignored)
python3 tests/test_segv.py
started ok
Segmentation fault (core dumped)
./tests/test_killed
ok so far
bash: line 1:  4242 Killed                  ./tests/test_killed
python3 tests/test_timeout.py
PASS
make: [Makefile:9: test] Error 124 (ignored)
python3 tests/test_expired.py
subprocess.TimeoutExpired: Command 'x' timed out after 5 seconds
K2_MODE=1 ./tests/test_fail
K2: FAIL, wrong bytes
python3 tests/test_silent.py
starting
set -e; t=$(mktemp "x.XXXXXX"); \\
\tcc -o "$t" x.c && "$t"
x: PASS
python3 tests/test_notrun.py
NOTRUN: no device
"""

WANT = {
    ('compile test_build', 'EXIT'),
    ('python3 tests/test_exit.py', 'EXIT'),
    ('python3 tests/test_star.py', 'EXIT'),
    ('./tests/test_abort', 'ABORT'),
    ('python3 tests/test_segv.py', 'SIGNAL'),
    ('./tests/test_killed', 'SIGNAL'),
    ('python3 tests/test_timeout.py', 'TIMEOUT'),
    ('python3 tests/test_expired.py', 'TIMEOUT'),
    ('K2_MODE=1 ./tests/test_fail', 'FAIL'),
    ('python3 tests/test_silent.py', 'NORESULT'),
    ('python3 tests/test_notrun.py', 'NOTRUN'),
}

started, bad = T.parse(LOG)
assert set(bad) == WANT, (sorted(set(bad) - WANT), sorted(WANT - set(bad)))
assert len(started) == 12, started


def compare(base, head, *extra):
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'b').write_text(base)
        Path(d, 'h').write_text(head)
        Path(d, 'k').write_text('# c\nxefs*\ttest_abort\tno such runtime\n')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = T.main([f'{d}/b', f'{d}/h', '--known', f'{d}/k', *extra])
        return rc, out.getvalue()


assert compare(LOG, LOG)[0] == 0
ok = 'python3 tests/test_a.py\nPASS\n./tests/test_abort\nPASS\n'
red = ok.replace('./tests/test_abort\nPASS\n', './tests/test_abort\nAborted (core dumped)\n')
rc, out = compare(ok, red)
assert rc == 1 and '+ ABORT    ./tests/test_abort' in out, out
rc, out = compare(ok, red, '--host', 'xefs2')  # known: shown, not counted
assert rc == 0 and 'KNOWN: no such runtime' in out and '(KNOWN)' in out, out
rc, out = compare(ok, 'python3 tests/test_a.py\nPASS\n')  # a cut log
assert rc == 1 and '+ MISSING  ./tests/test_abort' in out, out
assert compare(ok, '')[0] == 2 and compare('', ok)[0] == 2
assert compare(ok, 'python3 tests/test_a.py\nPASS\n', '--host', 'xefs2')[0] == 0  # gap explained by a known test
more = ok + 'python3 tests/test_b.py\nPASS\n'
for pair in ((ok, more), (more, 'python3 tests/test_a.py\nPASS\n')):  # counts differ, not explained
    rc, out = compare(*pair, '--host', 'xefs2')
    assert rc == 1 and 'test count: base' in out, out
rc, out = compare(ok, more)
assert '+ ADDED    python3 tests/test_b.py' in out and '2 test commands' in out and '3 test commands' in out, out
# make_test_summary.sh's summary.txt: the gate runner's format
SUMMARY = ('TOTAL 9 FAIL 4 NOTRUN 1 STATUS FAIL (1s) OVERBUDGET 1 BUILD 1s\n'
           '1\t1\tpython3 tests/test_exit.py\tAssertionError: a\ttab\ttmp/fail-1.log\n'
           '2\t124\tpython3 tests/test_timeout.py\tTIMEOUT after 900s\ttmp/fail-2.log\n'
           '3\t-6\t./tests/test_abort\tAssertion failed\ttmp/fail-3.log\n'
           '4\t139\t./tests/test_segv\t\ttmp/fail-4.log\n'
           'NOTRUN\t5\tpython3 tests/test_notrun.py\tNOTRUN: no device\thost limit\n'
           'OVERBUDGET\t1\t2.0\t1\tpython3 tests/test_exit.py\n')
started, bad = T.parse(SUMMARY)
assert set(bad) == {('python3 tests/test_exit.py', 'EXIT'), ('python3 tests/test_timeout.py', 'TIMEOUT'),
                    ('./tests/test_abort', 'ABORT'), ('./tests/test_segv', 'SIGNAL'),
                    ('python3 tests/test_notrun.py', 'NOTRUN')}, sorted(bad)
assert len(started) == 9
assert compare(SUMMARY, SUMMARY)[0] == 0
passed = 'TOTAL 9 FAIL 0 NOTRUN 0 STATUS PASS (1s)\n'
rc, out = compare(passed, SUMMARY)
assert rc == 1 and '+ ABORT    ./tests/test_abort' in out, out
assert compare(passed, passed.replace('TOTAL 9', 'TOTAL 10'))[0] == 1
rc, out = compare(passed, passed.replace('TOTAL 9', 'TOTAL 8'))
assert rc == 1 and 'MISSING' in out, out
# no test found, or a cut summary, is an error, never an empty list
for text in ('', 'gate started\n', 'TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL (build failed)\n',
             SUMMARY[:SUMMARY.index('3\t-6')]):
    rc, out = compare(text, text)
    assert rc == 2 and 'did not pass' not in out, (text, out)
# the seeded file parses and names tests that exist
root = Path(__file__).resolve().parents[1]
for test, why in T.known_rows(root / 'tests/known_env_failures.tsv', 'xefs2'):
    assert (root / 'tests' / f'{test}.py').exists() and why, test
assert len(T.known_rows(root / 'tests/known_env_failures.tsv', 'xefs2')) == 5
print('test_compare: every kind, expected FAIL lines, difference, known, missing and summary.txt PASS')
