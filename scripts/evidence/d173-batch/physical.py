#!/usr/bin/env python3
"""Reduce one restored D173 capture, one physical host per voter.

Use a separate invocation for each capture. The new files are reductions
of the raw data in the same evidence directory. No access to a live store.
"""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import statistics

import analyze
from analyze import require
import compare
import follower
import placement


def check_members(directory):
    for i in range(1, 4):
        exit_log = (directory / f"exit-efs{i}.txt").read_text()
        require(all(s in exit_log.splitlines() for s in
                    ("outcome=orderly", "metadata_persist=done", "rc=0")), ("exit", i))
        data = (directory / f"n{i}.bin").read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        require(f"{digest}  n{i}.bin" in exit_log.splitlines(), ("event file", i))
        counts = re.findall(r"d173 trace complete n=(\d+)", exit_log)
        require(len(counts) == 1 and int(counts[0]) * analyze.ROW.size == len(data),
                ("incomplete event stream", i))
        obs = json.loads((directory / f"n{i}.last").read_text().split("batch-obs ")[1])
        require(obs["counters"]["sync_error"] == obs["counters"]["rotate"] == 0,
                ("sync error or rotation", i))
    before = (directory / "ready.txt").read_text()
    after = (directory / "post.txt").read_text()
    leaders = re.findall(r"leaders group0=node(\d+) group2=node(\d+)", before + "\n" + after)
    require(len(leaders) == 6 and len(set(leaders)) == 1, "inconsistent leader placement")


def check_clients(directory, cases):
    totals = {}
    for first, end, label in cases:
        check = (directory / (label + "-check.log")).read_text()
        starts = re.findall(r"first (\d+) listed 1000 distinct 1000 expected 1000 plan ok", check)
        require(sorted(map(int, starts)) == list(range(first, end, 1000)), ("name plan", label))
        sums = [0] * 6
        for client in (("pairA", "pairB") if label == "pair" else (label,)):
            log = (directory / (client + ".log")).read_text()
            row = re.findall(r"^admission calls=(\d+) begins=(\d+) waits=(\d+) "
                             r"create_ns=(\d+) begin_ns=(\d+) wait_ns=(\d+)$", log, re.M)
            require(len(row) == 1, ("admission record", client))
            sums = [v + int(x) for v, x in zip(sums, row[0])]
        n, begins, waits, elapsed, admission, sleep = sums
        require(n == end - first and begins >= n and 0 <= sleep <= admission <= elapsed,
                ("admission counters", label))
        totals[label] = dict(calls=n, begins=begins, waits=waits, call_ns=elapsed,
                             admission_ns=admission, wait_ns=sleep)
    return totals


def maintenance(log):
    """Estimate GC pass intervals on this member's monotonic clock only."""
    offsets, passes = [], []
    for line in log.read_text().splitlines():
        obs = re.search(r'batch-obs \{"mono_us":(\d+)', line)
        gc = re.search(r'raft-host: gc-pass ms=(\d+) orphan=(\d+)', line)
        if not (obs or gc):
            continue
        stamp = datetime.fromisoformat(line.split()[0].replace("Z", "+00:00"))
        wall = round(stamp.timestamp() * 1_000_000)
        if obs:
            offsets.append(wall - int(obs[1]))
        if gc:
            passes.append((wall, int(gc[1]) * 1000, int(gc[2]) * 1000))
    if not offsets:
        return None, []
    offset = round(statistics.median(offsets))
    return max(offsets) - min(offsets), [
        (end - offset - length, end - offset, orphan) for end, length, orphan in passes
    ]


def view_intervals(directory, member):
    """Join a write lock acquisition to the observed hold on that view."""
    scans, writes = [], []
    raw = (directory / f"n{member}.bin").read_bytes()
    for kind, now, tag, start, end, group, value, same in analyze.ROW.iter_unpack(raw):
        if kind != ord("X") or tag not in (4, 5):
            continue
        require(start <= end <= now and same == 1, ("view or clock", member, tag))
        if tag == 5:
            scans.append((start, end, group, value))
        else:
            writes.append((start, end, group, value))
    scans.sort()
    writes.sort()
    for sequence in (scans, writes):
        require(all(x[1] <= y[0] for x, y in zip(sequence, sequence[1:])),
                ("overlapping intervals", member))
    return scans, writes


