#!/usr/bin/env python3
"""analyze.py <dir with fuse.log, <row>.json, <row>.strace, n*.sync> <efsd binary>
Prints one block per row: the strace/handler join, the handler split, the
COMMIT round trips and what each member synced in the row's window."""
import collections, glob, json, os, re, subprocess, sys

d, efsd = sys.argv[1:]


def pct(v):
    v = sorted(v)
    if not v:
        return 'n=0'
    q = lambda p: v[min(len(v) - 1, int(p * len(v)))]
    return 'p50=%d p95=%d p99=%d mean=%d' % (q(.5), q(.95), q(.99), sum(v) / len(v))


fsc = []
for line in open(d + '/fuse.log', errors='replace'):
    if 'FSC ino=' not in line:
        continue
    head, *jobs = line.split('FSC ', 1)[1].split(' n=')
    r = {k: float(v) for k, v in (f.split('=') for f in head.split())}
    r['j'] = [{k: int(v) for k, v in (f.split('=') for f in ('n=' + j).split())} for j in jobs]
    fsc.append(r)
syncs = {os.path.basename(f)[:-5]: [l.split(' ', 4) for l in open(f).read().splitlines()]
         for f in sorted(glob.glob(d + '/n*.sync'))}
base = 0
if 'EXEC' in subprocess.check_output(['readelf', '-h', efsd]).decode():
    base = 0x400000
names = {}


def site(off):
    if off not in names:
        out = subprocess.check_output(['addr2line', '-f', '-s', '-e', efsd,
                                       hex(base + int(off, 16) - 1)]).decode().split('\n')
        names[off] = '%s (%s)' % (out[0], out[1].split(' ')[0])
    return names[off]


def window_syncs(rows, t0, t1):
    return [r for r in rows if t0 <= float(r[0]) <= t1]


