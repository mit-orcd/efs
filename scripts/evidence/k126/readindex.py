#!/usr/bin/env python3
"""K126 measurement (not a gated test): ReadIndex calls the members make per unlink, to show that the victim check does not
read a group again that the handler already read in this attempt. Run it in the tree under test and in the base tree and compare.

Three loopback daemons (tests/k33_daemons.py, EFS_READ_PROF=1), one mount on node 1, leaders on node 3. 100 empty files are
created and, after the server counters settle, unlinked through the mount. The ReadIndex calls the members made for the
unlinks (read-prof ri_leader, summed over the members) per unlink are printed (the numbers include every RPC the unlink makes: lookups and getattrs read too).
Also prints the count for 100 files of 4 KiB (written just before the unlink: the lane group's read is required there)."""
import os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

N = 100
RP = re.compile(r'read-prof:.* ri_leader=(\d+)/\d+/\d+ ri_leader_covered=\d+/\d+/\d+ ri_remote=(\d+)/\d+/\d+')


def readindex(c):
    time.sleep(3.0)                    # the counters are printed periodically
    tot = 0
    for i in (1, 2, 3):
        last = None
        for m in RP.finditer(c.last_run(i)):
            last = m
        if last:
            tot += int(last.group(1))
    return tot


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126ri-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_READ_PROF='1', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = True
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt')
        res = {}
        idle0 = readindex(c)
        idle = readindex(c) - idle0
        print(f'idle ReadIndex calls over one reading interval: {idle}', flush=True)
        for kind, data in (('empty', b''), ('written', b'x' * 4096)):
            d = m.path / kind
            d.mkdir()
            for i in range(N):
                with open(d / f'f{i}', 'wb') as h:
                    h.write(data)
            before = readindex(c)
            for i in range(N):
                os.unlink(d / f'f{i}')
            res[kind] = (readindex(c) - before) / N
            print(f'ReadIndex calls per unlink, {kind} files: {res[kind]:.2f}', flush=True)
        print(f'READINDEX per unlink: empty {res["empty"]:.2f} written {res["written"]:.2f}', flush=True)
    finally:
        c.stop_all()
        if ok:
            subprocess.run(['rm', '-rf', str(work)])
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
