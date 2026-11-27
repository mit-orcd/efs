#!/usr/bin/env python3
"""Total the full-grant waits in a retained tests/test_ao_readdir_live.py fixture.

usage: stall_windows.py CAPTURE...
CAPTURE is the output of, run inside the fixture `efs-ao-live-*`:
    grep -H . evidence/*.log
A "window" is the union of the apply-sleep/read-sleep lines that slept at least 380 ms, i.e.
a waiter that ran its whole 400 ms grant. Phase times come from the daemon start stamps and
the mount's "fuse serving" line. lines_inside counts log lines of any process stamped inside a
window, 10 ms clear of both edges; busy_at_window_end counts refused creates logged within 10 ms
of a window's end. Stamps are the log writer's, taken when the line is written.
"""
import datetime
import re
import sys

for path in sys.argv[1:]:
    waits, stamps, starts, ready, refused, said = [], [], [], None, [], []
    for line in open(path, errors='replace'):
        text = line.rstrip('\n').partition(':')[2]
        start = re.match(r'==== start (\d+\.\d+)', text)
        if start:
            starts.append(float(start[1]))
            continue
        m = re.match(r'(20\d\d-\S+?)Z (.*)', text)
        if not m:
            continue
        at = datetime.datetime.fromisoformat(m[1] + '+00:00').timestamp()
        stamps.append(at)
        slept = re.search(r'(?:apply|read)-sleep us=(\d+)', m[2])
        if slept and int(slept[1]) >= 380000:
            waits.append((at - int(slept[1]) / 1e6, at))
        if m[2].startswith('fuse serving'):
            ready = at
        if re.search(r'create .*rc=-13', m[2]):
            refused.append(at)
        if not m[2].startswith('telemetry: overflow'):
            said.append(at)
    if not starts or ready is None:
        sys.exit(f'{path}: no daemon start stamp or no "fuse serving" line')
    starts.sort()
    fourth = starts[-1]
    windows = []
    for a, b in sorted(waits):
        if windows and a <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], b)
        else:
            windows.append([a, b])
    inside = sum(a + 0.01 < at < b - 0.01 for at in said for a, b in windows)
    at_end = sum(any(abs(at - b) <= 0.01 for _, b in windows) for at in refused)
    print(f'{path} total_s {max(stamps) - starts[0]:.2f} formation_s {ready - starts[0]:.2f} '
          f'mount_to_4th_start_s {fourth - ready:.2f} after_s {max(stamps) - fourth:.2f} '
          f'full_grant_waits {len(waits)} windows {len(windows)} '
          f'window_s {sum(b - a for a, b in windows):.2f} lines_inside {inside} '
          f'create_refused_busy {len(refused)} busy_at_window_end {at_end}')
