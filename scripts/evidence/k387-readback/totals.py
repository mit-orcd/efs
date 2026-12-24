# usage: totals.py RUNDIR... : per-series totals from rt.log, ops, rb records and mount logs (read-only)
import collections, glob, json, re, sys
T = collections.Counter(); ev = collections.Counter()
for D in sys.argv[1:]:
    t = open(D + '/rt.log', errors='replace').read()
    c = json.loads(re.search(r'^RL CELL (.*)$', t, re.M).group(1)); b = json.loads(re.search(r'^RB TOTALS (.*)$', t, re.M).group(1))
    T['runs'] += 1; T['writer_calls'] += c['writer_calls']; T['read_backs'] += b['files_compared']
    for f in glob.glob(D + '/rt/ops-*.json'):
        for o in json.load(open(f)):
            if o['rc'] != 'OK': ev['%s() %s' % (o['op'], o['rc'])] += 1
    for f in glob.glob(D + '/rt/rb-*.json'):
        for x in json.load(open(f)):
            if x['class'] != 'EQUAL' and x['class'] != 'NEW': ev['read() %s %s retry=%s' % (x['class'], x.get('errno', ''), x.get('again', {}).get('class'))] += 1
    logs = [l for f in glob.glob(D + '/rt/c/*/w*-gate-1.log') for l in open(f, errors='replace')]
    a = sum('fetch published' in l and ' rc=-9' in l for l in logs); d = sum('efs-fuse read: decode error' in l for l in logs)
    T['fetch_rc9_lines'] += a; T['decode_lines'] += d; T['runs_with_either'] += bool(a + d)
    print(D.rsplit('/', 1)[1], 'fetch_rc9=%d decode=%d' % (a, d))
print('TOTALS', dict(T)); print('EVENTS', dict(ev))
