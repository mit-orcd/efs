#!/usr/bin/env python3
"""Measure single view stalls and cumulative overlap within each slow leader reply."""
import argparse
import csv
import json
from pathlib import Path

import physical
from analyze import require, stats


def reduce(directory):
    groups = json.loads((directory / 'admission.json').read_text())
    selected = ('solo', 'pair')
    stages = {arm: [] for arm in selected}
    with (directory / 'followers.tsv').open() as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            if row['chosen'] == '1' and row['arm'] in stages:
                stages[row['arm']].append(row)
    result = {}
    for arm in selected:
        rows = stages[arm]
        a = groups[arm]
        require(a['calls'] == len(rows) == 10000, 'missing creates')
        waits = [int(r['leader_wait']) for r in rows]
        result[arm] = dict(admission_pct=round(100*a['admission_ns']/a['call_ns'], 2),
                           call_ms=round(a['call_ns']/a['calls']/1e6, 3),
                           quorum_us=stats(int(r['append_quorum']) for r in rows),
                           reply_us=stats(waits), over_10ms=sum(t >= 10000 for t in waits))
    scans, writes, blocked = [], [], []
    for member in (1, 2, 3):
        reads, locks = physical.view_intervals(directory, member)
        scans.extend(b - a for a, b, _, _ in reads)
        for a, b, _, _ in locks:
            writes.append(b - a)
            overlap = physical.overlap_us(a, b, reads)
            if overlap:
                blocked.append(overlap)
    result['whole_capture'] = dict(slice_us=stats(scans), write_us=stats(writes),
                                   blocked_us=stats(blocked), worst_overlap_us=max(blocked, default=0))
    delays = physical.delays(directory)
    for arm in selected:
        rows = delays[arm]['file_member_wait_write_discovery_us']
        require(rows is not None and len(rows) == result[arm]['over_10ms'],
                'missing lock coverage or wait records')
        result[arm]['longest_slow_reply'] = max(
            (dict(file=f, leader=m, wait_us=t, write_us=w, overlap_us=o)
             for f, m, t, w, o in rows), key=lambda x: x['wait_us'], default=None)
        result[arm]['overlap_ge_5ms_in_slow_replies'] = delays[arm]['apply_blocked_ge_5ms']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='+')
    print(json.dumps({d.name: reduce(d) for d in parser.parse_args().directory}, indent=2))
