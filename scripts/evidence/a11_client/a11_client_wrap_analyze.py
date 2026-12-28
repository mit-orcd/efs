#!/usr/bin/env python3
"""Validate alternating pairs and join strictly attributable FUSE callbacks."""

import csv
from collections import defaultdict
import math
from pathlib import Path
import re
import statistics
import sys

BUCKETS = ("fuse_reply", "codec", "hash", "send", "receive", "poll", "metadata")
CELL = re.compile(r"(.+)-(\d+)-(\d+)-r([1-3])-(plain|wrapped)")


def percentile(values, q):
    return sorted(values)[math.ceil(q * len(values)) - 1]


def load_callbacks(path):
    by_file = defaultdict(list)
    with path.open() as file:
        for line in file:
            if not line.startswith("A11WRAP,"):
                continue
            _, operation, *fields = next(csv.reader([line]))
            inode, offset, size, start, end, *ticks = map(int, fields)
            if len(ticks) != len(BUCKETS) + 2:
                raise ValueError("invalid callback row")
            by_file[inode, operation].append((start, end, offset, size, ticks))
    return by_file


def join(row, operation, size, callbacks):
    start, end, inode, block = (int(row[k]) for k in ("start_ns", "end_ns", "inode", "block"))
    letter = "f" if operation == "fsync" else "r" if operation.endswith("read") else "w"
    pending = sorted(span for span in callbacks.get((inode, letter), ())
                     if start <= span[0] < end)
    if not pending or any(b[0] < a[1] for a, b in zip(pending, pending[1:])):
        return None
    if letter == "f":
        if len(pending) != 1:
            return None
    else:
        expected = block * size
        for _, _, offset, length, _ in sorted(pending, key=lambda span: span[2]):
            if offset != expected or length <= 0:
                return None
            expected += length
        if expected != (block + 1) * size:
            return None
    # The reply can wake the syscall before its userspace wrapper returns.
    # Do not clip a category without knowing its position within the callback.
    if any(left > right or right > end or sum(ticks[:-2]) > right - left
           for left, right, _, _, ticks in pending):
        return None
    totals = [sum(values) for values in zip(*(span[4] for span in pending))]
    residual = end - start - sum(totals[:-2])
    if residual < 0:
        return None
    return totals[:-2] + [residual] + totals[-2:]


def main(directory):
    callbacks = load_callbacks(directory / "wrapped.log")
    statuses = dict(line.split() for line in (directory / "matrix.tsv").read_text().splitlines())
    cells = defaultdict(dict)
    for name, status in statuses.items():
        operation, size, streams, round_id, variant = CELL.fullmatch(name).groups()
        size, streams = int(size), int(streams)
        with (directory / f"{name}.csv").open() as file:
            rows = list(csv.DictReader(file))
        if status != "0" or len(rows) != streams * 16:
            sys.stderr.write(f"{name} invalid: status={status} rows={len(rows)}\n")
            continue
        expected_return = 0 if operation == "fsync" else size
        if any(int(row["returned_bytes"]) != expected_return for row in rows):
            raise ValueError(f"{name}: wrong byte count")
        cells[operation, size, streams][int(round_id), variant] = rows
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("operation", "size", "streams", "paired_rounds", "plain_calls", "wrapped_calls",
                     "plain_p50_ns", "wrapped_p50_ns", "p50_overhead_percent", "plain_p95_ns",
                     "wrapped_p95_ns", "p95_overhead_percent", "joined", "disposition",
                     *(f"{name}_sum_ns" for name in (*BUCKETS, "residual", "flush", "commit"))))
    for (operation, size, streams), runs in cells.items():
        pairs = [r for r in (1, 2, 3) if (r, "plain") in runs and (r, "wrapped") in runs]
        if not pairs:
            continue
        plain, wrapped = [[row for r in pairs for row in runs[r, v]]
                          for v in ("plain", "wrapped")]
        plain_ns, wrapped_ns = ([int(row["end_ns"]) - int(row["start_ns"]) for row in side]
                                for side in (plain, wrapped))
        p50, w50 = map(statistics.median, (plain_ns, wrapped_ns))
        p95, w95 = (percentile(v, .95) for v in (plain_ns, wrapped_ns))
        h50, h95 = (100 * (w / p - 1) for p, w in [(p50, w50), (p95, w95)])
        joined = [part for row in wrapped if (part := join(row, operation, size, callbacks)) is not None]
        disposition = ("insufficient rounds" if len(pairs) != 3 else
                       "overhead exceeds 5%" if max(h50, h95) > 5 else
                       "no exact joins" if not joined else "joined subset")
        writer.writerow((operation, size, streams, len(pairs), len(plain), len(wrapped),
                         p50, w50, f"{h50:.2f}", p95, w95, f"{h95:.2f}", len(joined),
                         disposition, *(sum(v) for v in zip(*joined))))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
