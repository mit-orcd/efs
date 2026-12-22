# Run: python3.9 scripts/evidence/a14-create/a14-report-runtime.py (from a directory containing work/a14-evidence). Page: docs/status/2026-12/a14-lock-physical-empty-create-baseline.md.
from pathlib import Path
from collections import defaultdict
import json
import re
import statistics

folder = Path('work/a14-evidence')
results = defaultdict(list)
direct = defaultdict(list)
rejects = []
leader_pattern = re.compile(r'^  group (0|2) hosted=1 role=LEADER leader=(\d+) term=(\d+) commit=(\d+)', re.M)

def leaders(path):
    rows = leader_pattern.findall(path.read_text())
    if len(rows) != 2 or {g for g, *_ in rows} != {'0', '2'}:
        raise ValueError('Missing unique leader snapshot')
    return {g: tuple(map(int, rest)) for g, *rest in rows}

def stats(values):
    return f'{statistics.median(values):.2f} [{min(values):.2f}–{max(values):.2f}]'

for log in sorted(folder.glob('*-matrix-*.log')):
    t, _, place_text = log.stem.split('-')
    place = int(place_text)
    if log.with_suffix('.rc').read_text().strip() != '0':
        continue
    n_dirs = None
    for line in log.read_text().splitlines():
        if line.startswith('{'):
            cell = json.loads(line)
            stem = f'{t}-{cell["name"]}'
            try:
                snapshots = [leaders(folder / f'{stem}-{suffix}') for suffix in ('idle-before', 'before', 'after')]
                for g, expected in (('0', 0), ('2', int(place == 1))):
                    ids = {s[g][:2] for s in snapshots}
                    if len(ids) != 1 or next(iter(ids))[0] != expected:
                        raise ValueError('Leadership/term differs')
                ts = [float((folder / f'{stem}-{phase}').read_text()) for phase in ('idle-start','start','end')]
                sums = [sum(v[2] for v in s.values()) for s in snapshots]
                idle, live = ts[1] - ts[0], ts[2] - ts[1]
                if min(idle,live) <= 0 or sums != sorted(sums) or cell['successful'] != 1024:
                    raise ValueError('Invalid counts')
                cell['commit'] = (sums[2]-sums[1]-(sums[1]-sums[0])*live/idle)/cell['successful']
                results[t,place,cell['workers'],cell['fsync'],cell['dirs']].append(cell)
            except (ValueError, FileNotFoundError) as exc:
                rejects.append(f'{stem}: {exc}')
        elif line.startswith('BENCH_OK kind=meta phase=mkdir '):
            n_dirs = int(re.search(r'ops=(\d+)',line)[1])
        elif line.startswith('BENCH_OK kind=meta phase=create ') and n_dirs is not None:
            found = dict(re.findall(r'(ops|fail|workers|ops_s)=([\d.]+)',line))
            if found['fail']=='0' and found['ops']=='1024':
                direct[t,place,int(found['workers']),n_dirs].append(float(found['ops_s']))
            n_dirs = None
print('## Mounted cells\n\nMedian [min–max] across runs. Latencies are milliseconds, with brackets showing the spread of per-run percentiles.\n')
print('| Transport | Leaders | Workers | fsync | Parents | n | Creates/s | Create p50 | Create p99 | fsync p50 | fsync p99 | Cycle p50 | Cycle p99 | Net commits/create |')
print('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
for (t,p,w,s,d), rows in sorted(results.items()):
    fields = [stats([r['creates_per_second'] for r in rows])]
    for stage in ('create','fsync','cycle'):
        for i in (0,1):
            values=[r['latency_ms'][stage][i] for r in rows if r['latency_ms'][stage]]
            fields.append(stats(values) if values else '—')
    fields.append(stats([r['commit'] for r in rows]))
    print('| '+' | '.join(map(str,[t,'split' if p==1 else 'colocated',w,'yes' if s else 'no',d,len(rows),*fields]))+' |')
print('\n## Matched 64/1-parent ratios\n\nRatios of cell medians, at fixed transport, placement, worker count and sync mode.\n')
print('| Transport | Leaders | Workers | fsync | Creates/s | Create p50 | Create p99 |')
print('|---|---|---|---|---|---|---|')
for (t,p,w,s,d), rows in sorted(results.items()):
    if d != 1 or (t,p,w,s,64) not in results: continue
    other=results[t,p,w,s,64]
    metrics=[lambda r:r['creates_per_second'], lambda r:r['latency_ms']['create'][0], lambda r:r['latency_ms']['create'][1]]
    ratios=[statistics.median(map(f,other))/statistics.median(map(f,rows)) for f in metrics]
    print(f'| {t} | {"split" if p==1 else "colocated"} | {w} | {"yes" if s else "no"} | '+' | '.join(f'{r:.2f}×' for r in ratios)+' |')
print('\n## Standalone rate controls\n\nEmpty namespace creates, no fsync. fsync and per-call percentile cells are unsupported.\n')
print('| Transport | Leaders requested | Workers | Parents | n | Creates/s |')
print('|---|---|---|---|---|---|')
for (t,p,w,d), rows in sorted(direct.items()):
    print(f'| {t} | {"split" if p==1 else "colocated"} | {w} | {d} | {len(rows)} | {stats(rows)} |')
print(f'\nValidated {sum(map(len,results.values()))} mounted repetitions of 144 planned and {sum(map(len,direct.values()))} standalone repetitions of 72 planned.')
if rejects:
    print('\nExcluded: '+', '.join(rejects))
