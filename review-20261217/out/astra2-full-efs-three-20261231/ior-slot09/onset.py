"""Summarize slot 09 device statistics across retained IOR runs.

Pass the evidence directories in any order. Each has the client's events.jsonl
and one store-device.tsv per member per leg. Measurements cover whole devices.
Only the first and last complete samples inside each phase define its interval.
The cumulative GiB fields count Linux sectors since counter reset, not live data.
"""
import argparse
import csv
import datetime as dt
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from pathlib import Path
from statistics import median


def utc(ns):
    return dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).isoformat(
        timespec='milliseconds').replace('+00:00', 'Z')


def load(path):
    with path.open() as stream:
        return [{k: v if k in ('slot', 'device') or v == '' else int(v)
                 for k, v in row.items()} for row in csv.DictReader(stream, delimiter='\t')]


def interval(a, b):
    def delta(k):
        n = b[k] - a[k]
        if n < 0:
            raise ValueError('counter reset at ' + utc(b['epoch_ns']))
        return n

    elapsed = delta('ns') / 1e9
    if (elapsed <= 0 or a['device'] != b['device'] or a['slot'] != b['slot']
            or abs(delta('epoch_ns') / 1e9 - elapsed) >= 2):
        raise ValueError('not comparable at ' + utc(b['epoch_ns']))
    size = delta('sectors') / 2048
    writes = delta('writes')
    flushes = delta('flushes') if a['flushes'] != '' and b['flushes'] != '' else None
    return dict(start=utc(a['epoch_ns']), end=utc(b['epoch_ns']),
                start_GiB=round(a['sectors'] / 2**21, 3), end_GiB=round(b['sectors'] / 2**21, 3),
                duration_s=round(elapsed, 3), writes=writes, reads=delta('reads'),
                MiB=round(size, 3), W_MiBs=round(size / elapsed, 3),
                avg_KiB=round(size * 1024 / writes, 3) if writes else None,
                write_ms=round(delta('write_ms') / writes, 5) if writes else None,
                queue=round(delta('time_in_queue_ms') / elapsed / 1000, 4),
                busy_pct=round(delta('busy_ms') / elapsed / 10, 3),
                flushes=flushes, flush_ms=round(delta('flush_ms') / flushes, 4) if flushes else None)


def scans(paths):
    segments = defaultdict(list)
    for p in paths:
        by_tag = defaultdict(list)
        with (p / 'fcstor003/events.jsonl').open() as stream:
            for line in stream:
                event = json.loads(line)
                by_tag[event['tag']].append(event)
        for path in sorted(p.glob('fcstor00*/*/store-device.tsv')):
            with path.open() as stream:
                first = next(csv.DictReader(stream, delimiter='\t'))
            if first['slot'] != '/data1/09':
                continue
            host = path.parent.parent.name
            tag = path.parent.name
            if tag not in by_tag:
                raise ValueError(f'missing events for {tag}')
            segments[(host, first['device'])].append(
                (int(first['epoch_ns']), p.parent.name, tag, by_tag[tag], path))
    for (host, dev), series in sorted(segments.items()):
        previous = None
        for _, suite, tag, events, path in sorted(series, key=lambda item: item[0]):
            trace = load(path)
            stamps = [r['epoch_ns'] / 1e9 for r in trace]
            if sorted(stamps) != stamps or len(stamps) < 2:
                raise ValueError(f'invalid sample times in {path}')
            context = dict(host=host, device=dev, suite=suite, tag=tag)
            if previous is not None:
                yield dict(**context, phase='gap_before', rep=0, **interval(previous, trace[0]))
            previous = trace[-1]
            yield dict(**context, phase='leg', rep=0, **interval(trace[0], trace[-1]))
            phases = defaultdict(int)
            pending = {}
            for ev in events:
                if 'begin' in ev:
                    pending[ev['begin']] = ev['t']
                if 'end' not in ev:
                    continue
                name = ev['end']
                start = pending.pop(name)
                end = ev['t']
                phases[name] += 1
                a = bisect_left(stamps, start)
                b = bisect_right(stamps, end) - 1
                if b > a:
                    yield dict(**context, phase=name, rep=phases[name], **interval(trace[a], trace[b]))
            if pending:
                raise ValueError('unmatched phase in ' + tag)


def summary(rows):
    by_suite = defaultdict(list)
    for row in rows:
        by_suite[(row['host'], row['device'], row['suite'])].append(row)
    for (host, dev, suite), group in by_suite.items():
        writes = [r for r in group if r['phase'] in ('write', 'ior-easy_write')]
        reads = [r for r in group if r['phase'] in ('verify', 'ior-easy_read')]
        if not writes or len(writes) != len(reads):
            raise ValueError('incomplete easy phases in ' + suite)
        data = dict(host=host, device=dev, suite=suite, n=len(writes))
        for r, prefix, keys in [
                (writes, 'write_', ['write_ms', 'flush_ms', 'MiB', 'avg_KiB', 'busy_pct', 'queue',
                                    'reads', 'duration_s']),
                (reads, 'read_', ['duration_s', 'reads'])]:
            for key in keys:
                name = prefix + key if key != 'write_ms' else key
                values = [item[key] for item in r if item[key] is not None]
                data[name] = round(median(values), 5) if values else None
        yield data


def save(path, records):
    with path.open('w') as stream:
        w = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(records)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('paths', nargs='+', type=Path, help='evidence trees with events and store-device.tsv')
    p.add_argument('--out', type=Path, default=Path('intervals.csv'))
    p.add_argument('--summary', type=Path, default=Path('medians.csv'))
    args = p.parse_args()
    rows = list(scans(args.paths))
    if not rows:
        p.error('no slot 09 device traces')
    save(args.out, rows)
    save(args.summary, list(summary(rows)))
