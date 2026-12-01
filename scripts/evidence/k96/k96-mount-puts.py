#!/usr/bin/env python3
"""Fragment PUT bytes per byte written through one mount, from the members' io-stats.

  k96-mount-puts.py TREE [RUNS]   in a private user, network and mount namespace with lo up; TREE holds the built
                                  efsd, efs-fuse and efs-mgmt. One 8 MiB file per case and run, sequential write()s
                                  without O_APPEND, one fsync() at the end or one after every write().

Reference: every 128 KiB chunk stored once as three 64 KiB fragments is 192 PUTs, 1.5 bytes per byte written.
A member adds a thread's counts to what io-stats reports only every 64 events or when the thread ends
(efs_iostats_add), so each case has its own mount and is read after the unmount."""
import os, re, shutil, sys, tempfile, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

k.EFSD, k.MGMT, k.FUSE = tree / 'efsd', tree / 'efs-mgmt', tree / 'efs-fuse'   # the production binaries

RUNS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
SIZE = 8 << 20
work = Path(tempfile.mkdtemp(prefix='efs-k96-mount-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'puts', [1, 2, 3], env)


CLASSES = ('put_chunk',)


def stats():
    got = dict.fromkeys((n + f for n in CLASSES for f in ('_ops', '_bytes', '_errors')), 0)
    for i in (1, 2, 3):
        rc, info = k.mgmt(env, 'io-stats', c.ep(i))
        assert rc == 0, info
        for n in CLASSES:
            found = re.findall(rf'^\s*{n}\s+ops=(\d+) bytes=(\d+) errors=(\d+)', info, re.M)
            assert len(found) == 1, info
            for f, v in zip(('_ops', '_bytes', '_errors'), found[0]):
                got[n + f] += int(v)
    return got


def settled():
    """The counters once they stop moving: the last mount's connection threads have ended and flushed."""
    last, got = None, stats()
    while got != last:
        time.sleep(0.5)
        last, got = got, stats()
    return got


ok = False
try:
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    print('case run put_ops put_bytes put_errors put_bytes_per_byte_written')
    for name, io in (('4K', 4096), ('32K', 32768), ('128K', 131072)):
        for each in (False, True):
            for run in range(1, RUNS + 1):
                case = f'{name}-{"fsync-each" if each else "fsync-once"}-{run}'
                data = os.urandom(SIZE)
                before = settled()
                m = k.Mount(c, 1, case)
                if case == '4K-fsync-once-1':
                    print('mount:', next(l for l in Path('/proc/mounts').read_text().split('\n') if f' {m.path} fuse' in l))
                path = m.path / case
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                for at in range(0, SIZE, io):
                    assert os.write(fd, data[at:at + io]) == io, 'short write'
                    if each:
                        os.fsync(fd)
                if not each:
                    os.fsync(fd)
                os.close(fd)
                assert path.read_bytes() == data, 'read() differs from what was written'
                m.close()
                after = settled()
                ops, byt, err = (after[n] - before[n] for n in ('put_chunk_ops', 'put_chunk_bytes', 'put_chunk_errors'))
                print(f'{case} {ops} {byt} {err} {byt / SIZE:.3f}', flush=True)
    ok = True
finally:
    c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
print('MOUNT-PUTS-DONE')
