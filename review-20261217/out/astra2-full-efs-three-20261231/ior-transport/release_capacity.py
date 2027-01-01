"""Summarize the two committed IOR series. All rates are decimal GB/s unless marked."""
import csv
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
CHUNK = 128 * 1024
TARGET = 2e9 / CHUNK


def read_rows(path):
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    index = {(r["arm"], r["case"], r["rep"]): r for r in rows}
    assert len(rows) == len(index)
    return index


def measure(directory):
    writes = read_rows(directory / "writes.csv")
    admissions = read_rows(directory / "admission.csv")
    groups = defaultdict(list)
    with (directory / "groups.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            groups[row["arm"], row["case"], row["rep"]].append(row)
    assert writes.keys() == admissions.keys() == groups.keys()
    for key, w in writes.items():
        arm = key[0]
        a = admissions[key]
        assert sorted(g["group"] for g in groups[key]) == ["0", "2"]
        assert all(int(g["tickets"]) == 32768 for g in groups[key])
        for field in ("send_ns", "batches", "batch_tickets", "singles", "tickets"):
            assert sum(int(g[field]) for g in groups[key]) == int(a[field])
        assert int(w["KiB"]) * 1024 == CHUNK
        assert int(w["attempts"]) == int(w["body_count"]) == int(a["tickets"]) == 65536
        assert int(w["pauses"]) == int(a["rpc_errors"]) == int(a["rejected"]) == 0
        count, tickets, singles = (int(a[k]) for k in ("batches", "batch_tickets", "singles"))
        assert count + singles == int(a["attempts"])
        assert tickets + singles == int(a["attempted_tickets"]) == int(a["tickets"])
        # send_ns counts a batch once. batch_ns charges its full duration to each ticket.
        send = int(a["send_ns"]) * 1e-9
        latency = send / count
        fill = tickets / count
        seconds = float(w["ior_seconds"])
        slots = len(groups[key]) * (1 if arm == "base" else 2)
        yield (arm, w["transport"]), dict(
            wall_MiBs=float(w["wall_MiBs"]), queue_ms=float(a["queue_ms"]),
            rpc_ms=float(a["rpc_ms"]), exchange_ms=float(a["exchange_ms"]),
            admit_ms=float(a["admit_ms"]), rpc_pct=100*float(a["rpc_ms"])/float(a["admit_ms"]),
            fragment_ms=float(w["mean_frag_ms"]), body_ms=float(w["mean_body_ms"]),
            bodies=float(w["mean_bodies_in_flight"]), batch_size=fill,
            batch_ms=1000*latency, active_batches=send/seconds,
            full_slots_GBs=slots*fill*CHUNK/latency/1e9,
            target_batch_size=TARGET*latency/slots, target_active_batches=TARGET*latency/fill,
            target_admissions=TARGET*float(a["admit_ms"])/1000,
            target_bodies=TARGET*float(w["mean_body_ms"])/1000,
            singles=singles)


def main():
    if len(sys.argv) not in (1, 3):
        sys.exit("Usage: release_capacity.py [admission_directory transport_directory]")
    directories = list(map(Path, sys.argv[1:])) or [HERE.parent / "ior-admission", HERE]
    by_series = defaultdict(list)
    for directory in directories:
        for series, row in measure(directory):
            by_series[series].append(row)
    assert len(by_series) == 8
    out = csv.writer(sys.stdout, lineterminator="\n")
    columns = [k for k in next(iter(by_series.values()))[0] if k != "singles"]
    out.writerow(["arm", "transport", *columns, "total_singles"])
    for series, rows in by_series.items():
        assert len(rows) == 3
        values = [f"{median(r[k] for r in rows):.3f}" for k in columns]
        out.writerow([*series, *values, sum(r["singles"] for r in rows)])


if __name__ == "__main__":
    main()
