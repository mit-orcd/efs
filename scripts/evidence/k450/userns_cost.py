#!/usr/bin/env python3
"""K450: what the /proc reads of a capability check cost, without root. One cluster with a remote leader, two
mounts on the client host (HEAD: the branch's efs-fuse, DEVEL: devel's), this script inside `unshare -U -r`
(every capability, own uid mapped). Arms: A = branch, own files mode 0000 (granted after the reads); B = branch,
mode 0600 (granted by the mode bits); C = devel, B's files; D (extra) = branch, mode 0600 files in an own
directory of mode 0000, so the lookup itself needs the capability.
Args: HEADMNT DEVELMNT setup|time|count ARM."""
import os
import statistics
import sys
import time

head, devel, what = sys.argv[1:4]
N, ROUNDS = 1000, 5
ARMS = {'A': (head, 'm000'), 'B': (head, 'm600'), 'C': (devel, 'm600'), 'D': (head, 'd000')}
NAMES = ['f%04d' % i for i in range(N)]


def calls(op, n=N):
    for name in NAMES[:n]:
        if op == 'open':
            os.close(os.open(name, os.O_RDONLY))
        else:
            os.stat(name)


assert os.getuid() == 0 and open('/proc/self/uid_map').read().split()[2] == '1', 'run under unshare -U -r'
if what == 'setup':
    for sub in ('m000', 'm600', 'd000'):
        os.mkdir(head + '/' + sub, 0o700)
        for name in NAMES:
            os.close(os.open(head + '/' + sub + '/' + name, os.O_CREAT | os.O_WRONLY, 0o600))
            if sub == 'm000':
                os.chmod(head + '/' + sub + '/' + name, 0)
    os.chmod(head + '/d000', 0)
elif what == 'count':
    mnt, sub = ARMS[sys.argv[4]]
    os.chdir(mnt + '/' + sub)
    calls(sys.argv[5], 100)
else:
    got = {}
    for r in range(ROUNDS):
        for arm in list(ARMS)[::1 if r % 2 == 0 else -1]:
            mnt, sub = ARMS[arm]
            os.chdir(mnt + '/' + sub)
            for op in ('open', 'stat'):
                calls(op, 50)
                t = time.monotonic()
                calls(op)
                got.setdefault((op, arm), []).append((time.monotonic() - t) / N * 1e6)
            os.chdir('/')
    for (op, arm), v in sorted(got.items()):
        print('%s %s median=%.1f us range=%.1f..%.1f' % (op, arm, statistics.median(v), min(v), max(v)))
