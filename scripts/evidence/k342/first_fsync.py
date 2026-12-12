#!/usr/bin/env python3
"""K342/K339: time a new 16 MiB file, first write() to fsync() return, and its fsync() alone, on three members, one mount.

The client reports chunks while write() still runs, so a cost in front of a report shows in the whole span first.

    first_fsync.py --work DIR [--delay-ms 50 --shim /path/raft_sync_delay.so] [--leaders A,B] [--files N]

Both metadata leaders are placed by --leaders (default 1,1), the mount is on member 1. With --delay-ms the members
that lead neither group load the shim, so their Raft log syncs, and so their acknowledgements, are that much later.
Split leaders leave no such member, so the delay is refused there. Run from a built tree with EFS_STORE_ROOT set.
"""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'scripts/evidence/v1'))
import common as h  # noqa: E402


def extra(p):
    p.add_argument('--delay-ms', type=int, default=0)
    p.add_argument('--shim')
    p.add_argument('--leaders', default='1,1')
    p.add_argument('--files', type=int, default=10)


a = h.parse(__doc__, extra)
leaders = [int(x) for x in a.leaders.split(',')]
slow = [i for i in (1, 2, 3) if i not in leaders]
assert not a.delay_ms or (a.shim and len(set(leaders)) == 1), '--delay-ms needs --shim and co-located leaders'
env = h.base_env(a)
c = h.cluster(a, 'k342', (1, 2, 3), env)
v = h.Verdicts()


def body():
    for i in (1, 2, 3):
        more = {'LD_PRELOAD': a.shim, 'EFS_SHIM_DELAY_MS': str(a.delay_ms)} if a.delay_ms and i in slow else None
        c.start(i, join=None if i == 1 else 1, extra_env=more)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for group, member in zip((0, 2), leaders):
        h.place_leaders(c, member, groups=(group,))
    m = h.Mount(c, 1, 'm1')
    data = os.urandom(16 << 20)
    took, whole = [], []
    for k in range(a.files):
        fd = os.open(m.path / f'new{k}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            done, begin = 0, time.monotonic()
            while done < len(data):
                done += os.write(fd, data[done:])
            start = time.monotonic()
            os.fsync(fd)
            end = time.monotonic()
            took.append(end - start)
            whole.append(end - begin)
        finally:
            os.close(fd)
    for name, values in (('first_fsync_s', took), ('write_to_fsync_s', whole)):
        s = sorted(values)
        print(f'leaders={a.leaders} mount_member=1 delay_ms={a.delay_ms} {name} median={s[len(s) // 2]:.3f} '
              f'max={s[-1]:.3f} all={" ".join(f"{x:.3f}" for x in values)}', flush=True)
    v.row('K342-first-fsync', True, f'{len(took)} files')


sys.exit(h.main(body, v, [c]))
