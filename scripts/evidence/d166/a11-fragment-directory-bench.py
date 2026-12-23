#!/usr/bin/env python3
# Run: python3.9 scripts/evidence/d166/a11-fragment-directory-bench.py --approved-path PATH. Page: docs/status/2026-12/astra-evidence-review-20261222.md @ 11bbb7c1a (review-only).
"""Run only after fresh tracker checkout and direct approval of --approved-path."""
import argparse
import collections
import os
from pathlib import Path
import random
import socket
import statistics
import subprocess
import time

ROOT = Path("/data1/14/a11-frag-dir-01a29a19")
SLOT = ROOT.parent


def name(index, generation=1):
    return f"00000001.0000000000000001.{index:08x}.0.{generation:016x}.0123456789abcdef"


def directory(base, index, leaf):
    return base / f"{index % 256:02x}" if leaf else base


def create(path):
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def missing(path):
    try:
        path.stat()
    except FileNotFoundError:
        return
    raise FileExistsError(path)


def measure(samples, key, action, *args):
    start = time.perf_counter_ns()
    action(*args)
    samples[key].append(time.perf_counter_ns() - start)


def run_cell(base, count, leaf, round_id):
    base.mkdir()
    samples = collections.defaultdict(list)
    order = list(range(count))
    random.Random(round_id).shuffle(order)
    created_leaves = set()
    for index in order:
        parent = directory(base, index, leaf)
        if parent not in created_leaves:
            start = time.perf_counter_ns()
            if leaf:
                parent.mkdir()
            create(parent / name(index))
            sync(parent)
            if leaf:
                sync(base)
            samples["first_use"].append(time.perf_counter_ns() - start)
            created_leaves.add(parent)
        else:
            create(parent / name(index))
    for index in order:
        parent = directory(base, index, leaf)
        path = parent / name(index)
        measure(samples, "lookup_first_pass", path.stat)
    for index in order:
        parent = directory(base, index, leaf)
        path = parent / name(index)
        fresh = parent / name(index, 2)
        measure(samples, "lookup_present", path.stat)
        measure(samples, "lookup_absent", missing, fresh)
        measure(samples, "create", create, fresh)
        measure(samples, "unlink", path.unlink)
        if index % 64 == 0:
            measure(samples, "directory_fsync", sync, parent)
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-path", required=True)
    args = parser.parse_args()
    if args.approved_path != str(ROOT) or socket.gethostname().split(".")[0] != "fcstor008":
        parser.error("requires approval of the exact path on fcstor008")
    mount = subprocess.check_output(
        ["findmnt", "-n", "-M", str(SLOT), "-o", "TARGET,SOURCE,FSTYPE"],
        text=True,
    ).split()
    if (len(mount) != 3 or mount[0] != str(SLOT) or mount[2] != "xfs"
            or SLOT.resolve() != SLOT or not os.access(SLOT, os.W_OK)):
        parser.error("the approved slot must be a writable XFS mount")
    ROOT.mkdir(mode=0o700)
    print(f"# mount={' '.join(mount)} root={ROOT}", flush=True)
    print("population,layout,round,operation,samples,p50_ns,p95_ns,p99_ns", flush=True)
    for count in (3072, 100000):
        for round_id in range(1, 11):
            for leaf in ((False, True) if round_id % 2 else (True, False)):
                layout = "leaf" if leaf else "flat"
                samples = run_cell(ROOT / f"{count}-{round_id}-{layout}", count, leaf, round_id)
                for operation, durations in samples.items():
                    ordered = sorted(durations)
                    size = len(ordered)
                    p95 = ordered[(95 * size + 99) // 100 - 1]
                    p99 = ordered[(99 * size + 99) // 100 - 1]
                    print(f"{count},{layout},{round_id},{operation},{size},"
                          f"{statistics.median(ordered)},{p95},{p99}", flush=True)


if __name__ == "__main__":
    main()
