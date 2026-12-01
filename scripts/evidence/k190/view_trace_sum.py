#!/usr/bin/env python3
"""K190, evidence only: read the runs of a view_trace.py build.

view_trace_sum.py DIR            DIR holds truncate_series.py's run-N.n[123].log, run-N.w[01].log
view_trace_sum.py --self-check

A slow round is a mount's `report-stale` line with pull_ms >= 3000; slow rounds of one run ending within 0.1 s are
one episode. For each it prints what the mount asked and was answered, what the members said about the asked lane
(lane = chunk index here: 16 chunks, 64 lanes) between the first ask and the end of the pull, and the first change of
that lane afterwards. Then the same counts for every other writer-view call of the runs (the denominator).
"""
import collections, datetime, re, sys
from pathlib import Path

BUSY = '5'
STAMP = re.compile(r'^(\S+?)Z (.*)')


def lines(path):
    for line in open(path, errors='replace'):
        if m := STAMP.match(line.rstrip('\n')):
            yield datetime.datetime.fromisoformat(m[1] + '+00:00').timestamp(), m[2]


def fields(text):
    return dict(re.findall(r'(\w[\w-]*)=([^ ]+)', text))


def calls(mount):
    """The writer-view calls of a mount's log: [(ino, ci, [(time, attempt, status, epoch)])]; attempt 0 starts one."""
    out, open_ = [], {}
    for t, text in mount:
        if text.startswith('vt: ask '):
            f = fields(text)
            key = f['ino'], int(f['ci'])
            if f['attempt'] == '0' or key not in open_:
                open_[key] = []
                out.append((*key, open_[key]))
            open_[key].append((t, int(f['attempt']), f['status'], int(f['epoch'])))
    return out


def lane_sets(members, lane, ino):
    """(time, cause, from, to) of every change of the lane's content epoch, as member 1 applied it."""
    for t, text in members[0]:
        if text.startswith('vt: lane-set '):
            f = fields(text)
            at = f.get('lane', f.get('ci'))
            if f.get('ino') == ino and at is not None and int(at) % 64 == lane:
                yield t, f['by'], f.get('from', '?'), f['to']


def study(members, mount, call, end):
    ino, ci, asks = call
    lane = ci % 64
    a = asks[0][0] - .005
    between = [(t, x) for m in members for t, x in m if a <= t <= end]
    sites = collections.Counter(fields(x)['site'] for _, x in between
                                if x.startswith('vt: busy ') and fields(x).get('ino') == ino)
    lag = [(int(f['row_epoch']), int(f['lane_epoch'])) for _, x in between if x.startswith('vt: busy site=lane-epoch')
           for f in [fields(x)] if int(f['ci']) == ci]
    served = sum(x.startswith('vt: serve ') and fields(x)['ino'] == ino and int(fields(x)['ci']) == ci
                 for _, x in between)
    shrinks = sum(x.startswith('vt: shrink ') and fields(x)['ino'] == ino for t, x in members[0] if a <= t <= end)
    during = [s for s in lane_sets(members, lane, ino) if a <= s[0] <= end]
    later = next((s for s in lane_sets(members, lane, ino) if s[0] > end), None)
    sweep = collections.Counter(x.split()[1] for _, x in between
                                if x.startswith('vt: sweep-') and fields(x)['ino'] == ino)
    ages = [int(fields(x)['age_ms']) for _, x in between
            if x.startswith('vt: sweep-age ') and fields(x)['ino'] == ino]
    cut = sorted({x.split()[1] for m in members for t, x in m if a - .03 <= t <= a and x.startswith('raft-host: pub-')
                  and f'ino={ino} ' in x})
    send = next(((t, fields(x)) for t, x in mount if t > end and x.startswith('vt: send ') and fields(x)['ino'] == ino),
                None)
    return dict(ci=ci, asks=len(asks), answers=''.join('B' if s == BUSY else 'o' if s == '0' else f'[{s}]'
                                                       for _, _, s, _ in asks),
                span_ms=round((asks[-1][0] - asks[0][0]) * 1000), served=served, sites=dict(sites),
                row_minus_lane=[r - x for r, x in lag], lane_changes_during=[(round(s[0] - a, 3), *s[1:]) for s in during],
                shrinks=shrinks, sweep=dict(sweep), sweep_age_max_ms=max(ages, default=None),
                first_lane_change_after=None if not later else (round(later[0] - end, 3), *later[1:]),
                next_send=None if not send else (round(send[0] - end, 3), send[1]['status'], 'epoch=' + send[1]['epoch']),
                before=cut)


