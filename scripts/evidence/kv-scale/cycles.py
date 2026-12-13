#!/usr/bin/env python3
"""L1 merge bytes per L1 cycle from a bench merge log and (creates, log size) samples: cycles.py KVLOG SAMPLES.

A cycle is the n-th L1 merge of each of the 15 big ranges (range >= 256). Folds (l0only=1) are not L1 merges, and a
merge under 1 MiB is not counted (one big-numbered range holds a single small row and merges hundreds of times).
WINDOW lines: merge bytes per create by class between the ends of consecutive cycles (flush and WAL are not in the log).
"""
import bisect, re, sys

def parse(lines, samples, merges=None):
    """lines: (offset, text); samples: (creates, offset). Returns {cycle: [bytes, ranges, first, last]}.
    merges, if given, receives (creates, class, bytes) for every merge."""
    offs = [o for _, o in samples]
    seen, out, cur = {}, {}, None
    for off, text in lines:
        if text.startswith('kv-compact: start'):
            r = int(re.search(r'range=(-?\d+)', text).group(1))
            cur = (r, 'l0only=0' not in text)
        elif text.startswith('kv-compact: end') and cur is not None:
            (r, fold), cur = cur, None
            size = int(re.search(r'bytes=(\d+)', text).group(1))
            at = samples[min(bisect.bisect_left(offs, off), len(samples) - 1)][0] if samples else 0
            if merges is not None:
                merges.append((at, 'fold' if fold else 'big_l1' if r >= 256 else 'small_l1', size))
            if fold or r < 256 or size < 1 << 20:
                continue
            n = seen[r] = seen.get(r, 0) + 1
            c = out.setdefault(n, [0, 0, at, at])
            c[0] += size
            c[1] += 1
            c[3] = at
    return out

def main(kvlog, sample_file):
    lines, off = [], 0
    with open(kvlog, 'rb') as f:
        for raw in f:
            lines.append((off, raw.decode('ascii', 'replace')))
            off += len(raw)
    samples = [tuple(map(int, s.split())) for s in open(sample_file)]
    merges, prev = [], None
    for n, (b, ranges, first, last) in sorted(parse(lines, samples, merges).items()):
        print('CYCLE %d l1_bytes=%d ranges=%d first_at=%d last_at=%d' % (n, b, ranges, first, last))
        if prev is not None and last > prev:
            per = {}
            for at, kind, size in merges:
                if prev < at <= last:
                    per[kind] = per.get(kind, 0) + size
            print('WINDOW %d..%d %s B/create' % (prev, last, ' '.join(
                '%s=%d' % (k, v // (last - prev)) for k, v in sorted(per.items()))))
        prev = last

if __name__ == '__main__':
    main(*sys.argv[1:])
