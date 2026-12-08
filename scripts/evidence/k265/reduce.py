#!/usr/bin/env python3
"""reduce.py LOG...: medians, p90 and means (microseconds) of the K265 records."""
import struct, sys

REC = struct.Struct('<BBHHHI4xQQQ9Q')
for path in sys.argv[1:]:
    data = open(path, 'rb').read()
    rows = [REC.unpack_from(data, o) for o in range(0, len(data) - REC.size + 1, REC.size)]

    def show(name, values, scale=1e-3):
        if not values:
            return
        v = sorted(values)
        print('  %-22s n=%-7d p50=%-9.1f p90=%-9.1f mean=%-9.1f' %
              (name, len(v), v[len(v) // 2] * scale, v[len(v) * 9 // 10] * scale, sum(v) * scale / len(v)))

    print(path, 'records', len(rows))
    cols = dict(pend=9, acquire=10, fetch=11, conn=12, send=13, poll=14, recv=15, verify=16, cpu=17)
    for kind, label in ((0, 'demand'), (1, 'read-ahead')):
        jobs = [r for r in rows if r[0] == kind]
        if not jobs:
            continue
        hit = [r for r in jobs if r[1]]
        miss = [r for r in jobs if not r[1]]
        print(' %s jobs %d, found in cache %d (waited on a pending fetch %d), fetched %d' %
              (label, len(jobs), len(hit), sum(1 for r in hit if r[cols['pend']]), len(miss)))
        show('queue (enqueue->run)', [r[7] - r[6] for r in jobs])
        show('service (run->done)', [r[8] - r[7] for r in jobs])
        for c, i in cols.items():
            show(c + (' [hit]' if c in ('pend', 'acquire') else ' [fetched]'),
                 [r[i] for r in (hit if c in ('pend', 'acquire') else miss)])
        show('busy workers at enq', [r[2] for r in jobs], 1)
        show('jobs ahead on worker', [r[3] for r in jobs], 1)
        print('  queued behind a job while >=1 of 64 workers idle: %d of %d' %
              (sum(1 for r in jobs if r[3] and r[2] < 64), len(jobs)))
    batches = [r for r in rows if r[0] == 2]
    show('batch jobs', [r[4] for r in batches], 1)
    show('batch entry->last done', [r[7] - r[6] for r in batches if r[7]])
    show('batch last done->wake', [r[8] - r[7] for r in batches if r[7]])
    for z, label in ((1, 'read() zero-copy'), (0, 'read() copy path')):
        show(label, [r[8] - r[6] for r in rows if r[0] == 3 and r[4] == z])
