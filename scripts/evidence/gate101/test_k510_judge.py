#!/usr/bin/env python3
"""k510_judge.py on lines cut from run r14 (fcstor004, Dec 24) and on changes to them.
usage: /usr/bin/python3 scripts/evidence/gate101/test_k510_judge.py"""
import contextlib
import io
import json
import tempfile
from pathlib import Path

from k510_judge import CLUSTER, main

OUT = 'ITEM K379C PASS | rc 0\nITEM K387C FAIL | rc 1\nITEM LF PASS | rc 0\nCOUNT p10: 3 items, PASS 2, FAIL 1, NOTRUN 0\n'
CALL = {'mount': 11, 'writer': 3, 'op': 'open', 'secs': 8.005354299675673, 'rc': 'EIO', 'wall': 1798146820.6851277}
AT = '2026-12-24T21:13:48.690Z '
STOP = AT + ('inode-rpc: retry-stop type=47 attempts=1 reason=deadline last_status=255 elapsed_ms=1421 '
             'deadline_ms=3970424067 id=-\n')
REPLY = AT + 'reply-eio call=ll_setattr_run ms=8000\n'
POOL = AT + 'efs: conn pool node=2 checkout deadline reached (pool=64 per node; timeout #1)\n'
FULL = 'node-full: node=2 at its connection limit\n'
BUSY = dict(CALL, rc='EBUSY')


def run(out=OUT, ops=(CALL,), counted=None, mount=STOP + REPLY, cell='a writer call failed', full=FULL, seven=False, member=''):
    with tempfile.TemporaryDirectory() as d:
        t = Path(d)
        (t / 'logs').mkdir()
        (t / CLUSTER).mkdir(parents=True)
        (t / 'out').write_text(out)
        (t / 'logs/K387C.log').write_text('K387 gate: FAIL restart: %s\n' % cell)
        (t / 'k387/rt.log').write_text('RL CELL {"writer_calls": 9, "writer_failed_calls": %d}\n'
                                       % (len(ops) if counted is None else counted))
        (t / 'k387/rt/ops-11.json').write_text(json.dumps(list(ops)))
        (t / CLUSTER / 'w11-gate-1.log').write_text(full + mount)
        (t / CLUSTER / 'n3.log').write_text(member)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            rc = main('--cell', t / 'logs/K387C.log', t) if seven else main(t / 'out', t)
        return rc, said.getvalue()


def red(why, **change):
    rc, said = run(**change)
    assert rc == 1 and why in said, (why, change, said)


assert run() == (0, 'judge: K510: mount 11 writer 3 open() EIO after 8.01 s\n'
                    'ALLOWED 2 items passed, 1 known red K510 (K387C), 1 calls\n'), run()
assert run(seven=True)[1].endswith('ALLOWED 1 known red K510 (K387C), 1 calls\n')
# r10: the call is 15.45 s, the step 8.001
assert run(ops=(dict(CALL, secs=15.45, wall=CALL['wall'] - 15.45 + 8.005),))[0] == 0
assert run(ops=(dict(CALL, op='ftruncate'),), mount=(STOP + REPLY).replace('type=47', 'type=63'))[0] == 0
later = lambda text, at: text.replace('21:13:48.690', at)
ends = lambda s: dict(CALL, wall=CALL['wall'] + s)
two = [CALL, ends(2)]
assert run(ops=two, mount=STOP + REPLY + later(STOP + REPLY, '21:13:50.690'))[0] == 0
red('no retry-stop', ops=two)
# (a)
for op in ({'rc': 'ENOSPC'}, {'op': 'fsync'}, {'op': 'write'}, {'secs': 30.0}):
    red('another shape', ops=(dict(CALL, **op),))
# (b)
red('no retry-stop', mount=REPLY)
red('no retry-stop', mount=STOP.replace('type=47', 'type=43') + REPLY)
red('no retry-stop', mount=STOP.replace('reason=deadline', 'reason=attempt-cap') + REPLY)
red('no retry-stop', ops=(ends(1),))                                                    # the lines are older than 0.5 s
red('no reply-eio', mount=STOP)
red('no reply-eio', mount=STOP + REPLY.replace('ll_setattr_run', 'll_open_run'))
red('no reply-eio', ops=(CALL, CALL))                                                   # one pair names one call
# (b) and (c), EBUSY
red('no conn pool', ops=(BUSY,), mount=STOP)
assert run(ops=(BUSY,), mount=POOL + STOP)[0] == 0                                     # r14's second shape
red('no retry-stop', ops=(BUSY,), mount=POOL)
for secs in (7.89, 8.21, 15.45):
    red('outside 7.9 to 8.2', ops=(dict(BUSY, secs=secs, wall=CALL['wall'] + 8.005 - secs),), mount=POOL + STOP)
