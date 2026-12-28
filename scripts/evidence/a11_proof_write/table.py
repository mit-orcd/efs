#!/usr/bin/env python3
"""Render proof timing and diagnostic evidence as Markdown tables."""
import argparse
import json
from pathlib import Path
from statistics import median

from reduce import commits, percentile


def arm_columns(rows, plain):
    values = [row["throughput_gib_s"] for row in rows]
    fsync = [entry["fsync_ns"] / 1e6 for row in rows for entry in row["samples"]]
    pairs = [row["throughput_gib_s"] / plain[row["pair"]] - 1 for row in rows
             if row["pair"] in plain]
    plain_values = list(plain.values())
    verdict = "—"
    if rows[0]["flavor"] != "plain" and plain_values:
        effect = median(values) - median(plain_values)
        spread = max(plain_values) - min(plain_values)
        verdict = "gain" if effect > spread else "loss" if effect < -spread else "within spread"
    return [
        f"{len(rows)}", f"{median(values):.3f} [{min(values):.3f}, {max(values):.3f}]",
        f"{100 * median(pairs):+.1f}%" if pairs else "—", verdict,
        "/".join(f"{percentile(fsync, p):.2f}" for p in (.50, .95, .99)),
        str(median(commits(row) for row in rows)),
        str(sum(row["degraded_ack_log_count"] for row in rows)),
    ]


def cell(rows):
    result = {}
    for row in rows:
        tag = (row["transport"], row["phase"], row["size"], row["writers"])
        result.setdefault(tag, []).append(row)
    return result


def format_table(rows, diagnostics):
    phase_for_diagnostic = {
        "diag": "first4", "diag16": "first16", "diag-decision": "decision",
        "diag-largest": "largest",
    }
    reports = {
        (row["transport"], phase_for_diagnostic[row["phase"]],
         row["size"], row["writers"], row["flavor"]):
            row["diagnostic"]["record_reports"]
        for row in diagnostics
    }
    print("| Transport | Phase | Request | Writers | Arm | Rounds | GiB/s median [min, max] | Paired vs plain | Beyond plain spread | fsync p50/p95/p99 ms | Commits/GiB median | Diagnostic REPORTs/GiB | Degraded ACK log count |")
    print("| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |")
    for tag, group in sorted(cell(rows).items()):
        plain = {row["pair"]: row["throughput_gib_s"] for row in group if row["flavor"] == "plain"}
        for flavor in ("plain", "k365", "gate16", "largest"):
            arms = [row for row in group if row["flavor"] == flavor]
            if arms:
                labels = [tag[0], tag[1], str(tag[2]), str(tag[3]), flavor]
                metrics = arm_columns(arms, plain)
                metrics.insert(-1, str(reports.get((*tag, flavor), "—")))
                print("| " + " | ".join(labels + metrics) + " |")



def gate_table(rows):
    print("\n| Transport | Request | Writers | Plain median | K365 median [min, max] | Gate16 median | Gate vs K365 | Difference ≤ K365 spread | Inside K365 range |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |")
    for tag, group in sorted(cell(rows).items()):
        samples = {
            flavor: [row["throughput_gib_s"] for row in group if row["flavor"] == flavor]
            for flavor in ("plain", "k365", "gate16")
        }
        if not all(samples.values()):
            continue
        comparison = samples["k365"]
        stock, baseline, gate = [median(samples[side]) for side in ("plain", "k365", "gate16")]
        spread = max(comparison) - min(comparison)
        print(f"| {tag[0]} | {tag[2]} | {tag[3]} | {stock:.3f} | "
              f"{baseline:.3f} [{min(comparison):.3f}, {max(comparison):.3f}] | "
              f"{gate:.3f} | {100 * (gate / baseline - 1):+.1f}% | "
              f"{'yes' if abs(gate - baseline) <= spread else 'no'} | "
              f"{'yes' if min(comparison) <= gate <= max(comparison) else 'no'} |")

def diag_table(rows):
    print("| Transport | Request | Writers | Arm | Write calls | Piece-completed chunks | Early claims | Largest-rule qualifications | Record REPORTs | REPORT records | Commits | PUT payload bytes |")
    print("| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for row in rows:
        diag = row["diagnostic"]
        members_before = row["before"]["members"]
        members_after = row["after"]["members"]
        puts = sum(members_after[h]["put_chunk"]["bytes"] -
                   members_before[h]["put_chunk"]["bytes"] for h in members_before)
        print("| " + " | ".join(map(str, [
            row["transport"], row["size"], row["writers"], row["flavor"],
            sum(s["write_calls"] for s in row["samples"]),
            diag["piece_completed_objects"], diag["early_flush_claims"], diag.get("qualified_chunks", "—"),
            diag["record_reports"], diag["report_records"], commits(row), puts,
        ])) + " |")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("paths", nargs="+", type=Path)
    args = ap.parse_args()
    rows = [json.loads(line) for path in args.paths
            for line in path.read_text().splitlines() if line.strip()]
    if any(row["writers"] != row["verified_files"] for row in rows):
        raise ValueError("unverified trial in supplied evidence")
    diagnostics = [row for row in rows if row["phase"].startswith("diag")]
    format_table([row for row in rows if not row["phase"].startswith("diag")], diagnostics)
    print()
    if decisions := [row for row in rows if row["phase"] in ("first16", "decision")]:
        gate_table(decisions)
    if diagnostics:
        diag_table(diagnostics)


if __name__ == "__main__":
    main()
