#!/usr/bin/env python3
"""p3_judge.py on made-up logs. usage: /usr/bin/python3 scripts/evidence/gate101/test_p3_judge.py"""
from p3_judge import K106, K106_CMD, entries, judge, named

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

P = 'K106 accept starved: '
STATE = P + ("end state: all_starved: EIO ['fsync@33.0s after 33.0s'] of 1; members refusing 3/3 from 0 to 61.0 s; "
             "read-back: fsync()ed 8/8 right, failed files old 0 new 1 other []")


def call(returned, end='none', whole='yes', errno=5, put=45057):
    words = {'giving-up': 'attempt 4 failed: network error (efs_rc=-6) \u2014 giving up',
             'failing-fast': 'only 1/3 peers live, cannot reach EC quorum \u2014 failing fast'}
    line = f' [put_fragments ino={put} chunk=0: {words[end]}]' if end in words else ''
    return (f'{P}failed call: fsync errno={errno} ino=45057 returned {returned} s after the first refused connection, '
            f'refused-whole {whole}, end={end}{line}')


def red(*calls, state=STATE, more=''):
    lost = [(0.1, 'fsync', 33.0, 5)] * len(calls)
    return '\n'.join([state, *calls, 'Traceback (most recent call last):', f'  File "/x/{K106_CMD}", line 1, in <module>',
                      f'AssertionError: write()/fsync()/close() failed: (start s, call, duration s, errno) {lost}', more])


assert named(red(call('33.0')))[0] == 'K538'
assert named(red(call('29.995')))[0] == 'K538'
assert named(red(call('8.7', 'giving-up'), call('33.0')))[0] == 'K541'
assert named(red(call('23.1', 'failing-fast')))[0] == 'K541'
opened = call('21.3').replace('call: fsync', 'call: open')
assert named(red(call('33.0'), more=''))[0] == 'K538'
with_open = red(call('33.0')).replace(call('33.0'), opened + '\n' + call('33.0'))     # open() is not in the asserted list
assert named(with_open)[0] == 'K538'                                                   # a tolerated open() beside it
def cut(ino=45057, durable=1, mark=2, degraded=True):
    lines = [f'node-dial-silent: node={mark} marked down, other dials ended=0 waits ended=0',
             f'put_fragments ino={ino} chunk=0 gen=ab12 nodes=1,2,3: degraded acknowledgement, fragment 1 for node 2 not '
             'acknowledged; published degraded for rebuild on return (why=busy marks=1:D,2:D)' if degraded else 'x',
             f'fsync ino={ino} chunk=0 gen=ab12 nodes=1,2,3 fragments=PMD: {durable} of 3 durable; need 2 (rc=-1)']
    return call('22.6', 'commit-cut') + ' [' + ' || '.join(lines) + ']'


assert named(red(cut()))[0] == 'K541'
# Must stay red.
for text in (red(call('22.6', 'commit-cut')),                             # without the line
             red(cut(ino=40961)),                                         # another file's line
             red(cut(durable=0)),
             red(cut(mark=4)),                                            # no member of the object marked down
             red(cut(degraded=False)),
             red(cut().replace('refused-whole yes', 'refused-whole no')),
             red(cut(), state=STATE.replace('8/8', '7/8'))):
    assert named(text) == (None, []), text
for text in (red(call('8.7')),                                             # early, no give-up line
             red(call('8.7', 'giving-up', put=40961)),                     # the line is another file's
             red(call('29.9')),
             red(call('33.0', whole='no')),
             red(call('7.9', 'giving-up', whole='no')),                    # early, a member not refusing
             red(call('33.0'), state=STATE.replace('3/3', '2/3')),
             red(call('33.0'), state=STATE.replace('other []', "other [('f', 'fsync', 7)]")),  # a failed file holds other bytes
             red(call('33.0'), state=STATE.replace('8/8', '7/8')),
             red(call('33.0'), state=STATE.replace('8/8', '0/0')),
             red(call('33.0'), state=''),
             red(call('33.0', errno=28)),
             red(),
             red(call('33.0'), more='WARNING: ThreadSanitizer: data race'),
             red(call('33.0'), more='Traceback (most recent call last):')):
    assert named(text) == (None, []), text


def k106(why='test rc=1', cmd=K106_CMD, name=K106, text=red(call('33.0'))):
    out = '\n'.join(['PASS a (1s)', f'FAIL {name}: {why} (9s)', 'PASS b (0s)',
                     'VERDICT: FAIL (3 run, 1 failed, 2s; logs in /l; scratch in /s)'])
    seen = []
    bad, passed, _, kinds, _ = judge(out, ['a', name, 'b'], 3, {name: cmd}, lambda p: seen.append(p) or text)
    return bad, passed, kinds, seen


assert k106() == ([], 2, ['K538'], [f'/l/{K106}.out'])                       # named, and not among the passed
assert k106(why='1 AddressSanitizer reports, test rc=1')[0]
assert k106(cmd='tests/test_other.py')[0]
assert k106(name='other_entry')[0]                                          # the same lines from another test
lists = "default_list_%s() {\ncat <<'LEOF'\n%s|x\nLEOF\n}\n"
assert entries(lists % ('asan', 'other') + lists % ('tsan', 'mine')) == {'mine': 'x'}     # by name, not by place
assert entries(lists % ('asan', 'other') + lists % ('tsan', 'mine'), 'asan') == {'other': 'x'}
print('p3 judge: PASS')
