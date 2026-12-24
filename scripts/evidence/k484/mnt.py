#!/usr/bin/env python3
"""mnt.py rdma|noquorum — run from a built tree. rdma: three members, one plain mount over RDMA, write+fsync+read.
noquorum N: three members formed, the two other than N stopped, one mount against N: seconds, exit code, last words.
onedown N: member N stopped for good, one mount against another member: seconds, exit code, last words."""
import os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, FUSE, payload

mode = sys.argv[1]
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'rdma' if mode == 'rdma' else 'tcp'
if mode == 'rdma':
    env['EFS_RDMA_DEV'] = 'mlx5_0'
with tempfile.TemporaryDirectory(prefix='k484g-') as d:
    w = Path(d)
    c = Cluster(w, 'k484g', [1, 2, 3], env)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for n in (1, 2, 3):
            c.wait_log(n, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        if mode == 'rdma':
            m = Mount(c, 1, 'm')
            data = payload('rdma', 8 << 20)
            with open(m.path / 'f', 'wb') as h:
                h.write(data); h.flush(); os.fsync(h.fileno())
            print('read back equal:', (m.path / 'f').read_bytes() == data)
            m.close()
            print('mount exit', m.p.returncode)
            print('\n'.join(x for x in m.logp.read_text().splitlines() if 'transport' in x.lower() or 'rdma' in x.lower())[:1500])
        elif mode == 'onedown':
            gone = int(sys.argv[2])
            c.stop(gone)
            p = w / 'od'
            p.mkdir()
            log = w / 'od.log'
            t0 = time.monotonic()
            with open(log, 'w') as h:
                r = subprocess.run([str(FUSE), c.ep(gone % 3 + 1), str(p)], env=env, stdout=h, stderr=subprocess.STDOUT, timeout=200)
            print(f'default: {time.monotonic() - t0:.1f} s exit={r.returncode} mounted={os.path.ismount(p)}')
            if os.path.ismount(p):
                subprocess.run(['fusermount3', '-u', str(p)], check=True)
            print('\n'.join(x for x in log.read_text().splitlines() if 'node' in x.lower() or 'could not' in x.lower() or 'ERROR' in x)[:900])
        else:
            live = int(sys.argv[2])
            from k33_daemons import mgmt
            print('raft-status:', mgmt(c.env, 'raft-status', c.ep(1))[1].strip()[:600])
            for n in (1, 2, 3):
                if n != live:
                    c.stop(n)
            for fg in (['-f'], []):
                p = w / ('nq' + ('f' if fg else 'd'))
                p.mkdir()
                log = w / (p.name + '.log')
                t0 = time.monotonic()
                with open(log, 'w') as h:
                    r = subprocess.run([str(FUSE), c.ep(live), str(p), *fg], env=env, stdout=h, stderr=subprocess.STDOUT, timeout=200)
                print(f'{"foreground" if fg else "default"}: {time.monotonic() - t0:.1f} s exit={r.returncode} mounted={os.path.ismount(p)}')
                print('\n'.join(log.read_text().splitlines()[-4:]))
    finally:
        c.stop_all()
