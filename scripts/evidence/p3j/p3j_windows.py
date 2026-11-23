#!/usr/bin/env python3
"""Summarize payload-free proposal-window metadata (not a latency benchmark).
Input JSON: {mib, windows:[[{group, session, epoch, seq}, ...], ...]}.
Session is an opaque local label. Windows must be observed, never inferred
from WAL adjacency. Only singleton ADMIT proposals belong in this input.
"""
import collections
import json
import sys

def summarize(data):
    mib = data['mib']
    if not isinstance(mib, (int, float)) or mib <= 0:
        raise ValueError('mib must be positive')
    singles = batches = eligible = windows = 0
    for window in data['windows']:
        windows += 1
        cohorts = collections.defaultdict(list)
        for row in window:
            key = (row['group'], row['session'], row['epoch'])
            cohorts[key].append(row['seq'])
            singles += 1
        for seqs in cohorts.values():
            # Duplicate identities cannot share the existing encoding.
            # Partition in arrival order, cap at the existing 32 tickets.
            current = set()
            for seq in seqs:
                if seq in current or len(current) == 32:
                    batches += 1
                    eligible += len(current) if len(current) > 1 else 0
                    current = set()
                current.add(seq)
            if current:
                batches += 1
                eligible += len(current) if len(current) > 1 else 0
    return dict(windows=windows, singleton_entries=singles,
                modeled_entries=batches, eligible_tickets=eligible,
                singleton_entries_per_mib=singles / mib,
                modeled_entries_per_mib=batches / mib)

if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        def row(seq, session='a', group=0):
            return dict(seq=seq, session=session, group=group, epoch=1)
        cases = [([], 0), ([row(i) for i in range(65)], 3),
                 ([row(1), row(1)], 2),
                 ([row(1), row(2, 'b')], 2),
                 ([row(1), row(2, group=1)], 2),
                 ([row(1), row(2)], 1)]
        for rows, expected in cases:
            assert summarize(dict(mib=1, windows=[rows]))['modeled_entries'] == expected
        assert summarize(dict(mib=1, windows=[[row(1)], [row(2)]]))['modeled_entries'] == 2
        print('PASS: 7 synthetic bounded accounting cases; no production timing claim')
    else:
        print(json.dumps(summarize(json.load(sys.stdin)), sort_keys=True))
