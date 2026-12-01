#!/usr/bin/env python3
"""K190, evidence only: read the runs of a view_trace.py build.

view_trace_sum.py DIR            DIR holds truncate_series.py's run-N.n[123].log, run-N.w[01].log
view_trace_sum.py --self-check

A slow round is a mount's `report-stale` line with pull_ms >= 3000; slow rounds of one run ending within 0.1 s are
one episode. For each it prints what the mount asked and was answered, what the members said about the asked lane
(lane = chunk index here: 16 chunks, 64 lanes) between the first and the last ask, the first change of that lane after
the last ask, and what happened to the asked chunk between the last shrink and the first ask: refusals at pack, at
apply (why=1: the file's epoch moved between pack and apply), and the leader's cuts at or below it (a log line names
no report, so these are per file, not per writer). Then the same counts for every other writer-view call.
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


def since_shrink(members, ino, ci, first):
    """What the members logged of this chunk between the last shrink before `first` and `first`."""
    shrink = max((t for t, x in members[0] if t <= first and x.startswith('vt: shrink ') and fields(x)['ino'] == ino),
                 default=first)
    seg = [(x, fields(x)) for m in members for t, x in m if shrink <= t <= first and f' ino={ino} ' in x]
    mine = [(x, f) for x, f in seg if f.get('ci') == str(ci)]
    return dict(shrink_ms_before=round((first - shrink) * 1000),
                pack_refused=sum(x.startswith(('raft-host: pub-stale ', 'raft-host: pub-excused ')) for x, _ in mine),
                apply_refused_why=sorted({int(f['why']) for x, f in mine
                                          if x.startswith('evidence: report-apply refused ')}),
                cuts_at_or_below=sorted({int(f['ci']) for x, f in seg
                                         if x.startswith('raft-host: pub-cut ') and int(f['ci']) <= ci}))


def study(members, mount, call, end):
    ino, ci, asks = call
    lane = ci % 64
    a, last = asks[0][0] - .005, asks[-1][0]
    between = [(t, x) for m in members for t, x in m if a <= t <= last]
    sites = collections.Counter(fields(x)['site'] for _, x in between
                                if x.startswith('vt: busy ') and fields(x).get('ino') == ino)
    lag = [(int(f['row_epoch']), int(f['lane_epoch'])) for _, x in between if x.startswith('vt: busy site=lane-epoch')
           for f in [fields(x)] if int(f['ci']) == ci]
    served = sum(x.startswith('vt: serve ') and fields(x)['ino'] == ino and int(fields(x)['ci']) == ci
                 for _, x in between)
    shrinks = sum(x.startswith('vt: shrink ') and fields(x)['ino'] == ino for t, x in members[0] if a <= t <= last)
    during = [s for s in lane_sets(members, lane, ino) if asks[0][0] <= s[0] <= last]
    later = next((s for s in lane_sets(members, lane, ino) if s[0] > last), None)
    shown = [fields(x) for t, x in mount if asks[0][0] - .005 <= t <= asks[0][0] and x.startswith('k208-view ')
             and f' ci={ci} ' in x]
    sweep = collections.Counter(x.split()[1] for _, x in between
                                if x.startswith('vt: sweep-') and fields(x)['ino'] == ino)
    ages = [int(fields(x)['age_ms']) for _, x in between
            if x.startswith('vt: sweep-age ') and fields(x)['ino'] == ino]
    send = next(((t, fields(x)) for t, x in mount if t > end and x.startswith('vt: send ') and fields(x)['ino'] == ino),
                None)
    return dict(ci=ci, asks=len(asks), answers=''.join('B' if s == BUSY else 'o' if s == '0' else f'[{s}]'
                                                       for _, _, s, _ in asks),
                span_ms=round((asks[-1][0] - asks[0][0]) * 1000), served=served, sites=dict(sites),
                row_minus_lane=[r - x for r, x in lag], lane_changes_during=[(round(s[0] - a, 3), *s[1:]) for s in during],
                shrinks=shrinks, sweep=dict(sweep), sweep_age_max_ms=max(ages, default=None),
                busy_epochs=sorted({e for _, _, s, e in asks if s == BUSY}),
                newest_record=[(int(f['newest']), int(f['record'])) for f in shown],
                first_change_after_last_ask_ms=None if not later else (round((later[0] - last) * 1000), *later[1:]),
                since_shrink=since_shrink(members, ino, ci, asks[0][0]),
                next_send=None if not send else (round(send[0] - end, 3), send[1]['status'], 'epoch=' + send[1]['epoch']))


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
            other[f'calls with {len(asks)} asks, last answer ' + ('ok' if asks[-1][2] == '0' else 'busy')] += 1
            if asks[0][2] != BUSY:
                other['first answer not busy'] += 1
                continue
            end = asks[-1][0]
            moved = [s for s in lane_sets(members, ci % 64, ino) if asks[0][0] - .005 <= s[0] <= end]
            other['first answer busy, ' + ('ended ok' if asks[-1][2] == '0' else 'ended busy')] += 1
            if asks[-1][2] != '0':
                continue
            other['busy then ok: lane changed by ' + (moved[0][1] if moved else 'nothing seen')] += 1
            other['busy then ok: the asker sent a report between its asks'] += any(
                asks[0][0] < t < end and x.startswith('vt: send ') for t, x in mounts[m])
            if moved:
                peer = per_mount['w1' if m == 'w0' else 'w0']
                other['busy then ok: the other writer was in a view call when the lane moved'] += any(
                    q[0][0] <= moved[0][0] <= q[-1][0] for _, _, q in peer)
            seen = since_shrink(members, ino, ci, asks[0][0])
            other['busy then ok: since the shrink, asked chunk refused at apply for the epoch'] += 1 in seen['apply_refused_why']
            other['busy then ok: since the shrink, a cut at or below the asked chunk'] += bool(seen['cuts_at_or_below'])
            other['busy then ok: both of those'] += 1 in seen['apply_refused_why'] and bool(seen['cuts_at_or_below'])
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
    stop = max((t for t, x in members[0] if x.startswith('vt: shrink ')), default=0)
    swept = [t for t, x in members[0] if x.startswith('vt: lane-set by=sweep ')]
    other['lane changes by sweep'] += len(swept)
    other['lane changes by sweep after the last shrink of the run'] += sum(t > stop for t in swept)
    other['slow calls: sweep proposals between the asks'] += sum(got['sweep'].get('sweep-propose', 0)
                                                                for *_, got in found)
    return len(episodes), found, other


def self_check():
    def log(*rows):
        return [(100 + t, x) for t, x in rows]
    members = [log((0.001, 'vt: busy site=lane-epoch ino=7 ci=3 lane=3 row_epoch=5 lane_epoch=4'),
                   (1.0, 'vt: shrink ino=7 epoch=6 size=0'),
                   (1.5, 'vt: lane-set by=publish ino=7 ci=2 from=5 to=6'),
                   (3.3, 'vt: lane-set by=publish ino=7 ci=67 from=4 to=6')), [], []]
    asks = [(100 + i * .4, i, '5', 0) for i in range(8)]
    members[0] = sorted(members[0] + log(
        (-.02, 'vt: shrink ino=7 epoch=5 size=0'),
        (-.01, 'evidence: report-apply refused why=1 ino=7 ci=3'),
        (-.003, 'raft-host: pub-cut ino=7 claim=9 to=1 from ci=2 dropped=1'),
        (-.003, 'raft-host: pub-stale why=image-base ino=7 ci=2 rec_base=1'),
        (-.002, 'raft-host: pub-cut ino=7 claim=9 to=1 from ci=5 dropped=1')))
    mount = log((-.0005, 'k208-view ino=7 ci=3 newest=5 record=5 captured=1'),
                (3.4, 'vt: send ino=7 count=1 ci=3 epoch=6 pub=9 rc=0 status=0'))
    got = study(members, mount, ('7', 3, asks), 103.15)
    assert got['answers'] == 'BBBBBBBB' and got['row_minus_lane'] == [1] and got['shrinks'] == 1
    assert got['lane_changes_during'] == []
    assert got['first_change_after_last_ask_ms'] == (500, 'publish', '4', '6')
    assert got['next_send'] == (0.25, '0', 'epoch=6') and got['newest_record'] == [(5, 5)]
    assert got['since_shrink'] == dict(shrink_ms_before=20, pack_refused=0, apply_refused_why=[1], cuts_at_or_below=[2])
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
