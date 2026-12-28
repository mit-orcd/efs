import json, glob, collections
R = '/data1/efs/runs/k395cap/'
for log in ('pt', 'rdk'):
    tot = collections.defaultdict(lambda: [0, 0.0, 0.0, 0])
    for l in open(R + log + '.log'):
        if l.startswith('=='):
            o = l.split()[6]; arm = l.split()[5]; rnd = l.split()[3]; continue
        if not l.startswith(('PT CELL', 'RD CELL')): continue
        ops = [x for f in glob.glob(R + o + '/ops-*.json') for x in json.load(open(f))]
        run = max(x['wall'] + x['secs'] for x in ops) - min(x['wall'] for x in ops)
        slow = max(ops, key=lambda x: x['secs'])
        writers = len({(x['mount'], x['writer']) for x in ops})
        sets = sum(x['op'] == 'close' for x in ops)
        over5 = sum(x['secs'] > 5 for x in ops)
        print(log, arm, rnd, 'writers', writers, 'run_s %.0f' % run, 'calls', len(ops), 'per_s %.0f' % (len(ops) / run), 'slowest %.1f %s %s' % (slow['secs'], slow['op'], slow['rc']), 'calls_over_5s', over5, 'median_call_ms %.1f' % (1000 * sorted(x['secs'] for x in ops)[len(ops) // 2]), 'mean_call_ms %.0f' % (1000 * sum(x['secs'] for x in ops) / len(ops)))
        t = tot[arm]; t[0] += len(ops); t[1] += run; t[2] = max(t[2], slow['secs']); t[3] += over5
    for a, t in sorted(tot.items()): print(log, 'TOTAL', a, 'calls', t[0], 'run_s %.0f' % t[1], 'per_s %.0f' % (t[0] / t[1]), 'slowest %.1f' % t[2], 'over5s', t[3])
