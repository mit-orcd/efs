#!/usr/bin/env python3
"""python3 stopped_calls_summary.py <run.log> ...: one block per forced_prepare.py run of a utimens or append case.

first: the measured call. second: the other mount's samples as runs of equal outcome, "<first start>..<last start>s
<outcome> xN call=<shortest>..<longest>s" (start counted from the stop). waits: forwarded commands that took 1 s or
more (member, command, receiver, milliseconds, transport rc, receiver's answer). recovery: txn-recover lines, counted
by age and verdict. forwards: for list-* runs, every forwarded command of the call's window, counted."""
import collections, json, re, sys


NAMES = {'5': 'PREPARE', '6': 'DECIDE', '7': 'RESOLVE', '40': 'PUT_TICKET_STATUS', '41': 'REPORT_PUBLISH',
         '83': 'TXN_RETIRE', '88': 'TXN_BATCH', '103': 'EXPIRY_SWITCH_READ'}


def command(text):
    m = re.match(r'cmd=(\d+) sub=(\d+)(.*)', text)
    if not m:
        return text
    cmd, sub, rest = m.groups()
    inner = f'({NAMES.get(sub, sub)})' if cmd == '88' else ''  # elsewhere the second byte is part of the body
    return NAMES.get(cmd, f'cmd={cmd}') + inner + rest


def kinds(text):
    if text == '-':
        return '-'
    c = collections.Counter(text.split(','))
    return ' '.join(f'{k}x{n}' for k, n in c.items())


for path in sys.argv[1:]:
    said = [x for x in open(path, errors='replace').read().splitlines() if x.startswith('K205 forced ')]
    if not said:
        print(path, 'NO RESULT')
        continue
    r = json.loads(said[-1][len('K205 forced '):])
    print(f"{path}: {r['case']} {r['verdict']} first={r.get('first')} size={r.get('size')} bad={r.get('bad')}"
          + (f" hold={r['hold']}" if r.get('hold', '1:88') != '1:88' else ''))
    if 'mtime_ns' in r:
        print('  mtime_ns', r['mtime_ns'], 'base', r['base_mtime_ns'])
    if 'appended' in r:
        print('  appended', ' '.join(str(x) for x in r['appended'][:12]), f"({len(r['appended'])} records)")
    runs = []
    for s in r.get('samples', []):
        what = s.get('errno', 'ok')
        if not runs or runs[-1][0] != what:
            runs.append([what, []])
        runs[-1][1].append(s)
    for what, got in runs:
        took = [s['seconds'] for s in got]
        opened = [s['open_s'] for s in got if 'open_s' in s]
        print(f"  second {got[0]['at']}..{got[-1]['at']}s {what} x{len(got)} call={min(took)}..{max(took)}s"
              + (f' open<={max(opened)}s' if opened else ''))
    lines = [(i, x) for i, v in r.get('member_lines', {}).items() for x in v]
    for i, x in lines:
        m = re.search(r'forward-slow (cmd=\d+ sub=\d+|rpc=\d+).*?to=(-?\d+) ms=(\d+) rc=(-?\d+)(?: reply=(-?\d+))?'
                      r'(?:.*?kinds=(\S+))?', x)
        if m and int(m.group(3)) >= 1000:
            print(f'  wait n{i} {x.split()[0][11:23]} {command(m.group(1))} to=n{int(m.group(2)) + 1} ms={m.group(3)} '
                  f'rc={m.group(4)} reply={m.group(5)} kinds={kinds(m.group(6) or "-")}')
    rec = collections.Counter((i, m.group(1), m.group(2)) for i, x in lines
                              for m in [re.search(r'txn-recover .*age=([\d.]+)s -> (\w+)', x)] if m)
    for (i, age, verdict), n in sorted(rec.items()):
        print(f'  recovery n{i} age={age}s {verdict} x{n}')
    if r['case'].startswith('list'):
        c = collections.Counter()
        for x in r.get('forwards', []):
            m = re.search(r'^(n\d) .*forward-any (cmd=\d+ sub=\d+ group=\d+|rpc=\d+) to=(\d+).*?(?:kinds=(\S+))?$', x)
            if m:
                c[(m.group(1), m.group(2), kinds(m.group(4) or '-'))] += 1
        for (n_, what, k), n in sorted(c.items()):
            print('  forward', n_, command(what), k, f'x{n}')