def overlap_us(start, end, spans):
    return sum(max(0, min(end, b) - max(start, a)) for a, b, *_ in spans)


def delays(directory):
    """Report mean stages for the slowest 1% and long leader waits.

    A slow operation is a file, not a distinct stall. Several entries can
    share one frame. Coarse log overlap cannot establish lock contention.
    """
    def records(name):
        with (directory / (name + ".tsv")).open() as stream:
            yield from csv.DictReader(stream, delimiter="\t")

    clocks = {n: maintenance(directory / f"n{n}.log") for n in range(1, 4)}
    views = {n: view_intervals(directory, n) for n in range(1, 4)}
    by_file = {r["file"]: r for r in records("creates")}
    seen, arms = set(), {"solo": [], "pair": []}
    for row in records("followers"):
        if row["arm"] not in arms or row["chosen"] != "1":
            continue
        c = by_file[row["file"]]
        require(row["file"] not in seen and c["workers"] == row["arm"] and
                all(c[k] == row[k] for k in ("leader", "group", "index", "append_quorum",
                                             "append_peer")), ("file join", row["file"]))
        seen.add(row["file"])
        row["end"] = int(c["first_peer_us"])
        arms[row["arm"]].append(row)

    result = {}
    for label, rows in arms.items():
        require(len(rows) == 10000, ("delay population", label))
        slow = sorted(rows, key=lambda r: (-int(r["append_quorum"]), int(r["file"])))[:100]
        fields = ("append_quorum", "to_outbox", "prior_window", "follower_wait",
                  "sync", "leader_wait", "transport")
        long = [r for r in rows if int(r["leader_wait"]) >= 10000]
        matches, distinct = 0, set()
        direct = []
        discovery_matches = set()
        long_writes = set()
        for r in long:
            member = int(r["leader"])
            scans, writes = views[member]
            start = r["end"] - int(r["leader_wait"])
            intervals = []
            for a, b, g, index in writes:
                if a < r["end"] and b > start:
                    intervals.append((max(a, start), min(b, r["end"])))
                    if b - a >= 10000:
                        long_writes.add((member, g, index, b - a, overlap_us(a, b, scans)))
            if overlap_us(start, r["end"], scans) >= 5000:
                discovery_matches.add(int(r["file"]))
            common = sum(overlap_us(a, b, scans) for a, b in intervals)
            held = sum(b - a for a, b in intervals)
            require(common <= held <= int(r["leader_wait"]), "overlap accounting")
            direct.append((int(r["file"]), member, int(r["leader_wait"]), held, common))
        for r in long:
            member = int(r["leader"])
            start = r["end"] - int(r["leader_wait"])
            for a, b, orphan in clocks[member][1]:
                if min(b, r["end"]) - max(a, start) >= 5000:
                    matches += 1
                    distinct.add((member, a, b, orphan))
                    break
        result[label] = dict(
            slowest_100_mean_us={f: statistics.mean(int(r[f]) for r in slow) for f in fields},
            max_quorum_us=int(slow[0]["append_quorum"]),
            file_member_wait_write_discovery_us=direct if any(s for s, _ in views.values()) else None,
            discovery_overlap_ge_5ms=len(discovery_matches),
            apply_blocked_ge_5ms=sum(common >= 5000 for _, _, _, _, common in direct),
            writes_member_group_index_duration_overlap_us=sorted(long_writes),
            leader_wait_ge_10ms=len(long), overlapping_gc_ge_5ms=matches,
            matched_member_start_end_orphan_us=sorted(distinct),
            clock_spread_us={n: clocks[n][0] for n in {int(r["leader"]) for r in rows}})
    return result


