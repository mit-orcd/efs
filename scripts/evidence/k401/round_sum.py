#!/usr/bin/env python3
"""The K401 host round's table and verdict. round_sum.py runs.jsonl [runs.jsonl...]: arms 'devel' and 'k401', paired
by round, round 0 dropped. The pass rule is on docs/status/2026-12/k401-round-20261224.md."""
import json
import math
import statistics as st
import sys

KEEP_GAIN = ('rand-r1-128k', 'rand-r32-128k', 'seq-r1-64k')
NOT_SLOWER = ('stride-12', 'streams5-1fd', 'shuf-r1-128k')


def judge(ratios):
    """[lo, hi] = the order-statistic interval that holds the median per-round ratio with 95% or more.
    faster: lo > 1.03. slower: hi < 0.97. not slower: median >= 1.00 and lo >= 0.95. more rounds: median >= 1.00
    and only lo misses. below 1: the median is under 1.00. Under 8 rounds: not decided."""
    n, s = len(ratios), sorted(ratios)
    if n < 8:
        return 'not decided'
    k, tail = 0, 0
    while 2 * (tail + math.comb(n, k)) <= 0.05 * 2 ** n:
        tail += math.comb(n, k)
        k += 1
    lo, hi = s[k - 1], s[n - k]
    if lo > 1.03:
        return 'faster'
    if hi < 0.97:
        return 'slower'
    if st.median(s) < 1.0:
        return 'below 1'
    return 'not slower' if lo >= 0.95 else 'more rounds'


def main(paths):
    runs = {}
    for k, path in enumerate(paths):
        for line in open(path):
            j = json.loads(line)
            if j['round']:
                runs.setdefault(j['cell'], {}).setdefault((k, j['round']), {})[j['tree']] = j
    verdicts = {}
    print('cell n | GiB/s devel k401 ratio(min med max) | GETs/read | waits/read fetched+blocked | verdict')
    for cell, rounds in runs.items():
        pairs = [(p['devel'], p['k401']) for p in rounds.values() if len(p) == 2]
        ratios = [b['gib_s'] / a['gib_s'] for a, b in pairs]
        verdicts[cell] = judge(ratios)
        col = []
        for arm in (0, 1):
            x = [p[arm] for p in pairs]
            col.append((st.median(j['gib_s'] for j in x),
                        st.median(j['gets_per_gib'] * j['bytes'] / 2**30 / j['reads'] for j in x),
                        st.median(j.get('waits_fetched', float('nan')) / j['reads'] for j in x),
                        st.median(j.get('waits_blocked', float('nan')) / j['reads'] for j in x)))
        (ag, age, af, ab), (bg, bge, bf, bb) = col
        print(f'{cell} {len(pairs)} | {ag:.3f} {bg:.3f} {min(ratios):.3f} {st.median(ratios):.3f} {max(ratios):.3f} | '
              f'{age:.2f} {bge:.2f} | {af:.3f}+{ab:.3f} {bf:.3f}+{bb:.3f} | {verdicts[cell]}')
    bad = [c for c in KEEP_GAIN if verdicts.get(c) != 'faster']
    bad += [c for c in NOT_SLOWER if verdicts.get(c) not in ('not slower', 'faster')]
    print('VERDICT:', 'PASS' if not bad else 'NOT PASSED: ' + ', '.join(f'{c}={verdicts.get(c, "not run")}' for c in bad))
    return bool(bad)


def self_check():
    assert judge([1.0] * 12) == 'not slower'
    assert judge([0.6] * 10 + [1.2] * 2) == 'slower'
    assert judge([1.5] * 12) == 'faster'
    assert judge([0.8] * 6 + [1.2] * 6) == 'more rounds'
    assert judge([0.96] * 2 + [1.01] * 10) == 'not slower'  # n=12: lo is the 3rd of the sorted ratios
    assert judge([0.94] * 3 + [1.01] * 9) == 'more rounds'
    assert judge([0.99] * 7 + [1.2] * 5) == 'below 1'
    assert judge([0.8] * 2 + [1.5] * 10) == 'faster'
    assert judge([1.5] * 7) == 'not decided'


if __name__ == '__main__':
    self_check()
    sys.exit(main(sys.argv[1:]) if sys.argv[1:] else 0)
