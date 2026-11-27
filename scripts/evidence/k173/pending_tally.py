# K173: per member log and pack group, from the packer's 30 s segment summaries:
# pending KiB (total - live - dead; above 2 KiB is more than rounding) and the
# largest gap between summaries. `pending_tally.py DIR_OR_LOG...`; a DIR is
# searched for efsd-n*.log and .log.gz. Read only.
import datetime, gzip, pathlib, re, sys

LINE = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[.\d]*Z packer: segments group=(\d+) active=\d+ '
                  r'total_kib=(\d+) live_kib=(\d+) dead_kib=(\d+) ')
logs = []
for a in map(pathlib.Path, sys.argv[1:]):
    logs += sorted(a.rglob('efsd-n*.log*')) if a.is_dir() else [a]
for p in logs:
    groups = {}
    with (gzip.open if p.suffix == '.gz' else open)(p, 'rt', errors='replace') as f:
        for line in f:
            m = LINE.match(line)
            if m:
                total, live, dead = map(int, m.group(3, 4, 5))
                groups.setdefault(int(m[2]), []).append((datetime.datetime.fromisoformat(m[1]), total - live - dead))
    for g, rows in sorted(groups.items()):
        gap = max(((b[0] - a[0]).total_seconds() for a, b in zip(rows, rows[1:])), default=None)
        held = [t.strftime('%H:%M:%S') for t, kib in rows if kib > 2]
        print(p.parent.name, p.name, 'group', g, 'summaries', len(rows), 'from', rows[0][0].time(), 'to',
              rows[-1][0].time(), 'largest gap s', gap, '| pending KiB max', max(k for _, k in rows),
              'last', rows[-1][1], f'above 2 from {held[0]} to {held[-1]}' if held else 'never above 2')
if not logs:
    sys.exit('pending_tally: no efsd-n*.log found')
