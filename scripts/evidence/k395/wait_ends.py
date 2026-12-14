#!/usr/bin/env python3
"""K397: for each copy stuck.py reported, the ends of waits in its mount log.

Usage: wait_ends.py DIR...   (each DIR holds log*/r*.log and the copies' st*/c-*/mnt1-*.log, as the kept tar files)
ack = since the call's record last had an event (-1 never); first = seconds from the longest fsync()'s start to the
first try that ended."""
import datetime, glob, re, sys

def t(s):
    return datetime.datetime.strptime(s[:23], '%Y-%m-%dT%H:%M:%S.%f').timestamp()

for d in sys.argv[1:]:
    for log in sorted(glob.glob(f'{d}/log*/r*.log')):
        stuck = re.search(r'k395stuck: \(call.*?(mnt1-\d+)', open(log, errors='replace').read())
        if not stuck:
            continue
        ends, long = [], []
        for x in open(glob.glob(f'{d}/**/{stuck[1]}.log', recursive=True)[0], errors='replace'):
            a = re.match(r'(\S+Z) wait-over check=no-progress .*since_ago=(\d+) .*?ack_ago=(-?\d+)', x)
            if a:
                ends.append((t(a[1]), int(a[2]), int(a[3])))
            b = re.match(r'(\S+Z) call-end op=fsync ino=\d+ ms=(\d+) errno=(\d+)', x)
            if b and int(b[2]) > 100000:
                long.append((t(b[1]) - int(b[2]) / 1000, int(b[2]) // 1000, int(b[3])))
        start = min(s for s, _, _ in long)
        print(d, log.rsplit('/', 1)[1], f'ends={len(ends)} since_ms={min(e[1] for e in ends)}..{max(e[1] for e in ends)}',
              f'with_ack={sum(e[2] >= 0 for e in ends)} first={ends[0][0] - ends[0][1] / 1000 - start:.1f}',
              'fsync=' + ','.join(f'{s}s/errno{n}' for _, s, n in long))
