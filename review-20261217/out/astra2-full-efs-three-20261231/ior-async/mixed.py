"""Bounded buffered-I/O check on a single, already mounted EFS client.

Run on a fresh directory, then verify on the same path after remount. Each run
retains eleven data files and one 128 KiB file. Reader and copy inputs are
written and synced before timing, so reads may hit the mount's cache. The hot
reader opens an independent descriptor and only reads between a completed
fsync and the next overwrite. This exercises same-mount visibility only.
"""
import argparse
import hashlib
import json
import math
import os
import struct
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MIB = 1 << 20
CHUNK = 128 << 10
COPY = 64 << 10
SYNC = 8 * MIB
BLOCKS = (COPY, CHUNK, MIB) * 2
CLOCK = time.monotonic_ns


def payload(root, label, size):
    key = (root.name + "/" + label).encode()
    block = hashlib.shake_128(key).digest(4096)
    return bytearray(block * (size // len(block)))


def stamp(buf, pos):
    # Identify each 4 KiB page by its file-specific bytes and logical offset.
    for i in range(0, len(buf), 4096):
        struct.pack_into("<Q", buf, i, pos + i)


def timed(stats, op, call, *args):
    start = CLOCK()
    value = call(*args)
    if stats is not None:
        stats[op].append(CLOCK() - start)
    return value


def put(f, buf, offset, stats, op):
    n = timed(stats, op, os.pwrite, f.fileno(), buf, offset)
    if n != len(buf):
        raise IOError(f"short write {f.name} at {offset}, {n}/{len(buf)}")


def get(f, buf, offset, stats, op):
    data = timed(stats, op, os.pread, f.fileno(), len(buf), offset)
    if data != buf:
        raise IOError(f"data mismatch {f.name} at {offset}, {len(data)}/{len(buf)} bytes")
    return data


def write_file(root, name, size, step, stats):
    buf = payload(root, name, step)
    with (root / name).open("xb", buffering=0) as f:
        for pos in range(0, size, step):
            stamp(buf, pos)
            put(f, buf, pos, stats, f"write_{step // 1024}k")
            if (pos + step) % SYNC == 0 or pos + step == size:
                timed(stats, "writer_fsync", os.fsync, f.fileno())


def read_file(root, name, size, stats, op):
    buf = payload(root, "source" if name == "copy" else name, CHUNK)
    with (root / name).open("rb", buffering=0) as f:
        for pos in range(0, size, CHUNK):
            stamp(buf, pos)
            get(f, buf, pos, stats, op)


def copy_file(root, size, stats):
    buf = payload(root, "source", COPY)
    with (root / "source").open("rb", buffering=0) as src, (root / "copy").open("xb", buffering=0) as dst:
        for pos in range(0, size, COPY):
            stamp(buf, pos)
            data = get(src, buf, pos, stats, "copy_read_64k")
            put(dst, data, pos, stats, "copy_write_64k")
            if (pos + COPY) % SYNC == 0 or pos + COPY == size:
                timed(stats, "copy_fsync", os.fsync, dst.fileno())


def distribution(values):
    values.sort()
    n = len(values)

    def ms(q):
        return round(values[math.ceil(q * n) - 1] / 1e6, 6)

    return dict(n=n, p50=ms(.5), p95=ms(.95), max=ms(1))


def exercise(root, size, generations):
    root.mkdir()
    for name in ("seed0", "seed1", "seed2", "source"):
        write_file(root, name, size, MIB, None)
    write_file(root, "hot", CHUNK, CHUNK, None)

    def hot(writer, stats):
        with (root / "hot").open("r+b" if writer else "rb", buffering=0) as f:
            ready.wait()
            for generation in range(1, generations + 1):
                buf = payload(root, f"hot-{generation}", CHUNK)
                stamp(buf, generation * CHUNK)
                if writer:
                    put(f, buf, 0, stats, "hot_write_128k")
                    timed(stats, "hot_fsync", os.fsync, f.fileno())
                handoff.wait()
                if not writer:
                    get(f, buf, 0, stats, "hot_read_128k")
                handoff.wait()

    def worker(i):
        stats = defaultdict(list)
        try:
            if i < 2:
                hot(i == 0, stats)
            else:
                ready.wait()
                if i == 2:
                    copy_file(root, size, stats)
                elif i < 6:
                    read_file(root, f"seed{i - 3}", size, stats, "reader_128k")
                else:
                    write_file(root, f"out{i - 6}", size, BLOCKS[i - 6], stats)
            return CLOCK(), stats
        except BaseException:
            handoff.abort()
            ready.abort()
            raise

    n = 6 + len(BLOCKS)
    starts = []
    ready = threading.Barrier(n, action=lambda: starts.append(CLOCK()))
    handoff = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=n) as pool:
        jobs = [pool.submit(worker, i) for i in range(n)]
    # Surface the original I/O error rather than a peer's aborted barrier.
    for job in jobs:
        exc = job.exception()
        if exc and not isinstance(exc, threading.BrokenBarrierError):
            raise exc
    results = [job.result() for job in jobs]
    stats = defaultdict(list)
    for _, record in results:
        for key, values in record.items():
            stats[key].extend(values)
    elapsed = (max(end for end, _ in results) - starts[0]) / 1e9
    copy_s = (results[2][0] - starts[0]) / 1e9
    # Wall rates count one copy stream on each side, plus synchronized hot I/O.
    reads = (4 * size + generations * CHUNK) / MIB
    writes = ((len(BLOCKS) + 1) * size + generations * CHUNK) / MIB
    return dict(seconds=elapsed, read_MiB=reads, write_MiB=writes,
                read_MiBs=reads / elapsed, write_MiBs=writes / elapsed,
                copy_MiBs=(size / MIB) / copy_s, copy_seconds=copy_s,
                ops_ms={k: distribution(v) for k, v in stats.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--mib", type=int, default=128)
    parser.add_argument("--local-smoke", action="store_true", help="allow a tiny ordinary directory test")
    args = parser.parse_args()
    root = args.directory
    if not 1 <= args.mib <= (4 if args.local_smoke else 128):
        parser.error("per-file size out of range")
    if not args.local_smoke and not root.parent.is_mount():
        parser.error("directory must be a direct child of a mounted filesystem")
    if root.is_symlink() or root.name in ("", ".", ".."):
        parser.error("invalid test directory")
    size = args.mib * MIB
    generations = max(1, size // SYNC)
    names = ["source", "copy", "seed0", "seed1", "seed2"] + [f"out{i}" for i in range(len(BLOCKS))]
    result = dict(mode=args.mode, mib_per_file=args.mib, generations=generations,
                  retained_MiB=(len(names) * size + CHUNK) / MIB, directory=root.name)
    if args.mode == "run":
        result.update(exercise(root, size, generations))
    if sorted(f.name for f in root.iterdir()) != sorted(names + ["hot"]):
        raise IOError("missing or unexpected directory entries")
    for name in names + ["hot"]:
        f = root / name
        if f.is_symlink() or not f.is_file() or f.stat().st_size != (CHUNK if name == "hot" else size):
            raise IOError(f"invalid file {f}")
    if args.mode == "verify":
        stats = defaultdict(list)
        start = CLOCK()
        for name in names:
            read_file(root, name, size, stats, "verify_128k")
        buf = payload(root, f"hot-{generations}", CHUNK)
        stamp(buf, generations * CHUNK)
        with (root / "hot").open("rb", buffering=0) as f:
            get(f, buf, 0, stats, "verify_128k")
        elapsed = (CLOCK() - start) / 1e9
        result.update(seconds=elapsed, verified_files=len(names) + 1,
                      verify_MiBs=result["retained_MiB"] / elapsed,
                      ops_ms={k: distribution(v) for k, v in stats.items()})
    print(json.dumps(dict(ok=True, **result), sort_keys=True))


if __name__ == "__main__":
    main()
