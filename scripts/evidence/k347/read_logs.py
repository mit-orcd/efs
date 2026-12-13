#!/usr/bin/env python3
"""K347: what the k300 logs on intel1 show about data flushes that ended BUSY. Run where the logs are:
   ssh intel1_efs 'python3 -' < scripts/evidence/k347/read_logs.py"""
import collections, datetime, glob, gzip, re

Z = '/data1/efs/logs/k300/'
RUNS = ('s11', 's11-split', 's12', 's13-basesplit', 's13-basesplitb', 's17-k367', 's17b-k367')
ONE_BYTE = ('mtime_bumps_on_write', 'mtime_monotonic_many_writes')


def at(line_time):
    return datetime.datetime.strptime(line_time, '%H:%M:%S.%f')


def lines(path):
    with gzip.open(path, 'rt', errors='replace') as f:
        return f.read().splitlines()


cases, kinds, gaps, ages, flushes = collections.Counter(), collections.Counter(), [], [], []
for run in RUNS:
    for d in sorted(glob.glob(Z + run + '/*.d')):
        servers = [lines(d + '/n%d.log.gz' % n) for n in (1, 2, 3)]
        for f in sorted(glob.glob(d + '/m?.log.gz')):
            client = lines(f)
            tsv = lines(f.replace('.log.gz', '.tsv.gz'))
            rows = [row.split('\t') for row in tsv]
            cases.update((r[0], r[1]) for r in rows if r[0] in ONE_BYTE and len(r) > 1)
            for i, line in enumerate(client):
                m = re.search(r'dcache-flush-fail ino=(\d+)', line)
                if not m:
                    continue
                ino, t = m[1], at(line[11:23])
                of_file = re.compile(r'ino=%s\b' % ino)
                if any('efs-fuse fsync' in x and of_file.search(x) for x in client[i:i + 3]):
                    flushes.append((d, f[-9:-7], ino, line[11:23]))
                    continue
                near = [x for x in client[i:i + 12] if x[11:21] == line[11:21]]
                abandon = next(x for x in near if 'append-abandon ino=%s ' % ino in x)
                answered = next(x for x in client[i:] if 'append-abandon-answered ino=%s ' % ino in x)
                kinds[(re.search(r'len=\d+ rc=-?\d+ retired=\d', abandon)[0],
                       'answered ' + re.search(r'rc=-?\d+ retired=\d', answered)[0],
                       'taken back' if any('shared-take-back ino=%s ' % ino in x for x in near) else 'NOT taken back',
                       'many_writes timeout' if any(r[:3] == ['mtime_monotonic_many_writes', 'FAIL', 'timeout after 30s']
                                                    for r in rows) else 'NO timeout',
                       'idle-publish later' if any('append-idle-publish ino=%s published' % ino in x
                                                   for x in client[i:]) else '-')] += 1
                seen = [at(x[11:23]) for s in servers for x in s if of_file.search(x) and x[:2] == '20']
                done = [at(x[11:23]) for s in servers for x in s
                        if re.search(r'report-split .* rc=0 .* ino=%s ' % ino, x)]
                gaps.append(round((t - max(x for x in done if x <= t)).total_seconds(), 2))
                ages.append(round((t - min(seen)).total_seconds(), 2))

print('one-byte cases over all mounts:', dict(cases))
print('failed write():', len(gaps))
for k, v in kinds.items():
    print('  %d x %s' % (v, ' | '.join(k)))
print('  s after the last rc=0 report of the file: min %s max %s' % (min(gaps), max(gaps)))
print('  s after the first server line of the file: min %s max %s' % (min(ages), max(ages)))

for d, m, ino, when in flushes:
    print('== fsync()', d[len(Z):], m, 'ino', ino, 'failed', when)
    t, splits, counters = at(when), {}, []
    for n in (1, 2, 3):
        errors = []
        for line in lines(d + '/n%d.log.gz' % n):
            r = re.search(r'report-split nrec=(\d+) .*? rc=(-?\d+) .*? ino=%s pub=(\S+)' % ino, line)
            if r and r[2] == '0':
                splits[r[3]] = (line[11:23], int(r[1]))
            r = re.search(r'iostats: get .* put ops=\d+ bytes=\d+ errors=(\d+)', line)
            if r:
                errors.append((at(line[11:23]), int(r[1])))
        before = [e for when_, e in errors if (t - when_).total_seconds() >= 30][-1]
        after = next(e for when_, e in errors if when_ >= t)
        counters.append('n%d +%d' % (n, after - before))
    done = sorted(splits.values())
    last = max(at(w) for w, _ in done if at(w) <= t)
    print('  member put errors, 30 s or more before to just after:', ', '.join(counters))
    print('  last rc=0 report before: %.1f s before the failure; records in all rc=0 reports: %d; last: %s nrec=%d'
          % ((t - last).total_seconds(), sum(n for _, n in done), done[-1][0], done[-1][1]))
