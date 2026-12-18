#!/usr/bin/env python3
"""Validate expected completed cells without dropping failed/partial rounds."""
import argparse
from collections import Counter
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("raw", type=Path)
    ap.add_argument("group", choices=("first4", "first16", "decision", "rest"))
    args = ap.parse_args()
    specs = {
        "first4": ("first4", (4096,), ("plain", "k365", "gate16")),
        "first16": ("first16", (16384,), ("plain", "k365", "gate16")),
        "decision": ("decision", (65536, 102400), ("plain", "k365", "gate16")),
        "rest": ("priority", (131072, 1048576), ("plain", "k365")),
    }
    phase, sizes, flavors = specs[args.group]
    for transport in ("tcp", "rdma"):
        path = args.raw / f"{transport}-{args.group}-{phase}.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        counts = Counter((r["size"], r["writers"], r["flavor"], r["pair"]) for r in rows)
        expected = Counter((size, writers, flavor, round_no)
                           for size in sizes for writers in (1, 4, 8)
                           for flavor in flavors for round_no in range(1, 6))
        if counts != expected:
            raise ValueError(f"{transport} {phase} missing {expected-counts}, duplicate or unexpected {counts-expected}")
        for row in rows:
            if row["transport"] != transport or row["bytes"] != 1 << 30:
                raise ValueError(f"mismatched transport or trial length: {row['tag']}")
            if row["verified_files"] != row["writers"] or len(row["samples"]) != row["writers"]:
                raise ValueError(f"missing verification/fsync observations: {row['tag']}")
        print(f"{transport} {phase}: {len(rows)} unique arms, "
              f"{sum(r['verified_files'] for r in rows)} second-mount file verifications")


if __name__ == "__main__":
    main()
