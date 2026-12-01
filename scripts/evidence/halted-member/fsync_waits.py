#!/usr/bin/env python3
"""fsync_waits.py [-v] RUNDIR...: in each traced halted_calls.py write_fsync run, the waits on the halted member.

Needs trace_fsync.py and k205/trace_forward.py lines (EFS_K205_ALL_FORWARD=1). All times are seconds after the SIGSTOP.
One line per run:
  done      when the first fsync() returned
  cli-cut   when the mount marked the halted member (node-waiter-cut or silent dial); -: never in the call
  marks     when each member that had waited on it marked it down (heartbeat), as member:time
  past-own  the longest wait by a member on the halted one that went on after that member's own mark: seconds past it
            (the wait and its member in brackets)
  cli-past  the same for the mount's exchanges with the halted member, after its own cut
  waits     the members' finished forwards and failed dials to the halted member, as member:what:count:longest-ms
A wait still open when the logs end is not seen. -v adds each wait.
"""
import json, re, sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

verbose = '-v' in sys.argv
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
    past = [(t - max(marks[mem], t - ms / 1000), mem, what, ms) for mem, what, ms, t in waits
            if mem in marks and t > marks[mem] + 0.005]
    worst = max(past, default=None)
    cpast = []
    for t, s in mount:
        m = re.match(r'k204 (rpc|commit) .*?nid=%d rc=-?\d+ ms=(\d+)' % h, s)
        if m and cut is not None and t > cut + 0.005 and 0 <= t <= done + 0.005:
            cpast.append((t - max(cut, t - int(m.group(2)) / 1000), m.group(1), int(m.group(2))))
    cworst = max(cpast, default=None)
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
