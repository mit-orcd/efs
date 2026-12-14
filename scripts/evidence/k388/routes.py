#!/usr/bin/env python3
"""K388: which calls reach the mount while a write() of the same file is unanswered. From a built tree with
tests/faults/fullwait-client: python3 scripts/evidence/k388/routes.py (EFS_STORE_ROOT, EFS_MOUNT_ROOT set).
An O_DIRECT write is held in the mount (EFS_FAULT_U1_HOLD write-request), issued by pwrite() or by io_submit(); each
route then runs for 2 s. What the
mount received meanwhile is read from libfuse's own request log (-d): the opcodes, and /sys/fs/fuse "waiting"."""
import mmap, os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
from test_k236_cross_mount import Aio  # noqa: E402

MIB = 1024 * 1024
OTHER = 'import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY)\nprint(flush=True)\nsys.stdin.readline()\nos.pwrite(fd,b"p"*4096,4*1024*1024)'


def page(byte, size):
    m = mmap.mmap(-1, size)
    m.write(byte * size)
    return m


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k388r-')).resolve()
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = k.root / 'efsd'
    cluster = k.Cluster(work, 'k388r', (1, 2, 3), env)
    control, fifo, A = work / 'hold', work / 'hold.fifo', None
    os.mkfifo(fifo)
    try:
        for n in (1, 2, 3):
            cluster.start(n, join=None if n == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        normal = k.FUSE
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        try:
            A = k.Mount(cluster, 1, 'a', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)), extra_args=('-d',))
        finally:
            k.FUSE = normal
        waiting = Path(f'/sys/fs/fuse/connections/{os.minor(os.stat(A.path).st_dev)}/waiting')
        routes = ('pwrite-thread', 'pwrite-o-direct-thread', 'pwrite-process', 'ftruncate', 'fallocate',
                  'close', 'fsync', 'read-the-range', 'read-elsewhere')
        aio = Aio()
        for first_call, name in [(f, r) for f in ('pwrite', 'io_submit') for r in routes]:
            path = A.path / f'{first_call}-{name}'
            path.write_bytes(b'x' * (8 * MIB))
            held = os.open(path, os.O_WRONLY | os.O_DIRECT)
            fd = os.open(path, os.O_RDWR)
            direct = os.open(path, os.O_RDWR | os.O_DIRECT)
            spare = os.open(path, os.O_RDWR)
            child = None
            if name == 'pwrite-process':
                child = subprocess.Popen([sys.executable, '-c', OTHER, str(path)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True)
                child.stdout.readline()
            call = {'pwrite-thread': lambda: os.pwrite(fd, b'b' * 4096, 4 * MIB),
                    'pwrite-o-direct-thread': lambda: os.pwrite(direct, page(b'b', 4096), 4 * MIB),
                    'pwrite-process': lambda: (child.stdin.write('\n'), child.stdin.flush(), child.wait()),
                    'ftruncate': lambda: os.ftruncate(fd, 8 * MIB - 4096),
                    'fallocate': lambda: os.posix_fallocate(fd, 0, 8 * MIB),
                    'close': lambda: os.close(spare),
                    'fsync': lambda: os.fsync(fd),
                    'read-the-range': lambda: os.pread(fd, 4096, 0),
                    'read-elsewhere': lambda: os.pread(fd, 4096, 4 * MIB)}[name]
            Path(f'{fifo}.ready').unlink(missing_ok=True)
            control.write_text(f'write-request 0 {fifo}\n')
            first = threading.Thread(target=(lambda: os.pwrite(held, page(b'a', MIB), 0)) if first_call == 'pwrite'
                                     else (lambda: (aio.submit(held, [(b'a' * MIB, 0)]), aio.results(1))), daemon=True)
            first.start()
            end = time.monotonic() + 30
            while not Path(f'{fifo}.ready').exists():
                assert time.monotonic() < end, f'{name}: the first write was never held'
                time.sleep(.01)
            seen, before = len(A.logp.read_text(errors='replace')), int(waiting.read_text())
            second = threading.Thread(target=call, daemon=True)
            second.start()
            time.sleep(2)
            text = A.logp.read_text(errors='replace')[seen:]
            ops = re.findall(r'unique: \d+, opcode: (\w+)', text)
            now, done = int(waiting.read_text()), not second.is_alive()
            release = os.open(fifo, os.O_WRONLY)
            os.write(release, b'G')
            os.close(release)
            first.join(60)
            second.join(60)
            after = re.findall(r'unique: \d+, opcode: (\w+)', A.logp.read_text(errors='replace')[seen:])
            print(f'ROUTE {first_call} {name}: while held: opcodes {ops} waiting {before}->{now} returned={done}; '
                  f'by the end: {after}', flush=True)
            for x in (held, fd, direct, *(() if name == 'close' else (spare,))):
                os.close(x)
        path = A.path / 'mmap'
        path.write_bytes(b'x' * MIB)
        fd = os.open(path, os.O_RDWR)
        try:
            mmap.mmap(fd, MIB, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
            print('ROUTE mmap-shared: mapped', flush=True)
        except OSError as e:
            print(f'ROUTE mmap-shared: mmap() fails, errno {e.errno} ({e.strerror}): no writeback route', flush=True)
        os.close(fd)
    finally:
        if A:
            A.close()
        cluster.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
