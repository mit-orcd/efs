#!/usr/bin/env python3
"""Does the lease count (kind 15) grow with the number of distinct closed files on a live mount, and does unlink or a
long idle release it? Mount A (node 1) and B (node 2). A creates N files d/h0..h<N-1> (write, close) -> count; B reads
each once (open, read, close) -> count; 90 s idle -> count; A unlinks them all -> count; close A, close B -> count.
N from K159_N (default 50). `LEASE-PROBE2 {json}`. Run from the tree under test. K159_KEEP=1 keeps the work dir."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lease_probe as p  # noqa: E402
u = p.u; k = u.k
N = int(os.environ.get('K159_N', '50'))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k159lease2-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env); r = dict(n=N)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA'); b = k.Mount(c, 2, 'mntB')
        da, db = a.path / 'd', b.path / 'd'
        da.mkdir(); r['0_start'] = p.per_group(c)
        for i in range(N):
            (da / ('h%d' % i)).write_bytes(b'h' * 4096)
        r['1_a_created'] = p.per_group(c)
        for i in range(N):
            fd = os.open(db / ('h%d' % i), os.O_RDONLY); os.read(fd, 8); os.close(fd)
        time.sleep(2); r['2_b_read'] = p.per_group(c)
        time.sleep(90); r['3_idle_90s'] = p.per_group(c)
        for i in range(N):
            os.unlink(da / ('h%d' % i))
        time.sleep(2); r['4_a_unlinked'] = p.per_group(c)
        a.close(); time.sleep(5); r['5_after_close_a'] = p.per_group(c)
        b.close(); time.sleep(5); r['6_after_close_b'] = p.per_group(c)
        if os.environ.get('K159_KEEP'):
            print('kept', work)
    finally:
        c.stop_all()
        print('LEASE-PROBE2 ' + json.dumps(r), flush=True)
    if not os.environ.get('K159_KEEP'):
        ed = Path.home() / 'bin' / 'edelete'
        if ed.exists(): subprocess.run([str(ed), '--force', '--delete', str(work)])
        else: print('kept (no ~/bin/edelete)', work)
    return 0


if __name__ == '__main__':
    sys.exit(main())
