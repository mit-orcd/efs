#!/usr/bin/env python3
"""k17_shapes.py FILES FINAL W125: the shape of every saved read of a k17_ab.sh series, from its bytes.

FILES is a copy of the series directory (runs/PHASE-SRC-N/out), FINAL the report lines of all its runs, W125 the
content model. Prints a `CASE` line per read outside class rewrite-in-flight, and per rewrite-in-flight read with the old
length and zeros to its end (how far it equals version k and k-1, from where on it is zeros, the re-read and the settled
content). Then it counts those cases per shape and source with how the re-read and the settled content relate to k, and
counts the non-empty rewrite-in-flight reads by source, length (that of k, of k-1 or
another) and the order of their 128 KiB chunks' contents: `k` new, `p` old, `z` zeros, `?` none (equal runs merged; a
chunk equal to both counts as k). A run's READ lines are paired with its saved reads in the report's own order (client,
then number: two readers can save the same file at the same length with other bytes); it fails if a pair differs in
name or length, or a count differs.
"""
import importlib.util, json, sys
from collections import Counter
from pathlib import Path

CHUNK = 128 << 10


def prefix(a, b):
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if a[:mid] == b[:mid] else (lo, mid - 1)
    return lo


def main(files, final, w125):
    spec = importlib.util.spec_from_file_location('w125_model', w125)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    tally, seen, saved, shapes = Counter(), 0, {}, {}
    for line in Path(final).read_text().splitlines():
        if not line.startswith('READ '):
            continue
        f = line.split()
        phase, src, n, side, _, name = f[1:7]
        kv = dict(x.split('=', 1) for x in f[7:])
        out = Path(files) / 'runs' / f'{phase}-{src}-{n}' / 'out'
        if out not in saved:
            saved[out] = sorted(out.glob('mismatch-*/*/meta.json'), key=lambda m: (m.parts[-3], int(m.parent.name)))[::-1]
        m = saved[out].pop() if saved[out] else sys.exit(f'no saved read left for: {line}')
        d = json.loads(m.read_text())
        got, k = (m.parent / d['name']).read_bytes(), int(kv['k'])
        if (m.parts[-3][-1], d['name'], len(got)) != (side, name, int(kv['len'])):
            sys.exit(f'{m} does not belong to: {line}')
        vk, vp = w.contents(name, k), w.contents(name, k - 1) if k else b''
        seen += 1
        order = []
        for o in range(0, len(got), CHUNK):
            p = got[o:o + CHUNK]
            order.append('k' if vk[o:o + len(p)] == p else 'p' if vp[o:o + len(p)] == p else 'z' if p == bytes(len(p)) else '?')
        order = ''.join(c for i, c in enumerate(order) if i == 0 or c != order[i - 1])
        length = 'len-k' if len(got) == len(vk) else 'len-k-1' if len(got) == len(vp) else 'len-other'
        shape = kv['class'] if kv['class'] != 'rewrite-in-flight' else \
            {'z': 'rewrite-all-zeros', 'pz': 'rewrite-old-then-zeros'}.get(order) if got and length == 'len-k-1' else None
        if shape:
            at = out / 'settled' / name
            settled = 'gone' if not at.is_file() else 'v' + ','.join(
                str(j) for j in range(w.MAX_VERSIONS + 1) if w.contents(name, j) == at.read_bytes())
            print(f'CASE {phase} {src} {n} {name} {shape} k={k} len={len(got)} len_k={len(vk)} len_k-1={len(vp)} '
                  f'equals_k_to={prefix(got, vk)} equals_k-1_to={prefix(got, vp)} zeros_from={len(got.rstrip(bytes(1)))} '
                  f'reread={"v%d" % d["version"] if d.get("settled") else "gone"} settled={settled} in_flight={kv["in_flight"]}')
            against = lambda v: 'gone' if v is None else 'k' if v == k else 'later' if v > k else 'earlier'  # noqa: E731
            c = shapes.setdefault((shape, src), Counter())
            c['reads'] += 1
            c['reread ' + against(d['version'] if d.get('settled') else None)] += 1
            # the settled content may equal several versions: k if k is one of them
            held = None if settled == 'gone' else [int(j) for j in settled[1:].split(',') if j]
            c['settled ' + ('none' if held == [] else against(k if held and k in held else held and held[0]))] += 1
        if kv['class'] == 'rewrite-in-flight' and got:
            tally[src, length, order] += 1
    if any(saved.values()):
        sys.exit('saved reads without a READ line')
    print(f'reads {seen}')
    for key, c in sorted(shapes.items()):
        print('SHAPE', *key, ' '.join(f'{k.replace(" ", "-")}={c[k]}' for k in sorted(c)))
    for key, count in sorted(tally.items()):
        print('REWRITE', *key, count)


if __name__ == '__main__':
    main(*sys.argv[1:4])
