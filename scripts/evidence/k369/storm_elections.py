#!/usr/bin/env python3
"""Elections and leaderless time of storm.py OUT directories, from the once-a-second member samples (member logs drop
role lines when their queue is full). Usage: storm_elections.py OUT..."""
import json, sys
from pathlib import Path


def rows(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.startswith('{')]


for out in map(Path, sys.argv[1:]):
    files = json.loads((out / 'summary.json').read_text())['files']
    samples = rows(out / 'samples.jsonl')
    t0 = samples[0]['t']
    total, partial = 0.0, 0
    print(f'== {out} files={files}')
    for g in ('g0', 'g2'):
        led, since, gaps, term, stepdowns, events = False, None, [], None, {}, []
        for row in samples:
            members = {n: row[n][g] for n in ('n1', 'n2', 'n3') if g in row.get(n, {})}
            partial += len(members) < 3
            if not members:
                continue
            leader = any(m['role'] == 'LEADER' for m in members.values())
            new = max(m['term'] for m in members.values())
            down = 0
            for n, m in members.items():
                down += max(0, m['capacity_stepdowns'] - stepdowns.get(n, 0))
                stepdowns[n] = m['capacity_stepdowns']
            if down:
                events.append(f'{row["t"] - t0:.0f}s capacity step-down x{down}')
            if term is not None and new > term:
                events.append(f'{row["t"] - t0:.0f}s term {term}->{new}')
            term = new
            if led and not leader and since is None:
                since = row['t']
            elif leader and since is not None:
                gaps.append(row['t'] - since)
                since = None
            led = led or leader
        if since is not None:
            gaps.append(samples[-1]['t'] - since)
        first = next(row[n][g]['term'] for row in samples for n in ('n1',) if g in row.get(n, {}))
        total += sum(gaps)
        print(f' {g}: term {first}->{term} (elections {term - first}) capacity_stepdowns={sum(stepdowns.values())} '
              f'gaps={len(gaps)} leaderless={sum(gaps):.0f} longest={max(gaps, default=0):.0f}')
        print('    ' + '; '.join(events))
    print(f' leaderless_per_10k_files={total / files * 1e4:.1f} total={total:.0f} samples={len(samples)} '
          f'member_answers_missing={partial}')
