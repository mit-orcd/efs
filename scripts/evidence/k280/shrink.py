#!/usr/bin/env python3
"""K280 second case: shrink one file again and again until ftruncate() fails. usage: shrink.py TREE STORE MOUNTS
Variants: one mount or two (the second stat()s each round), and 0, 1 or 9 appending write()+fsync() before each
shrink. ONLY=2 picks variants, WRITES=count overrides the appends per shrink (2 or more: the lengths keep rising, so
the history fills sooner than with 9; K282), PAUSE=seconds sleeps after each shrink, N=count (default 300). After the failure: how long it
took, the same call repeated, and the size seen by the same descriptor, the same mount and a new mount."""
import errno, os, re, sys, time
from pathlib import Path

MB, STEP = 1 << 20, 4096


def main(tree, store, mounts):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
    store.mkdir()
    mounts.mkdir()
    env = dict(os.environ, EFS_TRANSPORT='tcp')

    def call(fd, size):
        t = time.time()
        try:
            os.ftruncate(fd, size)
            return '0 after %.3fs' % (time.time() - t)
        except OSError as e:
            return '%s after %.3fs' % (errno.errorcode[e.errno], time.time() - t)

    only = os.environ.get('ONLY')
    for v, (nmounts, writes) in enumerate(((1, 0), (2, 0), (1, 9), (2, 9), (1, 1))):
        if only and str(v) not in only:
            continue
        writes = int(os.environ.get('WRITES', writes))
        work, mnt = store / ('v%d' % v), mounts / ('v%d' % v)
        work.mkdir()
        mnt.mkdir()
        c = Cluster(work, 'c', [1, 2, 3], env)

        def mount(name, node=1):
            real, c.dir = c.dir, mnt
            try:
                return Mount(c, node, name, env=env)
            finally:
                c.dir = real

        try:
            c.start(1); c.start(2, join=1); c.start(3, join=1)
            for i in (1, 2, 3):
                c.wait_log(i, r'raft-host: formed: 3 members', timeout=120)
            a = mount('a')
            b = mount('b', 2) if nmounts == 2 else None
            fd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
            os.pwrite(fd, os.urandom(8 * MB), 0)
            os.fsync(fd)
            size, load, slow, bad = 8 * MB, os.getloadavg()[0], 0.0, None
            for n in range(1, int(os.environ.get('N', '300')) + 1):
                for _ in range(writes):
                    os.pwrite(fd, os.urandom(STEP), size)
                    os.fsync(fd)
                    size += STEP
                if b:
                    os.stat(b.path / 'f')
                t = time.time()
                try:
                    os.ftruncate(fd, size - STEP)
                except OSError as e:
                    bad = '%s after %.3fs' % (errno.errorcode[e.errno], time.time() - t)
                    break
                slow = max(slow, time.time() - t)
                size -= STEP
                os.fsync(fd)
                time.sleep(float(os.environ.get('PAUSE', '0')))
            print('mounts %d writes-between %d load %.0f: %s' % (nmounts, writes, load, (
                'shrink %d failed: ftruncate(%d) = %s; %d shrinks succeeded, slowest %.3fs' % (n, size - STEP, bad, n - 1, slow))
                if bad else '%d shrinks succeeded, slowest %.3fs' % (n, slow)), flush=True)
            if bad:
                def sizes(when):
                    new = mount('n%d' % int(time.time() * 1000 % 100000))
                    print('  %s: fstat %d, same mount stat %d, new mount stat %d read %d' % (
                        when, os.fstat(fd).st_size, os.stat(a.path / 'f').st_size, os.stat(new.path / 'f').st_size,
                        len((new.path / 'f').read_bytes())), flush=True)
                    new.close()
                sizes('right after')
                for k in (1, 2):
                    print('  retry %d: %s' % (k, call(fd, size - STEP)), flush=True)
                time.sleep(60)
                print('  retry after 60 s: %s' % call(fd, size - STEP), flush=True)
                print('  a growing ftruncate(+4096): %s' % call(fd, size + STEP), flush=True)
                sizes('after the retries')
            try:
                os.close(fd)
                print('  close: 0')
            except OSError as e:
                print('  close: %s' % errno.errorcode[e.errno])
            logs = ''.join(c.log(i) for i in (1, 2, 3))
            print('  member lines: apply trunc-sweep rc=-13: %d; client errno lines: %d' % (
                len(re.findall(r'apply trunc-sweep rc=-13', logs)), len(re.findall(r'errno=', a.text()))), flush=True)
        finally:
            c.stop_all()
            keep = mounts / ('logs-v%d' % v)
            keep.mkdir()
            for x in list(mnt.glob('*.log')) + list((work / 'c').glob('*.log')):
                (keep / x.name).write_bytes(x.read_bytes())


if __name__ == '__main__':
    main(*(Path(x).resolve() for x in sys.argv[1:4]))
