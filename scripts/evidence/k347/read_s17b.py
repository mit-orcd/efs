#!/usr/bin/env python3
"""K347 items 2 and 3, s17b#11 and the four fsync() cases, from the k300 logs. Run where the logs are:
   ssh intel1_efs 'python3 -' < scripts/evidence/k347/read_s17b.py"""
import collections, datetime, gzip, re

Z = '/data1/efs/logs/k300/'
D = Z + 's17b-k367/k367-11.d/'


def at(line_time):
    return datetime.datetime.strptime(line_time, '%H:%M:%S.%f')


def lines(path):
    with gzip.open(path, 'rt', errors='replace') as f:
        return [l.rstrip() for l in f]


end, ino = at('03:27:22.097'), '7660'
for n in (1, 2, 3):
    log = lines(D + 'n%d.log.gz' % n)
    series, rcs, busy = [], collections.Counter(), []
    for l in log:
        if l[:2] != '20':
            continue
        before = (end - at(l[11:23])).total_seconds()
        m = re.search(r'iostats: get .* put ops=(\d+) bytes=\d+ errors=(\d+)', l)
        if m and -5 <= before <= 36:
            series.append('%s %s/%s' % (l[14:23], m[2], m[1]))
        m = re.search(r'getchunks slow ino=%s start=(\d+) .*rc=(-?\d+)' % ino, l)
        if m and 0 <= before <= 30:
            rcs[m[2]] += 1
            if m[2] == '-13':
                busy.append((l[11:23], int(m[1])))
    print('n%d PUT errors/ops: %s' % (n, '; '.join(series)))
    print('n%d GETCHUNKS lines for the file in the 30 s before, by rc: %s; BUSY at %s' % (n, dict(rcs), busy))
    print('n%d per-upload refusal lines (EFS_PUT_TICKET_DBG): %d'
          % (n, sum('put-upload refused' in l or 'put-upload status' in l for l in log)))

for run, mount, inode in (('s11/k342b-12.d', 'm6', 6974), ('s12/base-6.d', 'm3', 13810),
                          ('s17-k367/k367-9.d', 'm6', 5430), ('s17b-k367/k367-11.d', 'm0', 7660)):
    failed = [l.split('\t')[:3] for l in lines(Z + run + '/' + mount + '.tsv.gz')
              if l.startswith('truncate_big_ftruncate_honest')]
    print(run, mount, inode, failed)
