#!/usr/bin/env python3
"""K190: what the GETCHUNKS look at unused lanes costs a small file.

small_read.py [FILES [PASSES]]: run from the root of a built tree (make efsd efs-fuse efs-mgmt). Three members; mount
A writes FILES files of 4096 bytes (each fsync()ed), then PASSES fresh mounts on member 2 each open(), read() and
close() every file once. Prints each pass's per-file times.
"""
import faulthandler, os, shutil, statistics, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402


def main():
    files = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    passes = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(250)
    work = Path(tempfile.mkdtemp(prefix='efs-k190r-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190r', [1, 2, 3], env)
    mounts = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        mounts.append(Mount(c, 1, 'r-a', env=env))
        data = bytes(range(256)) * 16
        for k in range(files):
            fd = os.open(mounts[0].path / f'f{k}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            assert os.write(fd, data) == len(data), 'short write'
            os.fsync(fd)
            os.close(fd)
        print(f'small_read: {files} files written', flush=True)
        for p in range(passes):
            m = Mount(c, 2, f'r-{p}', env=env)
            mounts.append(m)
            took = []
            for k in range(files):
                t = time.monotonic()
                with open(m.path / f'f{k}', 'rb', buffering=0) as f:
                    assert os.pread(f.fileno(), len(data), 0) == data, f'wrong bytes in f{k}'
                took.append((time.monotonic() - t) * 1000)
            took.sort()
            print(f'small_read: pass {p}: median {statistics.median(took):.3f} ms, mean {statistics.fmean(took):.3f} '
                  f'ms, p99 {took[len(took) * 99 // 100]:.3f} ms, total {sum(took) / 1000:.2f} s', flush=True)
    finally:
        for m in mounts:
            m.closing = True
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
