#!/usr/bin/env python3
"""k17_past_end.py DIR W125: of the saved reads of K017 runs (DIR/SRC-N/out and DIR/SRC-N.report, one
c1_one_host.py run each, classified by s6/k17_ab_report.py), count the answers D65 forbids, per source.

The harness's class `rewrite-in-flight` accepts any mix of old bytes, new bytes and zeros while version k's rewrite
runs, so its count does not tell whether a read showed zeros past the new end. Here each saved read is compared with
version k (the one being written) and k-1:
  zeros-past-new-end  longer than k, and zero somewhere past k's end where k-1 has a non-zero byte (D65, K185)
  old-past-new-end    longer than k, the bytes past k's end all k-1's or both zero (a read split in requests: K186)
  empty / within-new  no longer than k
An INSIDE line is a read of k's length, not equal to k, with zero blocks (4 KiB steps): their offsets, and when the read
began and A's modification ended, in seconds from A's open of version k (the writes log, out/a.stopped).
"""
import importlib.util, json, sys
from collections import Counter
from pathlib import Path


def kind(got, vk, vp):
    if not got:
        return 'empty'
    if len(got) <= len(vk):
        return 'within-new'
    if any(not got[i] and (i >= len(vp) or vp[i]) for i in range(len(vk), len(got))):
        return 'zeros-past-new-end'
    return 'old-past-new-end'


def zero_extents(got, step=4096):
    out = []
    for at in range(0, len(got), step):
        if not any(got[at:at + step]):
            end = min(at + step, len(got))
            if out and out[-1][1] == at:
                out[-1][1] = end
            else:
                out.append([at, end])
    return out


def main(base, w125):
    spec = importlib.util.spec_from_file_location('w125_model', w125)
    w = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(w)
    tally, classes, runs = Counter(), Counter(), Counter()
    for report in sorted(Path(base).glob('*-*.report')):
        src, n = report.stem.split('-')
        out = Path(base) / report.stem / 'out'
        saved = sorted(out.glob('mismatch-*/*/meta.json'), key=lambda m: (m.parts[-3], int(m.parent.name)))
        reads = [line.split() for line in report.read_text().splitlines() if line.startswith('READ ')]
        assert len(saved) == len(reads), (report, len(saved), len(reads))
        runs[src] += 1
        for meta, f in zip(saved, reads):
            d = json.loads(meta.read_text())
            kv = dict(x.split('=', 1) for x in f[7:])
            got, k = (meta.parent / d['name']).read_bytes(), int(kv['k'])
            assert (d['name'], len(got)) == (f[6], int(kv['len'])), (meta, f)
            vk = w.contents(d['name'], k)
            vp = w.contents(d['name'], k - 1) if k else b''
            what = kind(got, vk, vp)
            tally[src, what] += 1
            classes[src, kv['class']] += 1
            if len(got) == len(vk) and got != vk and zero_extents(got):
                a = [x for x in (line.split('\t') for line in (out / 'a.stopped').read_text().splitlines())
                     if x[:2] == [d['name'], str(k)]]
                t0, t1 = (float(a[-1][4]), float(a[-1][5])) if a else (float('nan'),) * 2
                print(f'INSIDE {src} {n} {d["name"]} op={a[-1][2] if a else "?"} len={len(got)} zeros=' +
                      ','.join(f'{x}-{y}' for x, y in zero_extents(got)) +
                      f' read_began=+{d["read_time"] - t0:.3f}s A_closed=+{t1 - t0:.3f}s')
            if what.endswith('past-new-end'):
                print(f'CASE {src} {n} {d["name"]} {what} class={kv["class"]} len={len(got)} len_k={len(vk)} '
                      f'len_k-1={len(vp)}')
    for src in sorted(runs):
        print(f'SOURCE {src} runs={runs[src]} reads={sum(c for (s, _), c in tally.items() if s == src)} ' +
              ' '.join(f'class:{c}={n}' for (s, c), n in sorted(classes.items()) if s == src))
        for what in ('zeros-past-new-end', 'old-past-new-end', 'within-new', 'empty'):
            print(f'PAST {src} {what} {tally[src, what]}')


if __name__ == '__main__':
    # the one rule that can be wrong without a run noticing
    assert kind(b'ab\0\0', b'ab', b'xyzw') == 'zeros-past-new-end' and kind(b'abzw', b'ab', b'xyzw') == 'old-past-new-end'
    assert kind(b'', b'a', b'') == 'empty' and kind(b'a', b'ab', b'x') == 'within-new'
    assert zero_extents(b'a' + bytes(4) + b'b', 1) == [[1, 5]] and zero_extents(b'ab', 1) == []
    main(*sys.argv[1:3])
