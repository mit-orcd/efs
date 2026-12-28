#!/usr/bin/env python3
"""Validate the mounted matrix CSVs and render per-call latency quantiles."""

import csv
import math
from pathlib import Path
import statistics
import sys

directory = Path(sys.argv[1])
statuses = dict(line.split() for line in (directory / "matrix.tsv").read_text().splitlines())
if len(statuses) != 30:
    raise ValueError(f"expected 30 cells, found {len(statuses)}")
print("| Operation | KiB | Streams | Calls | p50 | p95 | p99 |")
print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
for cell, status in statuses.items():
    operation, size, streams = cell.rsplit("-", 2)
    expected = 64 * int(streams)
    expected_return = 0 if operation == "fsync" else int(size)
    with (directory / f"{cell}.csv").open() as file:
        rows = list(csv.DictReader(file))
    if status != "0" or len(rows) != expected:
        raise ValueError(f"{cell}: status {status}, calls {len(rows)}, expected {expected}")
    if any(int(row["returned_bytes"]) != expected_return for row in rows):
        raise ValueError(f"{cell}: wrong byte count")
    elapsed = sorted((int(row["end_ns"]) - int(row["start_ns"])) / 1000 for row in rows)
    if elapsed[0] < 0:
        raise ValueError(f"{cell}: negative elapsed time")
    p95 = elapsed[math.ceil(.95 * expected) - 1]
    p99 = elapsed[math.ceil(.99 * expected) - 1]
    print(f"| {operation} | {int(size)//1024} | {streams} | {expected} | "
          f"{statistics.median(elapsed):.1f} | {p95:.1f} | {p99:.1f} |")
