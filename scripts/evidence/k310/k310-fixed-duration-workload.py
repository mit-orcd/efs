#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/k310/k310-fixed-duration-workload.py plan OR cell MOUNT NAME ROW WORKERS ARM --released. Page: docs/status/2026-12/client-scaling-k310.md.
"""One mounted scaling cell. Execution requires a separate tracker release."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import stat
import threading
import time

ROWS = ("K310", "K311", "K314", "K315", "K316")
WORKERS = (1, 4, 16, 64)
CHUNK = 65536
BLOCK = 4096
SLOTS = 128
WARM_NS = 2_000_000_000
LIVE_NS = 10_000_000_000
COUNTER_CALLS = 128


def schedule():
    for repeat in (1, 2, 3):
        rows = ROWS if repeat != 2 else tuple(reversed(ROWS))
        workers = WORKERS if repeat != 2 else tuple(reversed(WORKERS))
        for row in rows:
            for count in workers:
                yield dict(arm="stock", repeat=repeat, row=row, workers=count)
    for row in ROWS:
        for count in WORKERS:
            yield dict(arm="counters", repeat=1, row=row, workers=count)


def timed_calls(operation, deadline, now=time.monotonic_ns):
    completed = late = index = 0
    while now() < deadline:
        operation(index)
        index += 1
        if now() <= deadline:
            completed += 1
        else:
            late += 1
    return completed, late, index


def full_write(fd, data, offset):
    if os.pwrite(fd, data, offset) != len(data):
        raise IOError("short write")


def run(mount, name, row, workers, arm):
    if not os.path.ismount(mount):
        raise ValueError("expected a verified live mount")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("fresh cohort name must use letters, digits, dash or underscore")
    root = Path(mount) / name
    root.mkdir()
    warm_start = []
    live_start = []
    warm = threading.Barrier(workers, action=lambda: warm_start.append(time.monotonic_ns()), timeout=180)
    live = threading.Barrier(workers, action=lambda: live_start.append(time.monotonic_ns()), timeout=180)

    def worker(index):
        payload = bytes([index+1]) * CHUNK
        path = root / f"worker-{index}"
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        written = set()
        width = BLOCK if row == "K315" else CHUNK
        try:
            if row in ("K310", "K314"):
                full_write(fd, payload, 0)
                os.fsync(fd)
            if row == "K310":
                def op(_):
                    if os.pread(fd, BLOCK, 0) != payload[:BLOCK]:
                        raise IOError("readback mismatch")
            elif row == "K314":
                def op(_):
                    attr = path.stat()
                    if attr.st_size != CHUNK or not stat.S_ISREG(attr.st_mode):
                        raise IOError("stat mismatch")
            else:
                def op(n):
                    slot = n % SLOTS
                    full_write(fd, payload[:width], slot * CHUNK)
                    written.add(slot)
                    if row == "K316" and (n+1) % 8 == 0:
                        os.fsync(fd)
            if arm == "stock":
                warm.wait()
                warm_count, warm_late, _ = timed_calls(op, warm_start[0] + WARM_NS)
                live.wait()
                count, late, _ = timed_calls(op, live_start[0] + LIVE_NS)
            else:
                for n in range(COUNTER_CALLS):
                    op(n)
                count, late, warm_count, warm_late = COUNTER_CALLS, 0, 0, 0
            if written:
                os.fsync(fd)
                for slot in sorted(written):
                    if os.pread(fd, width, slot * CHUNK) != payload[:width]:
                        raise IOError("final write readback mismatch")
            return count, late, warm_count, warm_late
        except BaseException:
            warm.abort()
            live.abort()
            raise
        finally:
            os.close(fd)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(worker, range(workers)))
    counts, late, warm_counts, warm_late = map(sum, zip(*results))
    return dict(arm=arm, row=row, workers=workers, calls=counts, late_calls=late,
                warm_calls=warm_counts, warm_late_calls=warm_late,
                warm_seconds=2 if arm=="stock" else None,
                measured_seconds=10 if arm=="stock" else None,
                counter_interval="process-lifetime" if arm=="counters" else None,
                verified=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    subs.add_parser("plan", help="print the schedule without touching a mount")
    cell = subs.add_parser("cell")
    cell.add_argument("mount")
    cell.add_argument("name")
    cell.add_argument("row", choices=ROWS)
    cell.add_argument("workers", type=int, choices=WORKERS)
    cell.add_argument("arm", choices=("stock", "counters"))
    cell.add_argument("--released", action="store_true")
    args = parser.parse_args()
    if args.action == "plan":
        for sample in schedule():
            print(json.dumps(sample))
        return
    if not args.released:
        parser.error("runtime held; a tracker release and exclusive fixture are required")
    try:
        print(json.dumps(run(args.mount, args.name, args.row, args.workers, args.arm)))
    except (OSError, ValueError, threading.BrokenBarrierError) as error:
        parser.exit(1, f"cell failed: {error}\n")


if __name__ == "__main__":
    main()
