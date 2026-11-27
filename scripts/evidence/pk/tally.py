#!/usr/bin/env python3
"""Figures from a run.py output directory (`tally.py OUT`), read from the pki logs of the instrumented
packer: for each group the compaction batches (passes less than 10 s apart), the packer's fragmentation
summaries (one per change shown), how total and dead bytes moved, admissions, cancels and abandons."""
import re, sys
from pathlib import Path

out = Path(sys.argv[1])
t0 = next((float(l.split()[0]) for l in (out / 'phases.txt').read_text().splitlines()
           if l.split(' ', 1)[1].startswith(('idle', 'unlink', 'punch', 'writers'))), None)
lines = sorted((float(l.split(' ', 1)[0]), p.suffix[1:], l.split(' ', 1)[1])
               for p in out.glob('pki.*') for l in p.read_text().splitlines())
t0 = t0 or lines[0][0]
print((out / 'phases.txt').read_text().rstrip())
print(f'times below are seconds from {t0:.1f}; B = bytes')


def kv(s):
    return {k: int(v) for k, v in re.findall(r'\b(\w+)=(\d+)(?=\s|$)', s)}


for g in (0, 2):
    passes = [(t, kv(s), s) for t, _, s in lines if s.startswith(f'pass g={g} ')]
    sums = [(t, kv(s)) for t, _, s in lines if s.startswith(f'fsum g={g} ')]
    print(f'\n== group {g}')
    batches = []
    for t, d, s in passes:
        if not batches or t - batches[-1][-1][0] > 10:
            batches.append([])
        batches[-1].append((t, d, s))
    print('batch start dur_s passes outputs moved sources_copied sources_drained sources_read scan_ms rest_ms')
    for n, b in enumerate(batches):
        # "visited" counts candidates the pass looked at; a source in the src list was read
        read = sum(len(re.findall(r' [0-9a-f]{16}:', s)) for _, _, s in b)
        m = sum(d['moved'] for _, d, _ in b)
        if m == 0 and n not in (0, len(batches) - 1):
            continue
        print(n + 1, f'{b[0][0] - t0:.0f}', f'{b[-1][0] - b[0][0]:.1f}', len(b), sum(d['moved'] > 0 for _, d, _ in b), m,
              sum(d['used'] for _, d, _ in b if d['moved']), sum(d['drained'] for _, d, _ in b if d['moved']), read,
              sum(d['scan_ms'] for _, d, _ in b) // len(b), sum(d['rest_ms'] for _, d, _ in b) // len(b))
    tot = {k: sum(d[k] for _, d, _ in passes) for k in ('moved', 'used', 'drained', 'visited')}
    print(f'all passes: {len(passes)}, moved {tot["moved"]}, candidates looked at {tot["visited"]}, '
          f'source copies {tot["used"]}, drained {tot["drained"]}')
    if not sums:
        continue
    print('summary t active total_B live_B dead_B pending_B holed small')
    shown, prev = 0, None
    key = lambda d: (d['active'], d['total'], d['dead'], d['pend'], d['holes'], d['small'])
    changes = [(t, d) for i, (t, d) in enumerate(sums) if i == 0 or key(d) != key(sums[i - 1][1])]
    step = max(1, len(changes) // 40)
    for t, d in changes[::step] + ([changes[-1]] if (len(changes) - 1) % step else []):
        print(f'{t - t0:.0f}', d['active'], d['total'], d['live'], d['dead'], d['pend'], d['holes'], d['small'])
    after = [d for t, d in sums if t >= t0] or [d for _, d in sums]
    for k in ('total', 'dead'):
        v = [d[k] for d in after]
        up = sum(max(0, y - x) for x, y in zip(v, v[1:]))
        print(f'{k} from t0: first {v[0]}, max {max(v)}, last {v[-1]}, sum of rises {up}')
    done = next((t for t, d in sums if t >= t0 and d['holes'] == 0), None)
    done = next((t for t, d in sums if done and t >= done and d['holes'] == 0 and
                 all(e['holes'] == 0 for u, e in sums if u >= t)), None)
    print('holed reached 0 for good at ' + (f'{done - t0:.0f} s' if done else 'never'))

print('\n== admissions, cancels, abandons')
adm = [(t, n, kv(s)) for t, n, s in lines if s.startswith('admit ')]
bad = [(t, n, s) for t, n, s in lines if s.startswith('admit ') and not s.endswith(' rc=0')]
print(f'admissions {len(adm)}, reported failed {len(bad)}')
for t, n, s in bad:
    print(f'  {t - t0:.1f} node {n}: {s}')
for word in ('cancel', 'abandon', 'switch-rc', 'short'):
    hit = [(t, n, s) for t, n, s in lines if s.startswith(word + ' ')]
    print(f'{word}: {len(hit)}' + (f', first {hit[0][0] - t0:.1f} s node {hit[0][1]}, last {hit[-1][0] - t0:.1f} s' if hit else ''))
    for t, n, s in hit[:6]:
        print(f'  {t - t0:.1f} node {n}: {s}')

# the lifted query-dirty counters (index-dirtying writes by key kind), node 1, from t0 on
import calendar, time
rows, last = {}, {}
for l in (out / 'n1.log').read_text(errors='replace').splitlines() if (out / 'n1.log').exists() else []:
    m = re.match(r'(\S+?)\.(\d+)Z query-dirty: mono_ms=\d+ kind=(\d+) put=(\d+) del=(\d+)', l)
    if m:
        t = calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')) + int(m[2]) / 1000
        k, now = int(m[3]), (int(m[4]), int(m[5]))
        was, last[k] = last.get(k, (0, 0)), now  # the counters are cumulative
        if t >= t0 and now != was:
            rows.setdefault(round(t - t0), []).append(f'{k}:{now[0] - was[0]}/{now[1] - was[1]}')
if rows:
    print('\n== node 1 index-dirtying writes after t0, new in each 10 s trace window with any, kind:put/del '
          '(2 inode, 5 lane, 8 intent, 11 decision, 17 append cursor)')
    for t, v in sorted(rows.items()):
        print(t, ' '.join(v))
