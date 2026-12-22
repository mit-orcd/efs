# Run: python3.9 scripts/evidence/k310/k310-observer-workload.py {prime,write,verify} MOUNT NAME {1,4} [--device DEVICE]. Page: docs/status/2026-12/client-scaling-k310.md.
"""Held observer workload with per-file syscall intervals and disk deltas."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import struct
import threading
import time

MIB = 1 << 20
BLOCKS = 4096
PATTERNS = 16

def patterns(name, worker):
    randomizer = random.Random(f'{name}/{worker}')
    return [bytearray(randomizer.randbytes(MIB)) for _ in range(PATTERNS)]

def payload(bufs, block):
    buf = bufs[block % PATTERNS]
    struct.pack_into('<Q', buf, 0, block)
    return buf

def disk_sample(device, records=None):
    records = Path('/proc/diskstats').read_text() if records is None else records
    matching = [line.split()[3:] for line in records.splitlines()
                if len(line.split()) >= 14 and line.split()[2] == device]
    if len(matching) != 1:
        raise ValueError(f'expected one diskstats record for {device}')
    values = matching[0]
    return dict(at_ns=time.monotonic_ns(), sectors_written=int(values[6]), busy_ms=int(values[9]))


def disk_delta(before, after):
    duration = (after['at_ns'] - before['at_ns']) / 1e9
    sectors = after['sectors_written'] - before['sectors_written']
    busy = after['busy_ms'] - before['busy_ms']
    if duration <= 0 or sectors < 0 or busy < 0:
        raise ValueError('invalid diskstats interval or counter reset')
    return dict(seconds=duration, mib_written=sectors * 512 / MIB,
                mib_s=sectors * 512 / MIB / duration, busy_share=busy / 1000 / duration)


def write_cell(directory, name, workers, blocks, device):
    directory.mkdir()
    start_disk = []
    anchor = []

    def start_clock():
        start_disk.append(disk_sample(device))
        anchor.append((time.monotonic_ns(), time.time_ns()))

    ready = threading.Barrier(workers, action=start_clock, timeout=120)

    def write_file(worker):
        data = patterns(name, worker)
        fd = os.open(directory/f'worker-{worker}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        writes = []
        try:
            ino = os.fstat(fd).st_ino
            ready.wait()
            for block in range(blocks):
                buffer = payload(data, block)
                start = time.monotonic_ns()
                count = os.write(fd, buffer)
                end = time.monotonic_ns()
                if count != MIB:
                    raise OSError(f'short write worker={worker} block={block}')
                writes.append((block*MIB, start, end))
            start_sync = time.monotonic_ns()
            os.fsync(fd)
            end_sync = time.monotonic_ns()
        finally:
            start_close = time.monotonic_ns()
            os.close(fd)
            end_close = time.monotonic_ns()
        return dict(worker=worker, inode=ino, tid=threading.get_native_id(), writes=writes,
                    fsync_ns=(start_sync,end_sync), close_ns=(start_close,end_close))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        times = list(pool.map(write_file, range(workers)))
    end_disk = disk_sample(device)
    first_write = min(t['writes'][0][1] for t in times)
    last_close = max(t['close_ns'][1] for t in times)
    assert start_disk[0]['at_ns'] <= first_write <= last_close <= end_disk['at_ns']
    return dict(bytes_written=workers*blocks*MIB, workers=workers,
                bytes_per_worker=blocks*MIB, device=device, elapsed_ns=last_close-first_write,
                first_write_ns=first_write, last_close_ns=last_close, anchor_ns=anchor[0],
                disk_before=start_disk[0], disk_after=end_disk, disk=disk_delta(start_disk[0],end_disk),
                writer_records=times)

def verify_file(directory, name, worker):
    data = patterns(name, worker)
    path = directory/f'worker-{worker}'
    assert path.stat().st_size == BLOCKS*MIB, path
    with path.open('rb', buffering=0) as stream:
        for block in range(BLOCKS):
            expected = payload(data, block)
            actual = stream.read(MIB)
            if actual != expected:
                raise ValueError(f'content mismatch {path} block {block}')
        assert stream.read(1) == b'', path
    return dict(verified_bytes=BLOCKS*MIB, checked_worker=worker, blocks=BLOCKS)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prime','write','verify'))
    parser.add_argument('mount', type=Path)
    parser.add_argument('name')
    parser.add_argument('workers', type=int, choices=(1,4))
    parser.add_argument('--device', default='nvme13n1')
    args = parser.parse_args()
    assert os.path.ismount(args.mount)
    assert args.name == Path(args.name).name and args.name not in ('.','..')
    directory = args.mount / args.name
    if args.action == 'verify':
        result = verify_file(directory, args.name, args.workers-1)
    else:
        result = write_cell(directory, args.name, args.workers, 1 if args.action=='prime' else BLOCKS, args.device)
    print(json.dumps(result))

if __name__=='__main__':
    main()
