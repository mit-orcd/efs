#!/usr/bin/python3
"""K122 "rdma whole" by comparison with 1.0.1 (fable's ruling, Dec 28): judge 50 alternating pairs.

usage: k122_judge.py LOGDIR     one driver log per run, base-NN.log (base = 1.0.1) and head-NN.log, of
scripts/evidence/task-gb/same_chunk_writers.py run with `--max-call 1.00 --check`. Read from each log, never from the exit
code: the EIO and other_errors counters (pwrite() and fsync() errors: the driver counts them and goes on), the longest
call and its verdict against the bound, the close() failures, short pwrite()s, the content and the replica check. The
longest call is one write-and-fsync attempt (tag build + pwrite() + fsync()) or one close(). A run without the counters
or the longest-call line is NOTRUN, not 0.
Exit 0 PASS by comparison, 1 red, 3 NOTRUN (not 50 runs of each arm). No repeat for a green; the arms are not pooled
with earlier runs."""
import re
import statistics
import sys
from math import comb
from pathlib import Path

N, BOUND, HANG, MEDIAN_FACTOR, P = 50, 1.00, 30.0, 1.25, 0.05


def fisher_higher(head, base, n=N):
    """One-sided Fisher exact p that head's count of slow runs (of n) is higher than base's (of n)."""
    total = head + base
    return sum(comb(n, x) * comb(n, total - x) for x in range(head, min(n, total) + 1)) / comb(2 * n, total)


def read_run(text):
    """One driver log: (longest, over, checks_ok, eio, other, close_errors, short), or None without its figures."""
    c = re.search(r'^writers=\d+ mode=whole .* EIO=(\d+) other_errors=(\d+) longest=', text, re.M)
    m = re.search(r'^longest call ([\d.]+)s, bound %.2fs .*: (PASS|FAIL)$' % BOUND, text, re.M)
    if not c or not m:
        return None
    checks = all(re.search('^%s' % line, text, re.M) for line in ('final content check: PASS', 'replicas identical: PASS'))
    closes = len(re.findall(r'^close writer=.* failed: ', text, re.M))
    # the verdict is on the unrounded time; the printed figure has two decimals
    return float(m[1]), m[2] == 'FAIL', checks, int(c[1]), int(c[2]), closes, text.count('short pwrite')


def judge(rows):
    """rows: (arm, read_run's result). Returns (exit code, lines)."""
    lost = sum(r is None for _, r in rows)
    arms = {a: [r for x, r in rows if x == a and r is not None] for a in ('base', 'head')}
    if len(rows) != 2 * N or any(len(v) != N for v in arms.values()):
        return 3, ['NOTRUN: %d base and %d head runs with figures of %d each, %d logs without them'
                   % (len(arms['base']), len(arms['head']), N, lost)]
    red, out, over, med = [], [], {}, {}
    for a, runs in arms.items():
        longest = [r[0] for r in runs]
        over[a], med[a] = sum(r[1] for r in runs), statistics.median(longest)
        out.append('%s: %d of %d over %.2f s, median %.3f s, max %.3f s' % (a, over[a], N, BOUND, med[a], max(longest)))
        if not all(r[2] for r in runs):
            red.append('%s: a content or replica check failed' % a)
        if max(longest) >= HANG:
            red.append('%s: a call reached %.0f s' % (a, HANG))
        for i, what in enumerate(('EIO', 'other errors', 'close() errors', 'short pwrite()s'), 3):
            if any(r[i] for r in runs):
                red.append('%s: %s: %d' % (a, what, sum(r[i] for r in runs)))
    p = fisher_higher(over['head'], over['base'])
    out.append('one-sided Fisher p (head higher) = %.4f' % p)
    if over['head'] > over['base'] and p < P:
        red.append('head has more runs over the bound than 1.0.1 (p < %.2f)' % P)
    if med['head'] > MEDIAN_FACTOR * med['base']:
        red.append("head's median is over %.2f times 1.0.1's" % MEDIAN_FACTOR)
    out.append("the 75-run page's column is pwrite() alone; the figure judged here is the attempt")
    out += ['RED ' + r for r in red]
    out.append('FAIL' if red else 'PASS by comparison with 1.0.1, bound %.2f s exceeded %d of %d on the head'
               % (BOUND, over['head'], N))
    return (1 if red else 0), out


if __name__ == '__main__':
    rc, lines = judge([(f.name.split('-')[0], read_run(f.read_text(errors='replace')))
                       for f in sorted(Path(sys.argv[1]).glob('*-*.log'))])
    print('\n'.join(lines))
    sys.exit(rc)
