import collections, json, re
from pathlib import Path
R = Path('/data1/efs/runs/k395cap'); o = None; P = {}
for l in open(R / 'restart5.log'):
    if l.startswith('=='): o = l.split()[6]
    elif l.startswith('RS CELL '):
        d = json.loads(l[8:]); t0, stop, up = d['t0'], d['stop_at'], d['up_at']
        ops = json.loads((R / o / 'ops.json').read_text())
        end = max(x['wall'] + x['secs'] for x in ops)
        ev, cn = [], collections.Counter()
        for n in (1, 2, 3):
            for p in (R / o / 'c').glob(f'*/n{n}.log'):
                for x in p.read_text(errors='replace').splitlines():
                    m = re.search(r'K395LEAD t=([\d.]+) g=(\d+) lead=(\d)', x)
                    if m: ev.append((float(m[1]), n, int(m[2]), int(m[3])))
                    m = re.search(r'K395(HAND|ST) t=([\d.]+) (g=\d+|set|cleared)', x)
                    if m: cn[(n, m[1] if m[1] == 'HAND' else m[3], float(m[2]) >= stop)] += 1
        ev.append((stop, d['restarted'], -1, 0))
        ev.sort()
        gaps = {}
        for g in sorted({e[2] for e in ev if e[2] >= 0}):
            lead, at, out = set(), stop, []
            for t, n, grp, is_lead in ev:
                if grp not in (g, -1): continue
                if not lead and t > at: out.append((at, min(t, end)))
                if is_lead: lead.add(n)
                else: lead.discard(n)
                at = max(at, t)
            if not lead and end > at: out.append((at, end))
            gaps[g] = [(a, b) for a, b in out if b > a]
        after = [x for x in ops if x['wall'] >= stop]
        over = {s: sum(x['secs'] > s for x in after) for s in (1, 5, 10)}
        by5 = {}
        for x in after:
            if x['secs'] > 5: by5[x['op']] = by5.get(x['op'], 0) + 1
        def dark(a, b): return max((sum(max(0, min(b, y) - max(a, z)) for z, y in G) for G in gaps.values()), default=0)
        slow = [x for x in after if x['secs'] > 5]
        sh = sum(dark(x['wall'], x['wall'] + x['secs']) for x in slow) / sum(x['secs'] for x in slow) if slow else None
        fail = {}
        for x in after:
            if x['rc'] != 'OK': fail[x['op'] + ' ' + x['rc']] = fail.get(x['op'] + ' ' + x['rc'], 0) + 1
        leaderless = {g: round(sum(b - a for a, b in G), 2) for g, G in gaps.items()}
        P[(d['arm'], d['round'])] = (sum(leaderless.values()), over[5])
        print(d['arm'], d['round'], 'calls after restart', len(after), 'over 1/5/10 s', over[1], over[5], over[10], 'over5 by op', by5,
              'leaderless_s', leaderless, 'longest', round(max((b - a for G in gaps.values() for a, b in G), default=0), 2), 'of', round(end - stop, 1),
              'leaderless share of over-5s call time', None if sh is None else round(sh, 2), 'failed', fail,
              'iterations', sum(x['op'] == 'open' for x in ops), 'of 768', '| restart took', round(up - stop, 1), 'at +', round(stop - t0, 1), 'writer procs', d['writer_procs_alive_at_restart'], 'unfinished', d['unfinished'], 'late_bad', len(d['late_bad']))
        print('   per member 1/2/3, before restart + after: hand-overs', [(cn[(n, 'HAND', False)], cn[(n, 'HAND', True)]) for n in (1, 2, 3)], 'starved set', [(cn[(n, 'set', False)], cn[(n, 'set', True)]) for n in (1, 2, 3)], 'cleared', [(cn[(n, 'cleared', False)], cn[(n, 'cleared', True)]) for n in (1, 2, 3)])
for name, i in (('time without leader', 0), ('calls over 5 s', 1)):
    pr = [(P[('d', r)][i], P[('b', r)][i]) for r in range(1, 6) if ('d', r) in P and ('b', r) in P]
    print(name, '(base, K395) per pair', [(round(a, 2), round(b, 2)) for a, b in pr], 'K395 higher in', sum(b > a for a, b in pr), 'of', len(pr))
