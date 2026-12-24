#!/usr/bin/env python3
"""p10_k510_judge.py on lines cut from run r14 (fcstor004, Dec 24) and on changes to them.
usage: /usr/bin/python3 scripts/evidence/gate101/test_p10_k510_judge.py"""
import json
import tempfile
from pathlib import Path

from p10_k510_judge import CLUSTER, main

OUT = 'ITEM K379C PASS | rc 0\nITEM K387C FAIL | rc 1\nITEM LF PASS | rc 0\nCOUNT p10: 3 items, PASS 2, FAIL 1, NOTRUN 0\n'
CALL = {'mount': 11, 'writer': 3, 'op': 'open', 'secs': 8.005354299675673, 'rc': 'EIO', 'wall': 1798146820.6851277}
STOP = ('2026-12-24T21:13:48.690Z inode-rpc: retry-stop type=47 attempts=1 reason=deadline last_status=255 elapsed_ms=1421 '
        'deadline_ms=3970424067 id=-\n')
REPLY = '2026-12-24T21:13:48.690Z reply-eio call=ll_setattr_run ms=8000\n'


def run(out=OUT, ops=(CALL,), counted=None, mount=STOP + REPLY, cell='a writer call failed'):
    with tempfile.TemporaryDirectory() as d:
        t = Path(d)
        (t / 'logs').mkdir()
        (t / CLUSTER).mkdir(parents=True)
        (t / 'out').write_text(out)
        (t / 'logs/K387C.log').write_text('K387 gate: FAIL restart: %s\n' % cell)
        (t / 'k387/rt.log').write_text('RL CELL {"writer_calls": 9, "writer_failed_calls": %d}\n'
                                       % (len(ops) if counted is None else counted))
        (t / 'k387/rt/ops-11.json').write_text(json.dumps(list(ops)))
        (t / CLUSTER / 'w11-gate-1.log').write_text(mount)
        return main(t / 'out', t)


assert run() == 0                                                                       # r14's first call is named
assert run(ops=(dict(CALL, rc='EBUSY', op='truncate'),)) == 0
later = lambda text: text.replace('21:13:48.690', '21:13:50.364')
second = dict(CALL, writer=1, rc='EBUSY', wall=1798146822.362663, secs=8.002190869767219)
assert run(ops=(CALL, second), mount=STOP + REPLY + later(STOP + REPLY)) == 0           # two calls, two pairs
assert run(ops=(CALL, second)) == 1                                                     # the second without its pair
for op in ({'rc': 'ENOSPC'}, {'op': 'fsync'}, {'op': 'write'}, {'secs': 15.45}, {'secs': 7.8}, {'secs': 8.3}):
    assert run(ops=(dict(CALL, **op),)) == 1, op
assert run(mount=STOP) == 1
assert run(mount=REPLY) == 1
assert run(mount=STOP.replace('type=47', 'type=63') + REPLY) == 1
assert run(mount=STOP.replace('reason=deadline', 'reason=budget') + REPLY) == 1
assert run(mount=STOP + REPLY.replace('ll_setattr_run', 'll_open_run')) == 1
assert run(mount=STOP + REPLY.replace('ms=8000', 'ms=11409')) == 1
assert run(mount=STOP.replace('48.690', '47.000') + REPLY) == 1                         # not within 0.5 s
assert run(ops=(dict(CALL, wall=CALL['wall'] - 2),)) == 1                                # the pair is another call's
assert run(ops=(), counted=1) == 1
assert run(counted=2) == 1
assert run(cell='rc=1 (x)') == 1
assert run(out=OUT.replace('LF PASS', 'LF FAIL')) == 1                                  # a second failed item
assert run(out=OUT.replace('LF PASS', 'LF NOTRUN')) == 1
assert run(out=OUT.split('COUNT')[0]) == 1
print('p10 K510 judge: PASS')
