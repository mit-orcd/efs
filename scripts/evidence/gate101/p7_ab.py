#!/usr/bin/env python3
"""Head against base, for part 7's speed lines: five alternating rounds. A line passes when the head's median rate is at
least 0.95 of the base's and its times at most 1.1; worse in all five rounds is also reported (tech lead, fable).
Usage: p7_ab.py rate HEAD BASE [FILES] | compact HEAD BASE WORK | p99 RESULTS.tsv | --self-check"""
import os, re, statistics as st, subprocess, sys
from pathlib import Path


RATE_FLOOR, TIME_CEIL = 0.95, 1.1        # head's median against 1.0's (fable, committed before the run)


def judge_rounds(name, head, base, higher_is_better):
    worse = sum((h < b) if higher_is_better else (h > b) for h, b in zip(head, base))
    ratio = st.median(head) / st.median(base) if st.median(base) else 1.0
    ok = ratio >= RATE_FLOOR if higher_is_better else ratio <= TIME_CEIL
    print(f'AB {name}: rounds {len(head)}, head worse in {worse}; head median {st.median(head):g} '
          f'({min(head):g}..{max(head):g}), base median {st.median(base):g} ({min(base):g}..{max(base):g}), '
          f'ratio {ratio:.3f} verdict={"ok" if ok else "FAILED"}', flush=True)
    if worse == len(head):
        print(f'REPORT {name}: head worse in all {worse} rounds: to fable and the tech lead, whatever the verdict', flush=True)


def collect(one_round):
    got = {}                                    # (name, higher_is_better) -> {'head': [...], 'base': [...]}
    for k in range(5):
        for side in (('base', 'head') if k % 2 == 0 else ('head', 'base')):
            for name, val in one_round(side).items():
                got.setdefault(name, {'head': [], 'base': []})[side].append(val)
    for n, v in got.items():
        judge_rounds(n[0], v['head'], v['base'], n[1])


def main():
    mode = sys.argv[1]
    if mode == '--self-check':
        import contextlib, io
        for head, base, up, want in ((96, 100, True, 'ok'), (94, 100, True, 'FAILED'),
                                     (109, 100, False, 'ok'), (112, 100, False, 'FAILED')):
            out, seen = io.StringIO(), []
            with contextlib.redirect_stdout(out):
                collect(lambda side: (seen.append(side), {('x', up): head if side == 'head' else base})[1])
            assert len(seen) == 10 and f'verdict={want}' in out.getvalue() and 'REPORT x' in out.getvalue(), out.getvalue()
        print('SELF-CHECK PASS')
    elif mode == 'rate':
        head, base = sys.argv[2:4]
        files = sys.argv[4] if len(sys.argv) > 4 else '10000'
        tool = Path(__file__).resolve().parents[1] / 'k454/create_rate.py'

        def one(side):
            tree = head if side == 'head' else base
            out = subprocess.run([sys.executable, str(tool), tree, files], capture_output=True, text=True).stdout
            print(out, end='', flush=True)
            got = {(f'create rate {lay}', True): float(v)
                   for lay, v in re.findall(r'layout=(\w+) .*per_second=(\d+)', out)}
            assert len(got) == 2, f'{side}: no two RATE lines'
            return got
        collect(one)
    elif mode == 'compact':
        head, base, work = sys.argv[2:5]
        src = Path(__file__).resolve().parents[1] / 'k503/merge_time.c'
        for side, tree in (('head', head), ('base', base)):
            subprocess.run(['gcc', '-O2', '-D_GNU_SOURCE', f'-I{tree}/include', '-o', f'{work}/{side}.bin', str(src),
                            f'{tree}/libefs.a', '-lpthread', '-lm', '-ldl'], check=True)
        n = [0]

        def one(side):
            got = {}
            for shape in (('400', '4', '0'), ('32', '16', '1')):
                n[0] += 1
                run = f'{work}/run{n[0]}'       # new each time: nothing is removed on the host
                os.mkdir(run)
                out = subprocess.run([f'{work}/{side}.bin', run, *shape], capture_output=True, text=True, check=True).stdout
                line = next(x for x in out.splitlines() if x.startswith('TIME'))
                print(side, line, flush=True)
                for what in ('export', 'compact'):
                    got[(f'{what} files={shape[0]} overlap={shape[2]}', False)] = float(re.search(what + r'=([\d.]+)', line)[1])
            return got
        collect(one)
    elif mode == 'p99':
        rows = [x.split('\t') for x in open(sys.argv[2]).read().splitlines()]
        for side in ('head', 'base'):
            v = [float(re.search(r'p99_open=([\d.]+)', '\t'.join(r))[1]) for r in rows if r[0] == side]
            print(f'P99 open() {side}: {v} median {st.median(v):g} s (printed, read by the lead and fable)')
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
