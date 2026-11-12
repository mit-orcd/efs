#!/usr/bin/env python3
"""Markdown tables from the bench.py outputs: python3 scripts/evidence/k126/summarize.py <dir with devel-*.txt and src-*.txt>
(`devel` = the tree without K126, `src` = the branch; names as written by the alternating driver in the page)."""
import glob, json, statistics, sys
from pathlib import Path

d = Path(sys.argv[1])


def rows(pattern):
    out = []
    for f in sorted(glob.glob(str(d / pattern))):
        for line in open(f):
            if line.startswith('K126-BENCH '):
                out.append(json.loads(line[11:]))
    return out


def rng(v):
    return f'{statistics.median(v):.0f} ({min(v):.0f}-{max(v):.0f})'


print('| op | victim kind | n | devel /s median (min-max) | branch /s median (min-max) | branch/devel | branch RPCs per op (calls / lookup / getattr) | devel RPCs per op |')
print('|---|---|---|---|---|---|---|---|')
for op in ('unlink', 'rename'):
    for kind in ('a_empty', 'b_written_here', 'c_written_elsewhere'):
        cell = {}
        for tree in ('devel', 'src'):
            rs = [r for r in rows(f'{tree}-rates-*.txt') if r.get('measure') == 'rate' and r['op'] == op and r['kind'] == kind]
            cell[tree] = rs
        if not cell['devel'] or not cell['src']:
            continue
        dv = [r['per_s'] for r in cell['devel']]
        br = [r['per_s'] for r in cell['src']]

        def per(rs, key):
            vals = [r['rpc'][key] / r['n'] for r in rs if r.get('rpc')]
            return f'{statistics.median(vals):.2f}' if vals else '-'
        print(f"| {op} | {kind} | {cell['src'][0]['n']} | {rng(dv)} | {rng(br)} | {statistics.median(br) / statistics.median(dv):.2f} | "
              f"{per(cell['src'], 'calls')} / {per(cell['src'], 'lookup')} / {per(cell['src'], 'getattr')} | "
              f"{per(cell['devel'], 'calls')} / {per(cell['devel'], 'lookup')} / {per(cell['devel'], 'getattr')} |")
print()
print('| tree | idle unlinks /s (2000 files left 10 s) | refusals (victim refused lines on the 3 members) | RPCs per unlink (calls / lookup / getattr) |')
print('|---|---|---|---|')
for tree in ('devel', 'src'):
    rs = [r for r in rows(f'{tree}-rates-*.txt') if r.get('measure') == 'idle_unlinks']
    if rs:
        rp = [r['rpc'] for r in rs if r.get('rpc')]
        m = lambda key: f"{statistics.median([x[key] / r['n'] for x, r in zip(rp, rs)]):.2f}" if rp else '-'
        print(f"| {tree} | {rng([r['per_s'] for r in rs])} | {[r['refusals'] for r in rs]} | {m('calls')} / {m('lookup')} / {m('getattr')} |")
print()
print('| appenders | op | tree | run | calls | failed calls (errno) | longest call s | refusals | appends ok | append errors |')
print('|---|---|---|---|---|---|---|---|---|---|')
for n in (1, 4, 16):
    for op in ('unlink', 'rename'):
        for tree in ('devel', 'src'):
            for i in (1, 2):
                for r in rows(f'{tree}-cont{n}-{i}.txt'):
                    if r['op'] == op:
                        print(f"| {n} | {op} | {'devel' if tree == 'devel' else 'branch'} | {i} | {r['calls']} | {r['failed'] or 0} | {r['longest_s']} | {r['refusals']} | {r['appends_ok']} | {r['append_errors'] or 0} |")
