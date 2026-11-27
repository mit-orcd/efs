#!/usr/bin/env python3
"""Client latency and server windows of K175 runs. usage: latency.py [--table] RUNDIR... (each holds capture.txt,
sys.txt, run.txt). --table prints one markdown row per run instead. K175_POOL_ALL=1 pools runs without a window too.
One line per run, then pooled percentiles over the observed runs that show a window (a scan wait of 380 ms or more).
A chain is the union of those waits, joining ones that overlap or start within 50 ms of the previous end."""
import collections
import datetime
import os
import re
import sys

FULL = 380000
STAMP = re.compile(r'^evidence/(\w+)\.log:(20\d\d-\S+?)Z (.*)')


def pct(v):
    v = sorted(v)
    if not v: return 'n=0'
    at = lambda q: v[min(len(v) - 1, int(q * len(v)))] / 1000
    return (f'n={len(v)} p50={at(.5):.1f} p95={at(.95):.1f} p99={at(.99):.1f} p99.9={at(.999):.1f} '
            f'max={v[-1] / 1000:.1f} over400ms={sum(x > 400000 for x in v)} over10s={sum(x > 1e7 for x in v)} (ms)')


def read(d):
    r = dict(lat=collections.defaultdict(list), count=collections.Counter(), waits=[], elect=[], stop=[], sleeps=[])
    for line in open(os.path.join(d, 'capture.txt'), errors='replace'):
        m = STAMP.match(line.rstrip('\n'))
        if not m: continue
        log, at, text = m[1], datetime.datetime.fromisoformat(m[2] + '+00:00').timestamp(), m[3]
        if f := re.match(r'k175-fuse op=(\w+) us=(\d+)', text): r['lat']['fuse ' + f[1]].append(int(f[2]))
        elif f := re.match(r'k175-lat type=(\d+) attempts=(\d+) .*us=(\d+)', text):
            r['lat']['rpc type ' + f[1]].append(int(f[3]))
            r['count']['rpc max attempts ' + f[1]] = max(r['count']['rpc max attempts ' + f[1]], int(f[2]))
        elif text == 'k175-statbusy': r['count']['statbusy'] += 1
        elif f := re.match(r'k175-(scanwait|askwait|wrwait|rdwait) us=(\d+)(?: rc=(-?\d+))?', text):
            r['count'][f[1]] += 1
            r['count'][f[1] + ' full'] += int(f[2]) >= FULL
            r['count'][f[1] + ' max_ms'] = max(r['count'][f[1] + ' max_ms'], int(f[2]) // 1000)
            if f[1] == 'scanwait' and int(f[2]) >= FULL:
                r['count'][f'scanwait rc {f[3]}'] += 1
                r['waits'].append((at - int(f[2]) / 1e6, at, log))
        elif text.startswith('inode-rpc: retry-stop'): r['stop'].append(text)
        elif f := re.search(r'(?:apply|read)-sleep us=(\d+)', text):
            if int(f[1]) >= FULL: r['sleeps'].append((at, log, text))
        if re.search(r'became leader|prevote|raft-obs: g\d+ term \d+->\d+ role (\w+)->(?!\1)', text):
            r['elect'].append((at, log, text))
    sysf = os.path.join(d, 'sys.txt')
    if os.path.exists(sysf):
        for line in open(sysf):
            _, op, us, rc, _name = line.split()
            r['lat']['sys ' + op].append(int(us))
            if rc != 'ok': r['count'][f'sys {op} errno {rc}'] += 1
    chains = []
    for a, b, _ in sorted(r['waits']):
        if chains and a <= chains[-1][1] + .05:
            chains[-1][1] = max(chains[-1][1], b); chains[-1][2] += 1
        else: chains.append([a, b, 1])
    r['chains'] = chains
    # the same union over full apply/read sleeps (stall_windows.py's measure), which an unpatched tree also prints
    union = []
    for at, _, text in sorted(r['sleeps']):
        a = at - int(re.search(r'us=(\d+)', text)[1]) / 1e6
        if union and a <= union[-1][1] + .05: union[-1][1] = max(union[-1][1], at)
        else: union.append([a, at])
    r['sleep_union'] = union
    return r


def cell(v, *qs):
    v = sorted(v)
    return ' / '.join(f'{v[min(len(v) - 1, int(q * len(v)))] / 1000:.0f}' for q in qs) if v else '-'


table = sys.argv[1:2] == ['--table']
if table:
    print('| run | windows / s in them / longest s | full scan waits | full writer / reader waits | LOOKUP p99 / p99.9 / max '
          '| CREATE p99 / max | syscall max: open-create / unlink / stat | syscalls over 10 s | failed syscalls | stat gave up |')
    print('|' + '---|' * 10)
pool = collections.defaultdict(list)
windowed = 0
for d in sys.argv[1 + table:]:
    r = read(d)
    if table:
        u, lat = r['sleep_union'], r['lat']
        patched = 'fuse LOOKUP' in lat
        stats = lat.get('sys stat-dir', []) + lat.get('sys stat-name', [])
        slow = sum(x > 1e7 for k, v in lat.items() if k.startswith('sys ') for x in v)
        bad = sum(n for k, n in r['count'].items() if ' errno ' in k)
        c = r['count']
        # a fixed tree has no scan wait to count: its runs are named fix*
        scans = 'n/a' if not patched or os.path.basename(d.rstrip('/')).startswith('fix') else c['scanwait full']
        print(f'| {os.path.basename(d.rstrip("/"))} | {len(u)} / {sum(b - a for a, b in u):.1f} / '
              f'{max((b - a for a, b in u), default=0):.2f} | {scans} | '
              f'{str(c["wrwait full"]) + " / " + str(c["rdwait full"]) if patched else "n/a"} | '
              f'{cell(lat.get("fuse LOOKUP", []), .99, .999, 1)} | {cell(lat.get("fuse CREATE", []), .99, 1)} | '
              f'{cell(lat.get("sys open-create", []), 1)} / {cell(lat.get("sys unlink", []), 1)} / {cell(stats, 1)} | '
              f'{slow} | {bad} | {c["statbusy"] if patched else "n/a"} |')
        continue
    chains = r['chains']
    longest = max(chains, key=lambda c: c[1] - c[0], default=None)
    inside = sum(a <= at <= b for at, _, _ in r['elect'] for a, b, _ in chains)
    print(f'## {os.path.basename(d.rstrip("/"))}: {open(os.path.join(d, "run.txt")).read().split(chr(10))[0]}')
    print('counts', dict(sorted(r['count'].items())), 'full apply/read sleeps', len(r['sleeps']), 'retry-stop', len(r['stop']))
    print(f'chains {len(chains)} longest_s {longest[1] - longest[0]:.2f} waits_in_it {longest[2]} election_lines_inside {inside}'
          if longest else 'chains 0')
    u = r['sleep_union']
    print(f'sleep windows {len(u)} total_s {sum(b - a for a, b in u):.2f} longest_s {max((b - a for a, b in u), default=0):.2f}')
    for k in sorted(r['lat']): print(' ', k, pct(r['lat'][k]))
    for s in r['stop'][:5]: print('  ', s)
    if chains or os.environ.get('K175_POOL_ALL'):
        windowed += 1
        for k, v in r['lat'].items(): pool[k] += v
if not table: print(f'\n== pooled over {windowed} runs')
for k in sorted(pool): print(' ', k, pct(pool[k]))
