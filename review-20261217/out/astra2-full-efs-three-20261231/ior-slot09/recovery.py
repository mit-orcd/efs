"""Reconstruct slot 09 idle intervals, IOR medians and independent local writes."""
import argparse
import json
import re
from pathlib import Path
from statistics import median

from onset import interval, load, save, scans, summary, utc


HOSTS = ('fcstor008', 'fcstor005', 'fcstor007')
CASES = ('sequential-8a', 'fragments-8a', 'sequential-1', 'preallocated-8',
         'sequential-large-8', 'fragments-4', 'fragments-16', 'fragments-8b', 'sequential-8b')


def preflight(text, host, dev, a, b):
    block = text.split('\n' + host + ' pre 0 ', 1)[1].split('\nreal ', 1)[0]
    fields = dict(re.findall(r'^/sys/class/block/' + dev + r'/([^ ]+) +(.+?) *$', block, re.M))
    used = re.search(r'^/dev/' + dev + r' +(\d{12,}) +(\d+) +(\d+) +(\d+)% /data1/09$', block, re.M)
    stat = list(map(int, fields['stat'].split()))
    for i, k in [(0, 'reads'), (4, 'writes'), (6, 'sectors'), (7, 'write_ms'),
                 (9, 'busy_ms'), (10, 'time_in_queue_ms'), (15, 'flushes'), (16, 'flush_ms')]:
        if not a[k] <= stat[i] <= b[k]:
            raise ValueError('preflight counter outside gap: ' + host + ' ' + k)
    if 'No unprivileged SMART via nvme' not in block:
        raise ValueError('check SMART availability')
    details = dict(model=fields['device/model'], firmware=fields['device/firmware_rev'],
                   state=fields['device/state'], used_pct_df=int(used[4]),
                   available_GiB=round(int(used[3])/2**30, 2), discards_at_pre=stat[11],
                   SMART='unavailable', scheduler=fields['queue/scheduler'].split()[0],
                   write_cache=fields['queue/write_cache'], wbt_lat_usec=fields['queue/wbt_lat_usec'])
    for name in ('current_link_speed', 'max_link_speed', 'current_link_width', 'max_link_width'):
        details[name] = fields['device/device/' + name]
    return details


def wall(path):
    with (path/'fcstor003/events.jsonl').open() as f:
        events = [json.loads(line) for line in f]
    rates = {}
    for net in ('rdma', 'tcp'):
        writes = [e for e in events if 'mibs' in e and f'-{net}-' in e['tag']]
        if [e['rep'] for e in writes] != [1, 2, 3]:
            raise ValueError('missing writes in ' + str(path))
        rates[net + '_wall_MiBs'] = round(median(e['mibs'] for e in writes), 3)
    return rates


def device_rows(pre, paths):
    shared, = [line for line in pre.splitlines() if line.startswith('shared ')]
    if not shared.startswith('shared fcstor003 cluster K380 '):
        raise ValueError('unexpected shared reservation')
    windows = list(scans(paths))
    stats = {(r['suite'], r['host']): r for r in summary(windows)}
    rates = [wall(p) for p in paths]
    for host in HOSTS:
        traces = [[load(p) for p in (path/host).glob('*/store-device.tsv')] for path in paths]
        a = max((t[-1] for t in traces[0]), key=lambda x: x['epoch_ns'])
        b = min((t[0] for t in traces[1]), key=lambda x: x['epoch_ns'])
        gap = interval(a, b)
        busy = b['busy_ms'] - a['busy_ms']
        elapsed = (b['ns'] - a['ns'])/1e9
        dev = a['device']
        if a['slot'] != '/data1/09' or busy > elapsed*1000:
            raise ValueError(host)
        data = dict(host=host, device=dev, slot='09', IOR_shared=shared[7:],
                    start=gap['start'], end=gap['end'], gap_s=gap['duration_s'],
                    gap_busy_ms=busy, gap_idle_est_s=round(elapsed-busy/1000, 3),
                    gap_reads=gap['reads'], gap_writes=gap['writes'], gap_MiB=gap['MiB'],
                    gap_flushes=gap['flushes'], **preflight(pre, host, dev, a, b))
        for path, rate in zip(paths, rates):
            name = path.parent.name
            s = stats[name, host]
            wr = [r for r in windows if r['host'] == host and r['suite'] == name and r['phase'] == 'write']
            if s['n'] != 6 or len(wr) != 6 or s['device'] != dev:
                raise ValueError('invalid writes for ' + host)
            metrics = dict(write_ms=s['write_ms'], first_write_ms=wr[0]['write_ms'],
                           busy_pct=s['write_busy_pct'], depth=s['write_queue'],
                           flush_ms=s['write_flush_ms'], avg_KiB=s['write_avg_KiB'],
                           device_MiBs=round(median(r['W_MiBs'] for r in wr), 3), **rate)
            data.update({name + '_' + k: v for k, v in metrics.items()})
        yield data


def local_rows(log, devices):
    entries = [json.loads(l) for l in log.splitlines() if l.startswith('{')]
    if len(entries) != len(devices)*len(CASES):
        raise ValueError('expected one isolation series per member')
    for device in devices:
        rows = [r for r in entries if r['host'] == device['host']]
        if [r['label'] for r in rows] != list(CASES):
            raise ValueError('missing or reordered isolation cases')
        for r in rows:
            a, b = r['start'], r['end']
            if (r['device'] != device['device'] or r['size'] * r['n'] != r['verified']
                    or r['verified'] != 544*2**20 or a['temp_mC'] != '' or b['temp_mC'] != ''):
                raise ValueError('check local measurements for ' + device['host'])
            delta = [j-i for i, j in zip(a['stat'], b['stat'])]
            if delta[4] <= 0 or round(delta[7]/delta[4], 5) != r['block_ms']:
                raise ValueError('inconsistent block counters')
            yield dict(host=r['host'], device=r['device'], slot='09', start=utc(a['time']),
                       case=r['label'], lanes=r['lanes'], KiB=r['size']//1024,
                       verified_MiB=r['verified']//2**20, seconds=r['seconds'], MiBs=r['rate'],
                       mean_pwrite_ms=r['mean_ms'], p99_pwrite_ms=r['p99_ms'],
                       busy_pct=r['busy'], block_ms=r['block_ms'], writes=delta[4],
                       device_MiB=delta[6]/2048, discards=delta[11], flushes=delta[15])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pre', type=Path)
    parser.add_argument('local', type=Path)
    parser.add_argument('p02', type=Path)
    parser.add_argument('p03', type=Path)
    parser.add_argument('--out', type=Path, default=Path('.'))
    args = parser.parse_args()
    devices = list(device_rows(args.pre.read_text(), [args.p02, args.p03]))
    local = list(local_rows(args.local.read_text(), devices))
    save(args.out/'recovery.csv', devices)
    save(args.out/'direct.csv', local)
