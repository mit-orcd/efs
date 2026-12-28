#!/usr/bin/env python3
"""Join the separate TCP read and write matrices for the owner."""
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys

from reduce_tools import ARMS, CELLS, valid
from read_tools import TOOLS


def unit(size):
    divisor, suffix = (1 << 20, "MiB") if size >= 1 << 20 else (1 << 10, "KiB")
    return f"{size/divisor:g} {suffix}"


def describe(counts):
    if not counts:
        return ""
    most, count = counts.most_common(1)[0]
    if len(counts) == 1:
        return unit(most)
    if len(counts) == 2:
        second, second_count = counts.most_common(2)[1]
        label = "once" if second_count == 1 else f"×{second_count}"
        return f"{unit(most)} + {unit(second)} {label}"
    total = sum(counts.values())
    return f"{unit(most)} ({count/total:.1%}), {unit(min(counts))}–{unit(max(counts))} range"


def grouped_text(histograms, labels):
    values = [describe(histogram) for histogram in histograms]
    if len(set(values)) == 1:
        return values[0]
    return "; ".join(f"{label} {value or 'none'}" for label, value in zip(labels, values))


def write_info(rows, cell):
    diagnostics = [r for r in rows if r["stage"] == "diag" and r["cell"] == cell]
    writes, reads = [], []
    for r in diagnostics:
        hist = r["trace"]
        combined = Counter()
        for key, n in hist["write_sizes"].items():
            combined[int(key.split("/")[-1])] += n
        writes.append(combined)
        reads.append(Counter({int(k): n for k, n in hist["read_sizes"].items()}))
    requests = f"W {grouped_text(writes, ARMS)}"
    if any(reads):
        requests = f"R {grouped_text(reads, ARMS)}, {requests}"
    matched = [[r["through_sync_ns"] / 1e9 for r in rows
                if r["stage"] == "timed" and r["cell"] == cell and r["arm"] == arm]
               for arm in ARMS]
    plain, *candidates = matched
    changes = [median(c / p - 1 for p, c in zip(plain, trial)) for trial in candidates]
    return requests, *changes, max(plain) - min(plain)


def read_info(rows, tool):
    arms = ("plain", "part-a")
    diag = [r for r in rows if r["phase"] == "diag" and r["tool"] == tool]
    sizes = grouped_text([Counter(dict(r["histogram"])) for r in diag], arms)
    plain, candidate = ([r["elapsed_ns"] / 1e9 for r in rows
                         if r["phase"] == "timed" and r["tool"] == tool and r["arm"] == arm]
                        for arm in arms)
    rate = median(a / b - 1 for a, b in zip(plain, candidate))
    spread = 1 / min(plain) - 1 / max(plain)
    return sizes, rate, spread


def main(root):
    written = valid(root / "tcp-tools.jsonl", CELLS)
    read = [json.loads(line) for line in (root / "tcp-read-tools.jsonl").read_text().splitlines() if line.strip()]
    print("## Owner comparison\n")
    print("Changes are medians of five matched pairs. For reads, positive means more throughput. "
          "For writes, negative means less elapsed time through the requested sync. "
          "Plain spread is the maximum minus minimum across the matching controls. "
          "A dash marks an untested comparison.\n")
    print("| Tool and workload | Actual FUSE request sizes | Part A read rate change | Gate16 write elapsed change | Largest-piece write elapsed change | Plain spread |")
    print("| --- | --- | ---: | ---: | ---: | ---: |")
    for tool in TOOLS:
        sizes, rate, spread = read_info(read, tool)
        print(f"| {tool} | R {sizes} | {rate:+.2%} | — | — | {spread:.4f} GiB/s |")
    for cell in CELLS:
        requests, gate, largest, spread = write_info(written, cell)
        print(f"| {cell} | {requests} | — | {gate:+.2%} | {largest:+.2%} | {spread:.4f} s |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
