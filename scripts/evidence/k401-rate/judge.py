#!/usr/bin/env python3
"""The K401 rate step's verdicts, from the driver's lines.

judge.py SHA12 RDMA_DEV DIR [ROUNDS]     reads DIR/rate-tcp.out and DIR/rate-rdma.out; ROUNDS 3 (fewer: a trial)
Always four lines, `RESULT k401-TRANSPORT-CELL SHA12 passed|failed|NOTRUN reason`. Exit 0: all passed; 3: none failed
but one NOTRUN; 1: one failed."""
import json, re, statistics, sys
from pathlib import Path

WANT = {'0': 1, '2': 1}
# (transport, cell): the least median of the per-round ratios head/base; all: every round's ratio also above 1
BARS = {('tcp', 'seq8'): (0.97, False), ('tcp', 'stride12'): (1.60, False),
        ('rdma', 'seq8'): (0.97, False), ('rdma', 'stride12'): (1.03, True)}


def judge(text, transport, cell, dev, rounds=3):
    """('passed'|'failed'|'NOTRUN', reason)"""
    says = 'transport tcp (EFS_TRANSPORT=tcp)' if transport == 'tcp' else 'transport rdma: rdma on ' + dev
    lines = text.splitlines()
    bad = [x for x in lines if x.startswith('READFAIL head %s ' % cell)]
    if bad:
        return 'failed', 'a read of the final commit failed or returned wrong bytes: ' + bad[0]
    for a in ('base', 'head'):
        members = [x for x in lines if x.startswith('MEMBER %s ' % a)]
        if len(members) != 3 or not all(says in x for x in members):
            return 'NOTRUN', "the %s members' own lines do not show %s" % (a, transport)
    seen = {}  # (round, replacement) -> {arm: record}
    for x in lines:
        if not x.startswith('{'):
            continue
        r = json.loads(x)
        if says not in r.get('mount_transport', ''):
            return 'NOTRUN', "a mount's own line does not show %s (%s round %d %s)" % (
                transport, r['cell'], r['round'], r['tree'])
        if r['cell'] == cell and r['round']:
            seen.setdefault((r['round'], bool(r.get('replacement'))), {})[r['tree']] = r
    ratios, replaced, got = [], 0, {'base': [], 'head': []}
    for n in range(1, rounds + 1):
        for again in (False, True):
            p = seen.get((n, again), {})
            if len(p) == 2 and all(r['leaders_start'] == WANT and r['leaders_end'] == WANT for r in p.values()):
                ratios.append(p['head']['gib_s'] / p['base']['gib_s'])
                for a in got:
                    got[a].append(p[a]['gib_s'])
                replaced += again
                break
    if len(ratios) < rounds:
        return 'NOTRUN', '%d of %d rounds counted' % (len(ratios), rounds)
    if 'DONE-ok' not in lines:
        return 'NOTRUN', 'the driver did not finish'
    low, every = BARS[transport, cell]
    med = statistics.median(ratios)
    ok = med >= low and (not every or all(r > 1 for r in ratios))
    return ('passed' if ok else 'failed'), (
        'median ratio %.3f (bar %.2f%s), rounds %s, base %.3f head %.3f GiB/s, %d replaced' % (
            med, low, ' and all above 1' if every else '', ' '.join('%.3f' % r for r in ratios),
            statistics.median(got['base']), statistics.median(got['head']), replaced))


def main(sha, dev, d, rounds=3):
    seen = set()
    for transport, cell in BARS:
        f = Path(d) / ('rate-%s.out' % transport)
        try:
            v, why = judge(f.read_text(errors='replace') if f.exists() else '', transport, cell, dev, rounds)
        except (ValueError, KeyError, TypeError, ZeroDivisionError) as e:  # a cut or broken line: four lines all the same
            v, why = 'NOTRUN', 'a line could not be read: %r' % e
        seen.add(v)
        print('RESULT k401-%s-%s %s %s %s%s' % (transport, cell, sha, v, 'TRIAL ' if rounds < 3 else '', why))
    return 1 if 'failed' in seen else 3 if 'NOTRUN' in seen else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:4], *map(int, sys.argv[4:5])))
