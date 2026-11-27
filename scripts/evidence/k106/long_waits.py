#!/usr/bin/env python3
"""K106: name what a long PUT window, a long REPORT or a failed fsync waited for, from a traced run (trace_extra.py).

Usage: long_waits.py RUNDIR [MIN_MS]    (RUNDIR holds mnt.log and ops.jsonl; MIN_MS default 4000)
Times are ms after the SIGSTOP, taken as the first operation + 5000 ms (K106_BASE). Prints every PUT window, REPORT wire
exchange and fsync/close longer than MIN_MS, then the trace lines of that inode (or thread) inside the interval."""
import calendar, json, re, sys, time
from pathlib import Path

run = Path(sys.argv[1])
MIN = int(sys.argv[2]) if len(sys.argv) > 2 else 4000
ops = [json.loads(l) for l in (run / 'ops.jsonl').read_text().splitlines()]
stop = int((min(o[2] for o in ops) + 5.0) * 1000)
TR = re.compile(r'^(?:\S+Z )?TR (\d+) tid=(\d+) ino=(\d+) (.*)$')
ISO = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.(\d{3})Z (.*)$')
ev = []  # (ms after stop, tid or 0, ino or 0, text)
for line in (run / 'mnt.log').read_text(errors='replace').splitlines():
    if m := TR.match(line):
        ev.append((int(m[1]) - stop, int(m[2]), int(m[3]), m[4]))
    elif m := ISO.match(line):
        ms = calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')) * 1000 + int(m[2])
        ino = re.search(r'\bino=(\d+)', m[3])
        ev.append((ms - stop, 0, int(ino[1]) if ino else 0, m[3]))
ev.sort(key=lambda e: e[0])


def show(title, a, b, keep):
    print(f'\n## {title}: {a} .. {b} ms ({b - a} ms)')
    lines = [e for e in ev if a - 5 <= e[0] <= b + 5 and keep(e)]
    for t, tid, ino, text in lines if len(lines) <= 120 else lines[:80] + [(0, 0, 0, f'... {len(lines) - 120} lines')] + lines[-40:]:
        print(f'{t:>7} tid={tid} ino={ino} {text[:200]}')


mark = lambda e: re.match(r'(mark |node-waiter-cut|TR mark)', e[3]) is not None or e[3].startswith('mark')
print('node marks:', [(e[0], e[3][:80]) for e in ev if mark(e)][:20])
# PUT windows per inode: open count above zero
depth, since = {}, {}
for t, tid, ino, text in ev:
    m = re.match(r'win-(open|close) win=(\d+)', text)
    if not m:
        continue
    w = int(m[2])
    if m[1] == 'open':
        if not depth.get(w):
            since[w] = t
        depth[w] = depth.get(w, 0) + 1
    elif depth.get(w):
        depth[w] -= 1
        if not depth[w] and t - since[w] >= MIN:
            tids = {e[1] for e in ev if e[2] == w and since[w] <= e[0] <= t and e[1]}
            show(f'put window ino={w}', since[w], t, lambda e: e[2] == w or (e[1] in tids and e[3].startswith(('mark', 'dial'))) or mark(e))
# REPORT exchanges: rpc-pick type=67 .. rpc-recv type=67 on one thread
pick = {}
for t, tid, ino, text in ev:
    if text.startswith('rpc-pick type=67'):
        pick[tid] = (t, text)
    elif text.startswith('rpc-recv type=67') and tid in pick:
        a, sent = pick.pop(tid)
        if t - a >= MIN:
            show(f'REPORT exchange tid={tid} ({sent}; {text})', a, t,
                 lambda e: (e[1] == tid and e[3].startswith(('report', 'rpc-', 'pub-'))) or mark(e) or 'report-slot' in e[3])
for o in ops:
    a = int(o[2] * 1000) - stop
    if o[4] or (o[3] * 1000 >= MIN and o[1] in ('fsync', 'close') and '--ops' in sys.argv):
        print(f'\noperation {o[1]} thread={o[0]} start={a} ms duration={o[3]} s errno={o[4]}')
for e in ev:
    if re.search(r'put-win-expire|report-slot-timeout ino|dcache-flush-fail|report-sync-fail', e[3]):
        print(f'{e[0]:>7} tid={e[1]} ino={e[2]} {e[3][:200]}')
