"""Reduce completed D173 captures. One row per directory and load, times in ms."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path


def client_window(directory, name, count):
    text = (directory / (name + ".log")).read_text()
    starts = re.findall(r"^start ([0-9.]+)", text, re.M)
    elapsed = re.findall(rf"^created {count} seconds ([0-9.]+)", text, re.M)
    if len(starts) != 1 or len(elapsed) != 1 or text.count("plan ok") != count // 1000:
        raise ValueError(f"incomplete client run {directory}/{name}")
    start = float(starts[0])
    return start, start + float(elapsed[0])


STAGES = ("append_peer", "to_outbox", "outbox", "follower_wait", "write",
          "sync_queue", "sync", "after_sync", "reply_outbox", "leader_wait",
          "transport", "other_group", "prior_window")


def rows(directory):
    reports = json.loads((directory / "follower.json").read_text())
    data = json.loads((directory / "results.json").read_text())
    for arm in ("solo", "pair", "oneA", "oneB"):
        clients = ("pairA", "pairB") if arm == "pair" else (arm,)
        count = 1000 if arm.startswith("one") else 10000
        intervals = [client_window(directory, name, count // len(clients)) for name in clients]
        # Both clients use the same machine's clock. Include their start skew.
        span = max(b for a, b in intervals) - min(a for a, b in intervals)
        copies = reports[arm]["counts"]
        peer = reports[arm]["first_peer_us"]
        timing = data[arm]["timing_us"]
        quorum = timing["append_quorum"]
        extra = sum(v["extra"] for v in copies.values())
        if (quorum["n"] != count or peer["append_peer"]["n"] != count or
                extra != timing["outbox"]["extra_copies"] or span <= 0):
            raise ValueError(f"inconsistent totals for {directory}/{arm}")
        yield [directory.name, arm, f"{count / span:.1f}",
               *(copies[k]["frames"] for k in ("partial", "timer", "other")), extra,
               *(f"{quorum[k]/1000:.3f}" for k in ("mean", "p99")),
               *(f"{peer[k]['mean']/1000:.3f}" for k in STAGES)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="+")
    out = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    out.writerow(["capture", "arm", "creates/s", "partial", "timer", "other",
                  "extra_entries", "quorum", "quorum_p99", *STAGES])
    for capture in parser.parse_args().captures:
        out.writerows(rows(capture))