# (c)
for ms in ('ms=7899', 'ms=8201', 'ms=11409'):
    red('no reply-eio', mount=STOP + REPLY.replace('ms=8000', ms))
# (d)
red('restart was not reached', full='')
red('restart was not reached', full='', seven=True)
red('items not passed', out=OUT.replace('LF PASS', 'LF FAIL'))
red('items not passed', out=OUT.replace('LF PASS', 'LF NOTRUN'))
red('COUNT', out=OUT.split('COUNT')[0])
red('did not fail at', cell='rc=1 (x)')
red('no single RL CELL', ops=(), counted=0)
red('the cell counts', counted=2)
# (e)
five = [ends(2 * i) for i in range(5)]
many = ''.join(later(STOP + REPLY, '21:13:%06.3f' % (48.690 + 2 * i)) for i in range(5))
assert run(ops=five[:4], mount=many)[1].endswith('4 calls\n')
red('more than 4', ops=five, mount=many)
# K395: r12's two fsync()s and its member 3 log
A = dict(CALL, op='fsync', secs=32.134395495057106, wall=1798146587.4814951)
B = dict(CALL, writer=1, op='fsync', secs=31.17769493162632, wall=1798146588.4384813)
said = lambda t, what, more='': '2026-12-24T%sZ accept-starved: %s (connection cap, live_conns=128%s)\n' % (t, what, more)
DOWN = '2026-12-24T21:09:50.119Z shutdown: outcome=orderly rc=0 phase=done\n'
UP = '2026-12-24T21:09:50.285Z efsd x (branch candidate), build=x: node 3 listening on 127.0.0.1:58013\n'
SET, OVER = said('21:09:50.329', 'set'), said('21:10:19.583', 'cleared')
OLD = said('21:09:47.528', 'set') + '2026-12-24T21:09:48.494Z handler: shutdown: closing connection\n'
MEMBER = OLD + DOWN + UP + SET + OVER + said('21:10:20.770', 'set')
assert run(ops=(A, B), member=MEMBER)[1] == (
    'judge: K395: mount 11 writer 3 fsync() EIO after 32.13 s\n'
    'judge: K395: mount 11 writer 1 fsync() EIO after 31.18 s\n'
    'ALLOWED 2 items passed, 1 known red K395 (K387C), 2 calls, K395 window 29.25 s\n'), run(ops=(A, B), member=MEMBER)
assert run(ops=(dict(A, op='close'),), member=MEMBER)[0] == 0
# (1)
for op in ({'op': 'open'}, {'op': 'write'}, {'rc': 'EBUSY'}):
    red('not K395: another shape', ops=(dict(A, **op),), member=MEMBER)
red('not K510: another shape', ops=(dict(A, secs=29.0),), member=MEMBER)
# (2) the new process's own window
for member in (OLD + UP + SET + OVER, OLD + DOWN + SET + OVER, OLD + DOWN + UP + SET, OLD + DOWN + UP + OVER,
               said('21:09:47.528', 'set') + OVER + DOWN + UP,
               OLD + DOWN + UP + SET + said('21:10:00.000', 'set', '; 2 changes not printed') + OVER):
    red('no restart of member 3', ops=(A,), member=member)
# (3)
red('not inside the call', ops=(A,), member=OLD + DOWN + UP + SET + said('21:10:00.000', 'cleared') + OVER)
red('not inside the call', ops=(A,), member=OLD + DOWN + UP + SET + said('21:10:19.000', 'cleared'))     # 0.6 s early
red('not inside the call', ops=(A,), member=OLD + DOWN + UP + SET + said('21:10:19.700', 'cleared'))     # after the return
red('not inside the call', ops=(dict(A, wall=A['wall'] + 3, secs=30.0),), member=MEMBER.replace('21:09:50.329', '21:09:50.400'))
# (4) 3.1 s of the call before the shutdown line
red('first 3 s', ops=(dict(A, wall=A['wall'] - 0.47, secs=32.61),), member=MEMBER)
red('restart was not reached', ops=(A,), member=MEMBER, full='')
# (5) four named calls of both kinds, five are red
pairs = ''.join(later(STOP + REPLY, '21:13:%06.3f' % (48.690 + 2 * i)) for i in range(3))
mixed = [A, ends(0), ends(2), ends(4)]
assert 'known red K510 and K395 (K387C), 4 calls, K395 window' in run(ops=mixed[:4], mount=pairs, member=MEMBER)[1]
red('more than 4', ops=mixed + [B], mount=pairs, member=MEMBER)
print('K510/K395 judge: PASS')
