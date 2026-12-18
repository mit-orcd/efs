#!/usr/bin/env python3
"""Validate and summarize A11-MIXED trials, matched within each transport."""
from collections import defaultdict
import json
import sys
from pathlib import Path
from statistics import median

GIB = 1 << 30
PREFIX = 1 << 20
SIZES = [4096, 16384, 65536, 102400]
ARMS = ["plain", "largest"]


def delta(row):
    before = row["before"]["commits"]
    after = row["after"]["commits"]
    if set(before) != set(after):
        raise ValueError(f"Raft groups changed: {row['tag']}")
    return sum(int(end) - int(before[group]) for group, end in after.items())


def load(raw, transport, phase, writers_list):
    path = raw / f"{transport}-campaign-{phase}.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    mixed = phase.endswith("mixed")
    rounds = 1 if phase == "diag-largest" else 5
    expected = [
        (size, writers, pair, flavor)
        for size in ([4096] if mixed else SIZES)
        for writers in writers_list for pair in range(1, rounds + 1)
        for flavor in (ARMS if pair % 2 else ARMS[::-1])
    ]
    actual = [(r["size"], r["writers"], r["pair"], r["flavor"]) for r in rows]
    if actual != expected:
        raise ValueError(f"missing, duplicate or out-of-order results: {path}")
    for row in rows:
        count = row["writers"]
        verified = (GIB + PREFIX) * count if mixed else GIB
        if (row["transport"] != transport or row["phase"] != phase
                or row["bytes"] != (GIB * count if mixed else GIB)
                or row["verified_bytes"] != verified or row["verified_files"] != count
                or row["degraded_ack_log_count"] or len(row["samples"]) != count):
            raise ValueError(f"verification or controls missing: {row['tag']}")
        if mixed and any(s["prefix_calls"] != 11 or s["write_calls"] != 262144 for s in row["samples"]):
            raise ValueError(f"mixed write geometry differs: {row['tag']}")
    return rows


def range_text(values, digits):
    return f"{median(values):.{digits}f} [{min(values):.{digits}f}, {max(values):.{digits}f}]"


def compare_spread(plain, candidate, digits):
    reference = median(plain)
    observed = median(candidate)
    spread = max(plain) - min(plain)
    position = "inside plain range" if min(plain) <= observed <= max(plain) else "outside plain range"
    effect = observed - reference
    verdict = "within spread" if abs(effect) <= spread else "above spread" if effect > 0 else "below spread"
    return f"{verdict} ({effect:+.{digits}f}, spread {spread:.{digits}f}), {position}"


def summarize(raw, transports):
    print("| Transport | Workload | Request KiB | Writers | Plain GiB/s median [min,max] | Largest-piece GiB/s median [min,max] | Paired median change | Absolute median change vs plain spread | Timed commits/GiB plain→largest |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |")
    diagnostics = []
    for transport in transports:
        workers = (4,8) if transport == "tcp" else (1,)
        for phase in ("mixed", "largest"):
            rows = load(raw, transport, phase, workers)
            diag = load(raw, transport, "diag-" + phase, workers)
            cells = defaultdict(lambda: defaultdict(list))
            for row in rows:
                cells[(row["size"], row["writers"])][row["flavor"]].append(row)
            for (size, writers), arms in cells.items():
                plain, candidate = (arms[flavor] for flavor in ARMS)
                p, c = ([r["throughput_gib_s"] for r in arm] for arm in (plain,candidate))
                paired = median(y / x - 1 for x,y in zip(p,c))
                verdict = compare_spread(p, c, 6)
                commits = [median(delta(r) / (r["bytes"] / GIB) for r in arm)
                           for arm in (plain,candidate)]
                print(f"| {transport} | {'mixed suffix' if phase == 'mixed' else 'uniform'} | "
                      f"{size // 1024} | {writers} | {range_text(p, 6)} | {range_text(c, 6)} | "
                      f"{paired:+.1%} | {verdict} | "
                      f"{commits[0]:.1f}→{commits[1]:.1f} |")
            diagnostics.extend(diag)

    clusters = defaultdict(lambda: defaultdict(list))
    for row in diagnostics:
        clusters[(row["transport"], row["phase"], row["size"],
                  row["writers"])][row["flavor"]].append(row)
    print("\n| Transport | Workload | Request KiB | Writers | Pairs | Plain REPORTs/GiB median [min,max] | Largest REPORTs/GiB median [min,max] | REPORT spread result | Largest suffix qualifications (total) | Largest suffix claims (total) | Largest prefix claims (total) | Diagnostic commits/GiB plain→largest |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |")
    for (transport, phase, size, writers), sides in clusters.items():
        plain, candidate = (sides[flavor] for flavor in ARMS)

        def report_rates(rows):
            return [row["diagnostic"]["record_reports"] * GIB / row["bytes"] for row in rows]

        p, c = report_rates(plain), report_rates(candidate)
        verdict = compare_spread(p, c, 3) if len(p) > 1 else "single diagnostic pair"
        suffix_qual = sum(r["diagnostic"].get("suffix_qualifications", r["diagnostic"]["qualified_chunks"]) for r in candidate)
        suffix_early = sum(r["diagnostic"].get("suffix_early_claims", r["diagnostic"]["early_flush_claims"]) for r in candidate)
        prefix_claims = sum(r["diagnostic"].get("prefix_early_claims", 0) for r in candidate)
        commits = [median(delta(r) * GIB / r["bytes"] for r in arm) for arm in (plain, candidate)]
        print(f"| {transport} | {phase} | {size // 1024} | {writers} | {len(p)} | "
              f"{range_text(p, 3)} | {range_text(c, 3)} | {verdict} | "
              f"{suffix_qual} | {suffix_early} | {prefix_claims} | {commits[0]:.1f}→{commits[1]:.1f} |")


if __name__ == "__main__":
    summarize(Path(sys.argv[1]), sys.argv[2:] or ["tcp", "rdma"])
