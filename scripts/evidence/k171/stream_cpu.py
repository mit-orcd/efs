#!/usr/bin/env python3
"""K171 (commit 5): what the flush threads cost on a pressured stream. Three loopback members and one mount with a
1 MiB dirty cache target; two threads each write 256 MiB in 1 MiB write()s to their own file, fsync() every 32 MiB.
Prints wall seconds and the efs-fuse process's user+system CPU seconds. From a built tree's root:
    make -j16 efs-fuse efs-mgmt tests/faults/efsd && python3 scripts/evidence/k171/stream_cpu.py"""
import mmap, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

MB, EACH = 1 << 20, 256


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k171-cpu-', dir=os.environ.get('TMPDIR')))
    env = {**os.environ, 'EFS_TRANSPORT': 'tcp'}
    c = k.Cluster(work, 'cpu', [1, 2, 3], env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = k.Mount(c, 1, 'writer', env={**env, 'EFS_DCACHE_BYTES': str(MB)})
        body = mmap.mmap(-1, MB)
        body.write(os.urandom(MB))
        failed = []

        def stream(name):
            try:
                fd = os.open(m.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                for i in range(EACH):
                    assert os.pwrite(fd, body, i * MB) == MB
                    if i % 32 == 31:
                        os.fsync(fd)
                os.close(fd)
            except BaseException as e:
                failed.append(f'{name}: {e!r}')

        def cpu():
            f = Path(f'/proc/{m.p.pid}/stat').read_text().rsplit(')', 1)[1].split()
            return (int(f[11]) + int(f[12])) / os.sysconf('SC_CLK_TCK')

        began, used = time.monotonic(), cpu()
        threads = [threading.Thread(target=stream, args=(n,)) for n in ('a', 'b')]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        print(f'wall_s={time.monotonic() - began:.2f} fuse_cpu_s={cpu() - used:.2f} bytes={2 * EACH}MiB '
              f'failed={failed}')
        m.close()
    finally:
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
