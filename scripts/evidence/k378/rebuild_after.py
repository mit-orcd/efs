#!/usr/bin/env python3
"""K256/K378: what happened to every degraded write of the K300 seven-mount runs. Reads the gzipped member and mount
logs (and suite results) in each run directory under the given directory (K256, on intel1:
/data1/efs/evidence/k256-20261211; K378: the OUT of k378_series.sh) and prints per run: degraded acknowledgements,
failed rebuild PUTs, for each chunk with a failed PUT the seconds from acknowledgement to first failure and from
first failure to rebuilt (no spare), seconds from acknowledgement to rebuilt for all, chunks never rebuilt, client
log lines with efs_rc and suite failures that name an errno."""
import datetime, glob, gzip, os, re, sys


def stamp(line):
    return datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f')


def secs(a, b):
    return round((b - a).total_seconds(), 1)


for d in sorted(x for x in glob.glob(os.path.join(sys.argv[1], '*')) if glob.glob(os.path.join(x, '*.log.gz'))):
    degraded, rebuilt, failed, puts, errors = {}, {}, {}, 0, []
    for z in glob.glob(os.path.join(d, '*.log.gz')):
        with gzip.open(z, 'rt', errors='replace') as f:
            for line in f:
                if 'efs_rc=-' in line:
                    errors.append((os.path.basename(z), line.strip()[:160]))
                bad = 'raft-host: rebuild ' in line and 'PUT failed' in line
                puts += bad
                m = re.search(r'ino=(\d+) (?:chunk|ci)=(\d+) gen=(\w+)', line)
                if not m:
                    continue
                k = (m[1], m[2], int(m[3], 16))
                if 'degraded acknowledgement' in line:
                    degraded[k] = min(stamp(line), degraded.get(k, stamp(line)))
                elif bad:
                    failed[k] = min(stamp(line), failed.get(k, stamp(line)))
                elif 'raft-host: rebuilt ' in line:
                    rebuilt.setdefault(k, stamp(line))
    took = sorted(secs(t, rebuilt[k]) for k, t in degraded.items() if k in rebuilt)
    print(os.path.basename(d), 'degraded', len(degraded), 'put_failed', puts, 'rebuilt', len(took), 'ack->rebuilt',
          (took[0], took[-1]) if took else None, 'not_rebuilt', [k for k in degraded if k not in rebuilt],
          'failed_without_ack', len([k for k in failed if k not in degraded]))
    for k, t in failed.items():
        print('  chunk', k[0], k[1], 'ack->first_failure', secs(degraded[k], t) if k in degraded else None,
              'no_spare', secs(t, rebuilt[k]) if k in rebuilt else 'NOT REBUILT')
    for e in errors:
        print('  client', *e)
    for t in glob.glob(os.path.join(d, 'm*.tsv')):
        for line in open(t, errors='replace'):
            if '\tFAIL\t' in line and re.search(r'Errno|Error|E[A-Z]{2,}\b', line):
                print('  suite', os.path.basename(t), line.strip().replace('\t', ' ')[:200])
