#!/usr/bin/env python3
"""python3 stall_chunktime.py <stall_long.py work dir> ...: how long chunks took to be stored in that run.

Reads the mount's trace (<work>/s/mnt.log, EFS_DCACHE_TRACE=1): per (inode, chunk), from the first `snap-copy` line to
the next `put-record` line. That span holds every PUT attempt and every wait between them: the trace does not tell one
long attempt from several short ones. Prints one line per run.
"""
import calendar, re, sys, time
from pathlib import Path

RX = re.compile(r'Z dcache ino=(\d+) ci=(\d+) (snap-copy|put-record) ')


def stamp(line):
    return calendar.timegm(time.strptime(line[:19], '%Y-%m-%dT%H:%M:%S')) + float('0.' + line[20:23])


for work in map(Path, sys.argv[1:]):
    began, spans = {}, []
    with open(work / 's' / 'mnt.log', errors='replace') as log:
        for line in log:
            m = RX.search(line)
            if not m:
                continue
            key = (m[1], m[2])
            if m[3] == 'snap-copy':
                began.setdefault(key, stamp(line))
            elif key in began:
                spans.append(stamp(line) - began.pop(key))
    assert spans, f'{work}: no snap-copy/put-record pair; was the mount traced?'
    print(f'{work.name} chunks {len(spans)} unfinished {len(began)} longest {max(spans):.1f} s '
          f'over10s {sum(s > 10 for s in spans)} over30s {sum(s > 30 for s in spans)}')
