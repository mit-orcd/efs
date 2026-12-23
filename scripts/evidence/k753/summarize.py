#!/usr/bin/env python3
"""Summarize retained K753 runs without counting placement or shutdown elections."""

from collections import Counter
from datetime import datetime
from pathlib import Path
import re
import sys

PHASE = re.compile(r"^K753 (workload-start|member-stop) (.+/n[123]\.log) bytes=(\d+)$", re.M)
PHASE_TIME = re.compile(r"^K753 (workload-start|member-stop) unix=([0-9.]+)$", re.M)
STAMP = re.compile(rb"^(\d{4}-\d\d-\d\dT[0-9:.]+)Z ")
LEADER = re.compile(rb"raft: group=(\d+) became leader term=(\d+)")
ROLE_LEADER = re.compile(rb"raft-obs: g(\d+) term \d+->(\d+) role \S+->LEADER\b")
DRAIN = re.compile(rb"\bdrain_max=(\d+)us\b")
OVERFLOW = re.compile(rb"telemetry: overflow=(\d+)")
HOLD = re.compile(rb"\bpump_hold_max=(\d+)us\b")
ERRNO = re.compile(r"\[Errno (\d+)\]")


def maximum(pattern, data):
    return max((int(value) for value in pattern.findall(data)), default=None)


def summarize(series_log):
    run = series_log.parent / "work"
    files = {}
    series_text = series_log.read_text(errors="replace")
    times = {phase: float(epoch) for phase, epoch in PHASE_TIME.findall(series_text)}
    for phase, path, offset in PHASE.findall(series_text):
        files.setdefault(Path(path), {})[phase] = int(offset)

    leaders = set()
    read_timeouts = Counter()
    drain = {}
    hold = {}
    overflow = {}
    bounded = 0
    for path, phases in files.items():
        if not path.is_file():
            continue
        data = path.read_bytes()
        if phases.keys() >= {"workload-start", "member-stop"} and times.keys() >= phases.keys():
            bounded += 1
            # Both bounds matter. A member's asynchronous sink can write the
            # tail of explicit placement after the client's byte-count marker.
            lines = []
            for line in data[phases["workload-start"]:phases["member-stop"]].splitlines():
                stamp = STAMP.match(line)
                if stamp is None:
                    continue
                event = datetime.fromisoformat(stamp[1].decode() + "+00:00").timestamp()
                if times["workload-start"] <= event <= times["member-stop"]:
                    lines.append(line)
            window = b"\n".join(lines)
            drain[path.name] = maximum(DRAIN, window)
            hold[path.name] = maximum(HOLD, window)
            overflow[path.name] = maximum(OVERFLOW, window)
            for pattern in (LEADER, ROLE_LEADER):
                leaders.update((int(group), int(term)) for group, term in pattern.findall(window))
            for line in window.splitlines():
                if b"admitted-read-timeout " in line or b"publication-read-timeout " in line:
                    read_timeouts[path.name] += 1
                    print(series_log.parent.name, path.name, line.decode(errors="replace"))

    counts = Counter(group for group, _ in leaders)
    print(series_log.parent.name, "bounded member logs", bounded, "of 3", "leader acquisitions by group",
          dict(sorted(counts.items())), "observed drain maxima (us)", drain,
          "observed pump hold maxima (us)", hold, "read timeout lines", dict(read_timeouts),
          "reported cumulative telemetry overflow", overflow)
    if files:
        member_log_dir = next(iter(files)).parent
        for mount_log in sorted(member_log_dir.glob("m[0-6].log")):
            with mount_log.open(errors="replace") as stream:
                for line in stream:
                    if "reply-eio call=" in line:
                        print(series_log.parent.name, mount_log.name, line.rstrip())
    for table in sorted((run / "results").glob("m*.tsv")):
        rows = table.read_text(errors="replace").splitlines()
        for row in rows:
            if re.search(r"\t(?:FAIL|NOTRUN)\t", row) or ERRNO.search(row):
                print(series_log.parent.name, table.name, row)
        if "# complete" not in rows:
            print(series_log.parent.name, table.name, "INCOMPLETE")


for log in sorted(Path(sys.argv[1]).glob("run-*/workload.log")):
    summarize(log)
