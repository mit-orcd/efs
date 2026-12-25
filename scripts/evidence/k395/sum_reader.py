import json, re, sys, statistics as st
L = '/data1/efs/runs/k395cap/'
for name in sys.argv[1:]:
    P = {}
    for l in open(L + name + '.log'):
        if l.startswith('RD CELL '):
            d = json.loads(l[8:]); R = d['readers']
            n = {c: sum(r['class'] == c for r in R) for c in ('refused', 'eio', 'all')}
            g = [r['first_good_s'] for r in R if r['first_good_s'] is not None]
            P[(d['arm'], d['round'])] = (n['refused'] + n['eio']) / len(R)
            print(name, d['arm'], d['round'], 'readers', len(R), n, 'dials', min(r['dials'] for r in R), '-', max(r['dials'] for r in R), sum(r['dials'] for r in R),
                  'reset', sum(r['reset'] for r in R), 'other', sum(r['declfail_other'] for r in R), 'readers_with_mark', sum(bool(r['marked']) for r in R),
                  'first_good_s', (min(g), st.median(g), max(g)) if g else None, 'errs', sorted({e for r in R for e in r['errs']}),
                  'first_to_4th_s', (lambda v: (min(v), st.median(v), max(v), len(v)) if v else None)([x for r in R for x in r['first_to_4th_s'].values()]), '| writers up', d['writer_mounts'], 'alive', d['writer_procs_alive_at_end'], 'calls', d['writer_calls'], 'failed', d['writer_failed_calls'], 'unfinished', d['writer_procs_unfinished'], 'closes', d['server_closes'], 'starved', d['accept_starved'], 'phase_s', d['reader_phase_s'])
    rounds = sorted({r for a, r in P})
    pairs = [(P.get(('d', r)), P.get(('b', r))) for r in rounds]
    print(name, 'pause arm share per round', [P.get(('p', r)) for r in rounds])
    print(name, 'share failing per pair (base, K395)', pairs, 'K395 higher in', sum(a is not None and b is not None and b > a for a, b in pairs), 'of', len(pairs))
