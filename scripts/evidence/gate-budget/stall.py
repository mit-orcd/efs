#!/usr/bin/env python3
"""stall.py GATEDIR FROM TO [GATEDIR FROM TO]...: md0 and its two mirror members
(2 s iostat samples of a gate-sampled.sh gate) from FROM to TO seconds into the
gate, with the dirty pages and the load."""
import datetime, sys

for i in range(1, len(sys.argv), 3):
    g, a, b = sys.argv[i], float(sys.argv[i + 1]), float(sys.argv[i + 2])
    start = float(open(g + '/start').readline())
    print('== %s %.0f-%.0f s into the gate: t dev w/s wMB/s w_await f/s f_await aqu util' % (g, a, b))
    at = None
    for line in open(g + '/iostat.txt'):
        f = line.split()
        if f and f[0][:2] == '20':
            at = datetime.datetime.strptime(f[0], '%Y-%m-%dT%H:%M:%S%z').timestamp() - start
        elif f and at is not None and a <= at <= b and f[0] in ('md0', 'sda', 'sdb'):
            print('%.0f %s %s %.0f %s %s %s %s %s' % (at, f[0], f[7], float(f[8]) / 1024, f[11], f[19], f[20], f[21], f[22]))
    for line in open(g + '/mem.tsv'):
        t, dirty, back, load = line.split('\t')
        if a <= float(t) - start <= b and int(float(t) - start) % 4 < 2:
            print('mem %.0f dirtyMB %d writebackMB %d load %s' % (float(t) - start, int(dirty) // 1024, int(back) // 1024, load.strip()))
