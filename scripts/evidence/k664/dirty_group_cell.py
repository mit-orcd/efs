#!/usr/bin/env python3
"""K664: a member that leads one group while its replica of the other takes an image.

    python3 scripts/evidence/k664/dirty_group_cell.py

Fault build (tests/faults/efsd), FUSE, efs-bench, EFS_STORE_ROOT and TMPDIR on the data volume. 3 loopback members,
one mount through member 2. Member 3 is stopped until both logs are cut past it, then started with group 2's install
frozen after its first step (EFS_FAULT_IMPORT_HOLD_FILE holding "2"), and group 0's leadership is moved to it. For 40 s
the mount does mkdir, create, write+fsync and stat in fresh directories; every call has to succeed. Then the install is
released and every file is read back through a mount on member 3. Exit 1 FAIL,
2 NOTRUN."""
import errno, os, re, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
sys.path.insert(0, str(root / 'tests/live'))
import k33_daemons as k  # noqa: E402
import k475_silent_live as k475  # noqa: E402

HOLD_S = 40


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k664d-', dir=os.environ.get('TMPDIR')))
    hold = work / 'hold'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_SNAP_BYTES=str(1 << 20), EFS_FAULT_IMPORT_HOLD_FILE=str(hold))
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    m = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 2, 'a')
        c.stop(3)
        for r in range(1, 41):
            subprocess.run([str(root / 'efs-bench'), c.ep(1), '--meta', '--files', '2000', '--dirs', '16', '--workers',
                            '16', '--phases', 'mkdir,create', '--keep', '--id', str(r)], env=c.env, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
            floors = [int(x) for n in (1, 2) for x in
                      re.findall(r'role=LEADER.*log_floor=(\d+)', k475.raft_status(c, n))]
            if len(floors) == 2 and min(floors) > 20000:
                break
        hold.write_text('2')
        c.start(3)
        done = lambda g: re.search(r'group=%d [^\n]*import applied|import applied [^\n]*group=%d\b' % (g, g), c.log(3))
        due = time.monotonic() + 120
        while not done(0) and time.monotonic() < due:
            time.sleep(0.5)
        if not done(0) or done(2):
            print('NOTRUN: group 0 imported=%s group 2 imported=%s' % (bool(done(0)), bool(done(2)))); return 2
        k.place_leaders(c, 3, groups=(0,), timeout=60)
        commit0 = lambda: max((int(x) for x in re.findall(r'^  group 0 .*?commit=(\d+)', k475.raft_status(c, 3),
                                                          re.M | re.S)), default=0)
        first0 = commit0()
        start, n, bad, slow = time.monotonic(), 0, [], 0.0
        while time.monotonic() - start < HOLD_S:
            d = m.path / ('k664-%d' % n)
            for name, op in (('mkdir', lambda: os.mkdir(d)), ('create+write+fsync', lambda: put(d / 'f')),
                             ('stat', lambda: os.stat(d / 'f'))):
                t = time.monotonic()
                try:
                    op()
                except OSError as e:
                    bad.append((name, n, errno.errorcode.get(e.errno, e.errno), round(time.monotonic() - t, 1)))
                slow = max(slow, time.monotonic() - t)
            n += 1
            time.sleep(0.05)
        held = not done(2)
        lead = c.leader_placement(3)[0] == c.node_id(3)
        moved0 = commit0() - first0
        ok = not bad and held and lead and n >= 20 and moved0 > 0
        print('K664 dirty group rounds=%d failed=%d slowest=%.1fs held=%s leads0=%s group0-commits=%d first=%s %s' %
              (n, len(bad), slow, held, lead, moved0, bad[:6], 'PASS' if ok else 'FAIL' if held else 'NOTRUN'),
              flush=True)
        hold.unlink()
        # the member that took the image: every file made while it did, read through a mount on it
        due = time.monotonic() + 120
        while not done(2) and time.monotonic() < due:
            time.sleep(0.5)
        late = k.Mount(c, 3, 'b')
        wrong = []
        for i in range(n):
            try:
                if (late.path / ('k664-%d' % i) / 'f').read_bytes() != b'x' * 4096:
                    wrong.append((i, 'bytes'))
            except OSError as e:
                wrong.append((i, errno.errorcode.get(e.errno, e.errno)))
        late.close()
        ok = ok and bool(done(2)) and not wrong
        print('K664 lagging member imported=%s files=%d wrong=%d first=%s %s' %
              (bool(done(2)), n, len(wrong), wrong[:6], 'PASS' if done(2) and not wrong else 'FAIL'), flush=True)
        return 0 if ok else 1 if held else 2
    finally:
        hold.unlink(missing_ok=True)
        if m:
            m.close()
        c.stop_all()
        print('logs:', work)


def put(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        os.write(fd, b'x' * 4096)
        os.fsync(fd)
    finally:
        os.close(fd)


if __name__ == '__main__':
    sys.exit(main())
