#!/usr/bin/env python3
"""Compare the largest-piece follow-up with the earlier exact K365 cells."""
import json
from pathlib import Path
from statistics import median
import sys

raw = Path(sys.argv[1])

def load(name):
    return [json.loads(line) for line in (raw / name).read_text().splitlines() if line.strip()]

historic = (
    load("tcp-first4-first4.jsonl")
    + load("tcp-first16-first16.jsonl")
    + load("tcp-decision-decision.jsonl")
)
followup = load("tcp-largest-largest.jsonl")
print("| Request KiB | Largest-piece median | Earlier K365 median [min, max] | Median difference |")
print("| ---: | ---: | ---: | ---: |")
for size in (4096, 16384, 65536, 102400):
    old = [r["throughput_gib_s"] for r in historic
           if r["size"] == size and r["writers"] == 1 and r["flavor"] == "k365"]
    new = [r["throughput_gib_s"] for r in followup
           if r["size"] == size and r["writers"] == 1 and r["flavor"] == "largest"]
    assert len(old) == len(new) == 5
    print(f"| {size // 1024} | {median(new):.3f} | "
          f"{median(old):.3f} [{min(old):.3f}, {max(old):.3f}] | "
          f"{100 * (median(new) / median(old) - 1):+.1f}% |")
