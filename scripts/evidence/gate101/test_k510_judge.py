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
# K538: r12's mount 0 (fsync() from 21:09:47.481, 32.134 s) and its member 3's window
LONG = dict(CALL, op='fsync', secs=32.134395495057106, wall=1798146587.4814951)
said = lambda t, what, more='': '2026-12-24T%sZ accept-starved: %s (connection cap, live_conns=128%s)\n' % (t, what, more)
SET, AGAIN, OVER = said('21:09:47.528', 'set'), said('21:09:50.329', 'set'), said('21:10:19.583', 'cleared')
assert run(ops=(LONG,), member=SET + AGAIN + OVER)[1] == (
    'judge: K538: mount 11 writer 3 fsync() EIO after 32.13 s\n'
    'ALLOWED 2 items passed, 1 known red K538 (K387C), 1 calls\n')
red('covers 30 s', ops=(LONG,), member=SET + AGAIN)                                     # no cleared line
red('covers 30 s', ops=(LONG,), member=AGAIN + OVER)                                    # 29.25 s of the wait
red('covers 30 s', ops=(LONG,), member=SET + said('21:10:00.000', 'cleared') + AGAIN + OVER)
red('covers 30 s', ops=(LONG,), member=SET + said('21:10:00.000', 'set', '; 2 changes not printed') + OVER)
red('not K538: another shape', ops=(LONG, dict(LONG, secs=29.0)), member=SET + OVER)    # one call back at 29 s
red('not K510: another shape', ops=(dict(LONG, secs=29.0),), member=SET + OVER)
for op in ({'op': 'open'}, {'rc': 'EBUSY'}):
    red('not K538: another shape', ops=(dict(LONG, **op),), member=SET + OVER)
red('restart was not reached', ops=(LONG,), member=SET + OVER, full='')
print('K510/K538 judge: PASS')
