#!/usr/bin/env python3
"""fsync_waits.py [-v] RUNDIR...: in each traced halted_calls.py write_fsync run, the waits on the halted member.

Needs trace_fsync.py and k205/trace_forward.py lines (EFS_K205_ALL_FORWARD=1). All times are seconds after the SIGSTOP.
One line per run:
  done      when the first fsync() returned
  cli-cut   when the mount marked the halted member (node-waiter-cut or silent dial); -: never in the call
  marks     when each member that had waited on it marked it down (heartbeat), as member:time
  past-own  the longest wait by a member on the halted one (ticket status, session read, dial) that was still open
            within HELD s of the fsync() return and had gone on after that member's own mark: seconds past the mark up
            to the return (the wait and its member in brackets)
  cli-past  the same for the mount after its own cut: its exchanges with the halted member, and its upload attempts
            with a fragment slot on it that failed there (an attempt also waits for its other two members: check
            the timeline for which reply ended it)
  waits     the members' finished forwards and failed dials to the halted member, as member:what:count:longest-ms
A wait still open when the logs end is not seen. -v adds each wait. The totals over the slow runs (first fsync() over
SLOW s) follow: how many had a member, or the mount, more than HELD s past its own mark or cut; how many had neither
and returned within 50 ms of member 1's mark; and the rest.
"""
import json, re, sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

verbose = '-v' in sys.argv
HELD = 0.1
SLOW = 7.1
total, overs = defaultdict(int), []
STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z (.*)')


def lines(path, stop):
    for line in path.read_text(errors='replace').splitlines():
        m = STAMP.match(line)
        if m:
            yield datetime.fromisoformat(m.group(1)).replace(tzinfo=timezone.utc).timestamp() - stop, m.group(2)


for run in map(Path, (a for a in sys.argv[1:] if a != '-v')):
    if not (run / 'result.json').is_file():
        continue
    r = json.loads((run / 'result.json').read_text())
    stop, h = r['stop_wall'], r['halted']
    call = [c for c in r['calls'] if c['pass'] == 1][0]
    done = call['wall_start'] - stop + sum(p['s'] for p in call['parts'])
    mount = [x for f in sorted(run.glob('m-*.log')) for x in lines(f, stop)]
    port = None
    for f in sorted(run.glob('m-*.log')):
        m = re.search(r'node id=%d [\d.]+:(\d+)' % h, f.read_text(errors='replace'))
        port = port or (m and m.group(1))
    assert port, run
    cuts = [t for t, s in mount if t >= 0 and re.match(r'node-(waiter-cut|dial-silent): node=%d\b' % h, s)]
    cut = min(cuts) if cuts else None
    marks, waits = {}, []
    for f in sorted(run.glob('n*.log')):
        mem = int(f.stem[1:])
        if mem == h:
            continue
        for t, s in lines(f, stop):
            if t < 0 or t > done + 5:
                continue
            if re.match(r'heartbeat: node %d .*marked down' % h, s):
                marks.setdefault(mem, t)
            m = (re.match(r'raft-host: forward-any cmd=(\d+) sub=\d+ group=\d+ to=%d ms=(\d+)' % (h - 1), s)
                 or re.match(r'raft-host: forward-any (rpc)=(\d+) to=%d ms=(\d+)' % (h - 1), s))
            d = re.match(r'k204 dial port=%s ok=0 ms=(\d+) caller_dl=(\d) armed=(\d)' % port, s)
            if m:
                g = m.groups()
                what, ms = ('rpc%s' % g[1], int(g[2])) if g[0] == 'rpc' else ('cmd%s' % g[0], int(g[1]))
            elif d:
                what, ms = 'dial(dl=%s,armed=%s)' % (d.group(2), d.group(3)), int(d.group(1))
            else:
                continue
            if t - ms / 1000 <= done and ms >= 50:
                waits.append((mem, what, ms, t))
    past = []
    for mem, what, ms, t in waits:
        if mem not in marks or t < done - HELD or not what.startswith(('cmd40', 'cmd9', 'dial')):
            continue
        over = min(t, done) - max(marks[mem], t - ms / 1000)
        if over > 0.005:
            past.append((over, mem, what, ms))
    worst = max(past, default=None)
    cpast = []
    for t, s in mount:
        m = re.match(r'k204 (rpc|commit) .*?nid=%d rc=-?\d+ ms=(\d+)' % h, s)
        p = re.match(r'k204 put-try ci=\d+ try=\d+ nodes=([\d,]+) rc=-?\d+ acked=\d+ failed=(\d+) ms=(\d+)', s)
        if p:
            nodes = [int(x) for x in p.group(1).split(',')]
            m = None
            if h in nodes and p.group(2)[nodes.index(h)] == '1':
                m = re.match(r'(k204) (put-try).*?ms=(\d+)', s)
                what, ms = 'put-try', int(p.group(3))
        elif m:
            what, ms = m.group(1), int(m.group(2))
        if m and cut is not None and t > cut + 0.005 and done - HELD <= t <= done + 0.005:
            cpast.append((t - max(cut, t - ms / 1000), what, ms))
    cworst = max(cpast, default=None)
    total['runs'] += 1
    if call['parts'][1]['s'] > SLOW:
        member = bool(worst) and worst[0] > HELD
        client = bool(cworst) and cworst[0] > HELD
        at_mark = not (member or client) and 1 in marks and abs(done - marks[1]) < 0.05
        total['slow'] += 1
        total['slow, a member past its own mark'] += member
        total['slow, the mount past its own cut'] += client
        total['slow, both'] += member and client
        total['slow, neither, returned at member 1 mark'] += at_mark
        total['slow, none of these'] += not (member or client or at_mark)
        if member:
            overs.append(worst[0])
    agg = defaultdict(list)
    for mem, what, ms, _ in waits:
        agg[mem, what].append(ms)
    print('%-18s done=%.3f cli-cut=%s marks=%s past-own=%s cli-past=%s waits=%s' % (
        run.name, done, '-' if cut is None else '%.3f' % cut,
        ','.join('%d:%.2f' % (m, marks[m]) for m in sorted({w[0] for w in waits}) if m in marks) or '-',
        '%.3f[m%d %s %dms]' % worst if worst else '0',
        '%.3f[%s %dms]' % cworst if cworst else '0',
        ' '.join('%d:%s:%d:%d' % (m, w, len(v), max(v)) for (m, w), v in sorted(agg.items())) or '-'))
    if verbose:
        for mem, what, ms, t in sorted(waits, key=lambda w: w[3]):
            print('    m%d %-20s %6.3f -> %6.3f (%d ms)' % (mem, what, t - ms / 1000, t, ms))
for k, v in total.items():
    print('%s: %d' % (k, v))
if overs:
    print('members past their own mark by %.3f to %.3f s' % (min(overs), max(overs)))
