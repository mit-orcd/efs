#!/usr/bin/env python3
"""K204: the members' trunc_hooks.py lines, one block per shrink that no request answered OK.

trunc_calls.py DIR [DIR...]: DIR holds a run's n1.log to n3.log. Requests for one file are one call until one
answers OK or 3 s pass without a request; calls with no OK are printed, then totals over all of them, the time and
the marks driven per request by its answer, and where a refused caller tuple stopped matching.
"""
import collections, datetime, glob, re, sys

LINE = re.compile(r'^(\S+Z) .*?k204ev (enter|try|done|mark|pre|left) ino=(\d+) (.*)$')


def stamp(s):
    return datetime.datetime.strptime(s, '%Y-%m-%dT%H:%M:%S.%fZ').timestamp()


for d in sys.argv[1:]:
    ev = collections.defaultdict(list)
    for f in sorted(glob.glob(f'{d}/n[0-9].log')):
        for line in open(f, errors='replace'):
            m = LINE.match(line)
            if m:
                ev[int(m[3])].append((stamp(m[1]), m[2], dict(re.findall(r'(\w+)=([-\w.]+)', m[4])), m[4]))
    t0 = min(e[0][0] for e in ev.values())
    failed, total = [], collections.Counter()
    for ino, rows in ev.items():
        rows.sort(key=lambda r: r[0])
        call, last = [], None
        for r in rows + [(float('inf'), 'enter', {}, '')]:
            if r[1] == 'enter' and call and (call_ok or r[0] - last > 3):
                if not call_ok:
                    failed.append((call[0][0], ino, call))
                call = []
            if r[0] == float('inf'):
                break
            if not call:
                call_ok = False
            call.append(r)
            last = r[0]
            if r[1] == 'done' and r[2].get('rc') == '0':
                call_ok = True
    print(f'== {d}: {len(failed)} calls with no request answered OK')
    for at, ino, call in sorted(failed):
        done = [r for r in call if r[1] == 'done']
        ends = collections.Counter((r[2]['at'], r[2]['rc']) for r in done)
        tries = collections.Counter((r[2]['at'], r[2]['rc']) for r in call if r[1] == 'try')
        us = sorted(int(r[2]['us']) for r in done)
        enters = [r[0] for r in call if r[1] == 'enter']
        gaps = sorted(b[0] - a[0] for a, b in zip(call, call[1:]) if b[1] == 'enter')
        marks = [r[2] for r in call if r[1] == 'mark']
        left = [r[3] for r in call if r[1] == 'left']
        total.update(ends)
        print(f'ino {ino} at +{at - t0:.1f}s, {call[-1][0] - at:.2f}s: {len(enters)} requests, ends {dict(ends)}, '
              f'attempts inside {dict(tries)}; request us min/max {us[0] if us else None}/{us[-1] if us else None}; '
              f'largest gap between requests {gaps[-1] if gaps else 0:.2f}s; marks seen {len(marks)} '
              f'(tx {len({m["tx"] for m in marks})}, dec {dict(collections.Counter(m["dec"] for m in marks))}); '
              f'left lines {len(left)}')
    print(f'TOTAL request ends in those calls: {dict(total)}')
    open_, by, delta = {}, collections.defaultdict(list), collections.defaultdict(list)
    for ino, rows in ev.items():
        for _, kind, kv, text in rows:
            if kind == 'enter':
                open_[ino] = 0
            elif kind == 'mark' and 'drive=' in text and ino in open_:
                open_[ino] += 1
            elif kind == 'pre' and ino in open_ and kv['rev_before'] == kv['rev_caller']:
                delta[open_[ino]].append(int(kv['rev_after']) - int(kv['rev_before']))
            elif kind == 'done' and ino in open_:
                by[kv['rc']].append((int(kv['us']) / 1e6, open_.pop(ino)))
    for rc, v in sorted(by.items()):
        us = sorted(x for x, _ in v)
        print(f'requests answered rc={rc}: {len(v)}, median {us[len(us) // 2]:.3f}s, p90 {us[int(len(us) * .9)]:.3f}s, '
              f'marks driven per request {dict(sorted(collections.Counter(n for _, n in v).items()))}')
    for n, v in sorted(delta.items()):
        print(f'refused with {n} marks driven: {len(v)}, revision moved over the pin finish by {sum(v) / len(v):.1f} on average, '
              f'{dict(sorted(collections.Counter(v).items()))}')
    pre = collections.Counter()
    for rows in ev.values():
        for _, kind, kv, _text in rows:
            if kind == 'pre':
                before = kv['rev_before'] == kv['rev_caller'] and kv['size_before'] == kv['size_caller']
                after = kv['rev_after'] == kv['rev_caller'] and kv['size_after'] == kv['size_caller']
                pre[(f"read rc={kv['rc0']}", 'before the pin finish: ' + ('matched' if before else 'moved'),
                     'after: ' + ('matched' if after else 'moved'),
                     'size ' + ('same' if kv['size_after'] == kv['size_caller'] else 'differs'))] += 1
    for key, n in sorted(pre.items(), key=lambda kv: -kv[1]):
        print(f'refused tuple x{n}: {", ".join(key)}')
