#!/usr/bin/env python3
"""Drive one mounted POSIX workload cell and write per-call CSV to stdout."""

import argparse
import concurrent.futures
import csv
import hashlib
import os
from pathlib import Path
import random
import sys
import threading
import time


def payload(stream, block, size, version):
    return hashlib.shake_128(f"{stream}:{block}:{version}".encode()).digest(size)


def worker(stream, args, directory, ready):
    block_size = args.size
    order = list(range(args.blocks))
    if args.operation.startswith("random"):
        random.Random(args.seed + stream).shuffle(order)
    path = directory / f"stream-{stream}"
    samples = []
    with path.open("x+b", buffering=0) as file:
        fd = file.fileno()
        for block in range(args.blocks):
            if os.pwrite(fd, payload(stream, block, block_size, 0),
                         block * block_size) != block_size:
                raise OSError("short setup write")
        os.fsync(fd)
        ready.wait(timeout=120)

        for block in order:
            offset = block * block_size
            if args.operation.endswith("read"):
                expected = payload(stream, block, block_size, 0)
                start = time.monotonic_ns()
                actual = os.pread(fd, block_size, offset)
                end = time.monotonic_ns()
                if actual != expected:
                    raise OSError(f"read mismatch at {path}:{offset}")
                count = len(actual)
            else:
                data = payload(stream, block, block_size, 1)
                if args.operation == "fsync":
                    if os.pwrite(fd, data, offset) != block_size:
                        raise OSError("short fsync preparation write")
                    start = time.monotonic_ns()
                    os.fsync(fd)
                    end = time.monotonic_ns()
                    count = 0
                else:
                    start = time.monotonic_ns()
                    count = os.pwrite(fd, data, offset)
                    end = time.monotonic_ns()
                    if count != block_size:
                        raise OSError("short timed write")
            samples.append((stream, block, start, end, count))
        os.fsync(fd)

    if not args.operation.endswith("read"):
        with path.open("rb", buffering=0) as file:
            for block in range(args.blocks):
                if file.read(block_size) != payload(stream, block, block_size, 1):
                    raise OSError(f"reopened data mismatch at {path}:{block}")
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new directory under the fixture mount")
    parser.add_argument("operation", choices=(
        "sequential-read", "random-read", "sequential-write", "random-write", "fsync"))
    parser.add_argument("size", type=int, choices=(4096, 131072, 1048576))
    parser.add_argument("streams", type=int, choices=(1, 8))
    parser.add_argument("--blocks", type=int, required=True)
    parser.add_argument("--seed", type=int, default=597)
    args = parser.parse_args()
    if args.blocks < 1:
        parser.error("--blocks must be positive")
    args.directory.mkdir()
    ready = threading.Barrier(args.streams)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.streams) as pool:
        futures = [pool.submit(worker, stream, args, args.directory, ready)
                   for stream in range(args.streams)]
        writer = csv.writer(sys.stdout)
        writer.writerow(("stream", "block", "start_ns", "end_ns", "returned_bytes"))
        for future in futures:
            writer.writerows(future.result())


if __name__ == "__main__":
    main()
