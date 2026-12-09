#!/usr/bin/env python3
"""K274: dd of 2 GiB to a new file against the same dd over the existing file. usage: dd.py TREE STORE MOUNTS SRC
TREE built after probe.py, SRC a 2 GiB file of random bytes outside the mount. Five rounds on one mount: new,
then rewrite with truncation and rewrite with conv=notrunc, their order swapped every other round."""
import os, re, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shapes import count


def used(store):
    return int(subprocess.check_output(['du', '-sm', str(store)], text=True).split()[0])


def main(tree, store, mounts, src):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
    store.mkdir()
    mounts.mkdir()
    env = dict(os.environ, EFS_TRANSPORT='tcp')
    c = Cluster(store, 'c', [1, 2, 3], env)
    try:
        c.start(1, quota='60G'); c.start(2, join=1, quota='60G'); c.start(3, join=1, quota='60G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        real, c.dir = c.dir, mounts
        m = Mount(c, 1, 'm', env=env)
        c.dir = real
        print('leaders', c.leader_placement(1), 'mount on node', c.node_id(1))
        mib = int(os.environ.get('MIB', '2048'))  # smaller: counts only
        for r in range(int(os.environ.get('ROUNDS', '5'))):
            f = m.path / ('f%d' % r)
            for kind in ['new'] + (['trunc', 'notrunc'] if r % 2 == 0 else ['notrunc', 'trunc']):
                os.sync()
                time.sleep(5)
                mark, trace = len(m.text()), mounts / 'strace'
                load, before = os.getloadavg()[0], used(store)
                conv = 'notrunc,fsync' if kind == 'notrunc' else 'fsync'
                a = time.monotonic()
                rc = subprocess.run(['strace', '-f', '-T', '-qq', '-e', 'trace=openat,write,ftruncate,fsync,fdatasync,close',
                                     '-o', str(trace), os.environ.get('DD', 'dd'), 'if=%s' % src, 'of=%s' % f, 'bs=1M',
                                     'count=%d' % mib, 'conv=' + conv, 'status=none']).returncode
                wall = time.monotonic() - a
                t = trace.read_text()
                opened = sum(float(x) for x in re.findall(r'openat\(.*%s".*<([\d.]+)>' % f.name, t))
                synced = sum(float(x) for x in re.findall(r'fsync(?:\(| resumed).*<([\d.]+)>', t))
                if rc:
                    print('FAILED rc=%d' % rc, [l[:200] for l in t.splitlines() if '= -1 E' in l and 'ENOENT' not in l][:8])
                text = m.text()[mark:]
                got, us = count(text, os.stat(f).st_ino)
                gets = {k: got[k] for k in ('load', 'snap', 'replay', 'spanrep', 'row', 'row-absent')}
                print('round %d %-7s %.3f GiB/s wall %.2fs open %.3fs writes+close %.2fs fsync %.3fs | %s get_ms %.1f '
                      'part pieces %d | load %.1f stores MiB %d->%d' % (
                          r, kind, mib / 1024 / wall, wall, opened, wall - opened - synced, synced, gets,
                          sum(us.values()) / 1000, got['part'], load, before, used(store)), flush=True)
            f.unlink()
        print('leaders at end', c.leader_placement(1))
        m.close()
    finally:
        c.stop_all()


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:5]))
