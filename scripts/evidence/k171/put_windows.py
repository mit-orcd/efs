#!/usr/bin/env python3
"""put_windows.py LOG...: reads a mount's EFS_DCACHE_TRACE log, per inode. An upload is in flight from its `snap-copy`
line to its `put-record` or `put-SKIP-old` line. Printed: how often the last upload in flight ended (drains); each
time a next one began more than 200 ms later with no `report-irec` line between (a REPORT nobody asked for), or a
REPORT came after more than 200 ms; whether the log ends drained with no REPORT; uploads never ended; the REPORTs with
a result other than 0; and how long after the last upload the last REPORT came. In flight is read from those lines, not
from the client's PUT windows, which can differ by a moment at either end."""
import re, sys
from datetime import datetime

EV = re.compile(r'(\d\d:\d\d:\d\d\.\d+)Z (?:dcache ino=(\d+) ci=(\d+) (snap-copy|put-record|put-SKIP-old)|report-irec ino=(\d+) size=(\d+) only=\d+ sync=(\d) rc=(-?\d+))')
for path in sys.argv[1:]:
    seen = {}
    for line in open(path, errors='replace'):
        m = EV.search(line)
        if not m:
            continue
        t = datetime.strptime(m[1], '%H:%M:%S.%f').timestamp()
        ino = m[2] or m[5]
        seen.setdefault(ino, []).append((t, m[4], int(m[3])) if m[2] else (t, 'irec', (int(m[6]), int(m[7]), int(m[8]))))
    for ino, ev in seen.items():
        ev.sort(key=lambda e: e[0])  # stable: same-millisecond lines keep file order
        open_, gaps, drained = set(), [], None
        failed = [n for _, what, n in ev if what == 'irec' and n[2]]
        last_irec = next(((n, t) for t, what, n in reversed(ev) if what == 'irec'), None)
        last_put = next((t for t, what, _ in reversed(ev) if what.startswith('put-')), None)
        for t, what, n in ev:
            if what == 'snap-copy':
                if drained is not None:
                    gaps.append((t - drained, 'reopened', drained))
                    drained = None
                open_.add(n)
            elif what == 'irec':
                if drained is not None:
                    gaps.append((t - drained, 'report', drained))
                    drained = None
            else:
                open_.discard(n)
                if not open_:
                    drained = t
        lost = [(round(d, 3), w) for d, w, _ in gaps if w == 'reopened' and d > 0.2]
        late = [round(d, 3) for d, w, _ in gaps if w == 'report' and d > 0.2]
        print(f'{path} ino={ino} drains={len(gaps)} reopened-after-200ms-no-report={lost} report-after-200ms={late}'
              f' drained-at-end-no-report={drained is not None} still-open={sorted(open_)[:6]}'
              f' failed-reports(size,sync,rc)={failed} last-report={last_irec and last_irec[0]} last-report-after-last-put={last_irec and last_put and round(last_irec[1] - last_put, 3)}')