def summarize_rates(directory):
    """Validate five unique rounds, count start skew in the elapsed span."""
    scale = "scale" in directory.name
    names = ("1x16", "2x8", "4x8") if scale else ("1x32", "2x16")
    arms = {name: {} for name in names}
    offset = int((directory / "filebase.txt").read_text())
    hz = int((directory / "hz.txt").read_text())
    target = "1" if directory.name[2] == "g" else "3"
    for point in ("ready", "post"):
        report = (directory / f"{point}.txt").read_text()
        require(report.count(f"leaders group0=node1 group2=node{target}") == 3 and
                report.count("voters=0x7") == 6, ("placement", point))
    for i in range(1, 4):
        receipt = (directory / f"exit-efs{i}.txt").read_text().splitlines()
        require({"outcome=orderly", "metadata_persist=done", "rc=0"}.issubset(receipt),
                ("exit", i))
        snapshot = json.loads((directory / f"n{i}.last").read_text().split("batch-obs ")[1])
        require(snapshot["counters"]["sync_error"] == 0, ("sync failure", i))
    for line in (directory / "arms.txt").read_text().splitlines():
        round_id, arm, _, ticks, base = line.split()
        require(round_id in set("abcde") and round_id not in arms[arm] and int(base) == offset,
                ("round or offset", line))
        prefix = f"{round_id}-{arm}"
        check = (directory / (prefix + "-check.log")).read_text()
        ids = re.findall(r"first (\d+) listed 1000 distinct 1000 expected 1000 plan ok", check)
        require(sorted(map(int, ids)) == list(range(offset, offset + 16000, 1000)),
                ("name check", prefix))
        offset += 16000
        clients = int(arm.split("x")[0])
        n = 16000 // clients
        intervals, call, admit, sleep = [], 0, 0, 0
        for j in range(clients):
            item = f"{prefix}-{j}"
            intervals.append(compare.client_window(directory, item, n))
            if scale:
                log = (directory / (item + ".log")).read_text()
                rows = re.findall(r"^admission calls=(\d+) begins=(\d+) waits=\d+ "
                                  r"create_ns=(\d+) begin_ns=(\d+) wait_ns=(\d+)$", log, re.M)
                require(len(rows) == 1, ("missing counters", item))
                count, begins, c, a, w = map(int, rows[0])
                require(count == begins == n and 0 <= w <= a <= c and c > 0, ("counters", item))
                call, admit, sleep = call + c, admit + a, sleep + w
        starts, ends = zip(*intervals)
        span = max(ends) - min(starts)
        require(span > 0 and all(b > a for a, b in intervals), ("duration", prefix))
        row = dict(rate=16000 / span, skew_ms=(max(starts) - min(starts)) * 1000,
                   voter1_cpu_us=int(ticks) * 1e6 / hz / 16000)
        if scale:
            row.update(call_ms=call / 16e9, admission_ms=admit / 16e9,
                       wait_ms=sleep / 16e9, admission_pct=100 * admit / call)
        arms[arm][round_id] = row
    result = {}
    for arm, runs in arms.items():
        require(set(runs) == set("abcde"), ("rounds", arm))
        med = {k: statistics.median(r[k] for r in runs.values()) for k in runs["a"]}
        result[arm] = dict(medians=med, runs=runs)
    return result


def main(directory):
    base = int((directory / "filebase.txt").read_text())
    require(base >= 0 and base % 1000 == 0, "unaligned file base")
    check_members(directory)
    cases = [(lo + base, hi + base, label) for lo, hi, label in analyze.FOLLOWER]
    totals = check_clients(directory, cases)
    saved = analyze.FOLLOWER[:]
    try:
        # Both modules reference the same list for the selected capture.
        analyze.FOLLOWER[:] = cases
        follower.main(directory)
    finally:
        analyze.FOLLOWER[:] = saved
    by_node = placement.reduce_run(directory, host_of=lambda member: member)
    for name, obj in (("admission", totals), ("placement", by_node),
                      ("delays", delays(directory))):
        (directory / (name + ".json")).write_text(json.dumps(obj, indent=2) + "\n")
    with (directory / "compare.tsv").open("w", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["capture", "arm", "creates/s", "partial", "timer", "other",
                         "extra_entries", "quorum", "quorum_p99", *compare.STAGES])
        writer.writerows(compare.rows(directory))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--rates", action="store_true", help="reduce a rep or scale directory")
    args = parser.parse_args()
    if args.rates:
        print(json.dumps(summarize_rates(args.directory), indent=2))
    else:
        main(args.directory)
