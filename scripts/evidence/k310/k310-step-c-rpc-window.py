# Run: python3.9 scripts/evidence/k310/k310-step-c-rpc-window.py MOUNT_LOG WORKLOAD_LOG. Page: docs/status/2026-12/client-scaling-k310.md.
"""Reduce stock RPC-PROF deltas against recorded sequential write intervals."""
import argparse
import calendar
import datetime
import json
from pathlib import Path
import re

MIB = 1 << 20
GUARD_NS = 2_000_000
LINE = re.compile(
    r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.(\d{3})Z RPC-PROF '
    r'calls=(\d+) checkout_us=(\d+) send_us=\d+ recv_us=\d+ '
    r'busy_us=\d+ busy_n=\d+ checkout_wait_n=(\d+) .*\breport=(\d+)/(\d+)us(?:\s|$)'
)


def snapshots(log):
    result = []
    for line in log.splitlines():
        if ' RPC-PROF calls=' not in line:
            continue
        parts = LINE.match(line)
        if not parts:
            raise ValueError(f'unrecognized RPC-PROF line: {line}')
        stamp, millis, calls, checkout, slow_checkout, reports, wait = parts.groups()
        utc = datetime.datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S')
        wall_ns = calendar.timegm(utc.timetuple()) * 1_000_000_000 + int(millis) * 1_000_000
        current = dict(wall_ns=wall_ns, calls=int(calls), checkout_us=int(checkout),
                       checkout_wait_n=int(slow_checkout), reports=int(reports), wait_us=int(wait))
        if result and any(current[k] < result[-1][k] for k in current):
            raise ValueError('non-monotonic time or cumulative counter')
        result.append(current)
    return result


def reduce(log, writer):
    rows = snapshots(log)
    mono_ns, real_ns = writer['anchor_ns']
    shift = real_ns - mono_ns
    start = writer['first_write_ns'] + shift
    end = writer['last_close_ns'] + shift
    prime = [r for r in rows if r['wall_ns'] < start-GUARD_NS]
    if not prime:
        raise ValueError('no confirmed profiled RPC dump before cell')
    inside = [r for r in rows if start+GUARD_NS <= r['wall_ns'] <= end-GUARD_NS]
    result = dict(profile='EFS_RPC_PROF=1', timestamps='EFS_LOG_TS=1', snapshot_count=len(rows),
                  preflight=prime[-1], guarded_internal_snapshots=len(inside))
    if len(inside) < 2:
        return dict(result, reason='fewer than two guarded snapshots within the write-to-close interval')
    first, last = inside[0], inside[-1]
    lower, upper = first['wall_ns'], last['wall_ns']
    if upper <= lower:
        raise ValueError('invalid snapshot interval')
    calls = last['reports'] - first['reports']
    wait_us = last['wait_us'] - first['wait_us']
    if calls == 0 and wait_us != 0:
        raise ValueError('wait sum changed without a matching count; non-atomic boundary')
    elapsed = (upper-lower)/1e9
    all_calls = last['calls'] - first['calls']
    checkout_us = last['checkout_us'] - first['checkout_us']
    slow_checkouts = last['checkout_wait_n'] - first['checkout_wait_n']
    checkout = dict(scope='all profiled RPCs on this mount', calls=all_calls,
                    total_us=checkout_us, mean_us=checkout_us/all_calls if all_calls else None,
                    count_ge_100us=slow_checkouts,
                    fraction_ge_100us=slow_checkouts/all_calls if all_calls else None,
                    report_only_us=None, report_only_count_ge_100us=None)
    intervals = [(start_ns+shift,end_ns+shift)
                 for worker in writer['writer_records']
                 for _,start_ns,end_ns in worker['writes']]
    assert len(intervals)*MIB == writer['bytes_written']
    complete = sum(lower <= b < upper for _,b in intervals)
    uncertain = sum(min(abs(b-lower),abs(b-upper)) <= GUARD_NS for _,b in intervals)
    boundary_crossings = sum(a<lower<=b or a<upper<=b for a,b in intervals)
    return dict(result, first=first,last=last,matched_seconds=elapsed,
                gap_start_s=(lower-start)/1e9,gap_end_s=(end-upper)/1e9,
                count=calls,wait_sum_us=wait_us,report_s=calls/elapsed,checkout=checkout,
                mean_wait_us=wait_us/calls if calls else None,
                average_reply_wait_occupancy=wait_us/1e6/elapsed,
                logical_bytes_completed=complete*MIB,
                logical_bytes_per_report=complete*MIB/calls if calls else None,
                writes_with_boundary_ambiguous_completion=uncertain,
                writes_crossing_a_snapshot=boundary_crossings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mount_log', type=Path)
    parser.add_argument('workload_log', type=Path)
    args = parser.parse_args()
    record, = [json.loads(line) for line in args.workload_log.read_text().splitlines() if line.startswith('{')]
    print(json.dumps(reduce(args.mount_log.read_text(),record),indent=2))


if __name__ == '__main__':
    main()
