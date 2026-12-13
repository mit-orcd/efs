#!/usr/bin/env python3
"""K256: was every degraded write of the K300 seven-mount runs rebuilt? Reads the kept gzipped logs under the
given evidence directory (on intel1: /data1/efs/evidence/k256-20261211) and prints, per run, the degraded
acknowledgements (mount logs), the seconds until each chunk's `raft-host: rebuilt` line (member logs), any not
rebuilt, and every client line with efs_rc."""
import datetime, glob, gzip, os, re, sys


def stamp(line):
    return datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f')


for run in ('devel-4', 'devel-5', 'devel-6', 'fix-5', 'fix-6'):
    degraded, rebuilt, errors = {}, {}, []
    files = glob.glob(os.path.join(sys.argv[1], run, '*.log.gz'))
    assert files, run + ': no logs'
    for z in files:
        with gzip.open(z, 'rt', errors='replace') as f:
            for line in f:
                if 'efs_rc=-' in line:
                    errors.append((os.path.basename(z), line.strip()[:160]))
                m = re.search(r'ino=(\d+) (?:chunk|ci)=(\d+) gen=(\w+)', line)
                if m and 'degraded acknowledgement' in line:
                    degraded.setdefault((m[1], m[2], int(m[3], 16)), stamp(line))
                elif m and 'raft-host: rebuilt ' in line:
                    rebuilt.setdefault((m[1], m[2], int(m[3], 16)), stamp(line))
    took = sorted((rebuilt[k] - t).total_seconds() for k, t in degraded.items() if k in rebuilt)
    print(run, 'degraded', len(degraded), 'rebuilt', len(took), 'seconds min/max',
          (took[0], took[-1]) if took else None, 'not rebuilt', [k for k in degraded if k not in rebuilt])
    for e in errors:
        print('  ', *e)
