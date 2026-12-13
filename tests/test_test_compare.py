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
assert compare(ok, '')[0] == 2
# the seeded file parses and names tests that exist
root = Path(__file__).resolve().parents[1]
for test, why in T.known_rows(root / 'tests/known_env_failures.tsv', 'xefs2'):
    assert (root / 'tests' / f'{test}.py').exists() and why, test
assert len(T.known_rows(root / 'tests/known_env_failures.tsv', 'xefs2')) == 5
print('test_compare: every kind, expected FAIL lines, difference, known and missing PASS')
