#!/usr/bin/env python3
"""K121 guard: the handler retires the decision row of every guarded transaction at the INODE's shard.

Three loopback daemons (tests/k33_daemons.py, EFS_RAFT_DBG), one efs-fuse mount on node 1, leaders on node 3. An 8 MiB file
(its lanes lie in both groups, so each truncate carries pins and a decision row) is truncated N times with the sizes
alternating. The resolve list of the handler holds the pins only; the coordinator was derived from that list, so the RETIRE
went to a pin shard (the 4th entry) and the decision row at the inode shard stayed for the sweeper (reviewer: not retired
within 25 s in 3 of 5 runs).
Checks, on the leader of both groups: within 10 s of the last call there are exactly N `applied txn-retire` lines, all
with the same coordinator (the inode's shard), none with a pin shard, and no recovery pass or sweeper line
(`txn-recover`, `decision-sweep`) was needed. Exit 1 on failure."""
import os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

N = 20
SIZE = 8 << 20


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-rows-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        f = m.path / 'f'
        f.write_bytes(b'A' * SIZE)
        fd = os.open(f, os.O_RDWR)
        for i in range(N):
            os.ftruncate(fd, SIZE - 1 if i % 2 == 0 else SIZE)
        os.close(fd)
        pat = r'applied txn-retire coord=(\d+) rc=-?\d+'
        deadline = time.monotonic() + 10
        while True:
            got = re.findall(pat, c.last_run(3))
            if len(got) >= N or time.monotonic() > deadline:
                break
            time.sleep(0.25)
        log = c.last_run(3)
        bad = [x for x in ('txn-recover', 'decision-sweep') if re.search(x, log)]
        print(f'{N} multi-lane truncates: {len(got)} RETIRE entries applied, coordinators {sorted(set(got))}; passes needed {bad}', flush=True)
        assert len(got) == N and len(set(got)) == 1 and not bad, (len(got), sorted(set(got)), bad)
        print('RESULT B: every decision row retired at the inode shard by the handler', flush=True)
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
