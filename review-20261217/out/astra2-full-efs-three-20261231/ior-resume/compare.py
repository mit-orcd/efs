#!/usr/bin/env python3
"""Compare one baseline and one final production suite. Keep clocks and sample counts explicit."""
import argparse
import csv
import math
from pathlib import Path
import statistics
import sys

from extract import BENCH, CLIENT, HOSTS, LEGS, check, extract


IOR = ('easy_write', 'easy_read', 'hard_write', 'hard_read')
MIXED = ('mixed_read', 'mixed_write', 'mixed_copy', 'mixed_verify')
CASES = (*IOR, *BENCH, *MIXED)
TRANSPORTS = ('rdma', 'tcp')


def index(rows):
    cells = {}
    metadata = set()
    for row in rows:
        key = (row['transport'], row['case'], int(row['rep']))
        check(key not in cells, f'duplicate {key}')
        check(int(row['rc']) == 0 and row['client'] == CLIENT and row['members'] == ','.join(HOSTS)
              and row['leader_0'] == row['leader_2'] == HOSTS[0] and row['slot'] == '09',
              f'inconsistent configuration {key}')
        check((row['transport'], row['run']) in zip(TRANSPORTS, LEGS), f'wrong leg for {key}')
        check(bool(row['ior_MiBs']) == (row['case'] in IOR), f'wrong clock for {key}')
        metadata.add((row['round'], row['source'], row['shared'], row['other_work']))
        cells[key] = row
    expected = {(tr, name, i) for tr in TRANSPORTS for name in CASES
                for i in ((1, 2, 3) if name in IOR else (1,))}
    check(expected == cells.keys(), 'missing or unexpected samples')
    check(len(metadata) == 1, 'mixed suites')
    for tr in TRANSPORTS:
        check(len({(s['cluster'], s['term_0'], s['term_2']) for s in cells.values()
                   if s['transport'] == tr}) == 1, f'changed cluster or terms for {tr}')
    return cells


def load(path):
    if path.is_dir():
        return index(extract(path))
    with path.open(newline='') as inp:
        return index(csv.DictReader(inp))


def compare(base, final):
    check({r['cluster'] for r in base.values()}.isdisjoint(r['cluster'] for r in final.values()),
          'cluster reused between suites')
    for tr in TRANSPORTS:
        for case in CASES:
            clocks = ('wall', 'ior') if case in IOR else ('efs-bench' if case in BENCH else 'mixed',)
            reps = (1, 2, 3) if case in IOR else (1,)
            for clock in clocks:
                field = 'ior_MiBs' if clock == 'ior' else 'wall_MiBs'
                row = dict(transport=tr, case=case, clock=clock, samples=len(reps))
                for label, source in (('base', base), ('final', final)):
                    data = [source[tr, case, rep] for rep in reps]
                    rates = [float(d[field]) for d in data]
                    check(all(math.isfinite(v) and v > 0 for v in rates), f'invalid rate for {case}')
                    row[label+'_median_MiBs'] = statistics.median(rates)
                    row[label+'_samples_MiBs'] = ' '.join(format(v, '.3f') for v in rates)
                    row[label+'_matches_start_end'] = ' '.join(
                        f"{d['matches_start']}/{d['matches_end']}" for d in data)
                    for k in ('round', 'source', 'shared', 'other_work'):
                        row[label+'_'+k] = data[0][k]
                row['change_pct'] = round(100*(row['final_median_MiBs']/row['base_median_MiBs']-1), 3)
                yield row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path, help='round folder or CSV from extract.py')
    parser.add_argument('final', type=Path, help='round folder or CSV from extract.py')
    args = parser.parse_args()
    try:
        rows = list(compare(load(args.baseline), load(args.final)))
    except (OSError, ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, csv.Error) as exc:
        parser.error(str(exc))
    out = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
