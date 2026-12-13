#!/usr/bin/env python3
"""K345: the stat()ed file's commits in each run of the stamped series (step1_stamps.py + step2_stamps.py).
Usage: step2.py OUT ARM. Client stages from the stat()ing and the owning mount's logs; each member request as
received -> proposed -> applied, with the answer it gave."""
import re, sys
from datetime import datetime
from pathlib import Path

out, arm = Path(sys.argv[1]), sys.argv[2]
NAMES = {(24, 0): 'mirror', (25, 0): 'sync', (23, 4): 'BEGIN', (23, 3): 'SURRENDER', (23, 10): 'CANCEL'}
STAGES = ['session admit', 'mirror pair 1', 'BEGIN', 'owner dequeues', 'owner drain + publish', 'SURRENDER',
          'mirror pair 2', 'CANCEL until the reply']


def stamped(path):
    for line in path.read_text(errors='replace').split('\n'):
        m = re.match(r'(\d{4}-\d\d-\d\dT[\d:.]+)Z (.*)', line)
        if m:
            yield datetime.strptime(m[1], '%Y-%m-%dT%H:%M:%S.%f').timestamp(), m[2]


def q(v):
    v = sorted(v)
    return 'n=%d p50=%.3f p90=%.3f max=%.3f' % (len(v), v[len(v) // 2], v[len(v) * 9 // 10], v[-1]) if v else '-'


rows, server, answers, pauses, client, expired, sleeps = [], {}, {}, [], {}, [0, 0], []
late_busy, tickets, stale, props = [0, 0], [], [0, 0], {}
split = []   # per stat(): run, total, returned, queue wait, rights change, commits proposed, the other stat()
for run in sorted(out.glob(arm + '-*.out'), key=lambda p: int(p.stem.split('-')[1])):
    text = run.read_text(errors='replace')
    kept = re.search(r'^run directory (\S+)', text, re.M)
    logs = sorted(out.glob(run.stem + '.*.log')) or sorted(Path(kept[1], 'cluster').glob('*.log'))
    log = {p.name.split('.')[-2]: list(stamped(p)) for p in logs}
    ino = re.search(r'STATINO open (\d+)', text)[1]
    secs = float(re.search(r'STAT open returned=\S+ seconds=([\d.]+)', text)[1])
    a, b = log['creator'], log['other']
    reqs = []   # [command, received, proposed, applied, rc, replied]
    for n in ('n1', 'n2', 'n3'):
        open_ = {}
        for t, line in log[n]:
            m = re.match(r'raft-host: apply-sleep us=(\d+)', line)
            if m:
                sleeps.append(int(m[1]) / 1e6)
            m = re.match(r'k345 (recv|proposed|applied|reply) cmd=(\d+) act=(\d+) ino=(\d+) g=\d+ rc=(-?\d+) t=(\d+)', line)
            if not m:
                continue
            stage, key, i, rc, tid = m[1], (int(m[2]), int(m[3])), m[4], int(m[5]), m[6]
            if stage == 'recv':
                open_[tid] = {'key': key, 'ino': i, 'recv': t}
            elif tid in open_ and open_[tid]['key'] == key and open_[tid]['ino'] == i:
                r = open_[tid]
                r[stage] = t
                if stage == 'applied':
                    r['arc'] = rc
                if stage == 'reply':
                    r['rc'] = rc
                    del open_[tid]
                    if 'applied' in r and 'proposed' in r:
                        expired[1] += 1
                        expired[0] += r['arc'] == -13 and r['applied'] - r['proposed'] >= 0.39
                    if i == ino and key in NAMES:
                        reqs.append(r)
    for r in sorted(reqs, key=lambda r: r['recv']):
        name = NAMES[r['key']]
        answers[name, r['rc']] = answers.get((name, r['rc']), 0) + 1
        if r['rc'] == -13 and 'applied' in r:
            late_busy[1] += 1
            late_busy[0] += r['applied'] - r['proposed'] >= 0.39
        if 'proposed' in r and 'applied' in r:
            server.setdefault((name, 'received to answer'), []).append(r['applied'] - r['recv'])
        if 'proposed' in r:
            server.setdefault((name, 'received to proposed'), []).append(r['proposed'] - r['recv'])
            if 'applied' in r:
                server.setdefault((name, 'proposed to answer'), []).append(r['applied'] - r['proposed'])

    def first(lines, pattern, after=0.0):
        return next((t for t, line in lines if t >= after and re.match(pattern, line)), None)

    def last(lines, pattern):
        return next((t for t, line in reversed(lines) if re.match(pattern, line)), None)
    start = first(b, r'k345 lookup-in name=open ')
    end = last(b, r'k345 lookup-out name=open rc=0 ')
    admit = first(b, r'k345 admit-end ', start)
    begin_send = first(b, r'k345 deleg-send ino=%s act=4 ' % ino, start)
    begin = first(b, r'k345 deleg-reply ino=%s act=4 rc=0 ' % ino, start)
    drain = first(a, r'k345 a-begin ino=%s ' % ino, begin or 0)
    flushed = first(a, r'k345 a-flushed ino=%s rc=0 ' % ino, drain or 0)
    surrendered = first(a, r'k345 deleg-reply ino=%s act=3 rc=0 ' % ino, flushed or 0)
    pair2 = next((r['reply'] for r in sorted(reqs, key=lambda r: r['reply']) if r['key'] == (25, 0) and r['rc'] == 0
                  and r['recv'] >= (surrendered or 0) - 0.005), None)
    # A command the member gave up on can still apply, so it may never be answered OK: take the state it left instead.
    by_state = []
    if begin is None:
        begin = first(b, r'delegation metadata ino=%s .*barrier=1' % ino, start or 0)
        by_state.append('BEGIN')
        drain = first(a, r'k345 a-begin ino=%s ' % ino, begin or 0)
        flushed = first(a, r'k345 a-flushed ino=%s rc=0 ' % ino, drain or 0)
        surrendered = first(a, r'k345 deleg-reply ino=%s act=3 rc=0 ' % ino, flushed or 0)
    if surrendered is None:
        surrendered = first(a, r'delegation observe ino=%s .*phase=5 ' % ino, flushed or 0)
        by_state.append('SURRENDER')
    if pair2 is None or (surrendered and pair2 < surrendered - 0.005):
        pair2 = first(b, r'delegation metadata ino=%s .*phase=5 ' % ino, surrendered or 0)
        by_state.append('pair2')
    at = [admit, begin_send, begin, drain, flushed, surrendered, pair2, end]
    missing = [n for n, t in zip(STAGES, at) if t is None] + ([] if start else ['start'])
    if missing:
        print('%s: no stamp for %s' % (run.stem, ', '.join(missing)))
        rows.append((run.stem, secs, None))
    else:
        if by_state:
            print('%s: stage end read from state, not an OK answer: %s' % (run.stem, ', '.join(by_state)))
        rows.append((run.stem, secs, [x - y for x, y in zip(at, [start] + at[:-1])]))
    # The split: A's queue, the rights change (mirror pairs, BEGIN, SURRENDER, CANCEL), the rest of that LOOKUP (session
    # admit, A's store and publication), and the two requests around it (the parent's LOOKUP and the GETATTR).
    got = re.search(r'STAT open returned=(\S+)', text)[1]
    d = rows[-1][2]
    moved = '' if re.search(r'^LEADERS after g0=m1 g2=m2', text, re.M) else ' (a leader moved)'
    parent_in = first(b, r'k345 lookup-in name=held ')
    parent_out = first(b, r'k345 lookup-out name=held ', parent_in or 0)
    attr_in = first(b, r'k345 getattr-in ', end or 0)
    attr_out = first(b, r'k345 getattr-out ', attr_in or 0)
    around = (parent_out - parent_in if parent_out else 0) + (attr_out - attr_in if attr_out else 0)
    inside = [line for t, line in b if start and end and start <= t <= end]
    admits = sum(bool(re.match(r'k345 sess-reply cmd=[1-9]\d* rc=0 ', x)) for x in inside)
    data = sum(bool(re.match(r'k345 ticket-end ino=%s rc=0 |report-irec ino=%s size=12288 .*sync=1 rc=0' % (ino, ino), x))
               for t, x in a if start and end and start <= t <= end)
    mine = [r for r in reqs if start and end and start <= r['recv'] <= end]
    split.append((run.stem + moved, secs, got, d and max(d[3], 0), d and sum(d[i] for i in (1, 2, 5, 6, 7)),
                  d and d[0] + d[4] + min(d[3], 0), around, len(mine), sum(r['applied'] - r['recv'] for r in mine if 'applied' in r),
                  admits, data))
    # how often each command for the file was proposed, and STALE answers that follow a BUSY of the same command
    seq, busy = {}, set()
    for r in sorted(reqs, key=lambda r: r['recv']):
        name = NAMES[r['key']]
        if r['rc'] == -14:
            stale[0] += name in busy
            stale[1] += 1
        if r['rc'] == -13:
            busy.add(name)
        seq[name] = seq.get(name, 0) + ('proposed' in r)
    for name, c in seq.items():
        props.setdefault(name, []).append(c)
    t_begin = first(a, r'k345 ticket-begin ino=%s ' % ino, drain or 0)
    t_end = first(a, r'k345 ticket-end ino=%s ' % ino, t_begin or 0)
    if t_begin and t_end and flushed:
        tickets.append((t_end - t_begin, flushed - t_end))
    tids = set()
    for t, line in b:
        m = re.match(r'k345 (?:admit-begin|deleg-send ino=%s) .*t=(\d+)' % ino, line)
        if m:
            tids.add(m[1])
    for t, line in a:
        m = re.match(r'k345 a-begin ino=%s .*t=(\d+)' % ino, line)
        if m:
            tids.add(m[1])
    for who, lines in (('stat()ing mount', b), ('owner', a)):
        for t, line in lines:
            m = re.match(r'k345 pause ms=(\d+) line=(\d+) t=(\d+)', line)
            if m and m[3] in tids and start and end and start <= t <= end:
                pauses.append((who, int(m[1]), int(m[2])))
            m = re.match(r'k345 (deleg|sess)-reply .*rc=(-?\d+)', line)
            if m and start and end and start <= t <= end and line.split()[-1][2:] in tids:
                key = (who, m[1], int(m[2]))
                client[key] = client.get(key, 0) + 1

print(f'== {arm}: seconds between, on the stat()ed file')
print('| run | stat() s | ' + ' | '.join(STAGES) + ' |')
print('|---' * (len(STAGES) + 2) + '|')
for name, secs, d in rows:
    print(f'| {name} | {secs:.1f} | ' + (' | '.join('%.2f' % x for x in d) if d else 'stamps missing') + ' |')
whole = [r[2] for r in rows if r[2]]
print('| **p50** | | ' + ' | '.join('%.2f' % sorted(v)[len(v) // 2] for v in zip(*whole)) + ' |')
f = lambda x: '-' if x is None else '%.2f' % x
print('\n| run | stat() s | returned | (a) A\'s queue s | (b) rights change s | other work in that LOOKUP s | parent LOOKUP + GETATTR s | rights commits proposed | their member time, summed s | session admit + ticket/publication commits |')
print('|---' * 10 + '|')
for name, secs, got, wait, rights, other, around, n, member, admits, data in split:
    print('| %s | %.2f | %s | %s | %s | %s | %.2f | %d | %.2f | %d + %d |' % (name, secs, got, f(wait), f(rights), f(other), around, n, member, admits, data))
print()
print('member requests for the file, by answer:', ', '.join('%s rc=%d: %d' % (n, rc, c) for (n, rc), c in sorted(answers.items())))
for key in sorted(server):
    print('  %-9s %-22s %s' % (*key, q(server[key])))
print('the file\'s BUSY answers that came 390 ms or more after the proposal: %d of %d' % tuple(late_busy))
print('proposals for the file per run, by command:', {n: '%d in %d runs' % (sum(v), len(v)) for n, v in sorted(props.items())})
print('STALE answers that follow a BUSY of the same command: %d of %d' % tuple(stale))
print('owner ticket, s:', q([t[0] for t in tickets]), ' ticket done to published, s:', q([t[1] for t in tickets]))
print('every delegation/session request on the members answered BUSY 400 ms or more after its proposal: %d of %d' % tuple(expired))
print('apply-sleep (a waiter slept over 20 ms for apply), s:', q(sleeps))
print("client answers on the path's threads:", dict(sorted(client.items())))
print('client pauses on those threads inside the stat():', len(pauses), 'total %.2f s' % (sum(p[1] for p in pauses) / 1000),
      sorted(set((p[0], p[1], p[2]) for p in pauses)))
