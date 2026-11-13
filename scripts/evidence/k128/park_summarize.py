#!/usr/bin/env python3
"""K128 park round: tables from the output of park_measure.sh (usage: park_summarize.py OUTDIR).

Per lane count and run: the writer's ops beside the utimens loop over its ops alone for the same wall time (fraction),
BUSY answers the writer's mount saw per 1,000 REPORTs, parks per 1,000 REPORTs and park duration p50/p95/max (ms),
utimensat p50, caller errors, the load at the start; then the plain write path (writer alone, ops/s) and the `stall`
gate's fraction and verdict."""
import json, re, statistics, sys
from pathlib import Path


def pct(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))] if s else float('nan')


def main():
    out = Path(sys.argv[1])
    runs = sorted(out.glob('*-[0-9]*'), key=lambda p: (int(p.name.rsplit('-', 1)[1]), p.name))
    rows, plain, stall = [], {}, []
    for d in runs:
        arm, i = d.name.rsplit('-', 1)
        j = d / 'utimens_cost.json'
        load = (d / 'load_start_utimens_cost').read_text().strip() if (d / 'load_start_utimens_cost').exists() else '?'
        if j.exists():
            r = json.loads(j.read_text())
            for n, lst in r['b'].items():
                for row in lst:
                    w, al = row['with_utimens'], row['alone']
                    rep = w.get('reports', 0)
                    us = [x / 1000 for x in w.get('park_us', [])]
                    rows.append((int(n), int(i), arm, load, w['ops'] / al['ops'] if al['ops'] else 0,
                                 1000 * w['busy_answers'] / rep if rep else float('nan'),
                                 1000 * len(us) / rep if rep else float('nan'),
                                 f'{pct(us, 50):.1f}/{pct(us, 95):.1f}/{max(us) if us else float("nan"):.1f}',
                                 row['utimens_during_writer']['p50_ms'], row['utimens_errors'].get('count', 0),
                                 w.get('capped', 0), w.get('park_timeouts', 0)))
                    plain.setdefault((int(n), arm), []).append(al['ops'] / al['wall_s'])
        sl = d / 'stall.log'
        if sl.exists():
            m = re.search(r'fraction of alone ([0-9.]+)', sl.read_text())
            stall.append((int(i), arm, (d / 'load_start_stall').read_text().strip() if (d / 'load_start_stall').exists() else '?',
                          m.group(1) if m else 'none', (d / 'stall.rc').read_text().strip() if (d / 'stall.rc').exists() else '?'))
    print('| lanes | pair | arm | load | writer fraction | BUSY per 1000 REPORTs | parks per 1000 REPORTs | park p50/p95/max ms | utimensat p50 ms | caller errors | cap refusals | park timeouts |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in sorted(rows):
        print(f'| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]:.2f} | {r[5]:.1f} | {r[6]:.1f} | {r[7]} | {r[8]} | {r[9]} | {r[10]} | {r[11]} |')
    print('\n| lanes | arm | writer alone ops/s per run | median |\n|---|---|---|---|')
    for (n, arm), v in sorted(plain.items()):
        print(f'| {n} | {arm} | {", ".join(f"{x:.0f}" for x in v)} | {statistics.median(v):.0f} |')
    print('\n| pair | arm | load | `stall` fraction | rc |\n|---|---|---|---|---|')
    for r in sorted(stall):
        print(f'| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} |')


if __name__ == '__main__':
    main()
