#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/k339/k339-drive-fdatasync.py RUN_ID (authorized Linux XFS fixture). Page: docs/status/2026-12/drive-fdatasync-floor.md.
"""Measure buffered append + fdatasync on two existing, isolated XFS volumes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time


PREALLOC = 4 * 1024**3
SECOND = 10**9
CELLS = {
    "one": ((0, False),),
    "one-prealloc": ((0, True),),
    "same-drive": ((0, False), (0, False)),
    "split-drive": ((0, False), (1, False)),
}


def inspect_slot(slot, run):
    mount = subprocess.check_output(
        ["findmnt", "-M", str(slot), "-n", "-o", "TARGET,SOURCE,FSTYPE"], text=True
    ).strip().split()
    if len(mount) != 3 or mount[0] != str(slot) or mount[2] != "xfs":
        raise RuntimeError(f"not an exact XFS mount: {slot}")
    device = Path(mount[1]).name
    if not re.fullmatch(r"nvme\d+n\d+", device):
        raise RuntimeError(f"not a direct NVMe namespace: {mount}")
    if not os.access(slot, os.W_OK) or any((slot / name).exists() for name in ("m1", "m2", run)):
        raise RuntimeError(f"unsafe or occupied slot: {slot}")
    serial = subprocess.check_output(
        ["lsblk", "-dn", "-o", "SERIAL", mount[1]], text=True
    ).strip()
    if not serial:
        raise RuntimeError(f"missing serial for {device}")
    return device, serial


def diskstats(devices):
    counters = {}
    for row in Path("/proc/diskstats").read_text().splitlines():
        fields = row.split()
        if fields[2] in devices:
            if len(fields) < 20:
                raise RuntimeError(f"missing block flush counters: {fields[2]}")
            counters[fields[2]] = [int(fields[18]), int(fields[19])]
    if set(counters) != set(devices):
        raise RuntimeError("missing or changed diskstats device identity")
    return counters


def preallocate(fd):
    # FALLOC_FL_KEEP_SIZE reserves unwritten extents without advancing EOF.
    libc = ctypes.CDLL(None, use_errno=True)
    fallocate = libc.fallocate
    fallocate.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_longlong, ctypes.c_longlong)
    fallocate.restype = ctypes.c_int
    if fallocate(fd, 1, 0, PREALLOC) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    if os.fstat(fd).st_size != 0 or os.fstat(fd).st_blocks * 512 < PREALLOC:
        raise RuntimeError("keep-size fallocate did not reserve the requested space")


def stream(fd, payload, gate, timing, reserved):
    gate.wait()
    start, deadline = timing
    total = 0
    durations = []
    while time.monotonic_ns() < deadline:
        if reserved and total + len(payload) > reserved:
            raise RuntimeError("stream exceeds verified preallocation")
        if os.pwrite(fd, payload, total) != len(payload):
            raise OSError("short record write")
        flush_start = time.monotonic_ns()
        os.fdatasync(fd)
        durations.append(time.monotonic_ns() - flush_start)
        total += len(payload)
    end = time.monotonic_ns()
    if not durations or os.fstat(fd).st_size != total:
        raise RuntimeError("empty stream or size mismatch")
    durations.sort()
    n = len(durations)
    return {"syncs": n, "bytes": total, "elapsed_s": (end - start) / SECOND,
            "syncs_per_s": n * SECOND / (end - start),
            "p50_ms": durations[math.ceil(.5 * n) - 1] / 10**6,
            "p99_ms": durations[math.ceil(.99 * n) - 1] / 10**6}


def run_cell(roots, devices, size, arm, rep, seconds):
    handles = []
    specs = CELLS[arm]
    items = []
    try:
        for number, (disk, prealloc) in enumerate(specs, 1):
            path = roots[disk] / f"r{rep}-{size}-{arm}-s{number}.bin"
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            handles.append(fd)
            if prealloc:
                preallocate(fd)
            os.fdatasync(fd)
            items.append((path, fd, disk, PREALLOC if prealloc else 0))
        gate = threading.Event()
        timing = []
        payload = os.urandom(size)
        with ThreadPoolExecutor(len(items)) as pool:
            jobs = [pool.submit(stream, fd, payload, gate, timing, reserved)
                    for _, fd, _, reserved in items]
            stamp = time.monotonic_ns()
            try:
                before = diskstats(devices)
            except BaseException:
                timing.extend([stamp, stamp])
                gate.set()
                raise
            start = time.monotonic_ns()
            timing.extend([start, start + seconds * SECOND])
            gate.set()
            streams = [job.result() for job in jobs]
            after = diskstats(devices)
            wall = (time.monotonic_ns() - stamp) / SECOND
        for item, stats in zip(items, streams):
            path, _, disk, reserved = item
            stats.update(file=str(path), device=devices[disk], reserved_bytes=reserved)
        block = {}
        for device in devices:
            completed = after[device][0] - before[device][0]
            flush_ms = after[device][1] - before[device][1]
            if min(completed, flush_ms) < 0:
                raise RuntimeError("diskstats counter regressed")
            block[device] = {"flushes": completed, "flush_ms": flush_ms,
                             "flushes_per_s": completed / wall,
                             "ms_per_flush": flush_ms / completed if completed else None}
        return {"record_bytes": size, "arm": arm, "repeat": rep, "streams": streams,
                "diskstats_wall_s": wall, "devices": block}
    finally:
        for fd in handles:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    args = parser.parse_args()
    if not re.fullmatch(r"k339-drive-sync-[\w-]+", args.run):
        parser.error("invalid private run name")
    slots = [Path("/data1/12"), Path("/data1/13")]
    devices, serials = zip(*(inspect_slot(slot, args.run) for slot in slots))
    if len(set(devices)) != 2 or len(set(serials)) != 2:
        raise RuntimeError("slots are not on distinct physical drives")
    roots = [slot / args.run for slot in slots]
    for root in roots:
        root.mkdir(mode=0o700)
    print(json.dumps({"roots": [str(root) for root in roots], "devices": devices,
                      "serials": serials, "seconds": 10}), flush=True)
    for rep in (1, 2, 3):
        sizes = (512, 4096, 65536) if rep != 2 else (65536, 4096, 512)
        arms = tuple(CELLS) if rep != 2 else tuple(reversed(CELLS))
        for size in sizes:
            for arm in arms:
                print(json.dumps(run_cell(roots, devices, size, arm, rep, 10)), flush=True)
                time.sleep(1)


if __name__ == "__main__":
    main()
