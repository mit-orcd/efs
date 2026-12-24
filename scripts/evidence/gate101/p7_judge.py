#!/usr/bin/env python3
"""Judges one part 7 line from its output alone; the cell's exit code is never read (some cells exit 0 without FUSE).
reach_n is exact, or "lo-hi" for a state that only some of a line's runs reach. NOTRUN: fewer matches of reach (the
state was not reached). "A && B" with "2+2" counts each pattern by itself. failed: more of them (a step ran again), bad matches, or fewer than pass_n matches of pass. Usage: p7_judge.py ROWS.tsv LINE OUTFILE (exit 0 passed, 1 failed, 3 NOTRUN) | --self-check"""
import re, sys


def judge(text, reach, reach_n, ok, ok_n, bad):
    n = lambda rx: len(re.findall(rx, text, re.M))
    good = n(ok)
    # "A && B" with "2+2": each pattern has its own count, so two of one cannot stand in for two of the other
    parts = []
    rxs, wants = reach.split(' && '), str(reach_n).split('+')
    assert len(rxs) == len(wants), f'row: {len(rxs)} reach patterns, {len(wants)} counts'
    for rx, want in zip(rxs, wants):
        lo, _, hi = want.partition('-')
        parts.append((n(rx), int(lo), int(hi or lo)))
    got = '+'.join(str(p[0]) for p in parts)
    if bad != '-' and n(bad):
        return 1, f'failed: a failure line ({bad}); reached {got} of {reach_n}, passed {good} of {ok_n}'
    if any(c < lo for c, lo, _ in parts):
        return 3, f'NOTRUN: reached {got} of {reach_n}'
    if any(c > hi for c, _, hi in parts):
        return 1, f'failed: reached {got} of {reach_n}, more than the row asks (did a step run again?)'
    if good < ok_n:
        return 1, f'failed: passed {good} of {ok_n}; reached {got}'
    return 0, f'passed: reached {got} of {reach_n}, passed {good} of {ok_n}'


def self_check():
    a = ('try 1: x\ntry 2: x\nDONE 0 wrong\n', r'^try \d', 2, r'^DONE 0 wrong', 1, 'WRONG')
    assert judge(*a)[0] == 0
    assert judge('NOTRUN no fuse\n', *a[1:])[0] == 3
    assert judge(a[0] + 'WRONG\n', *a[1:])[0] == 1
    assert judge('try 1: x\ntry 2: x\n', *a[1:])[0] == 1
    twice = judge(a[0] + a[0], *a[1:])   # a step that ran twice: 4 reach lines where 2 are asked
    assert twice[0] == 1 and 'reached 4 of 2' in twice[1], twice
    ranged = (a[0], a[1], '1-2', *a[3:])   # a row whose state is reached in some of its runs says so: "lo-hi"
    assert judge(*ranged)[0] == 0
    assert judge('DONE 0 wrong\n', *ranged[1:])[0] == 3
    assert judge(a[0] + 'try 3: x\n', *ranged[1:])[0] == 1
    halves = ('head\nhead\nbase\nbase\nSAME\n', '^head && ^base', '2+2', '^SAME', 1, '-')   # two things, each with its count
    assert judge(*halves)[0] == 0, judge(*halves)
    assert judge('head\nhead\nSAME\n', *halves[1:])[0] == 3
    assert judge('head\nhead\nhead\nhead\nSAME\n', *halves[1:])[0] != 0
    assert judge(halves[0] + 'head\nbase\n', *halves[1:])[0] == 1
    # the real k503-memory row: two trees, two peak lines each
    head, *rows = [r.split('\t') for r in open(__file__.replace('p7_judge.py', 'part7-rows.tsv')).read().splitlines() if r]
    r = next(x for x in (dict(zip(head, f)) for f in rows) if x['line'] == 'k503-memory')
    def cell(*trees):
        out = 'SAME-BYTES\n' + ''.join(f'{t} k503 export peak: 1\n{t} k503 compaction peak: 1\n' for t in trees)
        return judge(out, r['reach'], r['reach_n'], r['pass'], int(r['pass_n']), r['bad'])[0]
    assert cell('head', 'base') == 0
    assert cell('head') == 3, 'a run without the 1.0 half is not NOTRUN'
    assert cell('head', 'head') != 0 and cell('head', 'base', 'base') != 0
    print('SELF-CHECK PASS')
    return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        sys.exit(self_check())
    tsv, line, out = sys.argv[1:]
    head, *rows = [r.split('\t') for r in open(tsv).read().splitlines() if r]
    r = next(x for x in (dict(zip(head, f)) for f in rows) if x['line'] == line)
    rc, why = judge(open(out, errors='replace').read(), r['reach'], r['reach_n'], r['pass'], int(r['pass_n']), r['bad'])
    if rc == 3:   # the cell's own reason, printed with the verdict
        why += ''.join('; ' + x.strip()[:150] for x in re.findall(r'^.*NOTRUN.*$', open(out, errors='replace').read(), re.M)[:2])
    print(why)
    sys.exit(rc)
