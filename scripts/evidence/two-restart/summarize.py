#!/usr/bin/env python3
"""python3 summarize.py <series dir> [<series dir> ...]   (each written by restart.py)

Per series: the runs with a new file whose call failed, when the last such call returned after t0 (every member answering
efs-mgmt), when the restarted members' recovery cleared its fence (`recovery: verified in ... fence cleared`, member
logs), what a second mount read of each failed file, and, from a traced client (mount log of member 1), the stripes'
fragment states, the down marks at t0, after t0 and at each unproven stripe, the PUT attempts that missed a member and
the COMMITs that failed (rc -1 EFS_ERR_IO: a refusal reply; rc -6 EFS_ERR_NET: no reply). Member n is node id n.
The inode with a stripe or PUT line before t0 (nothing but the file written before the kill is open then) is reported as
`old file:` and left out of the counts about new files.
"""
import json, re, sys
from collections import Counter
from datetime import datetime
from pathlib import Path


def stamp(line):
    return datetime.fromisoformat(line.split()[0].replace('Z', '+00:00')).timestamp()


def span(xs):
    xs = sorted(xs)
    return 'none' if not xs else '%.2f / %.2f / %.2f' % (xs[0], xs[len(xs) // 2], xs[-1])


def marked(lines, t):
    """Ports whose down mark is set at time t: the last change before t is `down` and under 30 s old (EFS_NODE_DOWN_MS)."""
    last = {}
    for x in lines:
        m = re.search(r'km-trace: mark port=(\d+) (down|up)', x)
        if m and stamp(x) <= t:
            last[m.group(1)] = (m.group(2), stamp(x))
    return sorted(p for p, (what, at) in last.items() if what == 'down' and t - at < 30)


def one(d):
    runs = json.loads((d / 'result.json').read_text())
    done = [r for r in runs if r['verdict'] == 'RUN']
    c = {k: Counter() for k in ('call', 'stored', 'retry', 'after', 'writer', 'stripe', 'marks', 'commit', 'old',
                                'good', 'reach', 'at_t0', 'put', 'old_stripe', 'old_put')}
    last, fence, verified, last_restart, cleared_at, put_at = [], [], [], [], [], []
    split = {k: [0, 0] for k in ('over 0.5 s', 'at most 0.5 s')}
    old_back, late_ok, skip_runs, refused_runs = [], [], set(), set()
    skip_lines = marks_first = refused_failed = 0
    waited = at_t0 = down_after = put_runs = degraded_runs = early_refusal = late_refusal = other_commit = 0
    bad_runs = files = bad = late_return = late_start = no_fence = 0
    for r in done:
        cleared = []
        for v in r['kill']:
            log = (d / ('run-%d' % r['n']) / ('n%d.log' % v)).read_text(errors='replace')
            tail = log.rsplit('==== start', 1)[1]
            hit = [x for x in tail.splitlines() if 'fence cleared' in x]
            no_fence += not hit
            cleared += [stamp(hit[0]) - r['t0_wall']] if hit else []
            verified += [int(re.search(r'verified in (\d+) ms', hit[0]).group(1))] if hit else []
            waited += 'ReadIndex not proven yet' in tail
        clear = max(cleared) if len(cleared) == len(r['kill']) else None
        fence += [clear] if clear is not None else []
        got = []
        files += len(r['files'])
        for f in r['files']:
            if not f['failed']:
                c['good'][f['stored']] += 1
                continue
            bad += 1
            what, res, val, at = next(x for x in f['calls'] if x[1] != 'ok' or (x[0] == 'write' and x[2] != 1 << 20))
            c['call']['%s %s' % (what, res if res != 'ok' else 'short %s' % val)] += 1
            got.append(at[1])
            if clear is not None:
                late_return += at[1] > clear
                late_start += at[0] > clear
            c['stored'][f['stored_before_retry']] += 1
            c['retry'][f.get('retry_fsync', ['no descriptor'])[0]] += 1
            c['after'][f.get('stored_after_retry')] += 1
            c['writer'][f.get('writer_reads_after_retry')] += 1
        if clear is not None:
            k = split['over 0.5 s' if clear > 0.5 else 'at most 0.5 s']
            k[0] += bool(got)
            k[1] += 1
        if isinstance(r.get('old_fsync'), list):
            old_back.append(r['old_fsync'][2][1])
        if clear is not None and clear > 0.5 and not got:
            late_ok += [x[3][1] for f in r['files'][:2] for x in f['calls'] if x[0] == 'fsync']
        if got:
            bad_runs += 1
            last.append(max(got))
            last_restart.append(max(got) + r['answer_after_restart_s'])
        for k in ('old_fsync', 'old_close'):
            if r.get(k):
                c['old']['%s %s' % (k, r[k] if isinstance(r[k], str) else r[k][0])] += 1
        # the writing mount's log, from t0 on
        t0 = r['t0_wall']
        log = [x for x in (d / ('run-%d' % r['n']) / 'mnta.log').read_text(errors='replace').splitlines()
               if x[:4].isdigit()]
        stale = marked(log, t0)
        at_t0 += bool(stale)
        c['at_t0']['%d of %d restarted' % (len(stale), len(r['kill']))] += 1
        old = {m.group(1) for x in log if stamp(x) < t0 and ('km-trace: put ' in x or 'fragments=' in x)
               for m in [re.search(r'ino=(\d+)', x)] if m}
        marks, puts, degraded = None, 0, 0
        ups, refusals = [], []
        for x in log:
            at = stamp(x) - t0
            if at < -0.001:
                continue
            m = re.search(r'km-trace: mark port=\d+ (down|up)', x)
            if m:
                down_after += m.group(1) == 'down'
                cleared_at += [at] if m.group(1) == 'up' else []
                ups += [at] if m.group(1) == 'up' else []
            m = re.search(r'ino=(\d+)', x)
            was_old = bool(m) and m.group(1) in old and ('km-trace: put ' in x or 'km-trace: marks' in x or
                                                         'fragments=' in x)
            if was_old:
                f = re.search(r'fragments=(\w+): (\d) of 3 durable; (.*)', x)
                if f:
                    c['old_stripe']['%s %s of 3; %s' % (''.join(sorted(f.group(1))), f.group(2), f.group(3))] += 1
                c['old_put'][1] += 'km-trace: put ' in x
                continue
            if 'degraded acknowledgement' in x:
                skip_lines += 1
                skip_runs.add(r['n'])
            if 'km-trace: put ' in x:
                puts += 1
                put_at.append(at)
                c['put']['attempt %s rc=%s' % re.search(r'attempt=(\d+) rc=(-?\d+)', x).groups()] += 1
            if 'km-trace: marks at stripe' in x:
                marks = 'a member marked down' if re.search(r'down_ms=[1-9]', x) else 'no member marked down'
            m = re.search(r'fragments=(\w+): (\d) of 3 durable; (.*)', x)
            if m:
                key = '%s %s of 3; %s' % (''.join(sorted(m.group(1))), m.group(2), m.group(3))
                c['stripe'][key] += 1
                degraded += m.group(2) == '2'
                if m.group(2) != '2' and marks:
                    c['marks'][marks] += 1
            m = re.search(r'commit to node (\d) failed rc=(-?\d+)', x)
            if m:
                node = int(m.group(1))
                c['commit']['rc=%s' % m.group(2)] += 1
                refusals.append(at)
                if node in r['kill'] and len(cleared) == len(r['kill']):
                    # the client logs the refusal after the member sent it: judged by the line's own time
                    gone = cleared[r['kill'].index(node)]
                    early_refusal += at <= gone
                    late_refusal += at > gone
                else:
                    other_commit += 1
            if 'peers live' in x:
                c['reach']['cannot reach' if 'cannot reach' in x else 're-probed'] += 1
        put_runs += bool(puts)
        degraded_runs += bool(degraded)
        if degraded:
            refused_runs.add(r['n'])
        if got and refusals:
            refused_failed += 1
            marks_first += not marked(log, t0 + min(refusals)) and all(u <= min(refusals) for u in ups)
    print('## %s: %d of %d runs completed; down %s s' % (d.name, len(done), len(runs),
                                                          span([r['down_s'] for r in done])))
    for r in runs:
        if r['verdict'] != 'RUN':
            print('NOTRUN run', r['n'], r.get('error', '')[:300])
    print('runs with a failed new file: %d of %d; failed files %d of %d' % (bad_runs, len(done), bad, files))
    print('t0 after restart, s (min/median/max):', span([r['answer_after_restart_s'] for r in done]))
    print('last failed call of a run returned, s after t0 (min/median/max):', span(last))
    print('fence cleared on every restarted member, s after t0 (min/median/max):', span(fence),
          '| members without the line:', no_fence)
    print('failed calls that returned after the fence cleared: %d; that began after it: %d' % (late_return, late_start))
    print('last failed call of a run returned, s after the restart:', span(last_restart))
    print('recovery of a restarted member, `verified in` ms (min/median/max):', span(verified),
          '| members that logged `ReadIndex not proven yet` (a 500 ms retry): %d of %d' % (waited, len(verified)))
    for k, (a, b) in split.items():
        if b:
            print('runs whose fence cleared %s after t0: %d, of which with a failed new file: %d' % (k, b, a))
    if old_back:
        print('fsync() of the file written before the kill returned, s after the kill:', span(old_back))
    if c['old_put'][1]:
        print('old file: PUT attempts after t0 that missed a member: %d' % c['old_put'][1])
    print('runs with a member marked down on the writing mount at t0: %d of %d; marks cleared at s after t0: %s; '
          'down marks set after t0: %d' % (at_t0, len(done), span(cleared_at), down_after))
    print('runs with a PUT attempt after t0 that missed a member: %d; those attempts at s after t0: %s' %
          (put_runs, span(put_at)))
    print('runs with a stripe made durable with 2 of 3 and marked degraded after t0: %d' % degraded_runs)
    print('runs with a `degraded acknowledgement` of a new file after t0 (a PUT left a member out): %d (%d lines); '
          'of them also in the 2-of-3-at-fsync runs: %d' % (len(skip_runs), skip_lines, len(skip_runs & refused_runs)))
    if refused_failed:
        print('failing runs: %d; every down mark already cleared at the first refused COMMIT in: %d' %
              (refused_failed, marks_first))
    if late_ok:
        print('late fence and no failed file: first two files\' fsync() returned at s after t0:', span(late_ok))
    print('failed COMMITs of a restarted member logged before its fence line: %d, after: %d; of another member: %d' %
          (early_refusal, late_refusal, other_commit))
    for k, title in (('at_t0', 'members marked down at t0, runs'), ('put', 'those PUT attempts'),
                     ('call', 'failed call'), ('stored', 'failed file read by another mount before any retry'),
                     ('retry', 'retry of fsync() on the same descriptor, about 20 s after t0'),
                     ('after', 'then read by the other mount'), ('writer', 'then read by the writing mount'),
                     ('good', 'files without a failed call, read by the other mount'),
                     ('stripe', 'stripe lines logged after t0 (fragment letters sorted)'),
                     ('marks', 'down marks at the unproven stripes'), ('commit', 'failed COMMITs after t0'),
                     ('reach', '"peers live" lines after t0'), ('old', 'the file written before the kill'),
                     ('old_stripe', 'old file: stripe lines logged after t0')):
        if c[k]:
            print('%s: %s' % (title, '; '.join('%s x %d' % (a, b) for a, b in c[k].most_common())))


def selftest():
    assert span([]) == 'none' and span([3.0, 1.0, 2.0]) == '1.00 / 2.00 / 3.00'
    assert abs(stamp('1970-01-01T00:00:01.500Z x') - 1.5) < 1e-9
    log = ['1970-01-01T00:00:%02d.000Z km-trace: mark port=%d %s line 1' % x for x in
           ((1, 5, 'down'), (2, 6, 'down'), (3, 6, 'up'), (20, 7, 'down'))]
    assert marked(log, 10) == ['5'] and marked(log, 40) == ['7'] and marked(log, 0) == []


selftest()
for a in sys.argv[1:]:
    one(Path(a))