for name in ('a', 'b', 'c8', 'c32', 'd8', 'stream'):
    if not os.path.exists('%s/%s.json' % (d, name)):
        continue
    meta = json.load(open('%s/%s.json' % (d, name)))
    t0, t1 = meta['t0'], meta['t1']
    calls, pending = [], {}
    for line in open('%s/%s.strace' % (d, name)):
        m = re.match(r'(\d+)\s+([\d.]+) fsync\(\d+(?:<([^>]*)>)?(.*)', line)
        if m:
            pid, at, path, rest = m.groups()
            dur = re.search(r'<([\d.]+)>$', rest)
            if dur:
                calls.append((float(at), float(dur.group(1)), path, int(pid)))
            else:
                pending[pid] = (float(at), path)
        else:
            m = re.match(r'(\d+)\s+[\d.]+ <\.\.\. fsync resumed.*<([\d.]+)>$', line.strip())
            if m and m.group(1) in pending:
                at, path = pending.pop(m.group(1))
                calls.append((at, float(m.group(2)), path, int(m.group(1))))
    calls = sorted(c for c in calls if t0 <= c[0] <= t1)
    mine = sorted((r for r in fsc if t0 <= r['at'] <= t1), key=lambda r: r['at'])
    joined, used, order = [], set(), []
    for r in mine:
        for k, (at, dur, path, tid) in enumerate(calls):
            if k not in used and tid == r['tid'] and at <= r['at'] + 1e-5 \
                    and r['at'] + r['total'] / 1e6 <= at + dur + 2e-4:
                used.add(k)
                joined.append((dur * 1e6, r))
                order.append(k)
                break
    print('\n=== %s: fsync() calls strace=%d handler=%d joined=%d window=%.2f s errors=%s ===' % (
        name, len(calls), len(mine), len(joined), t1 - t0, meta.get('errors', [])))
    print('strace -T us        ', pct([c[1] * 1e6 for c in calls]))
    for key in ('total', 'flush', 'report', 'commit'):
        print('handler %-11s ' % key, pct([r[key] for r in mine]))
    if joined:
        print('strace - handler    ', pct([s - r['total'] for s, r in joined]))
        before = [(r['at'] - calls[k][0]) * 1e6 for k, (s, r) in zip(order, joined)]
        print('syscall entry to handler entry', pct(before))
        print('handler entry to flush start  ', pct([r['pre'] for s, r in joined]))
        tot = sum(s for s, r in joined)
        print('share of strace time: ' + ' '.join('%s=%.1f%%' % (k, 100 * sum(r[k] for s, r in joined) / tot)
                                                   for k in ('flush', 'report', 'commit')))
    jobs = [j for r in mine for j in r['j']]
    ok = [r for r in mine if r['j']]
    end = overlap = 0
    for r in mine:
        overlap += r['at'] * 1e6 < end
        end = max(end, r['at'] * 1e6 + r['total'])
    print('handlers that started while another fsync handler ran: %d' % overlap)
    total = sum(r['total'] for r in mine)
    # What each call's COMMIT wait would have been: a covered job is not sent;
    # a joinable one ends when the first in-flight COMMIT that covers it ends.
    # Simulated from the logged send and reply times; ignores second-order effects.
    everyone = collections.defaultdict(list)
    for j in jobs:
        everyone[j['n']].append(j)
    for label, join in (('skip covered', False), ('skip covered + join in flight', True)):
        saved = skipped = 0
        for r in ok:
            old = max(j['send'] + j['rtt'] for j in r['j'])
            start = min(j['send'] for j in r['j'])
            ends = []
            for j in r['j']:
                e = j['send'] + j['rtt']
                if j['cov']:
                    e, skipped = start, skipped + 1
                elif join and j['join']:
                    others = [k['send'] + k['rtt'] for k in everyone[j['n']]
                              if k['tgt'] >= j['need'] and k['send'] <= j['send'] < k['send'] + k['rtt']
                              and k is not j]
                    if others:
                        e, skipped = min(others), skipped + 1
                ends.append(e)
            saved += old - max(ends)
        if ok:
            print('simulated %s: %d of %d messages not sent, %.1f%% of handler time (%d us per call)' % (
                label, skipped, len(jobs), 100 * saved / total, saved / len(mine)))
    idle = [j for j in jobs if not j['wait']]
    print('COMMITs that found no root to wait for: %d of %d' % (len(idle), len(jobs)),
          pct([j['srv'] for j in idle]))
    for label, sel in (('flush<50us', lambda r: r['flush'] < 50), ('flush>=50us', lambda r: r['flush'] >= 50)):
        print('%s: %d calls' % (label, sum(1 for r in mine if sel(r))))
    print('stripes/call %.2f  COMMITs/call %.2f  calls with 0 COMMITs %d  by_history %d  retired_by_other %d  nonzero rc %d' % (
        sum(r['stripes'] for r in mine) / max(1, len(mine)), len(jobs) / max(1, len(mine)),
        len(mine) - len(ok), sum(r['hist'] for r in mine), sum(r['other'] for r in mine),
        sum(1 for r in mine if r['rc'])))
    if ok:
        print('commit - slowest rtt', pct([r['commit'] - max(j['rtt'] for j in r['j']) for r in ok]))
        print('calls: every COMMIT already covered by an earlier one %d, every one covered or joinable %d of %d' % (
            sum(1 for r in ok if all(j['cov'] for j in r['j'])),
            sum(1 for r in ok if all(j['cov'] or j['join'] for j in r['j'])), len(ok)))
    for n in sorted({j['n'] for j in jobs}):
        js = [j for j in jobs if j['n'] == n]
        print(' node %d: COMMITs=%d covered=%d joinable=%d' % (
            n, len(js), sum(j['cov'] for j in js), sum(j['join'] for j in js)))
        print('   rtt      ', pct([j['rtt'] for j in js]))
        print('   in server', pct([j['srv'] for j in js]))
        print('   rtt - srv', pct([j['rtt'] - j['srv'] for j in js]))
        asked = sum(j['wait'] for j in js)
        print('   roots waited per COMMIT %.2f, of which on a barrier another COMMIT asked or running %.1f%%' % (
            asked / len(js), 100 * sum(j['shared'] for j in js) / max(1, asked)))
    # member node ids follow the join order n1, n2, n3
    for member, rows in syncs.items():
        w = window_syncs(rows, t0, t1)
        got = sum(1 for j in jobs if j['n'] == int(member[1:]))
        kinds = collections.Counter((r[1], site(r[3])) for r in w)
        barriers = sum(v for (c, s), v in kinds.items() if c == 'syncfs' and 'put_sync_barrier' in s)
        waits = sum(j['wait'] for j in jobs if j['n'] == int(member[1:]))
        print(' %s syncs in window: %d, COMMITs received %d, barriers %d, %.2f COMMITs and %.2f root-waits per barrier' % (
            member, len(w), got, barriers, got / max(1, barriers), waits / max(1, barriers)))
        for (call, s), v in kinds.most_common():
            us = [float(r[2]) for r in w if r[1] == call and site(r[3]) == s]
            print('   %6d %-9s %-44s %s' % (v, call, s, pct(us)))
