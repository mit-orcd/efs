"""The writer log of a traced `repro.py stall` run (EFS_DCACHE_TRACE=1): per half second from the hold, chunks stored,
chunk records published, REPORT sends (builds with round_trace.py) and cache or report-room pressure lines.
Usage: stall_timeline.py <mnt-w.log>"""
import calendar, collections, re, sys, time
def at(l): return calendar.timegm(time.strptime(l[:19], '%Y-%m-%dT%H:%M:%S')) + float('0.' + l[20:23])
t0 = None; end = None; rows = collections.defaultdict(collections.Counter); stored = published = 0; last = {}
for line in open(sys.argv[1], errors='replace'):
    if 'u1-held' in line: t0 = at(line)
    if t0 is None: continue
    if 'u1-released' in line: end = at(line) - t0
    k = int((at(line) - t0) * 2)
    if ' put-record' in line: rows[k]['stored'] += 1; stored += 1
    elif re.search(r'Z report ino=\d+ ci=\d+ .* rc=0', line): rows[k]['published'] += 1; published += 1
    elif 'report-round ' in line: rows[k]['sends'] += 1
    elif 'report-pressure' in line: rows[k]['report-room'] += 1
    elif 'dcache-pressure' in line:
        rows[k]['cache-pressure'] += 1; last[k] = ' '.join(x for x in line.split() if x.startswith(('live=', 'backing=', 'failed=', 'metadata=')))
    rows[k]['_s'] = stored; rows[k]['_p'] = published
print('released after', end, 's')
for k in range(0, 22):
    r = rows.get(k, {})
    print(f'{k/2:5.1f}s stored={r.get("stored",0):5} published={r.get("published",0):5} sends={r.get("sends",0):4} cache-pressure={r.get("cache-pressure",0):3} report-room={r.get("report-room",0)} total stored/published={r.get("_s","-")}/{r.get("_p","-")} {last.get(k,"")}')
