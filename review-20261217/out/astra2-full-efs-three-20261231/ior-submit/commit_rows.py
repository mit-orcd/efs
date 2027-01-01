"""Validate the monotonic Raft admission timeline on a new three-member cluster.

Use read_leg(evidence, case), e.g. read_leg(Path('evidence'), '128-tcp-ib').
It returns a dict keyed by (group, term, idx) with leader stamps and follower
durations only. Each covering event can serve multiple commands. These are
per-admission exposures, never total disk or network utilization.
"""
import csv
from pathlib import Path

RAFT = 'group term idx append0 append1 send ack durable commit apply0 apply1'.split()
WAL = 'group term idx write0 write1 sync0 sync1'.split()


def ordered(row, fields, where):
    times = [row[k] for k in fields.split()]
    if not times or times[0] <= 0 or times != sorted(times):
        raise ValueError(f'{where} inconsistent stamps {fields} {times}')


def read_rows(path, header):
    rows = {}
    with Path(path).open(newline='') as f:
        reader = csv.reader(f, delimiter='\t')
        if next(reader, None) != header:
            raise ValueError(f'{path} header')
        for lineno, values in enumerate(reader, 2):
            if len(values) != len(header):
                raise ValueError(f'{path} line {lineno} incomplete record or overflow')
            row = dict(zip(header, map(int, values)))
            key = row['group'], row['term'], row['idx']
            if key in rows or key[0] not in (0, 2) or min(key[1:]) < 1:
                raise ValueError(f'{path} line {lineno} duplicate or invalid {key}')
            rows[key] = row
    return rows


def read_leg(evidence, case, leader='fcstor007', peers=('fcstor008', 'fcstor005')):
    base = Path(evidence) / leader / case
    out = read_rows(base / 'admit-raft.tsv', RAFT)
    if not out:
        raise ValueError(f'{case} no leader samples')
    for host in (leader, *peers):
        folder = Path(evidence) / host / case
        if host != leader and read_rows(folder / 'admit-raft.tsv', RAFT):
            raise ValueError(f'{case} extra leader {host}')
        wal = read_rows(folder / 'admit-wal.tsv', WAL)
        if wal.keys() != out.keys():
            raise ValueError(f'{folder} WAL key mismatch: {len(out.keys()-wal.keys())} absent, '
                             f'{len(wal.keys()-out.keys())} unexpected')
        for key, row in out.items():
            log = wal[key]
            where = f'{folder} {key}'
            ordered(log, 'write0 write1 sync0 sync1', where)
            if host == leader:
                row.update(log)
                ordered(row, 'append0 write0 write1 append1 send ack commit apply0 apply1', where)
                ordered(row, 'sync1 apply0', where)
                ordered(row, 'sync1 durable', where)
            else:
                row[host + '_write_ns'] = log['write1'] - log['write0']
                row[host + '_to_sync_ns'] = log['sync0'] - log['write1']
                row[host + '_sync_ns'] = log['sync1'] - log['sync0']
    return out


if __name__ == '__main__':
    import sys
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python3 -B commit_rows.py EVIDENCE')
    for tag in ('128-tcp-ib', '128-rdma-pool'):
        records = read_leg(sys.argv[1], tag)
        print(tag, len(records), 'admissions, 3x WAL key coverage')
