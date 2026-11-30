#!/usr/bin/env python3
"""python3 six_analyse.py <series out dir>: tabulate the six-member write runs (<build>-r<n>/stall-<l0>-<l2>-<stop>-1/).

Per run: failed write() calls, the stop-to-"marked down" delay each member logged, every forward that ran 10 s or more
(forwarding member, whether it votes in the target group, target member, command), and the forward cuts (why=mark or
why=leader), inode forwards refused for a down mark, and each command's re-asking under a mark (forward-mark-end:
routing attempts, attempts refused before any byte, duration, result). Then totals.
Member N is raft id N-1; group 0 votes on members 1,2,3 and group 2 on 2,3,4.
"""
import collections, json, re, sys
from pathlib import Path

VOTERS = {0: (1, 2, 3), 2: (2, 3, 4)}
STAMP = re.compile(r'^\d{4}-\d\d-\d\dT(\d\d):(\d\d):(\d\d\.\d+)Z ')


def secs(h, m, s):
    return int(h) * 3600 + int(m) * 60 + float(s)


out = Path(sys.argv[1])
cells = collections.defaultdict(list)
long_cmds = collections.Counter()
long_rpcs = collections.Counter()
cut_cmds = collections.Counter()
rpc_cuts = collections.Counter()
refused = collections.Counter()
mark_ends = collections.defaultdict(list)
marks = []
for run in sorted(out.glob('*-r*/stall-*')):
    build = run.parent.name.rsplit('-r', 1)[0]
    cell = ':'.join(run.name.split('-')[1:4])
    stop = int(cell.split(':')[2])
    text = (run / 'run.log').read_text(errors='replace')
    m = re.search(r'^K205 stopped_forward (\{.*\})$', text, re.M)
    if not m:
        print('NOJSON', run)
        continue
    d = json.loads(m.group(1))
    stop_at = secs(*d['stop_at'][0].split(':')) if 'stop_at' in d else None
    cont_at = secs(*d['cont_at'][0].split(':')) if 'cont_at' in d else None
    fails = []
    for n in 'fg':
        for x in d.get(n, {}).get('first_not_full', []):
            began, utc, dur, asked, got, err = x
            fails.append((n, utc, dur, err or 'short %d/%d' % (got, asked)))
    longest = [d.get(n, {}).get('longest_s') for n in 'fg']
    syncs = ['%s %s=%s' % (n, w, d[n][w][0]) for n in 'fg' for w in ('fsync', 'close') if n in d and w in d[n]]
    forwards, cuts, mark = [], [], {}
    for i in range(1, 7):
        p = run / ('n%d.log' % i)
        if not p.exists():
            continue
        for line in p.read_text(errors='replace').splitlines():
            t = STAMP.match(line)
            if not t or stop_at is None:
                continue
            at = secs(*t.groups()) - stop_at
            a = re.search(r'heartbeat: node (\d+) .*marked down', line)
            if a and int(a.group(1)) == stop and at >= 0 and i not in mark:
                mark[i] = round(at, 1)
            a = re.search(r'forward-slow cmd=(\d+) sub=(\d+) group=(\d+) to=(-?\d+) ms=(\d+) rc=(-?\d+) reply=(-?\d+)', line)
            if a and int(a.group(5)) >= 10000 and i != stop:  # the stopped member's own lines include its stop
                cmd, sub, g, to, ms, rc, reply = (int(v) for v in a.groups())
                key = (build, cmd, sub if cmd in (9, 88) else None, 'voter' if i in VOTERS[g] else 'NO-REPLICA')
                long_cmds[key] += 1
                forwards.append((round(at, 1), 'n%d%s->n%d g%d cmd=%d%s ms=%d rc=%d' % (
                    i, '' if i in VOTERS[g] else '(no replica)', to + 1, g, cmd, '/%d' % sub if cmd in (9, 88) else '', ms, rc)))
            a = re.search(r'forward-slow rpc=(\d+) to=(-?\d+) ms=(\d+) rc=(-?\d+)', line)
            if a and int(a.group(3)) >= 10000 and i != stop:
                rpc, to, ms, rc = (int(v) for v in a.groups())
                long_rpcs[(build, rpc, 'n%d' % i, 'n%d' % (to + 1))] += 1
                forwards.append((round(at, 1), 'n%d->n%d rpc=%d ms=%d rc=%d' % (i, to + 1, rpc, ms, rc)))
            a = re.search(r'forward-cut cmd=(\d+) sub=(\d+) group=(\d+) to=(\d+)(?: leader=-?\d+(?: why=(\w+))?)?', line)
            if a:
                cmd, sub, g, to = (int(v) for v in a.groups()[:4])
                why = a.group(5) or 'leader'
                cut_cmds[(build, cmd, sub if cmd in (9, 88) else None, why)] += 1
                cuts.append((round(at, 1), 'n%d->n%d g%d cmd=%d%s why=%s' % (
                    i, to + 1, g, cmd, '/%d' % sub if cmd in (9, 88) else '', why)))
            a = re.search(r'forward-cut rpc=(\d+) to=(\d+) why=mark', line)
            if a:
                rpc, to = (int(v) for v in a.groups())
                rpc_cuts[(build, rpc)] += 1
                cuts.append((round(at, 1), 'n%d->n%d rpc=%d why=mark' % (i, to + 1, rpc)))
            a = re.search(r'forward-refused rpc=(\d+) to=(\d+)', line)
            if a:
                refused[(build, int(a.group(1)))] += 1
            a = re.search(r'forward-mark-end cmd=(\d+) sub=(\d+) group=(\d+) asks=(\d+) refused=(\d+) ms=(\d+) rc=(-?\d+)', line)
            if a:
                cmd, sub, g, asks, no, ms, rc = (int(v) for v in a.groups())
                mark_ends[(build, cmd, sub if cmd in (9, 88) else None, rc)].append((asks, no, ms))
    marks += list(mark.values())
    cells[(cell, build)].append((d.get('verdict'), d.get('bad')))
    print('RUN %s %s %s %s longest_write_s=%s cont=+%.1f' % (run.parent.name, cell, d.get('verdict'), d.get('bad'), longest,
          (cont_at - stop_at) if cont_at else -1))
    for f in fails[:8]:
        print('  FAIL %s write() began +%.1f ran %.2f s: %s' % (f[0], secs(*f[1].split(':')) - stop_at, f[2], f[3]))
    print('  ', ' '.join(syncs))
    print('   marked-down after stop (member: s):', mark)
    # One line per distinct forward shape: count, earliest start, longest.
    shape = {}
    for at, f in forwards:
        head, ms = f.split(' ms=')
        ms = int(ms.split()[0])
        c = shape.setdefault(head, [0, 1e9, 0, at])
        c[0] += 1
        c[1] = min(c[1], at - ms / 1000)
        c[2] = max(c[2], ms)
    for head, (n, began, ms, at) in sorted(shape.items(), key=lambda x: x[1][1]):
        print('   LONG %s x%d began +%.1f longest %d ms' % (head, n, began, ms))
    for at, c in sorted(cuts)[:12]:
        print('   CUT +%.1f %s' % (at, c))
    if len(cuts) > 12:
        print('   ... %d cuts' % len(cuts))
