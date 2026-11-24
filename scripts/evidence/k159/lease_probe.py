#!/usr/bin/env python3
"""Which operation leaves open-lease records (kind 15) behind, and do they ever go away? Three loopback daemons, mount A
(node 1) and mount B (node 2). Prints the lease count (sum over members and the two data groups, and per group) after:
the mounts, A creating and writing d/g, A's rename-over churn alone, one read of g on B, B readers (20 short-lived
processes open d/f until ENOENT while A churns), 60 s idle (every 10 s), closing mount A, closing mount B.
`LEASE-PROBE {json}`. Run from the tree under test. K159_KEEP=1 keeps the work dir."""
import json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import unconsumed_pin as u  # noqa: E402
k = u.k


def per_group(c):
    l = u.leases(c); g = {}
    for n in l.values():
        for grp, v in n.items():
            g[grp] = g.get(grp, 0) + (v[0] if v else 0)
    return dict(total=sum(g.values()), by_group=g)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k159lease-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env); r = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA'); b = k.Mount(c, 2, 'mntB')
        da, db = a.path / 'd', b.path / 'd'
        r['0_mounts'] = per_group(c)
        da.mkdir(); (da / 'g').write_bytes(b'g' * 4096)
        r['1_a_created_g'] = per_group(c)
        for i in range(100):
            (da / 'tmp').write_bytes(b'%06d' % i * 600); os.rename(da / 'tmp', da / 'f')
            os.unlink(da / 'f')
        r['2_a_churn_100'] = per_group(c)
        fd = os.open(db / 'g', os.O_RDONLY); os.read(fd, 8); os.close(fd); time.sleep(1)
        r['3_b_read_g'] = per_group(c)
        stop = threading.Event()

        def churn():
            i = 0
            while not stop.is_set():
                i += 1
                (da / 'tmp').write_bytes(b'%06d' % i * 600); os.rename(da / 'tmp', da / 'f')
                try: os.unlink(da / 'f')
                except OSError: pass
        th = threading.Thread(target=churn); th.start()
        for _ in range(20):
            subprocess.run([sys.executable, '-c', u.READER, str(db), '2'], timeout=120)
        stop.set(); th.join()
        r['4_after_20_readers'] = per_group(c)
        r['5_idle'] = []
        for s in range(0, 61, 10):
            r['5_idle'].append((s, per_group(c)['total'])); time.sleep(10)
        a.close(); time.sleep(5)
        r['6_after_close_a'] = per_group(c)
        b.close(); time.sleep(5)
        r['7_after_close_b'] = per_group(c)
        if os.environ.get('K159_KEEP'):
            print('kept', work)
    finally:
        c.stop_all()
        print('LEASE-PROBE ' + json.dumps(r), flush=True)
    if not os.environ.get('K159_KEEP'):
        ed = Path.home() / 'bin' / 'edelete'
        if ed.exists(): subprocess.run([str(ed), '--force', '--delete', str(work)])
        else: print('kept (no ~/bin/edelete)', work)
    return 0


if __name__ == '__main__':
    sys.exit(main())
