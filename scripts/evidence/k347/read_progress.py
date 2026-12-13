#!/usr/bin/env python3
"""K347: what was served for the failing file in the 30 s before each of the four fsync() EIO (k300 logs on intel1).
   ssh intel1_efs 'python3 -' < scripts/evidence/k347/read_progress.py"""
import datetime, gzip, re

Z = '/data1/efs/logs/k300/'
CASES = (('s11/k342b-12.d', 6974, 'm6', '15:44:54.751'), ('s12/base-6.d', 13810, 'm3', '16:55:46.982'),
         ('s17-k367/k367-9.d', 5430, 'm6', '02:15:32.103'), ('s17b-k367/k367-11.d', 7660, 'm0', '03:27:22.097'))


def at(line_time):
    return datetime.datetime.strptime(line_time, '%H:%M:%S.%f')


def lines(path):
    with gzip.open(path, 'rt', errors='replace') as f:
        return f.read().splitlines()


for d, ino, mount, failed in CASES:
    end, pulls, reports = at(failed), [], []
    for n in (1, 2, 3):
        for line in lines(Z + d + '/n%d.log.gz' % n):
            m = re.search(r'getchunks slow ino=%d start=(\d+) n=(\d+) ri_ms=(\d+) total_ms=\d+ rc=(-?\d+) slow=(\d+)' % ino,
                          line)
            if m and 0 <= (end - at(line[11:23])).total_seconds() <= 30:
                pulls.append((line[11:23], n, int(m[1]), int(m[3]), int(m[4]), int(m[5])))
            m = re.search(r'report-split nrec=(\d+) .*finish_ms=(\d+) .* rc=0 .*ino=%d ' % ino, line)
            if m and abs((end - at(line[11:23])).total_seconds()) <= 45:
                reports.append((line[11:23], int(m[1]), int(m[2])))
    pulls.sort()
    print('== %s %s ino %d, fsync() failed %s' % (d, mount, ino, failed))
    print('  GETCHUNKS lines for the file in the 30 s before: %d, answered rc=0: %d, start values mod 8: %s'
          % (len(pulls), sum(p[4] == 0 for p in pulls), sorted({p[2] % 8 for p in pulls})))
    print('  reports rc=0 within 45 s (end time, records, finish_ms):', sorted(set(reports)))
    if ino == 6974:
        print('  time member start ri_ms rc slow(member-wide counter)')
        for p in pulls:
            print('   %s n%d %d %d %d %d' % p)
        for line in lines(Z + d + '/%s.log.gz' % mount):
            if re.search(r'ino=%d\b' % ino, line) and '15:44' <= line[11:16] <= '15:45':
                print('  client', line[11:230])
