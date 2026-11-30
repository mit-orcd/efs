#!/usr/bin/env python3
"""python3 analyze.py <run_cell.sh out dir> [--example ROUND]

Per round: calls per second and failed calls (rates.py), the mount's `opid-admission: BUSY` lines. For a round of a
trace_patch.py build also: for each refused call the oldest operation id it was waiting behind (how long that SETATTR
ran, how many BUSY replies it got from which member, its result), and over all members what answered BUSY and why.
--example prints every line of one refused call's oldest id."""
import collections, json, re, sys
from pathlib import Path

def read(path):
    """The log's lines without their leading UTC timestamp."""
    return [re.sub(r'^\d{4}-\d\d-\d\dT[\d:.]+Z ', '', l) for l in path.read_text(errors='replace').splitlines()]


root = Path(sys.argv[1])
example = sys.argv[sys.argv.index('--example') + 1] if '--example' in sys.argv else None
total = collections.Counter()
over = collections.Counter()  # traced rounds together
for d in sorted((p for p in root.iterdir() if (p / 'rates.out').exists()), key=lambda p: int(p.name)):
    said = re.findall(r'^K205 rates (.*)$', (d / 'rates.out').read_text(), re.M)
    cell = json.loads(said[-1])['cells']['utimens x8'] if said else None
    lines = read(d / 'mnt.log')
    transport = sorted({m for l in lines for m in re.findall(r'^efs-fuse: transport.*', l)})
    refused = sum(l.startswith('opid-admission: BUSY') for l in lines)
    print('round', d.name, cell, 'admission lines', refused, transport)
    if cell:
        total['calls_ok'] += round(cell['per_s'] * json.loads(said[-1])['seconds'])
        total.update({'failed_' + k: v for k, v in cell['failed'].items()})
    total['admission_lines'] += refused
    members = {int(m.group(1)): read(p)
               for p in d.glob('n*.log') for m in [re.match(r'n(\d)\.log', p.name)]}
    ends = {}
    busy = collections.defaultdict(list)
    for l in lines:
        m = re.match(r'k218-cli-end t=(\d+) seq=(\d+) ino=(\d+) ms=(\d+) busy=(\d+) rc=(-?\d+)', l)
        if m:
            ends[int(m.group(2))] = dict(zip(('t', 'seq', 'ino', 'ms', 'busy', 'rc'), map(int, m.groups())))
        m = re.match(r'k218-cli-busy t=(\d+) seq=(\d+) ino=(\d+) n=(\d+) member=(\d+)', l)
        if m:
            busy[int(m.group(2))].append(int(m.group(5)))
    if not ends:
        continue
    refusals = [tuple(map(int, m.groups())) for m in
                (re.match(r'k218-cli-admit-refused t=(\d+) waited_ms=(\d+) scoped=(\d) oldest=(\d+) next=(\d+)', l)
                 for l in lines) if m]
    blockers = collections.Counter(r[3] for r in refusals)
    print('  refused calls', len(refusals), 'waited_ms', sorted(collections.Counter(r[1] for r in refusals).items())[:8],
          'scoped', collections.Counter(r[2] for r in refusals), 'next-oldest',
          collections.Counter(r[4] - r[3] for r in refusals))
    for seq, n in blockers.most_common():
        e = ends.get(seq)
        print('  oldest seq %d held up %d calls: %s; BUSY replies by member %s' %
              (seq, n, e and 'ms=%(ms)d busy=%(busy)d rc=%(rc)d ino=%(ino)d' % e, dict(collections.Counter(busy[seq]))))
    for r in refusals:
        e = ends.get(r[3])
        over['refused: behind an id that ' + ('had ended when the line was printed' if not r[3] else
             'has no end line' if not e else 'ended rc=%d' % e['rc'])] += 1
        over['refused: waited %d..%d ms' % ((r[1] // 100) * 100, (r[1] // 100) * 100 + 99)] += 1
        over['refused: next-oldest %s' % ('16' if r[4] - r[3] == 16 else 'other')] += 1
    for seq in blockers:
        if seq in ends:
            e = ends[seq]
            over['blocker: busy=%d' % e['busy']] += 1
            over['blocker ms min'] = min(over.get('blocker ms min', 10 ** 9), e['ms'])
            over['blocker ms max'] = max(over.get('blocker ms max', 0), e['ms'])
    for m, n in collections.Counter(x for v in busy.values() for x in v).items():
        over['BUSY replies to the mount from member %d' % m] += n
    for e in ends.values():
        over['SETATTR ended rc=%d' % e['rc']] += 1
    for ml in members.values():
        for l in ml:
            if l.startswith('k218-srv-receipt-busy'):
                over['member: receipt-busy'] += 1
            m = re.match(r'k218-srv-once .*step=([\w-]+) rc=(-?\d+)', l)
            if m:
                over['member: attempt failed at %s rc=%s' % m.groups()] += 1
            m = re.match(r'k218-srv-utimens .* rc=(-?\d+)', l)
            if m:
                over['member: answered rc=%s' % m.group(1)] += 1
    # one line per applying member: count each refused transaction once
    for tx, kind, key, rc in {(m.group(4), m.group(1), m.group(2), m.group(3)) for ml in members.values() for l in ml
                             for m in [re.match(r'k218-apply-refused kind=(\w+) keykind=(\d+) rc=(-?\d+) tx=(\w+)', l)]
                             if m}:
        over['refused PREPARE: %s key kind %s rc=%s' % (kind, key, rc)] += 1
    why = collections.Counter()
    kinds = collections.Counter()
    for i, ml in members.items():
        txs = set()
        for l in ml:
            m = re.match(r'k218-srv-(receipt-busy|once|utimens) (.*)', l)
            if m:
                f = dict(re.findall(r'(\w+)=(-?\w+)', m.group(2)))
                why[(i, m.group(1), f.get('step', ''), f['rc'])] += 1
                if f.get('step') == 'execute':
                    txs.add(f['tx'])
        for j, other in members.items():
            for l in other:
                m = re.match(r'k218-apply-refused kind=(\w+) keykind=(\d+) rc=(-?\d+) tx=(\w+)', l)
                if m and m.group(4) in txs:
                    kinds[(i, j, m.group(1), int(m.group(2)), int(m.group(3)))] += 1
    print('  member lines (member, line, step, rc):', sorted(why.items()))
    print('  refused PREPAREs of those attempts (coordinating member, applying member, kind, key kind, rc):',
          sorted(kinds.items()))
    if example == d.name and refusals:
        t, waited, scoped, seq, nxt = refusals[0]
        print('EXAMPLE refused call: t=%d waited_ms=%d oldest=%d next=%d' % (t, waited, seq, nxt))
        txs = set()
        for l in lines:
            if re.search(r'k218-cli-(busy|end) t=\d+ seq=%d ' % seq, l):
                print('  mount ', l)
        for i, ml in sorted(members.items()):
            for l in ml:
                if re.search(r'k218-srv-[\w-]+ seq=%d ' % seq, l):
                    print('  member', i, l)
                    txs.update(re.findall(r' tx=(\w+)', l))
        for i, ml in sorted(members.items()):
            for l in ml:
                if l.startswith('k218-apply-refused') and l.rsplit('tx=', 1)[1] in txs:
                    print('  member', i, l)
print('total', dict(total))
for k in sorted(over):
    print('  traced', k, over[k])
