#!/usr/bin/env python3
"""Summarize retained K753 runs without counting placement or shutdown elections."""

from collections import Counter
from pathlib import Path
import re
import sys

PHASE = re.compile(r"^K753 (workload-start|member-stop) (.+/n[123]\.log) bytes=(\d+)$", re.M)
LEADER = re.compile(rb"raft: group=(\d+) became leader term=(\d+)")
ROLE_LEADER = re.compile(rb"raft-obs: g(\d+) term \d+->(\d+) role \S+->LEADER\b")
DRAIN = re.compile(rb"\bdrain_max=(\d+)us\b")
HOLD = re.compile(rb"\bpump_hold_max=(\d+)us\b")
ERRNO = re.compile(r"\[Errno (\d+)\]")


def maximum(pattern, data):
    return max((int(value) for value in pattern.findall(data)), default=None)


def summarize(series_log):
    run = series_log.parent / "work"
    files = {}
    for phase, path, offset in PHASE.findall(series_log.read_text(errors="replace")):
        files.setdefault(Path(path), {})[phase] = int(offset)

    leaders = set()
    read_timeouts = Counter()
    drain = {}
    hold = {}
    bounded = 0
    for path, phases in files.items():
        if not path.is_file():
            continue
        data = path.read_bytes()
        drain[path.name] = maximum(DRAIN, data)
        hold[path.name] = maximum(HOLD, data)
        if phases.keys() >= {"workload-start", "member-stop"}:
            bounded += 1
            window = data[phases["workload-start"]:phases["member-stop"]]
            for pattern in (LEADER, ROLE_LEADER):
                leaders.update((int(group), int(term)) for group, term in pattern.findall(window))
            for line in window.splitlines():
                if b"admitted-read-timeout " in line or b"publication-read-timeout " in line:
                    read_timeouts[path.name] += 1
                    print(series_log.parent.name, path.name, line.decode(errors="replace"))

    counts = Counter(group for group, _ in leaders)
    print(series_log.parent.name, "bounded member logs", bounded, "of 3", "leader acquisitions by group",
          dict(sorted(counts.items())), "observed drain maxima (us)", drain,
          "observed pump hold maxima (us)", hold, "read timeout lines", dict(read_timeouts))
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
