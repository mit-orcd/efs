#!/usr/bin/env python3
"""K256: the members' waits for their own Raft entry to apply, from the `apply-sleep us=` log lines (printed for
waits over 20 ms only). apply_wait.py LOGDIR prints one JSON object: count and a histogram in 5 ms bins.
apply_wait.py --summary OUT.jsonl prints, per transport, build and arm: files/s (median, range, n) over the runs
whose leaders ended where asked, the split/together ratio, and the pooled wait histogram with median and p90."""
import collections, json, re, statistics, sys
from pathlib import Path

BINS = list(range(20, 100, 5)) + [100, 150, 200, 500]


def histogram(directory):
    h = collections.Counter()
    for log in Path(directory).glob('n*.log'):
        for us in re.findall(r'apply-sleep us=(\d+)', log.read_text(errors='replace')):
            h[max(b for b in BINS if b <= max(int(us) // 1000, 20))] += 1
    return {'n': sum(h.values()), 'bins': {str(b): h[b] for b in BINS if h[b]}}


def quantile(h, q):
    left = q * sum(h.values())
    for b in sorted(h):
        left -= h[b]
        if left <= 0:
            return b


def summary(path):
    cells = collections.defaultdict(list)
    for line in open(path):
        r = json.loads(line)
        if r['leaders'] == r['asked']:
            cells[r['net'], r['build'], r['arm']].append(r)
        else:
            print('leaders moved, run not counted:', r['net'], r['build'], r['arm'], r['run'])
    med = {}
    for key, rows in sorted(cells.items()):
        v = [r['files_per_s'] for r in rows]
        med[key] = statistics.median(v)
        h = collections.Counter()
        for r in rows:
            h.update({int(b): n for b, n in r['apply_waits']['bins'].items()})
        n = sum(h.values())
        print(*key, f'files/s median {med[key]} ({min(v)}-{max(v)}) n={len(v)}')
        if n:
            print(f'    waits>20ms {n}, per file {n / sum(r["files_per_s"] * r["took"] for r in rows):.2f}; of those '
                  f'median bin {quantile(h, .5)} ms, p90 bin {quantile(h, .9)} ms; bins%',
                  ' '.join(f'{b}:{100 * h[b] / n:.0f}' for b in BINS if h[b]))
    for net, build in sorted({k[:2] for k in med}):
        if (net, build, 'split') in med and (net, build, 'together') in med:
            print(net, build, 'split/together', round(med[net, build, 'split'] / med[net, build, 'together'], 2))


if sys.argv[1] == '--summary':
    summary(sys.argv[2])
else:
    print(json.dumps(histogram(sys.argv[1])))
