#!/usr/bin/env python3
"""K211 piece 3 item (d): what several write() calls per fsync() do to the writer, from `eio.sh writes`.

writes_table.py DIR: DIR is that step's logs/dev, with past|below-wN-I.log and trace-past|below-wN-I/member*.log
(unit_refusal_hooks.py and bar_window.py patch applied). Per shape and N (the appender's write() calls per fsync()),
over its runs: the writer's fsync() calls; the "aborted" answers to REPORTs of 8 records or more (the writer's 1 MiB)
and to smaller ones (the appender's); the longest run of aborted ids; the writer's longest fsync() of each run; the
appender's longest write(); errnos; and of the appender's reservations (member1's cursor rows, whose value is the open
count) how many were granted while an earlier one was still open.
"""
import ast
import collections
import glob
import os
import re
import sys

ROW = re.compile(r'k211 row us=\d+ kind=17 ino=(\d+) lane=-?\d+ v=(\d+)')
ANSWER = re.compile(r' report-receipt \S+ ino=\d+ nrec=(\d+) .* rc=-35 ')
d = sys.argv[1]
t = collections.defaultdict(lambda: collections.defaultdict(list))
for f in sorted(glob.glob(d + '/*-w*-*.log')):
    shape, n, _ = os.path.basename(f)[:-4].split('-')
    r = t[shape, int(n[1:])]
    text = open(f, errors='replace').read()
    m = re.search(r'append_beside: shape \S+ (\{.*?\}) first bad: (.*)', text)
    if not m or 'longest call s' not in text:
        print('   UNFINISHED ' + os.path.basename(f))
        continue
    calls, bad = ast.literal_eval(m[1]), m[2]
    worst = ast.literal_eval(re.search(r'longest call s (\{.*?\})', text)[1])
    run = int(re.search(r'longest run of aborted ids (\d+)', text)[1])
    r['files'].append(calls['files'])
    r['afsync'].append(calls['A fsync'])
    for i in (1, 2, 3):
        for line in open('%s/trace-%s/member%d.log' % (d, os.path.basename(f)[:-4], i), errors='replace'):
            if x := ANSWER.search(line):
                r['writer' if int(x[1]) >= 8 else 'appender'].append(1)
    r['run'].append(run)
    r['along'].append(worst['A fsync'])
    r['blong'].append(worst['B write'])
    if bad != '[]':
        r['bad'].append(os.path.basename(f) + ' ' + bad)
    prev = {}
    for line in open('%s/trace-%s/member1.log' % (d, os.path.basename(f)[:-4]), errors='replace'):
        if x := ROW.search(line):
            ino, v = x[1], int(x[2])
            if v > prev.get(ino, 0):
                r['grants'].append(prev.get(ino, 0) > 0)
            prev[ino] = v
print('shape  N runs files | A fsync  writer aborted  per fsync  appender aborted  longest run |'
      ' A fsync longest s per run | B write longest s | grants while one open')
for (shape, n), r in sorted(t.items()):
    g = r['grants']
    print('%-6s %2d %4d %5d | %7d %8d %8.2f %8d %6d | %s | %.2f | %d of %d (%.0f%%)' % (
        shape, n, len(r['files']), sum(r['files']), sum(r['afsync']), len(r['writer']),
        len(r['writer']) / sum(r['afsync']), len(r['appender']), max(r['run']),
        ' '.join('%.1f' % x for x in r['along']),
        max(r['blong']), sum(g), len(g), 100.0 * sum(g) / max(len(g), 1)))
    for x in r['bad']:
        print('   BAD ' + x[:300])
