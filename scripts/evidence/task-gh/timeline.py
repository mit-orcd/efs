#!/usr/bin/env python3
"""Task GH: per-run K110 timeline from append_failover.py output.

usage: timeline.py RUN.log LOGDIR   (LOGDIR = <run>/logs holding efsd-nN.log and fuse-mnt.log)
Prints, in UTC time order: each failover event (kill, restart), each member's boot / recovery verdict,
the first final-fsync line of the client and its fragments= field. Read-only; no side effects.
"""
import json, re, sys, datetime as dt

run_log, logdir = sys.argv[1], sys.argv[2]
iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime('%H:%M:%S.%f')[:-3]
ev = []
for line in open(run_log, errors='replace'):
    if line.startswith('failover '):
        e = json.loads(line[9:])
        if 'killed' in e:
            ev.append((e['t'], f"EVENT SIGKILL node {e['killed']} (leader of group {e['group']}); restarted 5 s later"))
tm = re.compile(r'^(\d{4}-\d\d-\d\dT)(\d\d:\d\d:\d\d\.\d+)Z (.*)')
out = []
for n in (1, 2, 3):
    for line in open(f'{logdir}/efsd-n{n}.log', errors='replace'):
        m = tm.match(line)
        if not m:
            continue
        msg = m.group(3)
        if 'recovery uncertain' in msg:
            out.append((m.group(2), 'n%d previous incarnation killed (unclean stop, durable seq=%s)' % (n, re.search(r'durable seq=(\d+)', msg).group(1))))
        elif 'store: put sync' in msg and ' async boot=' in msg:
            out.append((m.group(2), 'n%d boot=%s starts' % (n, re.search(r'boot=(\d+)', msg).group(1))))
        elif 'verified in' in msg and 'fence cleared' in msg:
            out.append((m.group(2), f'n{n} recovery verified: ' + re.search(r'verified in \d+ ms', msg).group(0)))
        elif 'shutdown:' in msg:
            out.append((m.group(2), f'n{n} {msg[:50]}'))
first = None
for line in open(f'{logdir}/fuse-mnt.log', errors='replace'):
    m = tm.match(line)
    if m and ' fsync ino=' in line and '(rc=-1)' in line and first is None:
        first = (m.group(2), 'client FIRST EIO ' + m.group(3)[:140])
    if m and 'fsync: restarted members' in line:
        out.append((m.group(2), 'client ' + m.group(3)))
    if m and 'efs-fuse fsync: I/O error' in line:
        out.append((m.group(2), 'client ' + m.group(3)[:60]))
if first:
    out.append(first)
for t, s in ev:
    out.append((iso(t)[:12], s))
for t, s in sorted(out):
    print(t, s)