print('--- per cell: runs, failed')
for k in sorted(cells):
    v = cells[k]
    print(k, len(v), sum(1 for x in v if x[0] != 'PASS'), collections.Counter(b for x in v for b in (x[1] or [])))
print('--- raft command forwards >= 10 s by (build, cmd, sub, forwarder):')
for k, n in sorted(long_cmds.items(), key=str):
    print(' ', k, n)
print('--- inode request forwards >= 10 s by (build, rpc, from, to):')
for k, n in sorted(long_rpcs.items()):
    print(' ', k, n)
print('--- command cuts by (build, cmd, sub, why):')
for k, n in sorted(cut_cmds.items(), key=str):
    print(' ', k, n)
print('--- inode forwards cut by a mark, by (build, rpc):')
for k, n in sorted(rpc_cuts.items()):
    print(' ', k, n)
print('--- inode forwards refused for a mark, by (build, rpc):')
for k, n in sorted(refused.items()):
    print(' ', k, n)
print('--- commands that re-asked under a mark, by (build, cmd, sub, rc): count, max attempts, max refused, max ms')
for k, v in sorted(mark_ends.items(), key=str):
    print(' ', k, len(v), max(x[0] for x in v), max(x[1] for x in v), max(x[2] for x in v))
if marks:
    print('--- marked down after stop: n=%d min=%.1f median=%.1f max=%.1f s' % (
        len(marks), min(marks), sorted(marks)[len(marks) // 2], max(marks)))
