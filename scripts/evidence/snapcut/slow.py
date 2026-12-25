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
    out = open(run + '/out.log', errors='replace').read()
    if (kill := re.search(r'KILL t=([\d.]+) .*', out)):
        stop = float(kill[1])
    slow = sorted((o for o in ops if o[3] > 6), key=lambda o: o[2])
    lead = {}
    for name in sorted(logs):
        for t, x in logs[name]:
            if t < stop and (m := re.search(r'raft: group=(\d+) became leader term=(\d+)', x)) and int(m[2]) >= lead.get(int(m[1]), (0,))[0]:
                lead[int(m[1])] = (int(m[2]), name)
    print(f'RUN {run.rsplit("/", 1)[1]}: leaders at the stop {{{", ".join(f"g{g}={v[1]}" for g, v in sorted(lead.items()))}}}'
          + (f' | {kill[0]}' if kill else '') + f' | ops in the 5 s before: {sum(o[2] < stop for o in ops)}')
    print(f'{run.rsplit("/", 1)[1]}: calls above 6 s: {len(slow)} of {len(ops)}, longest {max(o[3] for o in ops)} s; stop {stamp(stop)}')
    for thread, op, t0, dur, err in slow[:12]:
        end = t0 + dur
        cut = {n: max((t for t, x in logs[n] if 'raft-snap: start' in x and t <= end), default=None) for n in sorted(logs) if re.fullmatch(r'n\d', n)}
        print(f'  {op} thread={thread} dur={dur} errno={err} start={stamp(t0)} ({t0 - stop:+.2f} s of the stop) end={stamp(end)}')
        last = max(((t, n) for n in logs for t, x in logs[n] if 'txn-recover' in x and t <= end + 0.05), default=None)
        print(f'    last txn-recover before the end: ' + (f'{end - last[0]:.2f} s before, on {last[1]}' if last else 'none') + ' (client BUSY pause at most 0.8 s)')
        print('    last cut before the end: ' + ' '.join(f'{n}={stamp(t)}' for n, t in cut.items() if t))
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
