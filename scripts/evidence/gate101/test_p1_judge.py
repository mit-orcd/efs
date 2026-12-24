#!/usr/bin/env python3
"""p1_judge.py on made-up summaries in make_test_summary.sh's format. usage: /usr/bin/python3 scripts/evidence/gate101/test_p1_judge.py"""
from p1_judge import judge

CMDS = '\n'.join(['./tests/test_raft', 'python3 tests/test_k190_unmount_hold.py', 'python3 tests/test_k062_shrink_regrow.py',
                  'EFS_X=1 python3 tests/a.py \\', '  --long', ''])
NR = 'NOTRUN\t%d\tpython3 x\tK190 unmount hold: NOTRUN (no background REPORT took the files)'


def summary(*rows, status='INCOMPLETE'):
    return '\n'.join([f'TOTAL 4 FAIL 0 NOTRUN {len(rows)} STATUS {status} (9s) BUILD 1s', *rows, ''])


def run(text, results=(), cmds=CMDS, log=''):
    tries = iter(results)
    return judge(text, cmds, lambda n: next(tries), lambda path: log)


HELD, OK, AGAIN = summary(NR % 1), (0, 'PASS'), (0, 'NOTRUN (no hold)')
lines, rc, n = run(summary(status='PASS'))                  # the summary's exit 0
assert (rc, n) == (0, ''), lines
lines, rc, n = run(HELD, [AGAIN, OK])                       # its exit 3 with only K234, reached on try 3: nothing to cover
assert (rc, n) == (0, '') and 'COUNT K234 PASS (try 3' in '\n'.join(lines) and not any('p1-notrun' in x for x in lines), lines
lines, rc, n = run(summary(NR % 3))                         # its exit 3 with another command: one to cover, printed whole
assert (rc, n) == (0, '1 NOTRUN to be covered') and 'COUNT p1-notrun: EFS_X=1 python3 tests/a.py --long' in lines, lines
lines, rc, n = run(summary(NR % 1, NR % 3), [OK])
assert (rc, n) == (0, '1 NOTRUN to be covered') and sum('p1-notrun' in x for x in lines) == 1, lines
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
# K388's known red: its command and its lines only
def red(cmd='python3 tests/test_k211_turn_content.py'):
    return summary('0\t1\t%s\tAssertionError\ttmp/fail-0.log' % cmd, status='FAIL')


def log(*entries, shape='past'):
    return '$ python3 tests/test_k211_turn_content.py\n# exit 1\nTraceback (most recent call last):\n  ...\nAssertionError: %r\n' % ((shape, 'bad file', repr(list(entries))),)


KNOWN = log("f1: A's bytes at 4198400 differ", 'f1: 58896 bytes of B for 65536, 0 unknown')
lines, rc, n = run(red(), log=KNOWN)
assert (rc, n) == (0, '3 passed, 1 known red K388, 0 NOTRUN to be covered'), (n, lines)   # never among the passes
assert any(x.startswith('COUNT p1-known-red: K388') for x in lines) and 'COUNT p1-result: ' + n in lines, lines
for other in (log('a writer had not returned after 130 s on f1'), log('f1: 65536 bytes of B for 65536, 4 unknown'),
              log('f1: 69632 bytes of B for 65536, 0 unknown'), log("f1: A's bytes at 1 differ", shape='below'), log(),
              KNOWN + 'Traceback (most recent call last):\nOSError: x\n', KNOWN.replace('# exit 1\n', '# exit 1\nanother line\n'),
              KNOWN.replace('  ...\n', '  ...\nanother line\n'), ''):
    assert run(red(), log=other)[1] == 1, other
assert run(red('python3 tests/test_other.py'), log=KNOWN)[1] == 1          # another command with those lines
lines, rc, n = run(summary(status='PASS'), log=KNOWN)                       # k211 green: nothing named
assert rc == 0 and not any('known-red' in x for x in lines)
# K535's known red: race 20 alone, with its one outcome (the log's lines from da5cbf70750a, p1/034544)
RACE = 'python3 tests/test_k432_k425_mounted.py race 20'


def race(cmd=RACE):
    return summary('0\t1\t%s\tAssertionError\ttmp/fail-0.log' % cmd, status='FAIL')


FAIL535 = 'FAIL round 1: want one mounted and one refused: alive [], dead rc [0, 1]'
SAID = 'refusal b (rc 1): 2026-12-24T09:02:47.666Z efs-fuse: cannot establish safe-stop control channel'
TAIL = 's: session revoked at unmount: epoch=1 touched=0 rc=0 cleaned=0 probe_failed=0'
RACELOG = '\n'.join(['$ ' + RACE, '# exit 1', FAIL535,
                     'refusal a (rc 0): no line that says why', SAID, 'a: ' + TAIL, '', 'b: ' + TAIL, '',
                     'Traceback (most recent call last):', '  File "/s/tests/test_k432_k425_mounted.py", line 261, in <module>',
                     '    sys.exit(main(sys.argv[1:]))', '  File "/s/tests/test_k432_k425_mounted.py", line 212, in cell_race',
                     '    assert up(p, mnt)', 'AssertionError', 'kept store /data1/efs/runs/x/c-y', ''])
