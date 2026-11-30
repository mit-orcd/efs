#!/usr/bin/env python3
"""summary.py OUT: the series scripts/evidence/k125/series.sh left in OUT. One line per run, then totals per
(mode, tree). summary.py DIR, a directory holding one run's report.json, progress files and logs/, prints that run's
line only. Positions are of the EARLIEST writer's first final fsync(): kills sent before it, and seconds from the
last such kill, that member's restart and its verified recovery (negative: the fsync came first). Its start is exact in
"retry" runs (fsync-calls-*.json) and, in "plain" runs, the writer's last progress time minus the fsync's seconds (so
late by the close() that follows). "stripes" are the fragment letters of the first lines the mount logged for stripes
it refused (D durable, P pending, L lost, M never acknowledged, K marked), at most 8 per sweep, each stripe (chunk and
object) counted once; "p_on_killed" and "l_on_killed" count those whose pending, or lost, fragment is on the member
killed last before the fsync. "write_s" is the slowest writer's time for its writes. "zero_since_verified": seconds from
that member's verified recovery to the latest writer's first fsync() that returned 0."""
import collections, datetime as dt, glob, json, os, re, statistics, sys

STAMP = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+)Z (.*)')


def stamped(path):
    for line in open(path, errors='replace'):
        m = STAMP.match(line)
        if m:
            yield dt.datetime.fromisoformat(m[1] + '+00:00').timestamp(), m[2]


def phase(t, kill, restart, verified):
    """Where time t falls after the last kill sent before it."""
    return 'down' if t < restart else 'recovering' if t < verified else 'after recovery'


assert [phase(t, 0, 5, 7) for t in (1, 6, 8)] == ['down', 'recovering', 'after recovery']


def one(d):
    rep = json.load(open(d + '/report.json'))
    wr = rep['writers']
    calls = [json.load(open(f)) for f in glob.glob(d + '/fsync-calls-*.json')]
    if calls:
        start = min(c[0][0] for c in calls)
        ends = [c[0][0] + c[0][1] for c in calls]
    else:
        p = [json.load(open('%s/writer-%d-progress.json' % (d, w['writer']))) for w in wr]
        start = min(x['wall'] - w['final_fsync_seconds'] for x, w in zip(p, wr))
        ends = [x['wall'] for x in p]
    kills = [e for e in rep['events'] if 'killed' in e]
    before = [e for e in kills if e['t'] < start]
    r = dict(verdict=rep['verdict'], integrity=rep.get('integrity'),
             write_s=round(max(w['write_seconds'] for w in wr), 2),
             errnos=[w['final_fsync_errno'] for w in wr], failed_writes=sum(w['failed'] for w in wr),
             first_fsync_s=round(max(c[0][1] for c in calls) if calls else max(w['final_fsync_seconds'] for w in wr), 3),
             kills=len(kills), kills_before=len(before), kills_during=len([e for e in kills if start <= e['t'] <= max(ends)]),
             failed_checks=sorted(k for k, v in rep['checks'].items() if v is False
                                  or (k == 'transport' and not v['started_as_requested'])))
    victim = rv = None
    if before:
        k = before[-1]
        victim = k['killed']
        log = list(stamped('%s/logs/efsd-n%d.log' % (d, k['killed'])))
        rs = min((t for t, m in log if 'store: put sync' in m and ' async boot=' in m and t > k['t']), default=float('inf'))
        rv = min((t for t, m in log if 'verified in' in m and 'fence cleared' in m and t >= rs), default=float('inf'))
        r.update(killed=k['killed'], phase=phase(start, k['t'], rs, rv), since_kill=round(start - k['t'], 2),
                 since_restart=round(start - rs, 2), since_verified=round(start - rv, 2))
    seen, lost, proven = {}, 0, 0
    for _, m in stamped(d + '/logs/fuse-mnt.log'):
        s = re.match(r'fsync ino=\d+ chunk=(\d+) gen=(\w+) nodes=(\d+),(\d+),(\d+) fragments=(\w{3}): \d of 3 durable.*rc=-1', m)
        if s:
            seen.setdefault((s[1], s[2]), (s[6], [int(s[3]), int(s[4]), int(s[5])]))
        s = re.search(r'restarted members: (\d+) fragments proven by their barrier history, (\d+) lost', m)
        if s:
            proven, lost = proven + int(s[1]), lost + int(s[2])
    r.update(stripes=dict(collections.Counter(f for f, _ in seen.values())), distinct_stripes=len(seen),
             fragments_proven=proven, fragments_lost=lost)
    for letter, key in (('P', 'p_on_killed'), ('L', 'l_on_killed')):
        r[key] = sum(any(c == letter and n == victim for c, n in zip(f, nodes)) for f, nodes in seen.values())
    if calls and rv is not None:
        zero = [next((t + d for t, d, e in c if e == 0), None) for c in calls]
        if all(zero):
            r['zero_since_verified'] = round(max(zero) - rv, 2)
    if calls:
        r['retry'] = [dict(calls=len(c), eio=sum(1 for x in c if x[2] == 5), final=c[-1][2],
                           to_zero_s=round(c[-1][0] + c[-1][1] - c[0][0], 3)) for c in calls]
    return r


