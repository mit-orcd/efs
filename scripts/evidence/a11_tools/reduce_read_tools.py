#!/usr/bin/env python3
"""Render actual read callback sizes and matched stock-tool timings."""
import json
from pathlib import Path
from statistics import median
import sys

from read_tools import ARMS, TOOLS


def render(rows, versions):
    expected = [(phase, tool, round_no, arm) for phase, rounds in (("timed", 5), ("diag", 1))
                for tool in TOOLS for round_no in range(1, rounds + 1)
                for arm in (ARMS if round_no % 2 else ARMS[::-1])]
    if [(r["phase"], r["tool"], r["round"], r["arm"]) for r in rows] != expected:
        raise ValueError("missing, repeated or non-alternating read measurement arms")
    if any(r["verified_source_bytes"] != 1 << 30 for r in rows):
        raise ValueError("unexpected verified source length")
    print("## Versions and observed FUSE reads\n")
    print("| Tool | Version | Arm | Read request sizes in bytes × callbacks | Member GET bytes |")
    print("| --- | --- | --- | --- | ---: |")
    for row in (r for r in rows if r["phase"] == "diag"):
        requests = ", ".join(f"{size} × {count}" for size, count in row["histogram"])
        fetched = sum(member["bytes"] for member in row["members"].values())
        print(f"| {row['tool']} | {versions[row['tool']]} | {row['arm']} | {requests} | {fetched} |")
    print("\n## Matched wall times\n")
    print("| Tool | Plain time median [min, max] (s) | Part A time median [min, max] (s) | Plain → Part A median GiB/s | Median paired rate change | Plain time spread (s) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for tool in TOOLS:
        plain, candidate = ([r["elapsed_ns"] / 1e9 for r in rows
                             if r["tool"] == tool and r["phase"] == "timed" and r["arm"] == arm]
                            for arm in ARMS)
        paired = median(a / b - 1 for a, b in zip(plain, candidate))
        groups = [f"{median(arm):.3f} [{min(arm):.3f}, {max(arm):.3f}]" for arm in (plain, candidate)]
        rates = [median(1 / value for value in arm) for arm in (plain, candidate)]
        print(f"| {tool} | {groups[0]} | {groups[1]} | {rates[0]:.4f} → {rates[1]:.4f} | {paired:+.2%} | {max(plain)-min(plain):.3f} |")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    rows = [json.loads(line) for line in (root / "tcp-read-tools.jsonl").read_text().splitlines() if line.strip()]
    versions = json.loads((root / "tcp-read-versions.json").read_text())
    render(rows, versions)