lines, rc, n = run(race(), log=RACELOG)
assert (rc, n) == (0, '3 passed, 1 known red K535, 0 NOTRUN to be covered'), (n, lines)
assert 'COUNT p1-known-red: K535 ' + RACE in lines and 'COUNT p1-result: ' + n in lines, lines
assert run(summary(status='PASS'), log=RACELOG)[1:] == (0, '')   # race 20 green: a pass, nothing named
both = summary('0\t1\t%s\tx\ttmp/a.log' % RACE, '3\t1\tpython3 tests/test_k211_turn_content.py\tx\ttmp/b.log', status='FAIL')
got = judge(both, CMDS, lambda n: (0, ''), lambda path: RACELOG if path == 'tmp/a.log' else KNOWN)
assert got[1:] == (0, '2 passed, 1 known red K388, 1 known red K535, 0 NOTRUN to be covered'), got
assert run(race(), log=RACELOG.replace('2026-12-24T09:02:47.666Z ', ''))[1] == 0   # EFS_LOG_TS=0: no stamp
swapped = RACELOG.replace('[0, 1]', '[1, 0]').replace('refusal a (rc 0)', 'refusal b (rc 0)').replace(SAID, SAID.replace(' b ', ' a '))
assert run(race(), log=swapped)[1] == 0, swapped   # a is the refused one
for other in (RACELOG.replace(SAID + '\n', ''),                                     # the refused start's line is missing
              RACELOG.replace(SAID, 'refusal b (rc 1): efs-fuse: another efs-fuse is starting'),
              RACELOG.replace(SAID, SAID.replace(' b ', ' a ')),                     # said by the start with rc 0
              RACELOG.replace(SAID + '\n', '').replace('b: ' + TAIL, 'b: ' + SAID.split(': ', 1)[1])):   # only in a tail
    assert run(race(), log=other)[1] == 1, other
assert run(race('python3 tests/test_k432_k425_mounted.py race 5'), log=RACELOG)[1] == 1   # another command
assert run(race('python3 tests/test_k432_k425_mounted.py k425 20'), log=RACELOG)[1] == 1
for other in (RACELOG.replace(FAIL535, FAIL535 + '\nFAIL content: bytes differ'),        # a content failure beside it
              RACELOG.replace(FAIL535, FAIL535 + '\n' + FAIL535.replace('1:', '2:')),    # a second failure line
              RACELOG + 'FAIL round 3: the refused start did not say why:\n',
              RACELOG.replace('alive [], dead rc [0, 1]', 'alive [7], dead rc [1]'),
              RACELOG.replace('[0, 1]', '[-11, 1]'),
              RACELOG.replace('    assert up(p, mnt)\n', '    assert up(p, mnt), out(p)\n'),   # the first start failed
              RACELOG.replace('AssertionError\n', 'OSError: x\n'),
              RACELOG + 'Traceback (most recent call last):\nOSError: x\n',
              RACELOG.replace('b: ' + TAIL, 'b: ERROR: AddressSanitizer: heap-use-after-free'),
              RACELOG.replace('kept store', 'another line\nkept store'),
              RACELOG.split('Traceback')[0], ''):
    assert run(race(), log=other)[1] == 1, other
# K122's bound alone on an fcstor host is a reading
def k122log(over='1.61', bound='1.00', content='PASS', tail=True, errors='EIO=0 other_errors=0'):
    rows = ['$ x', '# exit 1', 'writers=4 mode=whole %s longest=%ss' % (errors, over),
            'longest call %ss, bound %ss (tag+pwrite+fsync or close timing only): FAIL' % (over, bound)]
    if tail:
        rows += ['final content check: %s (tags [(1, 250)], 131072 bytes)' % content, 'replicas identical: PASS']
    return '\n'.join(rows) + '\n'


def k122run(log, host):
    text = summary('0\t1\tpython3 tests/test_k122_same_chunk.py\tkept\ttmp/fail-0.log', status='FAIL')
    return judge(text, CMDS, lambda n: (0, ''), lambda path: log, host)


lines, rc, n = k122run(k122log(), 'fcstor004')
assert (rc, n) == (0, '3 passed, 1 K122 reading, 0 NOTRUN to be covered'), (n, lines)
assert any('k122 reading on fcstor004: longest call 1.61 s, bound 1.00 s, not judged here, K213' in x for x in lines), lines
assert k122run(k122log(content='FAIL'), 'fcstor004')[1] == 1
assert k122run(k122log(), 'node9901')[1] == 1
assert k122run(k122log(tail=False), 'fcstor004')[1] == 1                    # cut short
assert k122run(k122log(errors='EIO=1 other_errors=0'), 'fcstor004')[1] == 1
assert k122run(k122log(over='9.10', bound='8.00'), 'fcstor004')[1] == 1     # another bound
assert k122run(k122log() + 'close writer=1 mount=m seconds=1.0 failed: OSError\n', 'fcstor004')[1] == 1
print('p1 judge: PASS')
