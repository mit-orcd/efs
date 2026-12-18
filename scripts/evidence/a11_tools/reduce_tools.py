#!/usr/bin/env python3
"""Validate the A11-TOOLS matrix and render matched wall times and traces."""
import argparse
from itertools import zip_longest
import json
from pathlib import Path
from statistics import median

from tools_bench import ARMS, CELLS

GIB = 1 << 30
CHUNK = 128 << 10
TOOLS = ('cp', 'dd', 'tar', 'sync')


def times(rows, field):
    return [r[field] / 1e9 for r in rows]


def show(values, digits=3):
    return f"{median(values):.{digits}f} [{min(values):.{digits}f}, {max(values):.{digits}f}]"


def member_totals(row, key):
    before, after = (row[when]["members"] for when in ("before", "after"))
    return sum(after[node][key]["bytes"] - before[node][key]["bytes"] for node in before)


def valid(path, cells):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    wanted = [(stage, cell, arm, round_no) for stage, rounds in (("timed", 5), ("diag", 1))
              for cell in cells for round_no in range(1, rounds + 1)
              for arm in (ARMS if round_no % 2 else ARMS[::-1])]
    seen = [(r["stage"], r["cell"], r["arm"], r["round"]) for r in rows]
    for position, (expected, observed) in enumerate(zip_longest(wanted, seen), 1):
        if expected != observed:
            raise ValueError(f"incomplete or out-of-order matrix at arm {position}: "
                             f"expected {expected}, got {observed}; "
                             f"expected {len(wanted)} arms, got {len(seen)}")
    for row in rows:
        files, size = (324, 4 * 128 * (1 << 20) + 64 * (4+8+16+32+64)*1024) if row["cell"] == "tar" else (1, GIB)
        if (row["verified_files"], row["verified_bytes"]) != (files, size):
            raise ValueError(f"byte census differs for {row['tag']}")
        if row["degraded"] or row["member_errors"]:
            raise ValueError(f"guard failed for {row['tag']}")
    return rows


def read_versions(path):
    versions = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        tool = line.split(maxsplit=1)[0]
        if tool not in TOOLS or tool in versions or not any(marker in line for marker in ("GNU", "coreutils")):
            raise ValueError(f"unexpected tool version line: {line}")
        versions[tool] = line.replace("|", "\\|")
    if versions.keys() != set(TOOLS):
        raise ValueError(f"missing tool versions: {', '.join(sorted(set(TOOLS) - versions.keys()))}")
    return versions


def render_requests(rows, versions):
    print("## Tool versions and FUSE requests\n")
    print("| Tool | Version |")
    print("| --- | --- |")
    for tool in TOOLS:
        print(f"| {tool} | {versions[tool]} |")
    print("\nStock mount flags bypass the kernel page cache. These request counts come from "
          "the separate diagnostic triplet. The logical chunk size is 128 KiB.\n")
    print("| Job | Arm | FUSE write request histogram (bytes:count) | Below 128 KiB | Exactly 128 KiB | Above 128 KiB | FUSE read requests (bytes:count) | Fsync calls | Record REPORTs / records / bytes | Callback occupancy ms | Cluster PUT / GET bytes |")
    print("| --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: | --- | ---: |")
    for row in rows:
        if row["stage"] != "diag":
            continue
        trace = row["trace"]
        writes = ", ".join(f"{k}:{v}" for k, v in trace["write_sizes"].items())
        counts = [(int(key.split("/")[-1]), n) for key, n in trace["write_sizes"].items()]
        below = sum(n for size, n in counts if size < CHUNK)
        exact = sum(n for size, n in counts if size == CHUNK)
        above = sum(n for size, n in counts if size > CHUNK)
        reads = ", ".join(f"{k}:{v}" for k, v in trace["read_sizes"].items()) or "—"
        latency = ", ".join(f"{op} {ns / 1e6:.2f}" for op, ns in trace["callback_service_ns"].items())
        latency += f", REPORT {trace['report_service_ns'] / 1e6:.2f}"
        print(f"| {row['cell']} | {row['arm']} | {writes} | {below} | {exact} | {above} | {reads} | {trace['fsync_callbacks']} | "
              f"{trace['record_reports']} / {trace['report_records']} / {trace['report_bytes']} | "
              f"{latency} | {member_totals(row, 'put_chunk')} / {member_totals(row, 'get_chunk')} |")


def render_timings(rows, cells):
    print("\n## Matched wall times\n")
    print("| Job | Arm | Tool exit seconds median [min,max] | Through sync seconds median [min,max] | Paired time delta through sync | Absolute median difference vs plain spread |")
    print("| --- | --- | ---: | ---: | ---: | ---: |")
    for cell in cells:
        stage = [r for r in rows if r["cell"] == cell and r["stage"] == "timed"]
        plain = times([r for r in stage if r["arm"] == "plain"], "through_sync_ns")
        for arm in ARMS:
            group = [r for r in stage if r["arm"] == arm]
            end = times(group, "through_sync_ns")
            paired = median(e / p - 1 for e, p in zip(end, plain))
            print(f"| {cell} | {arm} | {show(times(group, 'tool_ns'))} | {show(end)} | "
                  f"{paired:+.2%} | {median(end)-median(plain):+.4f}s / "
                  f"{max(plain)-min(plain):.4f}s |")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("jsonl", type=Path)
    ap.add_argument("--versions", type=Path, help="defaults to versions.log next to the JSONL")
    ap.add_argument("--cells", nargs="+", choices=CELLS, default=CELLS)
    args = ap.parse_args()
    rows = valid(args.jsonl, args.cells)
    versions = read_versions(args.versions or args.jsonl.with_name("versions.log"))
    render_requests(rows, versions)
    render_timings(rows, args.cells)
