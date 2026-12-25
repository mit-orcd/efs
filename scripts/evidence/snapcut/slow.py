#!/usr/bin/env python3
"""usage: slow.py RUNDIR... : every call above 6 s of a K106 cell (ops.jsonl), with what the members and the mount
logged while it ran. The stop is taken at the first operation + 5 s (K106_BASE)."""
import datetime, glob, json, re, sys

EVENTS = ('became leader term=', 'import installed', 'import start', 'raft-snap: advance', 'kv wal sync failed',
          'raft-snap: start', 'raft-snap: end')


def epoch(line):
    try:
        return datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def stamp(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%H:%M:%S.%f')[:-3]


for run in sys.argv[1:]:
    ops = [json.loads(x) for x in open(glob.glob(run + '/efs-k106-*/ops.jsonl')[0])]
    stop = min(o[2] for o in ops) + 5.0
    logs = {}
    for f in glob.glob(run + '/efs-k106-*/**/*.log', recursive=True) + glob.glob(run + '/efs-k106-*/*.log'):
        logs[f.rsplit('/', 1)[1][:-4]] = [(t, x.rstrip()) for x in open(f, errors='replace') if (t := epoch(x))]
    slow = sorted((o for o in ops if o[3] > 6), key=lambda o: o[2])
    print(f'{run.rsplit("/", 1)[1]}: calls above 6 s: {len(slow)} of {len(ops)}, longest {max(o[3] for o in ops)} s; stop {stamp(stop)}')
    for thread, op, t0, dur, err in slow[:12]:
        end = t0 + dur
        print(f'  {op} thread={thread} dur={dur} errno={err} start={stamp(t0)} ({t0 - stop:+.2f} s of the stop) end={stamp(end)}')
        for name in sorted(logs):
            if re.fullmatch(r'n\d', name):
                ev = [(t, x) for t, x in logs[name] if any(e in x for e in EVENTS)]
                inside = [(t, x) for t, x in ev if t0 - 0.5 <= t <= end + 0.5]
                key = [(t, x) for t, x in inside if 'raft-snap: start' not in x and 'raft-snap: end' not in x]
                snaps = [t for t, x in inside if 'raft-snap: start' in x]
                ends = [int(m.group(1)) for t, x in inside if 'raft-snap: end' in x and (m := re.search(r' ms=(\d+)', x))]
                print(f'    {name}: cuts in the call {len(snaps)} (longest export {max(ends, default=0)} ms)' + ''.join(f'\n      {stamp(t)} {x[25:185]}' for t, x in key[:8]))
        for name in sorted(logs):
            if not re.fullmatch(r'n\d', name):
                near = [(t, x) for t, x in logs[name] if t0 - 0.2 <= t <= end + 0.2]
                print(f'    mount {name}: {len(near)} lines' + ''.join(f'\n      {stamp(t)} {x[25:185]}' for t, x in near[:14]))
