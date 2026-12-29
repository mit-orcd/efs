#!/usr/bin/env python3
"""D173: compare confirmed names and replicas after one live interruption."""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from test_d173_cycle import BINARIES, Cycle, GROUPS, ROOT, not_run
from store_root import store_root


def entries(c, parent):
    """Do not discard duplicate names, including across page boundaries."""
    names, cursor = [], ()
    for _ in range(4096):
        rc, out = c.mgmt('raft-readdir', c.ep(1), parent, *cursor)
        m = re.search(r'status=0 count=(\d+) src=(\d+) done=(\d+) cookie=(\S*) names=(.*)', out)
        assert not rc and m, out
        page = m[5].split(',') if m[5] else []
        assert len(page) == int(m[1]), out
        names.extend(page)
        if m[3] == '1':
            counts = Counter(names)
            assert all(n == 1 for n in counts.values()), counts
            return counts
        assert cursor != (m[2], m[4]), out
        cursor = m[2], m[4]
    raise AssertionError('listing never ended')


def confirm(c, ledger, expected):
    rows = re.findall(r'^confirmed (\d+) (\S+) (\d+)$', ledger.read_text(), re.M)
    assert len(rows) == expected, ('confirmed rows', len(rows), 'expected', expected)
    seen, listing = set(), {}
    for parent, name, ino in rows:
        assert (parent, name) not in seen, (parent, name)
        seen.add((parent, name))
        if parent not in listing:
            listing[parent] = entries(c, parent)
        assert listing[parent][name] == 1 and c.inode(parent, name) == int(ino), (parent, name, ino)
    print('checked', len(rows), 'confirmed names, no duplicates')


def transfer(c, group, old, new):
    def step():
        rc, out = c.mgmt('raft-step-down', c.ep(old), group, new)
        if rc == 0 and 'rc=0' in out:
            return True
        assert 'rc=-13' in out, out
    c.wait('caught-up transfer target', step, timeout=40)
    c.wait('new leader', lambda: int(c.ready()[str(group)]) == new, timeout=60)
    print('moved group', group, 'from', old, 'to', new)


def interrupt(c, case, bench):
    if case == 'transfer':
        for g in GROUPS:
            old = int(c.ready()[str(g)])
            transfer(c, g, old, old % 3 + 1)
            assert bench.poll() is None, 'workload ended during transfer'
        return
    # Keep the seed up. A leader may have to step aside while this node is away.
    if case == 'kill':
        member = c.members[3]
        assert member.poll() is None and bench.poll() is None
        member.kill()
        rc = member.wait(60)
        assert rc == -9, rc
        del c.members[3]
        print('D173 SIGKILL confirmed', member.pid, flush=True)
        c.launch(3)
        return

    for g in GROUPS:
        if int(c.ready()[str(g)]) == 3:
            transfer(c, g, 3, 1)
    c.stop_members([3])
    # The leader must no longer retain the entries that 3 would need.
    # Use the largest confirmed log index after 3 stopped as an upper bound.
    def fields(i):
        rc, out = c.mgmt('raft-status', c.ep(i))
        assert not rc, out
        return {int(g): (int(last), int(floor)) for g, last, floor in
                re.findall(r'group (\d+) hosted=1 role=LEADER .*? last=(\d+) .*?log_floor=(\d+)', out)}
    def both():
        data = {**fields(1), **fields(2)}
        return data if set(data) == set(GROUPS) else None
    start = c.wait('leaders after stop', both)

    def cut():
        now = both()
        assert bench.poll() is None, ('workload ended before image needed', start, now)
        return now and any(now[g][1] > start[g][0] + 1 for g in GROUPS)
    c.wait('log floor beyond absent member', cut, timeout=120)
    print('log (last, floor) at stop', start, 'at rejoin', both())
    log = c.work / 'n3.log'
    pos = log.stat().st_size
    c.launch(3)

    def installed():
        with log.open('rb') as stream:
            stream.seek(pos)
            text = stream.read().decode(errors='replace')
        # A redundant snapshot can be acknowledged without importing a row.
        # Require the matching import in the same group after the member left.
        applied = set(re.findall(r'raft-snap: import applied group=([02]) incl=(\d+) ', text))
        done = set(re.findall(r'raft-snap: import installed group=([02]) incl=(\d+) rc=0\b', text))
        done.update(re.findall(r'raft\[([02])\]: on_snap_req INSTALLED incl=(\d+)\b', text))
        for g, idx in sorted(applied & done):
            if int(idx) > start[int(g)][0]:
                return f'import applied and INSTALLED group={g} incl={idx}'
    proof = c.wait('installed image', installed, timeout=180)
    print('image evidence', proof)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('case', choices=('kill', 'transfer', 'image'))
    ap.add_argument('--base', type=int, required=True)
    ap.add_argument('--binary', choices=BINARIES, default='tests/faults/efsd')
    ap.add_argument('--full', action='store_true', help='start ordinary storage members')
    args = ap.parse_args()
    if args.case == 'image' and not args.binary.startswith('tests/faults/'):
        not_run('image requires the fault build for EFS_FAULT_SNAP_BYTES')
    os.environ['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix=args.case+'-', dir=store_root()))
    print('kept', work, flush=True)
    c = Cycle(work, args.base, binary=args.binary, full=args.full)
    if args.case == 'image':
        # The cut keeps a whole byte window. Drive multiple windows of short CREATEs.
        c.env.update(EFS_FAULT_SNAP_BYTES='4096', EFS_RAFT_DBG='1')
    count = 1200 if args.case == 'image' else 360
    ledger = work / 'confirmed.log'
    try:
        c.bring_up()
        with ledger.open('x') as out:
            bench = subprocess.Popen([ROOT / 'efs-bench', '--meta', '--files', str(count), '--dirs', '2',
                                      '--workers', '2', '--rate', '16', '--phases', 'create', '--keep',
                                      '--confirm', c.ep(1)], stdout=out, stderr=subprocess.STDOUT, env=c.env)
            try:
                def writing():
                    assert bench.poll() is None, 'workload ended before interruption'
                    return ledger.read_text().count('confirmed ') >= 10
                c.wait('first file acknowledgments', writing)
                interrupt(c, args.case, bench)
            finally:
                try:
                    result = bench.wait(timeout=240)
                except subprocess.TimeoutExpired:
                    bench.terminate()
                    bench.wait(timeout=30)
                    raise
        c.ready()
        confirm(c, ledger, count + 2)
        c.same_rows()
        assert result == 0, result
    finally:
        c.stop_members()
    print('D173', args.case, 'PASS')


if __name__ == '__main__':
    main()
