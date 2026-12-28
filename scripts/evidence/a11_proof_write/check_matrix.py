#!/usr/bin/env python3
"""Validate expected completed cells without dropping failed/partial rounds."""
import argparse
from collections import Counter
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("raw", type=Path)
    ap.add_argument("group", choices=("first4", "first16", "decision", "rest", "largest", "diag-largest"))
    args = ap.parse_args()
    specs = {
        "first4": ("first4", (4096,), ("plain", "k365", "gate16")),
        "first16": ("first16", (16384,), ("plain", "k365", "gate16")),
        "decision": ("decision", (65536, 102400), ("plain", "k365", "gate16")),
        "rest": ("priority", (131072, 1048576), ("plain", "k365")),
        "largest": ("largest", (4096, 16384, 65536, 102400), ("plain", "largest")),
        "diag-largest": ("diag-largest", (4096, 16384, 65536, 102400), ("plain", "largest")),
    }
    phase, sizes, flavors = specs[args.group]
    is_largest = args.group in ("largest", "diag-largest")
    workers = (1,) if is_largest else (1, 4, 8)
    rounds = 1 if args.group == "diag-largest" else 5
    group = "largest" if is_largest else args.group
    for transport in (("tcp",) if is_largest else ("tcp", "rdma")):
        path = args.raw / f"{transport}-{group}-{phase}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        counts = Counter((r["size"], r["writers"], r["flavor"], r["pair"]) for r in rows)
        expected = Counter((size, writers, flavor, round_no)
                           for size in sizes for writers in workers
                           for flavor in flavors for round_no in range(1, rounds + 1))
        if counts != expected:
            raise ValueError(f"{transport} {phase} missing {expected-counts}, duplicate or unexpected {counts-expected}")
        order = [(size, writers, flavor, round_no)
                 for size in sizes for writers in workers
                 for round_no in range(1, rounds + 1)
                 for flavor in (flavors if round_no % 2 else flavors[::-1])]
        actual_order = [(r["size"], r["writers"], r["flavor"], r["pair"]) for r in rows]
        if actual_order != order:
            raise ValueError(f"{transport} {phase} did not alternate in the planned order")
        for row in rows:
            if row["transport"] != transport or row["bytes"] != 1 << 30:
                raise ValueError(f"mismatched transport or trial length: {row['tag']}")
            if row["verified_files"] != row["writers"] or len(row["samples"]) != row["writers"]:
                raise ValueError(f"missing verification/fsync observations: {row['tag']}")
            if row["degraded_ack_log_count"]:
                raise ValueError(f"degraded acknowledgement in healthy run: {row['tag']}")
            if row["phase"] == "diag-largest" and "qualified_chunks" not in row["diagnostic"]:
                raise ValueError(f"missing qualification counter: {row['tag']}")
        print(f"{transport} {phase}: {len(rows)} unique arms, "
              f"{sum(r['verified_files'] for r in rows)} second-mount file verifications")


if __name__ == "__main__":
    main()
