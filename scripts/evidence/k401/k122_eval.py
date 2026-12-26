#!/usr/bin/env python3
"""K401: judge k122_three_arms.sh's "RUN round arm rc longest" lines by the rule fixed before the first run.

  valid   base against base2: red count (Fisher, two-sided) and per-run longest call (permutation of the medians,
          two-sided), both p >= 0.05; otherwise INVALID, neither pass nor fail.
  FAIL    head against the two bases pooled: red rate above (Fisher, one-sided p < 0.05), or per-run longest call
          longer (permutation of the medians, one-sided p < 0.05).
A red run is one whose test exits non-zero. Usage: k122_eval.py RUNLINES [ROUNDS]"""
import math
import random
import statistics
import sys

PERMS = 100000


def fisher_upper(a, n, b, m):
    """P(at least a of the k reds fall in the n runs)."""
    k = a + b
    return sum(math.comb(n, x) * math.comb(m, k - x) for x in range(a, min(k, n) + 1)) / math.comb(n + m, k)


def fisher_two(a, n, b, m):
    k = a + b
    p = [math.comb(n, x) * math.comb(m, k - x) / math.comb(n + m, k) for x in range(max(0, k - m), min(k, n) + 1)]
    obs = math.comb(n, a) * math.comb(m, b) / math.comb(n + m, k)
    return min(1.0, sum(q for q in p if q <= obs * (1 + 1e-9)))


def perm_median(x, y, two_sided):
    """p of median(x) - median(y) (its size when two_sided) under relabelling; fixed seed."""
    stat = statistics.median(x) - statistics.median(y)
    pool, n, rng, hits = x + y, len(x), random.Random(401), 0
    for _ in range(PERMS):
        rng.shuffle(pool)
        d = statistics.median(pool[:n]) - statistics.median(pool[n:])
        hits += (abs(d) >= abs(stat) - 1e-12) if two_sided else (d >= stat - 1e-12)
    return (hits + 1) / (PERMS + 1)


def judge(arms):
    b1, b2, h = arms['base'], arms['base2'], arms['head']
    reds = {n: sum(rc != 0 for rc, _ in v) for n, v in arms.items()}
    longest = {n: [t for _, t in v] for n, v in arms.items()}
    for n in ('base', 'base2', 'head'):
        print(f'{n}: {len(arms[n])} runs, {reds[n]} red, median longest {statistics.median(longest[n]):.3f} s, max {max(longest[n]):.2f} s')
    vr = fisher_two(reds['base'], len(b1), reds['base2'], len(b2))
    vt = perm_median(longest['base'], longest['base2'], True)
    fr = fisher_upper(reds['head'], len(h), reds['base'] + reds['base2'], len(b1) + len(b2))
    ft = perm_median(longest['head'], longest['base'] + longest['base2'], False)
    print(f'base against base2 (two-sided): reds p={vr:.3f}, longest p={vt:.3f}')
    print(f'head against the pooled bases (one-sided): reds p={fr:.3f}, longest p={ft:.3f}')
    if vr < 0.05 or vt < 0.05:
        return 'INVALID'
    if fr < 0.05 or ft < 0.05:
        return 'FAIL'
    return 'no difference found at this power (10 % against 30 % reds)'


def parse(lines):
    arms, other = {}, []
    for line in lines:
        f = line.split()
        if f[:1] != ['RUN']:
            continue
        if len(f) < 5 or f[4] == 'load':
            raise SystemExit('NOTRUN: a run has no longest call, read its log: ' + line.strip())
        rc, t = int(f[3]), float(f[4])
        arms.setdefault(f[2], []).append((rc, t))
        if rc and t <= 1.0:
            other.append(line.strip())
    return arms, other


if __name__ == '__main__':
    arms, other = parse(open(sys.argv[1]))
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    if sorted(arms) != ['base', 'base2', 'head'] or any(len(v) != rounds for v in arms.values()):
        raise SystemExit(f'NOTRUN: want base, base2, head with {rounds} runs each, got ' + str({n: len(v) for n, v in arms.items()}))
    for line in other:
        print('red without a call over 1 s (read its log):', line)
    print('VERDICT:', judge(arms))