def one_run(base):
    members = [list(lines(f'{base}.n{i}.log')) for i in (1, 2, 3)]
    mounts = {m: list(lines(f'{base}.{m}.log')) for m in ('w0', 'w1')}
    slow = sorted((t, m, int(fields(x)['pull_ms'])) for m, log in mounts.items() for t, x in log
                  if x.startswith('report-stale: ') and int(fields(x)['pull_ms']) >= 3000)
    episodes, found, used = [], [], set()
    for t, m, pull in slow:
        if not episodes or t - episodes[-1][-1][0] > .1:
            episodes.append([])
        episodes[-1].append((t, m, pull))
    per_mount = {m: calls(log) for m, log in mounts.items()}
    for n, episode in enumerate(episodes):
        for t, m, pull in episode:
            for k, call in enumerate(per_mount[m]):
                if t - pull / 1000 - .01 <= call[2][0][0] <= t:
                    used.add((m, k))
                    found.append((n, m, pull, study(members, mounts[m], call, t)))
    other = collections.Counter()
    for m, cs in per_mount.items():
        for k, (ino, ci, asks) in enumerate(cs):
            if (m, k) in used:
                continue
            other['calls'] += 1
            if asks[0][2] != BUSY:
                other['first answer not busy'] += 1
                continue
            end = asks[-1][0]
            moved = [s for s in lane_sets(members, ci % 64, ino) if asks[0][0] - .005 <= s[0] <= end]
            other['first answer busy, ' + ('ended ok' if asks[-1][2] == '0' else 'ended busy')] += 1
            other['busy then ok: lane changed by ' + (moved[0][1] if moved else 'nothing seen')] += asks[-1][2] == '0'
    cuts = sum(x.startswith('raft-host: pub-cut ') for log in members for _, x in log)
    sends = collections.Counter(fields(x)['status'] for log in mounts.values() for _, x in log
                                if x.startswith('vt: send '))
    again = collections.Counter((m, fields(x)['pub']) for m, log in mounts.items() for _, x in log
                                if x.startswith('vt: send ') and fields(x)['pub'] != '0')
    other['REPORT sends'] += sum(sends.values())
    other['REPORT answered busy'] += sends[BUSY]
    other['REPORT answered stale'] += sends['11']
    other['publication ids sent twice'] += sum(v > 1 for v in again.values())
    other['pub-cut lines'] += cuts
    other['lane changes by sweep'] += sum(x.startswith('vt: lane-set by=sweep ') for _, x in members[0])
    return len(episodes), found, other


def self_check():
    def log(*rows):
        return [(100 + t, x) for t, x in rows]
    members = [log((0.001, 'vt: busy site=lane-epoch ino=7 ci=3 lane=3 row_epoch=5 lane_epoch=4'),
                   (1.0, 'vt: shrink ino=7 epoch=6 size=0'),
                   (1.5, 'vt: lane-set by=publish ino=7 ci=2 from=5 to=6'),
                   (3.3, 'vt: lane-set by=publish ino=7 ci=67 from=4 to=6')), [], []]
    asks = [(100 + i * .4, i, '5', 0) for i in range(8)]
    got = study(members, log((3.4, 'vt: send ino=7 count=1 ci=3 epoch=6 pub=9 rc=0 status=0')), ('7', 3, asks), 103.15)
    assert got['answers'] == 'BBBBBBBB' and got['row_minus_lane'] == [1] and got['shrinks'] == 1
    assert got['lane_changes_during'] == [] and got['first_lane_change_after'] == (0.15, 'publish', '4', '6')
    assert got['next_send'] == (0.25, '0', 'epoch=6')
    assert calls(log((0, 'vt: ask ino=7 ci=3 attempt=0 node=1 status=5 epoch=0'),
                     (.05, 'vt: ask ino=7 ci=3 attempt=1 node=1 status=0 epoch=6')))[0][2][1][3] == 6
    print('self-check PASS')


if __name__ == '__main__':
    if sys.argv[1] == '--self-check':
        self_check()
        raise SystemExit
    total, episodes = collections.Counter(), 0
    runs = sorted(Path(sys.argv[1]).glob('run-*.n1.log'), key=lambda p: int(p.name.split('.')[0][4:]))
    for path in runs:
        base = str(path)[:-len('.n1.log')]
        n, found, other = one_run(base)
        episodes += n
        total.update(other)
        for e, m, pull, got in found:
            print(f'{Path(base).name} episode {e + 1} {m} pull_ms={pull} {got}')
    print(f'runs={len(runs)} episodes={episodes}')
    for k, v in sorted(total.items()):
        print(f'{v:7d}  {k}')