def spread(v):
    return 'none' if not v else '%s/%s/%s' % (min(v), round(statistics.median(v), 3), max(v))


out = sys.argv[1]
if os.path.exists(out + '/report.json'):
    print(json.dumps(one(out)))
    sys.exit()
groups = collections.defaultdict(list)
for line in open(out + '/runs.tsv'):
    mode, name, i, rc = line.split('\t')[:4]
    d = '%s/%s-%s-%s' % (out, mode, name, i)
    if not os.path.exists(d + '/report.json'):
        print('RUN', mode, name, i, 'rc', rc, 'NO REPORT')
        groups[(mode, name)].append(None)
        continue
    r = one(d)
    print('RUN', mode, name, i, 'rc', rc, json.dumps(r))
    groups[(mode, name)].append(r)
for (mode, name), all_ in sorted(groups.items()):
    runs = [r for r in all_ if r]
    eio = [r for r in runs if any(r['errnos'])]
    print('\nTOTAL %s %s: runs %d (no report %d), verdict FAIL %d, a first final fsync() failed in %d runs (%d of %d '
          'writers, errnos %s), integrity PASS %d, failed writes %d' % (
              mode, name, len(all_), len(all_) - len(runs), sum(r['verdict'] != 'PASS' for r in runs), len(eio),
              sum(bool(e) for r in runs for e in r['errnos']), sum(len(r['errnos']) for r in runs),
              sorted({e for r in runs for e in r['errnos']}), sum(r['integrity'] == 'PASS' for r in runs),
              sum(r['failed_writes'] for r in runs)))
    print('  failed checks:', dict(collections.Counter(c for r in runs for c in r['failed_checks'])))
    for label, sel in (('failing', eio), ('passing', [r for r in runs if r not in eio])):
        if not sel:
            continue
        k = [r for r in sel if 'phase' in r]
        print('  %s %d: phase %s; kills before %s; during the fsync %d runs' % (
            label, len(sel), dict(collections.Counter(r['phase'] for r in k)),
            dict(collections.Counter(r['kills_before'] for r in sel)), sum(r['kills_during'] > 0 for r in sel)))
        for f in ('since_kill', 'since_restart', 'since_verified', 'write_s', 'first_fsync_s', 'fragments_lost'):
            print('    %-15s min/median/max %s' % (f, spread([r[f] for r in (k if f.startswith('since') else sel)])))
        print('    refused stripes (distinct)', dict(sum((collections.Counter(r['stripes']) for r in sel), collections.Counter())),
              'P on the last killed member %d, L on it %d, of %d' % tuple(
                  sum(r[x] for r in sel) for x in ('p_on_killed', 'l_on_killed', 'distinct_stripes')))
    w = [x for r in runs for x in r.get('retry', []) if x['eio']]
    if mode == 'retry':
        print('  writers that got EIO %d, ended at 0: %d, ended otherwise %d; calls min/median/max %s; seconds from first '
              'call to 0: %s' % (len(w), sum(x['final'] == 0 for x in w), sum(x['final'] != 0 for x in w),
                                 spread([x['calls'] for x in w]), spread([x['to_zero_s'] for x in w if x['final'] == 0])))
        print('  failing runs, first 0 since the killed member\'s verified recovery, s:',
              spread([r['zero_since_verified'] for r in eio if 'zero_since_verified' in r]))
