#!/usr/bin/env python3
"""K235 review F1/B3: does the kernel give a reopened file the lock owner of the description it closed?

Mounted loop (three loopback daemons, mounts a and b). Each round on mount a: open, F_OFD_SETLK [0,100), close, open
again, F_OFD_SETLK [200,300); then mount b asks F_SETLK [0,100) until it is free (3 s) and the round's second
description is closed. Counts the rounds where [0,100) stayed held after 3 s, and, from the mount's log, the lock owners
of the requests. The mount must print them: add to plock_request() after `m->desc = ...;`
    fprintf(stderr, "K235TRACE setlk owner=%llu fh=%llu\\n", (unsigned long long)owner, (unsigned long long)(fi ? fi->fh : 0));
(a temporary patch, not committed). Usage: owner_reuse.py ROUNDS   from the repository root, after `make efsd efs-fuse efs-mgmt`.
Fixture: Linux, /dev/fuse, fusermount3; about 2 minutes for 1000 rounds."""
import fcntl, os, struct, sys, time, tempfile, subprocess, re, collections
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k
from test_k235_ofd_release_mounted import ofd, take
N = int(sys.argv[1])
with tempfile.TemporaryDirectory(prefix='efs-reuse-', dir=os.environ.get('TMPDIR')) as w:
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(__import__('pathlib').Path(w), 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3): c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        a = k.Mount(c, 1, 'a', env=c.env); b = k.Mount(c, 2, 'b', env=c.env)
        pa, pb = a.path / 'f', b.path / 'f'
        keep = os.open(pb, os.O_RDWR | os.O_CREAT, 0o644)
        stuck = 0; slow = 0
        for r in range(N):
            f1 = os.open(pa, os.O_RDWR); ofd(f1, fcntl.F_WRLCK, 37, 0, 100); os.close(f1)
            f2 = os.open(pa, os.O_RDWR); ofd(f2, fcntl.F_WRLCK, 37, 200, 100)
            t = time.monotonic(); got = take_rng = None
            while True:
                fd = os.open(pb, os.O_RDWR)
                try:
                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 100, 0); fcntl.lockf(fd, fcntl.LOCK_UN, 100, 0); ok = True
                except OSError: ok = False
                os.close(fd)
                if ok or time.monotonic() - t > 3: break
                time.sleep(0.01)
            if not ok: stuck += 1
            elif time.monotonic() - t > 0.05: slow += 1
            os.close(f2)
            for _ in range(300):
                fd = os.open(pb, os.O_RDWR)
                try:
                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 400, 0); fcntl.lockf(fd, fcntl.LOCK_UN, 400, 0); break
                except OSError: time.sleep(0.01)
                finally: os.close(fd)
        txt = a.logp.read_text()
        own = re.findall(r'K235TRACE setlk owner=(\d+) fh=(\d+)', txt)
        print('rounds', N, 'still locked after 3 s (bytes 0-99 held by the closed description):', stuck, 'seen after >50 ms:', slow)
        by = collections.defaultdict(set)
        for o, fh in own: by[o].add(fh)
        print('setlk requests', len(own), 'distinct owners', len(by), 'owners used by 2+ fh values', sum(1 for v in by.values() if len(v) > 1))
        pairs = [(own[i][0], own[i + 1][0]) for i in range(0, len(own) - 1, 2)]
        print('rounds where A and A\' had the same owner:', sum(1 for x, y in pairs if x == y), 'of', len(pairs))
    finally:
        c.stop_all()
