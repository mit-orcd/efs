#!/usr/bin/env python3
"""Measure a writer alone, remote path stats, a held peer descriptor and the subsequent sole writer.

Run on two existing EFS mounts of one private cluster. Use a fresh directory per run.
The measurements after the peer closes include any wait to regain exclusive caching.
Use the independent D48 IOR harness for multi-rank TCP/RDMA scaling.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time


def sample(phase, operation, count, byte_count, started):
    elapsed = time.monotonic_ns() - started
    print(json.dumps(dict(phase=phase, operation=operation, operations=count,
                          bytes=byte_count, elapsed_ns=elapsed,
                          mib_per_second=byte_count * 1e9 / (elapsed * 2**20) if byte_count else None)),
          flush=True)


def descriptors(stack, directory, count, flags):
    fds = []
    for i in range(count):
        fd = os.open(directory / str(i), flags, 0o600)
        stack.callback(os.close, fd)
        fds.append(fd)
    return fds


def measure(a, b, files, record_size, records):
    with ExitStack() as handles:
        owners = descriptors(handles, a, files, os.O_RDWR | os.O_CREAT | os.O_EXCL)
        # Distinct data in every timed overwrite. Construct it outside the timed sections.
        payloads = [hashlib.shake_256(f'k236-{i}'.encode()).digest(record_size)
                    for i in range(records)]
        length = records * record_size

        def write(phase, shift):
            start = time.monotonic_ns()
            for i in range(records):
                data = payloads[(shift + i) % records]
                for fd in owners:
                    n = os.pwrite(fd, data, i * record_size)
                    if n != record_size:
                        raise IOError(f'short write {n} at record {i}')
            sample(phase, 'pwrite', files * records, files * length, start)
            start = time.monotonic_ns()
            for fd in owners:
                os.fsync(fd)
            sample(phase, 'fsync', files, 0, start)

        def read(phase, fds, shift):
            start = time.monotonic_ns()
            for i in range(records):
                expected = payloads[(shift + i) % records]
                for fd in fds:
                    if os.pread(fd, record_size, i * record_size) != expected:
                        raise IOError(f'{phase}: incorrect bytes at record {i}')
            sample(phase, 'pread_and_verify', files * records, files * length, start)

        write('sole', 0)
        read('sole', owners, 0)
        for i, fd in enumerate(owners):
            if os.pwrite(fd, b'X', length) != 1:
                raise IOError(f'short extension of file {i}')
        start = time.monotonic_ns()
        sizes = [os.stat(b / str(i)).st_size for i in range(files)]
        sample('remote_path_stat_dirty', 'stat', files, 0, start)
        print(json.dumps(dict(phase='remote_path_stat_dirty', correct_sizes=sizes.count(length + 1),
                              files=files)), flush=True)
        start = time.monotonic_ns()
        for i in range(files):
            os.stat(b / str(i))
        sample('remote_path_stat_again', 'stat', files, 0, start)
        write('after_stat', 1)
        with ExitStack() as shared:
            start = time.monotonic_ns()
            peers = descriptors(shared, b, files, os.O_RDWR)
            sample('second_mount', 'open', files, 0, start)
            write('shared', 2)
            read('shared_peer', peers, 2)
            start = time.monotonic_ns()
        sample('second_mount', 'close', files, 0, start)
        write('after_last_peer_close', 3)
        read('after_last_peer_close', owners, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('owner', type=Path)
    parser.add_argument('peer', type=Path)
    parser.add_argument('--files', type=int, default=4)
    parser.add_argument('--record-size', type=int, choices=(47008, 1048576), default=47008)
    parser.add_argument('--records', type=int, default=64)
    args = parser.parse_args()
    if args.records < 4 or args.files < 1:
        parser.error('need at least four records and one file')
    if not all(os.path.ismount(p) for p in (args.owner, args.peer)) or args.owner.stat().st_dev == args.peer.stat().st_dev:
        parser.error('supply two distinct mount roots')
    own_dir = Path(tempfile.mkdtemp(prefix='k236-cost-', dir=args.owner))
    try:
        peer_dir = args.peer / own_dir.name
        if peer_dir.stat().st_ino != own_dir.stat().st_ino:
            raise ValueError('peer does not see the source directory inode')
        measure(own_dir, peer_dir, args.files, args.record_size, args.records)
    finally:
        shutil.rmtree(own_dir)


if __name__ == '__main__':
    main()
