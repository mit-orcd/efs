"""Bounded O_DIRECT isolation test on new private files only. No EFS, network or raw disk I/O."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import mmap
import os
import socket
import statistics
import sys
import threading
from time import monotonic_ns as ns, sleep, time_ns

from device import device_info, read_int

SLOT = Path('/data1/09')
HOST = socket.gethostname().split('.')[0].split('-')[0]
ROOT = SLOT / 'astra2-f3-20261231'
MIB = 1 << 20


def clock(path, temp):
    v = os.statvfs(SLOT)
    return dict(time=time_ns(), ns=ns(), stat=list(map(int, (path/'stat').read_text().split())),
                temp_mC=read_int(temp), free=v.f_frsize*v.f_bavail)


def run_case(root, label, size, lanes, files, allocate=False):
    per_worker = 544 * MIB // lanes // size
    total = size * lanes * per_worker
    path, temp = device_info(SLOT)
    base = root / label
    base.mkdir(mode=0o700)
    ready = threading.Barrier(lanes + 1, timeout=60)
    go = threading.Event()
    # Create all streams in separate directories, then write in parallel.
    def stream(i):
        prefix = base / str(i)
        prefix.mkdir(mode=0o700)
        flags = os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_DIRECT
        buf = mmap.mmap(-1, size)
        buf[:] = os.urandom(size)
        checkbuf = mmap.mmap(-1, size)
        def filename(j):
            return prefix / f'{j:06d}.dat'
        fd = None
        if not files:
            fd = os.open(filename(0), flags, 0o600)
            if allocate:
                os.posix_fallocate(fd, 0, per_worker*size)
        lat = []
        ready.wait()
        assert go.wait(10)
        for j in range(per_worker):
            if files:
                fd = os.open(filename(j), flags, 0o600)
            buf[:8] = j.to_bytes(8, 'little')
            before = ns()
            result = os.pwrite(fd, buf, 0 if files else j * size)
            lat.append(ns() - before)
            assert result == size
            if files:
                os.close(fd)
        done = ns()
        if not files:
            os.close(fd)
        return lat, done, buf, checkbuf, filename

    with ThreadPoolExecutor(lanes) as pool:
        futures = [pool.submit(stream, i) for i in range(lanes)]
        ready.wait()
        start = clock(path, temp)
        go.set()
        result = [f.result() for f in futures]
        end = clock(path, temp)
        elapsed = (max(r[1] for r in result)-start['ns']) / 1e9
        latencies = sorted(d for r in result for d in r[0])
        # Read every byte back directly outside the timed interval. Neither
        # this test nor its throughput makes any durability claim.
        for _, _, buf, checkbuf, filename in result:
            for j in range(per_worker):
                if files or j == 0:
                    fd = os.open(filename(j), os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECT)
                assert os.preadv(fd, [checkbuf], 0 if files else j*size) == size
                buf[:8] = j.to_bytes(8, 'little')
                assert buf[:] == checkbuf[:]
                if files or j == per_worker-1:
                    os.close(fd)
            buf.close()
            checkbuf.close()
    delta = [b-a for a,b in zip(start['stat'],end['stat'])]
    return dict(host=HOST, label=label, size=size, files=files, lanes=lanes, allocated=allocate,
                n=len(latencies), verified=total, seconds=round(elapsed,5), device=path.name,
                rate=round(total/MIB/elapsed,2), mean_ms=round(statistics.mean(latencies)/1e6,5),
                p99_ms=round(latencies[(99*len(latencies)-1)//100]/1e6,5),
                busy=round(delta[9]*1e6/(end['ns']-start['ns'])*100,2),
                block_ms=round(delta[7]/delta[4],5), start=start, end=end)


if __name__ == '__main__':
    if not __debug__ or os.geteuid() == 0 or HOST not in ('fcstor007','fcstor008','fcstor005'):
        raise SystemExit('Run as the slot owner with assertions enabled')
    os.umask(0o077)
    name = sys.argv[1]
    assert name in ('astra2-f3-slot09-20270101a', 'astra2-f3-slot09-20270101b')
    assert Path.cwd().resolve() == (Path.home() / 'orcd/scratch/efs' / name / HOST).resolve()
    assert SLOT.resolve() == SLOT and SLOT.is_mount() and os.access(SLOT, os.W_OK)
    assert ROOT.resolve() == ROOT and ROOT.is_dir() and ROOT.stat().st_uid == os.geteuid()
    root = ROOT / name
    path, temp = device_info(SLOT)
    assert clock(path,temp)['free'] > 128*1024*MIB
    root.mkdir(mode=0o700)
    for label, kib, n, many, alloc in [
        ('sequential-8a',68,8,False,False),
        ('fragments-8a',68,8,True,False),
        ('sequential-1',68,1,False,False),
        ('preallocated-8',68,8,False,True),
        ('sequential-large-8',1024,8,False,False),
        ('fragments-4',68,4,True,False),
        ('fragments-16',68,16,True,False),
        ('fragments-8b',68,8,True,False),
        ('sequential-8b',68,8,False,False)]:
        print(json.dumps(run_case(root,label,kib*1024,n,many,alloc)),flush=True)
        sleep(.25)
