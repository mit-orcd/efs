#!/usr/bin/env python3
"""p3_judge.py on made-up logs. usage: /usr/bin/python3 scripts/evidence/gate101/test_p3_judge.py"""
from p3_judge import judge

NAMES = ['a', 'tsan_tsd_destructor', 'b']
NOTRUN = 'NOTRUN: this toolchain does not show the case (no report without the suppression, rc=0)'


def log(mid, last='PASS b (0s)', failed=1):
    return '\n'.join(['built tsan tree', 'PASS a (1s)', *mid, last, f'VERDICT: FAIL (3 run, {failed} failed, 2s; x)'])


def bad(text):
    return judge(text, NAMES, 3)[0]


ok = ['FAIL tsan_tsd_destructor: test rc=3, entry reported NOTRUN (0s)', NOTRUN]
assert not bad(log(ok))                                                                 # that entry alone: passes
assert bad(log(['FAIL tsan_tsd_destructor: 1 ThreadSanitizer reports, test rc=66 (0s)']))  # a real FAIL
assert bad(log(ok, 'FAIL b: test rc=3, entry reported NOTRUN (0s)\n' + NOTRUN, 2))         # another entry NOTRUN
assert bad(log(ok, ''))                                                                  # a missing entry
assert bad(log(ok).split('VERDICT')[0])                                                  # cut off
print('p3 judge: PASS')
