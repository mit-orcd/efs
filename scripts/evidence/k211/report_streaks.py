#!/usr/bin/env python3
"""report_streaks.py DIR... : K211. Does the appender keep applying while the writer's REPORTs are refused?

Each DIR holds member*.log of one append_beside.py run made with EFS_RECEIPT_TRACE=1 (K190_KEEP=1 K190_TRACE=DIR).
Prints the run's appender rate and, for the three longest runs of "aborted" (rc -35) answers to one mount on one file,
the one-record REPORTs of the other mount on that file that applied inside the streak.
"""
import collections, datetime, glob, re, sys

LINE = re.compile(r'^(\S+) report-receipt id=(\w+)/\S+ ino=(\d+) nrec=(\d+) how=\w+ rc=(-?\d+).*attempts=(\d+)')
Row = collections.namedtuple('Row', 'at mount ino nrec rc attempts')

for d in sys.argv[1:]:
    rows = []
    for f in glob.glob(d + '/member*.log'):
        for line in open(f, errors='replace'):
            m = LINE.match(line)
            if m:
                at = datetime.datetime.fromisoformat(m[1].replace('Z', '+00:00'))
                rows.append(Row(at, m[2], m[3], int(m[4]), int(m[5]), int(m[6])))
    rows.sort()
    applied = collections.defaultdict(list)
    for r in rows:
        if r.nrec == 1 and r.rc == 0:
            applied[r.ino].append(r.at)
    span = sum((v[-1] - v[0]).total_seconds() for v in applied.values())
    streaks = []
    for ino in {r.ino for r in rows if r.rc == -35}:
        on = [r for r in rows if r.ino == ino]
        writer = collections.Counter(r.mount for r in on if r.rc == -35).most_common(1)[0][0]
        run = []
        for r in [r for r in on if r.mount == writer] + [None]:
            if r and r.rc == -35:
                run.append(r)
            elif run:
                streaks.append((len(run), ino, run[0].at, run[-1].at, writer))
                run = []
    count = sum(map(len, applied.values()))
    print(f'{d}: appender applied {count}, {count / span:.1f}/s; aborted {sum(r.rc == -35 for r in rows)}')
    for n, ino, a, b, writer in sorted(streaks, reverse=True)[:3]:
        other = [r for r in rows if r.ino == ino and r.mount != writer and a <= r.at <= b]
        ok = [r.at for r in other if r.rc == 0]
        edges = [a, *ok, b]
        gap = max((y - x).total_seconds() for x, y in zip(edges, edges[1:]))
        secs = (b - a).total_seconds()
        print(f'  streak {n} over {secs:.1f} s: appender applied {len(ok)} ({len(ok) / secs:.1f}/s), longest gap '
              f'{gap:.2f} s, refused {len(other) - len(ok)}')
