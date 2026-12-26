#!/usr/bin/env python3
"""sum.py RUNS.jsonl MEMBER.log... [--wire RPCWIRE.log]   (probe pass)   |   sum.py --self-check
Members: one row per cell and member, from the batch-obs and kp-obs lines around the cell's burst (a burst is a run
of 5 s intervals with more than 500 new log entries; bursts must match the cells one to one, in order).
--wire: request latency by (type, tag, sub, probe) inside each cell's client-clock window."""
import collections, json, sys


def obs(path, prefix):
    out = []
    for line in open(path, errors='replace'):
        at = line.find(prefix + ' {')
        if at >= 0:
            out.append(json.loads(line[at + len(prefix) + 1:]))
    return out


def bursts(entries, floor=500):
    """entries = cumulative log entries per line -> [(line before, line after)]"""
    out, start = [], None
    for i in range(1, len(entries)):
        busy = entries[i] - entries[i - 1] > floor
        if busy and start is None:
            start = i - 1
        if not busy and start is not None:
            out.append((start, i - 1))
            start = None
    assert start is None, 'the last burst has no idle line after it'
    return out


def member(path, cells):
    bo, kp = obs(path, 'batch-obs'), obs(path, 'kp-obs')
    pair = [(b, min(kp, key=lambda k: abs(k['mono_us'] - b['mono_us']))) for b in bo]
    pair = [(b, k) for b, k in pair if abs(k['mono_us'] - b['mono_us']) < 1_000_000]
    bo, kp = [b for b, _ in pair], [k for _, k in pair]
    found = bursts([b['hist']['wal_entries']['sum'] for b in bo])
    assert len(found) == len(cells), (path, 'bursts', len(found), 'cells', len(cells))
    for cell, (i, j) in zip(cells, found):
        secs = (cell['t1'] - cell['t0']) / 1e9
        def h(k):
            return (bo[j]['hist'][k]['n'] - bo[i]['hist'][k]['n'], bo[j]['hist'][k]['sum'] - bo[i]['hist'][k]['sum'])
        def s(k):
            a, b = kp[i].get(k, [0, 0]), kp[j].get(k, [0, 0])
            return b[0] - a[0], b[1] - a[1]
        def mean(p):
            return round(p[1] / p[0]) if p[0] else None
        def busy(p):
            return round(p[1] / 1e6 / secs, 2)
        ent, syncs = h('wal_entries'), h('wal_entries')[0]
        assert busy(s('s7')) <= 1.05, (path, cell['name'], 'h->mu held more than the cell', busy(s('s7')))
        yield {'cell': cell['name'], 'rate': cell['rate'], 'secs': round(secs, 1),
               'log_entries_per_create': round(sum(v - bo[i]['commands'][k]
                                                for k, v in bo[j]['commands'].items()) / cell['files'], 1),
               'entries_per_sync': round(ent[1] / syncs, 1) if syncs else None, 'syncs_per_s': round(syncs / secs),
               'log_sync_us': mean(h('sync_us')), 'log_sync_busy': busy(h('sync_us')),
               'kv_sync_us': mean(h('kv_release_us')), 'kv_sync_busy': busy(h('kv_release_us')),
               'apply_us': mean(s('s8')), 'apply_busy': busy(s('s8')),
               'mu_wait_us': mean(s('s6')), 'mu_held': busy(s('s7')),
               'pump_cpu': round((kp[j]['pumpcpu_us'] - kp[i]['pumpcpu_us']) / 1e6 / secs, 2),
               'creates_in_service': round(s('s9')[1] / s('s9')[0] / 1000, 1) if s('s9')[0] else None,
               'create_req_us': mean(s('t125')), 'commands': {k: v - bo[i]['commands'][k]
                   for k, v in bo[j]['commands'].items() if v - bo[i]['commands'][k] > 100}}


def wire(path, cells):
    pend, done = collections.defaultdict(collections.deque), []
    for line in open(path, errors='replace'):
        p = line.split()
        if len(p) < 12:
            continue
        ns, d, key = int(p[0]), p[2], (p[3], p[4])
        if d == 'S':
            pend[key].append((ns, (int(p[6]), int(p[8]), int(p[9]), int(p[10]))))
        elif pend[key]:
            t, kind = pend[key].popleft()
            done.append((t, ns - t, kind))
    for c in cells:
        per = collections.defaultdict(list)
        for t, dur, kind in done:
            if c['t0'] <= t <= c['t1'] and dur < 100e6:
                per[kind].append(dur / 1000)
        for kind, v in sorted(per.items(), key=lambda x: -len(x[1])):
            v.sort()
            if len(v) > 100:
                yield {'cell': c['name'], 'type,tag,sub,probe': kind, 'n': len(v),
                       'mean_us': round(sum(v) / len(v)), 'p50_us': round(v[len(v) // 2]), 'p99_us': round(v[len(v) * 99 // 100])}


def self_check():
    assert bursts([0, 5, 2000, 4000, 4003, 4003, 9000, 9001]) == [(1, 3), (5, 6)]


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['--self-check']:
        self_check()
        sys.exit(print('ok'))
    w = None
    if '--wire' in args:
        at = args.index('--wire')
        w = args[at + 1]
        del args[at:at + 2]
    cells = [c for c in map(json.loads, open(args[0])) if c['pass'] != 'stock']  # one cluster: smoke, then probe
    for log in args[1:]:
        for row in member(log, cells):
            print(json.dumps({'member': log, **row}))
    if w:
        for row in wire(w, cells):
            print(json.dumps(row))
