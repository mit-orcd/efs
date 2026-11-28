#!/usr/bin/env python3
"""K198: how a process's memory maps changed in a soak run.

    maps.py OUT ROLE [EVERY]    OUT = a soak --out directory with smaps/, ROLE =
                                client-0, client-1, node-2, ...; EVERY: print
                                every n-th snapshot (default 6)

First table: resident MiB (and mapping count) per class of mapping. Then every
anonymous mapping of 9 MiB or more as size/resident MiB at address (MiB units,
hex). A growing allocation shows as one mapping whose size doubles."""
import collections, glob, gzip, json, re, sys
from pathlib import Path

CLASSES = ((0, 1.5, 'anon<1.5M'), (1.5, 7, 'anon 1.5-7M'), (7, 9, 'anon 7-9M'), (9, 31, 'anon 9-31M'),
           (31, 33.5, 'anon ~32M'), (33.5, 63, 'anon 33-63M'), (63, 67, 'anon ~64M'), (67, 1e9, 'anon>67M'))


def read(path):
    out, cur = {}, None
    for line in gzip.open(path, 'rt'):
        m = re.match(r'^([0-9a-f]+)-([0-9a-f]+) (\S+) \S+ \S+ \S+\s*(.*)$', line)
        if m:
            cur = (int(m[1], 16), int(m[2], 16), m[3], m[4].strip())
            out[cur] = 0
        elif line.startswith('Rss:'):
            out[cur] = int(line.split()[1])
    return out


def kind(key):
    a, b, perms, path = key
    if path:
        return path if path.startswith('[') else 'file'
    if perms.startswith('---'):
        return 'reserved'
    return next(name for lo, hi, name in CLASSES if lo <= (b - a) / 2**20 < hi)


def main(argv):
    out, role, every = Path(argv[0]), argv[1], int(argv[2]) if len(argv) > 2 else 6
    load = next(json.loads(l)['epoch'] for l in open(out / 'timeline.jsonl') if '"warmup-complete"' in l)
    files = sorted(glob.glob(str(out / 'smaps' / f'{role}-*.gz')))
    rows = []
    for f in files[::every] + ([files[-1]] if (len(files) - 1) % every else []):
        rows.append(((int(re.search(r'-(\d+)\.gz$', f)[1]) - load) / 3600, read(f)))
    sums = []
    for t, maps in rows:
        c, n = collections.Counter(), collections.Counter()
        for key, rss in maps.items():
            c[kind(key)] += rss / 1024
            n[kind(key)] += 1
        sums.append((t, c, n))
    top = sorted({k for _, c, _ in sums for k in c}, key=lambda k: -max(c[k] for _, c, _ in sums))[:9]
    print(f'{len(files)} snapshots\nload h | ' + ' | '.join(top) + ' | total')
    for t, c, n in sums:
        print(f'{t:6.2f} | ' + ' | '.join(f'{c[k]:.0f} ({n[k]})' for k in top) + f' | {sum(c.values()):.0f}')
    print('\nanonymous mappings of 9 MiB or more, size/resident MiB @ address')
    for t, maps in rows:
        big = sorted((a, (b - a) / 2**20, rss / 1024) for (a, b, perms, path), rss in maps.items()
                     if not path and b - a >= 9 * 2**20 and not perms.startswith('---'))
        print(f'{t:6.2f} ' + ' '.join(f'{size:.1f}/{rss:.0f}@{a >> 20:x}' for a, size, rss in big))


if __name__ == '__main__':
    main(sys.argv[1:])
