#!/usr/bin/env python3
"""K211: what refused mount A's flush in a run of append_beside.py that failed without leaving an unapplied commit
(shapes below and past), on a tree patched by trace_hooks.py and hooks.py.

refusals.py DIR... (K190_TRACE directories: member1..3.log, mountA.log). For the first failed flush mount A logged,
counts the member lines about that file from 50 ms before the flush began to its failure: PREPAREs refused, the
intent a write met, and publish.c refusals by an append bound (with how many of those claims were past the bound).
Every member applies each PREPARE, so a count is up to three times the PREPAREs, less the lines dropped.
"""
import collections
import datetime
import re
import sys
from pathlib import Path


def stamp(line):
    when = datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f')
    return when.replace(tzinfo=datetime.timezone.utc).timestamp()


for run in sys.argv[1:]:
    mount = Path(run, 'mountA.log').read_text(errors='replace').splitlines()
    first = next(x for x in mount if 'report-sync-fail' in x or 'dcache-flush-fail' in x)
    ino = re.search(r'ino=(\d+)', first).group(1)
    ms = int(re.search(r'total_ms=(\d+)', first).group(1))
    end = stamp(first)
    start = end - ms / 1000 - 0.05
    count = collections.Counter()
    past = total = commit = 0
    for log in sorted(Path(run).glob('member*.log')):
        for line in log.read_text(errors='replace').splitlines():
            text = line[25:]
            if text.startswith('k190busy stage-commit'):
                commit += 1
            if f'ino={ino} ' not in line:
                continue
            at = re.search(r' t=([\d.]+)', line)  # the call's time where the line carries it, else the write's
            if not start <= (float(at.group(1)) if at else stamp(line)) <= end:
                continue
            bound = re.match(r'k190busy (open-append|append-bar) .*size=(\d+).*(?:watermark|bar)=(\d+)', text)
            if bound:
                count['publish.c refusal, ' + bound.group(1)] += 1
                total += 1
                past += int(bound.group(2)) > int(bound.group(3))
            elif text.startswith(('k211 write-check', 'k211 prepare-refused')):
                count[re.sub(r' ino=\d+| t=[\d.]+', '', text[5:]).strip()] += 1
    failed = sum('report-sync-fail' in x for x in mount)
    stuck = any('report-no-progress' in x for x in mount)
    print(f'== {run}: flush failed after {ms} ms, rc={first.rsplit("rc=", 1)[1]}, failed flushes {failed}, '
          f'report-no-progress logged {stuck}; refused applies of committed stages in the whole run {commit}')
    for key in sorted(count):
        print(f'   {count[key]:4} {key}')
    if total:
        print(f'   claims past their bound: {past} of {total} publish.c refusals')
