#!/usr/bin/env python3
"""fsync-many-table.py OUTPUT-of-fsync-many.sh: per arm the client's fsync() rows and each member's barrier figures."""
import collections
import json
import re
import statistics
import sys

FS = re.compile(r'FSYNC-SPLIT n=(\d+) total_us=(\d+) wb_us=\d+ lock_us=\d+ put_us=(\d+) report_us=(\d+) commit_us=(\d+)(?: admit_us=(\d+))?')
CS = re.compile(r'COMMIT-SPLIT n=(\d+) total_us=(\d+) barriers=(\d+) syncfs_us=(\d+) record_us=(\d+) max_flight=(\d+)')

snaps, wall, members = {}, collections.defaultdict(list), collections.defaultdict(list)
arm = key = host = None
for line in open(sys.argv[1]):
    if line.startswith('arm '):
        r, p = re.match(r'arm round=(\d) procs=(\w+)', line).groups()
        arm = p
    elif m := re.match(r'== (before|after)-(\d)-(\w+)', line):
        key = (m[1], m[3], int(m[2]))
        snaps[key] = {}
    elif m := re.match(r'== (fcstor\d+)', line):
        key, host = None, m[1]
    elif m := CS.search(line):
        members[host].append(tuple(map(int, m.groups())))
    elif m := re.match(r'many procs=\d+ fsync n=\d+ median_ms=([\d.]+) mean_ms=[\d.]+ p99_ms=([\d.]+)', line):
        wall[arm].append([float(m[1]), float(m[2])])
    elif m := re.match(r'many procs=\d+ files_per_s=(\d+)', line):
        wall[arm][-1].append(int(m[1]))
    elif key and (m := FS.search(line)):
        snaps[key]['fs'] = tuple(int(g or 0) for g in m.groups())
    elif key and 'RPC-PROF' in line:
        snaps[key]['rpc'] = {k: int(us) for k, us in re.findall(r'(\w+)=\d+/(\d+)us', line)}
    elif key and line.startswith('{"pid"'):
        snaps[key]['pp'] = [m_[3] / 1000 for m_ in json.loads(line)['metrics']]

for p in ('1', '8', '24', '48', '24a', '24w', '24d'):
    rows, mem = [], collections.defaultdict(list)
    for r in (1, 2, 3):
        a, b = snaps.get(('before', p, r)), snaps.get(('after', p, r))
        if not b:
            continue
        n = b['fs'][0] - a['fs'][0]
        total, put, report, commit = ((b['fs'][i] - a['fs'][i]) / n / 1000 for i in (1, 2, 3, 4))
        ticket, chunks = ((b['rpc'][k] - a['rpc'][k]) / n / 1000 for k in ('ticket', 'getchunks'))
        admit, run = ((b['pp'][i] - a['pp'][i]) / n / 1000 for i in (1, 2))
        adm = (b['fs'][5] - a['fs'][5]) / n / 1000
        rows.append((admit - ticket, ticket, chunks, run, adm, put - adm - chunks, report, commit, total, put))
        for h, lines in members.items():
            # a member sometimes takes one DATA_COMMIT more than the client made fsync()s
            s = [x for x in lines if 0 <= x[0] - a['fs'][0] <= 10]
            e = [x for x in lines if 0 <= x[0] - b['fs'][0] <= 10]
            if not s or not e:
                print('NO EXACT LINE', h, p, r, a['fs'][0], b['fs'][0])
                continue
            s, e = s[-1], e[0]
            req, tot, bar, syn, rec = (e[i] - s[i] for i in range(5))
            flight = max(x[5] for x in lines if s[0] < x[0] <= e[0])
            mem[h].append((req, bar, req / bar, tot / req / 1000, syn / bar / 1000, rec / bar / 1000, flight))
    if not rows:
        continue
    first = rows[0]
    med = [statistics.median(c) for c in zip(*rows)]
    w = [statistics.median(c) for c in zip(*wall[p])]
    if p == '1':  # the put-phase file holds 256 threads, so those rows are whole in the first arm only
        print('%-4s view %.2f ticket %.2f chunkmap %.2f frags %.2f (round 1)' % (p, *first[:4]))
    print('%-4s admit %.2f other-put %.2f report %.2f commit %.2f mount-total %.2f (flush %.2f) | p50 %.2f p99 %.2f '
          'files/s %.0f' % (p, *med[4:6], *med[6:8], med[8], med[9], *w))
    print('     rounds commit %s total %s' % ([round(x[7], 2) for x in rows], [round(x[8], 2) for x in rows]))
    for h in sorted(mem):
        m = [statistics.median(c) for c in zip(*mem[h])]
        print('     %s requests %d barriers %d req/barrier %.2f commit %.2f syncfs %.2f record %.2f max_flight %d' % (h, *m))
