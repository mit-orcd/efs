#!/usr/bin/env python3
"""python3 matrix_table.py <matrix.sh out dir>: one line per run of the K205 matrix kept under <out>/{comb,bonly}/
stall-<lead0>-<lead2>-<stopped>-<round>, then the counts per arm.

write    the driver's longest write() per file, every write() that returned an errno or a short count (errno or bytes,
         seconds), and any other bad result (fsync(), close(), read-back).
valid    the mount logged RDMA transport up, the leaders were as placed and the stall lasted 40 s.
path a   a running member logged a forwarded command of 29 s or more (forward-slow cmd=); sub 5 of cmd 88 is PREPARE.
cut      node-waiter-cut lines in the mount log (path b fix); fcut: forward-cut lines of running members (K205 F1)."""
import collections, json, re, sys
from pathlib import Path

root = Path(sys.argv[1])
for arm in ('comb', 'bonly'):
    n = collections.Counter()
    for run in sorted((root / arm).glob('stall-*'), key=lambda p: (p.name.split('-')[4], p.name)):
        line = [x for x in (run / 'run.log').read_text(errors='replace').splitlines()
                if x.startswith('K205 stopped_forward ')]
        o = json.loads(line[-1][len('K205 stopped_forward '):]) if line else {}
        if 'g' not in o or 'close' not in o['g']:
            print(arm, run.name, 'NO RESULT')
            n['no result'] += 1
            continue
        mnt = (run / 'mnt.log').read_text(errors='replace')
        stopped = run.name.split('-')[3]
        waits, fcut = collections.Counter(), 0
        for log in run.glob('n[0-9].log'):
            if log.name == f'n{stopped}.log':
                continue
            text = log.read_text(errors='replace')
            fcut += text.count('raft-host: forward-cut')
            for m in re.finditer(r'forward-slow cmd=(\d+)(?: sub=(\d+))? group=\d+ to=\d+ ms=(\d+)', text):
                if int(m.group(3)) >= 29000:
                    waits[f'{m.group(1)}/{m.group(2) or 0}'] += 1
        stall = round(o['cont_at'][1] - o['stop_at'][1], 1)
        valid = 'RDMA transport up' in mnt and o['leaders_before'] == {str(i): v for i, v in zip((0, 2), o['want_leaders'])} \
            and 39 <= stall <= 42
        odd = [f'{k}:{x[5] or x[4]}@{x[2]}s' for k in 'fg' for x in o[k]['first_not_full']]
        other = [x for x in o['bad'] if 'write()' not in x]
        a = bool(waits)
        cut = mnt.count('node-waiter-cut')
        fail = o['verdict'] != 'PASS'
        print(f"{arm} {run.name} {o['verdict']} valid={valid} longest={o['f']['longest_s']}/{o['g']['longest_s']} "
              f"odd={odd} other={other} cut={cut} fcut={fcut} path_a={dict(waits) or '-'}")
        n['runs'] += 1
        n['valid'] += valid
        key = 'with path a' if a else 'without path a'
        n[key] += 1
        n[key + ', FAIL'] += fail
        n[key + ', with cut'] += bool(cut)
        n['runs with a forward-cut'] += bool(fcut)
    print(arm, dict(n))
