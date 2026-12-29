#!/usr/bin/env python3
"""judge.py on recorded driver lines (recorded/: k401ma and k401nm, fcstor005, Dec 28). Run with no argument.
The recorded runs printed one set of members and no mount line per round; both are filled in here."""
import json, sys, tempfile, io, contextlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import judge as J

SAYS = {'tcp': 'transport tcp (EFS_TRANSPORT=tcp)', 'rdma': 'transport rdma: rdma on mlx5_2'}


def recorded(name, transport):
    members, rows = [], []
    for x in (Path(__file__).parent / 'recorded' / (name + '.out')).read_text().splitlines():
        if x.startswith('member ') and 'report' in x:
            members.append(x)
        elif x.startswith('{'):
            r = json.loads(x)
            r['mount_transport'] = 'efs-fuse: ' + SAYS[transport] + ' (recorded run)'
            rows.append(r)
    return ['MEMBER %s %s' % (a, m[len('member '):]) for a in ('base', 'head') for m in members], rows


def text(members, rows, done=True):
    return '\n'.join(members + [json.dumps(r) for r in rows] + (['DONE-ok'] if done else []))


def v(transport, cell, members, rows, rounds=3, **kw):
    return J.judge(text(members, rows, **kw), transport, cell, 'mlx5_2', rounds)


def scaled(rows, cell, ratios):
    """the recorded rows with head's figure set to base's times ratios[round-1]"""
    base = {r['round']: r['gib_s'] for r in rows if r['cell'] == cell and r['tree'] == 'base'}
    return [dict(r, gib_s=base[r['round']] * ratios[r['round'] - 1])
            if r['cell'] == cell and r['tree'] == 'head' and 1 <= r['round'] <= len(ratios) else r for r in rows]


# the recorded verdicts
M, R = recorded('k401ma-rate-tcp', 'tcp')
assert v('tcp', 'seq8', M, R) == ('passed', 'median ratio 1.002 (bar 0.97), rounds 1.014 1.002 0.990, base 6.800 '
                                            'head 6.826 GiB/s, 0 replaced'), v('tcp', 'seq8', M, R)
assert v('tcp', 'stride12', M, R)[0] == 'passed' and '1.889' in v('tcp', 'stride12', M, R)[1]
Mt, Rt = recorded('k401nm-rate-tcp', 'tcp')
assert v('tcp', 'seq8', Mt, Rt, 6)[0] == 'failed' and '0.817' in v('tcp', 'seq8', Mt, Rt, 6)[1]
Mr, Rr = recorded('k401nm-rate-rdma', 'rdma')
assert v('rdma', 'stride12', Mr, Rr, 6)[0] == 'passed', v('rdma', 'stride12', Mr, Rr, 6)

# each bar at its edge
for transport, cell, m, rows in (('tcp', 'seq8', M, R), ('tcp', 'stride12', M, R), ('rdma', 'seq8', Mr, Rr),
                                 ('rdma', 'stride12', Mr, Rr)):
    low = J.BARS[transport, cell][0]
    for by, want in ((low + 0.001, 'passed'), (low - 0.001, 'failed')):
        got = v(transport, cell, m, scaled(rows, cell, [by] * 3))
        assert got[0] == want, (transport, cell, by, got)
# stride12 over RDMA: the median passes, one round is below 1
assert v('rdma', 'stride12', Mr, scaled(Rr, 'stride12', [1.05, 1.05, 0.99]))[0] == 'failed'
assert v('tcp', 'stride12', M, scaled(R, 'stride12', [1.7, 1.7, 0.99]))[0] == 'passed'


def refused(r):
    return dict(r, leaders_end={})


def hit(r, n, cell='seq8'):
    return r['cell'] == cell and r['round'] == n and r['tree'] == 'head'


# a refused round: not replaced, replaced once, refused twice; two counted rounds are never a pass
once = [refused(r) if hit(r, 2) else r for r in R]
again = [dict(r, replacement=True) for r in R if r['cell'] == 'seq8' and r['round'] == 2]
assert v('tcp', 'seq8', M, once) == ('NOTRUN', '2 of 3 rounds counted')
got = v('tcp', 'seq8', M, once + again)
assert got[0] == 'passed' and got[1].endswith('1 replaced'), got
assert v('tcp', 'seq8', M, once + [refused(r) for r in again])[0] == 'NOTRUN'
# a mount or member line naming another transport: what 'tcp' and 'rdma' as substrings would accept
for wrong in ('efsd: transport rdma: rdma on mlx5_2 (TCP carries setup)', 'efsd: transport auto: tcp (no usable RDMA device)'):
    assert v('tcp', 'seq8', [M[0].split('transport=')[0] + 'transport=' + wrong] + M[1:], R)[0] == 'NOTRUN'
    assert v('rdma', 'seq8', Mr, [dict(r, mount_transport='efs-fuse: transport auto: tcp (no usable RDMA device)')
                                  if hit(r, 1) else r for r in Rr])[0] == 'NOTRUN'
assert v('tcp', 'seq8', M[:3], R)[0] == 'NOTRUN'  # one arm's members only
assert v('tcp', 'seq8', M, R, done=False) == ('NOTRUN', 'the driver did not finish')
assert J.judge(text(M, R) + '\nREADFAIL head seq8 round 2 rc=1 differs', 'tcp', 'seq8', 'mlx5_2')[0] == 'failed'
assert J.judge(text(M, R[:4]) + '\nREADFAIL base seq8 round 1 rc=1 x', 'tcp', 'seq8', 'mlx5_2')[0] == 'NOTRUN'

# a transport that never ran still has its two lines
with tempfile.TemporaryDirectory() as d:
    (Path(d) / 'rate-tcp.out').write_text(text(M, R))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = J.main('0' * 12, 'mlx5_2', d)
    lines = out.getvalue().splitlines()
assert rc == 3 and [x.split()[1:4] for x in lines] == [
    ['k401-tcp-seq8', '000000000000', 'passed'], ['k401-tcp-stride12', '000000000000', 'passed'],
    ['k401-rdma-seq8', '000000000000', 'NOTRUN'], ['k401-rdma-stride12', '000000000000', 'NOTRUN']], lines
# a driver killed mid-line, and a base figure of 0: still four lines, NOTRUN
zero = [dict(r, gib_s=0) if r['tree'] == 'base' else r for r in R]
for broken in (text(M, R, done=False) + '\n{"transport": "tc', text(M, zero)):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'rate-tcp.out').write_text(broken)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = J.main('0' * 12, 'mlx5_2', d)
    assert rc == 3 and [x.split()[3] for x in out.getvalue().splitlines()] == ['NOTRUN'] * 4, out.getvalue()
print('test_judge: ok')
