#!/usr/bin/env python3
"""K128 step 1 and 5 tables from the utimens_cost.json files of scripts/evidence/k121/utimens_cost.py.

usage: summarize.py DIR   where DIR holds <tree>-<run>/utimens_cost.json (tree = devel | branch; step 1 uses
run1..run3/utimens_cost.json, pass --step1). Prints markdown: (a) utimensat latency (median over runs of the
p50, p95, max per run) and Raft entries per call (c); (b) per run: the caller's errors, the writer's operations
beside the loop and alone, its errors, its longest call, and the fraction of its alone count."""
import json, statistics, sys
from pathlib import Path


def load(d, step1):
    out = {}
    for p in sorted(d.glob('*/utimens_cost.json')):
        tree = 'devel' if step1 else p.parent.name.rsplit('-', 1)[0]
        out.setdefault(tree, []).append(json.loads(p.read_text()))
    return out


def med(v):
    return round(statistics.median(v), 1)


def main():
    step1 = '--step1' in sys.argv
    d = Path([x for x in sys.argv[1:] if not x.startswith('--')][0])
    runs = load(d, step1)
    for tree, rs in runs.items():
        print(f'\n### {tree} ({len(rs)} runs)\n')
        print('| active lanes | utimensat p50 ms | p95 ms | max ms | Raft entries per call |\n|---|---|---|---|---|')
        for n in sorted(rs[0]['a'], key=int):
            a = [r['a'][n]['utimens'] for r in rs]
            c = [r['c'][n]['per_call'] for r in rs if n in r['c']]
            print(f'| {n} | {med([x["p50_ms"] for x in a])} | {med([x["p95_ms"] for x in a])} | {med([x["max_ms"] for x in a])} | '
                  f'{med(c) if c else "-"} |')
        print('\n| lanes | run | utimens failed (of 200) | first errno | writer ops beside | writer ops alone | fraction | writer errors | writer longest ms | BUSY answers |\n|---|---|---|---|---|---|---|---|---|---|')
        for n in sorted(rs[0]['b'], key=int):
            for i, r in enumerate(rs):
                for row in r['b'][n]:
                    e = row['utimens_errors']
                    w, al = row['with_utimens'], row['alone']
                    print(f'| {n} | {i + 1} | {e.get("count", 0)} | {e.get("first", "-")[:28]} | {w["ops"]} | {al["ops"]} | '
                          f'{w["ops"] / al["ops"]:.2f} | {w["errors"]} | {w["longest_ms"]:.0f} | {w["busy_answers"]} |')


if __name__ == '__main__':
    main()
