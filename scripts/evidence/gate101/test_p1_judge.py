#!/usr/bin/env python3
"""p1_judge.py on made-up summaries in make_test_summary.sh's format. usage: /usr/bin/python3 scripts/evidence/gate101/test_p1_judge.py"""
from p1_judge import judge

CMDS = '\n'.join(['./tests/test_raft', 'python3 tests/test_k190_unmount_hold.py', 'python3 tests/test_k062_shrink_regrow.py',
                  'EFS_X=1 python3 tests/a.py \\', '  --long', ''])
NR = 'NOTRUN\t%d\tpython3 x\tK190 unmount hold: NOTRUN (no background REPORT took the files)'


def summary(*rows, status='INCOMPLETE'):
    return '\n'.join([f'TOTAL 4 FAIL 0 NOTRUN {len(rows)} STATUS {status} (9s) BUILD 1s', *rows, ''])


def run(text, results=(), cmds=CMDS):
    tries = iter(results)
    return judge(text, cmds, lambda n: next(tries))


HELD, OK, AGAIN = summary(NR % 1), (0, 'PASS'), (0, 'NOTRUN (no hold)')
lines, rc, n = run(summary(status='PASS'))                  # the summary's exit 0
assert (rc, n) == (0, 0), lines
lines, rc, n = run(HELD, [AGAIN, OK])                       # its exit 3 with only K234, reached on try 3: nothing to cover
assert (rc, n) == (0, 0) and 'COUNT K234 PASS (try 3' in '\n'.join(lines) and not any('p1-notrun' in x for x in lines), lines
lines, rc, n = run(summary(NR % 3))                         # its exit 3 with another command: one to cover, printed whole
assert (rc, n) == (0, 1) and 'COUNT p1-notrun: EFS_X=1 python3 tests/a.py --long' in lines, lines
lines, rc, n = run(summary(NR % 1, NR % 3), [OK])
assert (rc, n) == (0, 1) and sum('p1-notrun' in x for x in lines) == 1, lines
assert run(summary('1\t1\tpython3 tests/test_k190_unmount_hold.py\tboom\ttmp/fail-1.log', status='FAIL'))[1] == 1   # exit 1
assert run(summary(status='FAIL') + 'PREFLIGHT_ERROR store-scratch.log\n')[1] == 1                                   # probe error
assert run(HELD, [AGAIN] * 9)[1] == 1                       # ten tries, never reached
assert run(HELD, [(1, 'boom')])[1] == 1                     # a rerun that fails
assert run(summary(status='PASS'), cmds='./tests/test_raft\npython3 tests/test_k062_shrink_regrow.py\n')[1] == 1   # K234 missing
assert run(summary(NR % 2))[1] == 1                         # K62 NOTRUN
limit, budget = NR % 3 + '\thost limit', 'OVERBUDGET\t0\t9.0\t5\t./tests/test_raft'
assert run(summary(limit, budget))[1] == 1 and run(summary(NR % 3, budget))[1] == 0
assert run('TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL (build or command enumeration failed)\n')[1] == 1
assert run('', cmds='')[1] == 1                             # no summary.txt
print('p1 judge: PASS')
