#!/usr/bin/python3
"""K122 "rdma whole" by comparison with 1.0.1 (fable's ruling, Dec 28): judge 50 alternating pairs.

usage: k122_judge.py RUNS.tsv     one line per run: arm (base = 1.0.1, head), longest call in s, checks_ok (1/0: content
and replica checks), pwrite() errors, fsync() errors, close() errors, pwrite() short counts.
The longest call is what scripts/evidence/task-gb/same_chunk_writers.py times: tag build + pwrite() + fsync() as one
attempt, or one close().
Exit 0 PASS by comparison, 1 red, 3 NOTRUN (not 50 runs of each arm). No repeat for a green; the arms are not pooled
with earlier runs."""
import statistics
import sys
from math import comb

N, BOUND, HANG, MEDIAN_FACTOR, P = 50, 1.00, 30.0, 1.25, 0.05


def fisher_higher(head, base, n=N):
    """One-sided Fisher exact p that head's count of slow runs (of n) is higher than base's (of n)."""
    total = head + base
    return sum(comb(n, x) * comb(n, total - x) for x in range(head, min(n, total) + 1)) / comb(2 * n, total)


def judge(rows):
    """rows: (arm, longest, checks_ok, pwrite_err, fsync_err, close_err, short). Returns (exit code, lines)."""
    arms = {a: [r[1:] for r in rows if r[0] == a] for a in ('base', 'head')}
    if len(rows) != 2 * N or any(len(v) != N for v in arms.values()):
        return 3, ['NOTRUN: %d base and %d head runs of %d each' % (len(arms['base']), len(arms['head']), N)]
    red, out, over, med = [], [], {}, {}
    for a, runs in arms.items():
        longest = [r[0] for r in runs]
        over[a], med[a] = sum(x > BOUND for x in longest), statistics.median(longest)
        out.append('%s: %d of %d over %.2f s, median %.3f s, max %.3f s' % (a, over[a], N, BOUND, med[a], max(longest)))
        if not all(r[1] for r in runs):
            red.append('%s: a content or replica check failed' % a)
        if max(longest) >= HANG:
            red.append('%s: a call reached %.0f s' % (a, HANG))
        for i, what in enumerate(('pwrite() returned an error', 'fsync() returned an error', 'close() returned an error',
                                  'pwrite() returned a short count'), 2):
            if any(r[i] for r in runs):
                red.append('%s: %s' % (a, what))
    p = fisher_higher(over['head'], over['base'])
    out.append('one-sided Fisher p (head higher) = %.4f' % p)
    if over['head'] > over['base'] and p < P:
        red.append('head has more runs over the bound than 1.0.1 (p < %.2f)' % P)
    if med['head'] > MEDIAN_FACTOR * med['base']:
        red.append("head's median is over %.2f times 1.0.1's" % MEDIAN_FACTOR)
    out += ['RED ' + r for r in red]
    out.append('FAIL' if red else 'PASS by comparison with 1.0.1, bound %.2f s exceeded %d of %d on the head'
               % (BOUND, over['head'], N))
    return (1 if red else 0), out


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        rows = [(a, float(t), ok == '1', int(p), int(y), int(c), int(s)) for a, t, ok, p, y, c, s in
                (line.split() for line in f if line.strip())]
    rc, lines = judge(rows)
    print('\n'.join(lines))
    sys.exit(rc)
