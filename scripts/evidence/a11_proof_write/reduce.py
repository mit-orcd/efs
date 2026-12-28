#!/usr/bin/env python3
"""Summarize verified K365 arms and paired changes from campaign JSONL."""
import argparse
import json
import math
from pathlib import Path
from statistics import median


def percentile(values, percentile):
    return sorted(values)[max(0, math.ceil(len(values) * percentile) - 1)]


def commits(row):
    before, after = row["before"]["commits"], row["after"]["commits"]
    if before.keys() != after.keys() or any(after[key] < value for key, value in before.items()):
        raise ValueError(f"unstable commit counters in {row['tag']}")
    return sum(after[key] - value for key, value in before.items())


def number(value):
    return f"{value:.3f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("results", nargs="+", type=Path)
    args = ap.parse_args()
    rows = [json.loads(line) for path in args.results
            for line in path.read_text().splitlines() if line.strip()]
    for row in rows:
        if row["verified_files"] != row["writers"]:
            raise ValueError(f"unverified run {row['tag']}")
    cases = {(row["transport"], row["phase"], row["size"], row["writers"])
             for row in rows}
    for transport, phase, size, writers in sorted(cases):
        print(transport, phase, size, writers)
        group = [row for row in rows if
                 (row["transport"], row["phase"], row["size"], row["writers"])
                 == (transport, phase, size, writers)]
        plain = {row["pair"]: row["throughput_gib_s"] for row in group
                 if row["flavor"] == "plain"}
        for flavor in ("plain", "k365", "gate16"):
            arms = [row for row in group if row["flavor"] == flavor]
            if not arms:
                continue
            values = [row["throughput_gib_s"] for row in arms]
            fsyncs = [sample["fsync_ns"] / 1e6 for row in arms for sample in row["samples"]]
            rate = median(values)
            paired = [row["throughput_gib_s"] / plain[row["pair"]] - 1 for row in arms
                      if row["pair"] in plain]
            print(flavor, f"n={len(arms)}",
                  f"GiB/s {number(rate)} [{number(min(values))}, {number(max(values))}]",
                  f"paired={number(100 * median(paired))}%" if paired else "paired=none",
                  f"fsync_ms={number(percentile(fsyncs,.50))}/{number(percentile(fsyncs,.95))}/{number(percentile(fsyncs,.99))}",
                  f"commits/GiB={median([commits(row) for row in arms])}",
                  f"degraded={sum(row['degraded_ack_log_count'] for row in arms)}")
            if phase.startswith("diag"):
                for row in arms:
                    calls = sum(s["write_calls"] for s in row["samples"])
                    fields = row["diagnostic"] | {"commits": commits(row)}
                    rates = {key: round(value / calls, 10) for key, value in fields.items()}
                    puts = [row["after"]["members"][host]["put_chunk"]["bytes"]
                            - row["before"]["members"][host]["put_chunk"]["bytes"]
                            for host in row["after"]["members"]]
                    print(f"  per GiB {fields} / per write {rates} / PUT bytes {puts}")


if __name__ == "__main__":
    main()
