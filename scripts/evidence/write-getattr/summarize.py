#!/usr/bin/env python3
"""python3 summarize.py <dir with rate/ and count/ of run_write.sh>: the tables of the page, in Markdown."""
import json, statistics, sys
from pathlib import Path

root = Path(sys.argv[1])
CELLS = ['4k:1', '4k:8', '1m:1', '1m:8', '1mu:1']
WHO = [('before', 'nonroot'), ('after', 'nonroot'), ('before', 'root'), ('after', 'root')]


def load(mode):
    got = {}
    for p in sorted((root / mode).glob(mode + '-*.json')):
        _, build, who, n = p.stem.split('-')
        r = json.loads(p.read_text())
        assert r['verdict'] == 'RUN' and (r['uid'] == 0) == (who == 'root'), (p, r['verdict'], r.get('error'))
        assert r['leaders_before'] == r['leaders_after'] == {'0': 1, '2': 2}, (p, r['leaders_before'], r['leaders_after'])
        for c in r['cells']:
            assert c['file_uid'] == r['uid'], (p, c['file_uid'])
            got.setdefault((c['cell'], build, who), []).append(c)
        if 'unlinked_open' in r:
            got.setdefault(('unlinked', build, who), []).append(r['unlinked_open'])
    return got


def med(v):
    return '%s (%s to %s)' % tuple(('{:,.0f}' if x >= 100 else '{:.1f}').format(x)
                                   for x in (statistics.median(v), min(v), max(v)))


rate = load('rate')
print('| cell | writer | build | runs | write() calls/s | MB/s | MB/s to close() after fsync() |')
print('|---|---|---|---|---|---|---|')
for cell in CELLS:
    for build, who in WHO:
        r = rate.get((cell, build, who))
        if r:
            print('| %s | %s | %s | %d | %s | %s | %s |' %
                  (cell, who, build, len(r), med([x['writes_per_s'] for x in r]), med([x['mb_per_s'] for x in r]),
                   med([x['mb_per_s_with_fsync'] for x in r])))
print('\n| cell | writer | after/before, median calls/s | after/before, median MB/s to close() |')
print('|---|---|---|---|')
for cell in CELLS:
    for who in ('nonroot', 'root'):
        a, b = (rate.get((cell, build, who), []) for build in ('after', 'before'))
        if a and b:
            print('| %s | %s | %s |' % (cell, who, ' | '.join(
                '%.3f' % (statistics.median(x[k] for x in a) / statistics.median(x[k] for x in b))
                for k in ('writes_per_s', 'mb_per_s_with_fsync'))))

count = load('count')
print('\n| cell | writer | build | write() calls | GETATTR sent in the write() phase | per call | mean reply wait, us '
      '| members 1/2/3 `ga` | forwards |')
print('|---|---|---|---|---|---|---|---|---|')
for cell in CELLS:
    for build, who in WHO:
        for c in count.get((cell, build, who), []):
            a, b, i = (c['probe'][k] for k in ('before', 'after', 'idle'))
            n = b['getattr'] - a['getattr']
            idle = i['getattr'] - b['getattr']
            remote = not a['members_ga_gafwd']  # members on another host (K220): their counters are not read
            ga = ['-' if remote else b['members_ga_gafwd'][m][0] - a['members_ga_gafwd'][m][0] for m in '123']
            fwd = '-' if remote else sum(b['members_ga_gafwd'][m][1] - a['members_ga_gafwd'][m][1] for m in '123')
            print('| %s | %s | %s | %d | %d%s | %.3f | %s | %s/%s/%s | %s |' %
                  (cell, who, build, c['writes'], n, ' (probe %d)' % idle if idle else '', n / c['writes'],
                   '%.0f' % ((b['getattr_us'] - a['getattr_us']) / n) if n else '-', *ga, fwd))
wired = [(k, v) for k, v in rate.items() if k[0] != 'unlinked' and 'wire_write_phase' in v[0]]
if wired:  # what left this host while the write()s ran, as a multiple of the bytes written
    print('\n| cell | writer | build | network device sent / written | RDMA port sent / written |')
    print('|---|---|---|---|---|')
    for cell in CELLS:
        for build, who in WHO:
            for k, v in wired:
                if k == (cell, build, who):
                    print('| %s | %s | %s | %s |' % (cell, who, build, ' | '.join(
                        med([x['wire_write_phase'].get(n, 0) / (x['writes'] * x['size']) for x in v])
                        for n in ('net_tx_bytes', 'ib_port_xmit_data'))))
print('\nfile modes:', sorted({c['file_mode'] for v in count.values() for c in v if 'file_mode' in c}))
for build, who in WHO:
    print('unlinked-open', build, who, count.get(('unlinked', build, who)))
