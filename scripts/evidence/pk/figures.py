#!/usr/bin/env python3
"""`figures.py OUT...`: the page's figures that tally.py does not print, from run.py output directories of
the instrumented packer. A `stuck` run: the passes that read sources while set A was held, the distinct
source sets, and how long after the release no holed segment was left. A `pending` run: the failed
admissions, who cancelled them and how late, and the pending bytes in the leader's summaries."""
import re, sys
from pathlib import Path


def stuck(out):
    ph = {l.split(' ', 1)[1]: float(l.split()[0]) for l in (out / 'phases.txt').read_text().splitlines()}
    t0 = next(v for k, v in ph.items() if k.startswith('punch'))
    rel = next(v for k, v in ph.items() if k.startswith('release set A'))
    sets, n, moved, live, leased = set(), 0, 0, 0, 0
    first = last = None
    for p in out.glob('pki.*'):
        for l in p.read_text().splitlines():
            t, s = l.split(' ', 1); t = float(t)
            if not s.startswith('pass g=') or not t0 + 20 < t < rel: continue
            src = re.findall(r' ([0-9a-f]{16}):\d+:(\d+)/(\d+):(\d+):(\d+)', s)
            if not src: continue
            n += 1; m = int(re.search(r'moved=(\d+)', s)[1]); moved += m
            first = first or t - t0; last = t - t0
            sets.add(frozenset(x[0] for x in src))
            if n == 1: live = sum(int(x[2]) for x in src); leased = sum(int(x[3]) for x in src); nsrc = len(src)
    print(out.name, 'release at', round(rel - t0, 1), 's; passes with sources while held', n, 'distinct source sets', len(sets),
          'distinct sources', len(set().union(*sets)) if sets else 0, 'moved', moved, 'first/last', round(first or 0), round(last or 0),
          'first pass: sources', nsrc if n else 0, 'live', live, 'leased-seen', leased)
    z = [l.split(' ', 1) for p in out.glob('pki.*') for l in p.read_text().splitlines() if ' fsum g=' in l]
    done = None
    for t, s in sorted(z, key=lambda x: float(x[0])):
        h = int(re.search(r'holes=(\d+)', s)[1]); act = int(re.search(r'active=(\d+)', s)[1])
        if float(t) > rel and act and h == 0 and done is None: done = float(t)
    print('  first summary with no holed segment after release:', round(done - rel, 1) if done else None, 's after release')


def pending(out):
    ph = [(float(l.split()[0]), l.split(' ', 1)[1]) for l in (out / 'phases.txt').read_text().splitlines()]
    t0 = ph[0][0]
    at = lambda k: next(t for t, n in ph if n.startswith(k))
    lines = sorted((float(l.split(' ', 1)[0]), p.suffix[1:], l.split(' ', 1)[1]) for p in out.glob('pki.*') for l in p.read_text().splitlines())
    kv = lambda s: dict(re.findall(r'\b(\w+)=([-0-9a-f]+)', s))
    bad = [(t, n, kv(s)) for t, n, s in lines if s.startswith('admit ') and not s.endswith(' rc=0')]
    cancels = [(t, n, kv(s)) for t, n, s in lines if s.startswith('cancel ')]
    print(out.name, 'failed admissions', len(bad), 'rcs', sorted({b[2]['rc'] for b in bad}), 'nodes', sorted({b[1] for b in bad}),
          'terms', sorted({b[2]['term'] for b in bad}), 'files/bytes', sorted({(b[2]['n'], b[2]['bytes']) for b in bad}))
    for i in range(1, 4):
        a, z = at(f'stall {i}: node'), at(f'stall {i}: released')
        print(f'  stall {i}: held {z - a:.1f} s, failed admissions started in it/after {sum(a <= t < z + 3 for t, _, _ in bad)}')
    lat = []
    for t, n, b in bad:
        ok = [(u, m, c) for u, m, c in cancels if c['id'] == b['id'] and c['rc'] == '0']
        if ok: lat.append((ok[0][0] - t, ok[0][1] == n))
    print('  failed admissions later cancelled rc=0:', len(lat), 'max s after failure', round(max((l for l, _ in lat), default=0), 1),
          'same node', all(s for _, s in lat), 'cancels with rc!=0:', [(round(t - t0, 1), c['rc']) for t, _, c in cancels if c['rc'] != '0'])
    ids = [c['id'] for _, _, c in cancels if c['rc'] == '0']
    print('  cancel rc=0 total', len(ids), 'before leader move', sum(t < at('leaders moved') - 3 for t, _, c in cancels if c['rc'] == '0'))
    f = [(t, kv(s)) for t, _, s in lines if s.startswith('fsum g=')]
    for g in ('0', '2'):
        v = [(t, d) for t, d in f if d['g'] == g]
        idle = [d for t, d in v if at('idle') <= t < at('leaders moved') - 3]
        print(f'  group {g}: max pending seen', max((int(d['pend']) for _, d in v), default=0), 'pending at end of idle',
              idle[-1]['pend'] if idle else None, 'active', idle[-1]['active'] if idle else None, 'segs', idle[-1]['pend_segs'] if idle else None,
              'last', v[-1][1]['pend'] if v else None, v[-1][1]['active'] if v else None, 'term', v[-1][1]['term'] if v else None)
        seen = []
        for t, d in v:
            if not seen or seen[-1][1] != d['pend']: seen.append((round(t - t0), d['pend']))
        print('   pending changes', seen[:12])
    owners = {(kv(s)['owner_node'], kv(s)['owner_term'], kv(s)['pending'], kv(s)['count']) for _, _, s in lines if s.startswith('pending g=')}
    print('  pending segments owner/term/pending/count', sorted(owners)[:6])


for d in sys.argv[1:]:
    run = Path(d)
    (stuck if 'hold set A open' in (run / 'phases.txt').read_text() else pending)(run)
