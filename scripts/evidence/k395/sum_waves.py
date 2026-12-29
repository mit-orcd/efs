import json, sys, statistics as st
L = '/data1/efs/runs/k395cap/'
for name in sys.argv[1:]:
    tot = {}; o = None
    for l in open(L + name + '.log'):
        if l.startswith('=='): o = l.split()
        elif l.startswith('RD CELL '):
            d = json.loads(l[8:]); R = d['readers']; a = d['arm']
            n = [sum(r['class'] == c for r in R) for c in ('refused', 'eio', 'all')]
            g = [r['first_good_s'] for r in R if r['first_good_s'] is not None]
            w = [x for x in d['works_again_s'] if x is not None]
            print(name, a, o[5], o[6], 'round', d['round'], 'readers refused/eio/all', n, 'errs', sorted({e for r in R for e in r['errs']}),
                  'first_good_s med', round(st.median(g), 2) if g else None, '| writer calls', d['writer_calls'], 'failed', d['failed_by_call'],
                  'works_again med/max/never', (round(st.median(w), 2), max(w), d['works_again_s'].count(None)) if w else (None, None, d['works_again_s'].count(None)),
                  'late_bad', len(d['late_bad']), 'closes', d['server_closes'], 'starved', d['accept_starved'], 'phase_s', d['reader_phase_s'], 'unfinished', d['writer_procs_unfinished'])
            t = tot.setdefault(a, [0, 0, 0, 0, 0])
            t[0] += n[0] + n[1]; t[1] += len(R); t[2] += sum(v for k, v in d['failed_by_call'].items() if k.startswith(('fsync', 'close'))); t[3] += sum(d['failed_by_call'].values()); t[4] += 1
    for a, t in sorted(tot.items()):
        print(name, 'TOTAL', a, 'rounds', t[4], 'failed readers', t[0], 'of', t[1], 'failed fsync+close', t[2], 'all failed calls', t[3])
