"""Offline K256 comparison. See compare.md for the independent receipt contract."""
import argparse
import hashlib
import json
import re
import statistics
from datetime import datetime
from fractions import Fraction
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate JSON key')
    return result


def positive(n):
    return type(n) is int and n > 0


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_log(path, receipt, seen):
    require(not path.is_symlink() and path.is_file(), f'missing or linked {path}')
    data = path.read_bytes()
    sha = digest(data)
    require(receipt['complete'] is True and receipt['sha256'] == sha and sha not in seen,
            f'incomplete, changed or reused {path}')
    seen.add(sha)
    transport = [line for line in data.splitlines() if b'efsd: transport' in line]
    require(len(transport) == 1, f'missing or ambiguous transport in {path}')
    # log_ts.c installs this UTC prefix before transport startup unless disabled.
    match = re.fullmatch(rb'([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z )?'
                         rb'efsd: transport rdma: rdma on mlx5_0 \(TCP carries setup\)', transport[0])
    require(match, f'wrong transport or timestamp in {path}')
    if match[1]:
        datetime.strptime(match[1].decode('ascii'), '%Y-%m-%dT%H:%M:%S.%fZ ')


def validate(root, approved_sha):
    raw = (root / 'receipt.json').read_bytes()
    require(digest(raw) == approved_sha, 'unapproved receipt')
    plan = json.loads(raw, object_pairs_hook=unique)
    campaign = plan['campaign']
    require(re.fullmatch(r'[A-Za-z0-9_-]+', campaign), 'campaign')
    client, members = plan['client'], plan['members']
    require(isinstance(members, list) and len(members) == 3 and len(set([client] + members)) == 4,
            'need four distinct hosts')
    require(re.fullmatch(r'fcstor00[3-6]', client) and
            all(re.fullmatch(r'fcstor0(0[3-9]|1[0-5])', h) for h in members), 'ineligible host')
    bookings = plan['bookings']
    require(set(bookings) == set([client] + members), 'booking coverage')
    for host, booking in bookings.items():
        require(booking['role'] == ('client' if host == client else 'member') and
                booking['exclusive'] is True and booking['campaign'] == campaign and
                isinstance(booking['id'], str) and booking['id'].strip(), 'booking evidence')
    require(all(bookings[h]['id'] != bookings[client]['id'] for h in members), 'shared client booking')
    require(plan['build'] == 'c4' and re.fullmatch('[0-9a-f]{40}', plan['commit']), 'build')
    binaries = plan['binaries']
    require(set(binaries) == {'efsd', 'efs-fuse', 'efs-mgmt'} and
            all(re.fullmatch('[0-9a-f]{64}', sha) for sha in binaries.values()), 'binary receipts')
    load = plan['load']
    require(all(positive(load[k]) for k in ('threads', 'mounts', 'seconds')), 'load')
    count = load['threads'] * load['mounts']
    rates = {'split': [], 'together': []}
    expected = {f'{campaign}-{arm}{r}' for arm in rates for r in range(6)}
    require(set(plan['samples']) == expected, 'receipt coverage')
    seen = set()
    for line in (root / 'rows.jsonl').read_bytes().splitlines():
        row = json.loads(line, object_pairs_hook=unique)
        arm, r = row['arm'], row['run']
        tag = f'{campaign}-{arm}{r}'
        require(type(r) is int and arm in rates and tag in expected, 'duplicate or unexpected row')
        expected.remove(tag)
        sample = plan['samples'][tag]
        require(digest(line) == sample['row_sha256'] and row['logs'] == tag, 'unbound row')
        require(row['net'] == 'rdma' and row['device'] == 'mlx5_0' and
                all(row[k] == plan[k] for k in ('build', 'commit', 'binaries', 'client', 'members', 'load')),
                'configuration mismatch')
        first = 1 + (r + r // 3) % 3
        leaders = [first, first if arm == 'together' else first % 3 + 1]
        mounts = [1 + (r + i) % 3 for i in range(load['mounts'])]
        for field, want in [('asked', leaders), ('leaders', leaders), ('mount_members', mounts)]:
            require(row[field] == want and all(positive(i) for i in row[field]), field)
        workers = row['workers']
        require(isinstance(workers, list) and len(workers) == count and
                all(positive(w['files']) and w['ok'] is True and type(w['id']) is int for w in workers)
                and sorted(w['id'] for w in workers) == list(range(count)), 'worker evidence')
        ns = row['elapsed_ns']
        require(positive(ns) and ns >= load['seconds'] * 10**9, 'elapsed time')
        require(type(row['took']) in (int, float) and
                abs(row['took'] - ns / 10**9) <= 0.005000001, 'rounded time mismatch')
        rate = Fraction(sum(w['files'] for w in workers) * 10**9, ns)
        require(positive(row['files_per_s']) and row['files_per_s'] == round(rate), 'rate mismatch')
        rates[arm].append(rate)
        directory = root / tag
        require(not directory.is_symlink() and directory.is_dir(), 'run directory')
        logs = sample['logs']
        require(isinstance(logs, list) and len(logs) == 3, 'log count')
        for i, (host, log) in enumerate(zip(members, logs), 1):
            require(log['run_id'] == tag and positive(log['member']) and log['member'] == i and
                    log['host'] == host and log['fresh'] is True, 'log identity')
            check_log(directory / f'n{i}.log', log, seen)
    require(not expected, 'missing rows')
    return statistics.median(rates['split']) / statistics.median(rates['together'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('approved_sha')
    args = parser.parse_args()
    try:
        ratio = validate(args.root, args.approved_sha)
    except (ValueError, OSError, TypeError, KeyError, OverflowError) as exc:
        print('WITHHOLD', exc)
        return 2
    passed = ratio <= Fraction(6, 5)
    print('PASS' if passed else 'FAIL', 'split/together', ratio)
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
