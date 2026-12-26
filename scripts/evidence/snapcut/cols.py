import glob, json, re, sys, datetime
def ep(l):
    try: return datetime.datetime.strptime(l[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError: return None
st = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%H:%M:%S.%f')[:-3]
for p in range(1, 11):
  for a in ('head', 'ctl'):
    run = f'/data1/10/cut65536-2134454c/l{p}-{a}-leader2'
    out = open(run + '/out.log').read()
    m = re.search(r'KILL t=([\d.]+) member=(\d)', out); t, v = float(m[1]), m[2]
    logs = {f.rsplit('/',1)[1][:-4]: [(x, l.rstrip()) for l in open(f, errors='replace') if (x := ep(l))] for f in glob.glob(run + '/efs-k106-*/**/n[123].log', recursive=True)}
    rec = sorted((x, n, l) for n in logs for x, l in logs[n] if x > t and 'txn-recover' in l)
    ages = [re.search(r'age=([\d.]+)s', l) for _, _, l in rec]; res = [re.search(r'-> (\w+)', l) for _, _, l in rec]
    tally = {}
    for r in res: k = r[1] if r else 'other'; tally[k] = tally.get(k, 0) + 1
    ag = [float(x[1]) for x in ages if x]
    last = [(x, l) for x, l in logs['n' + v] if x <= t and ('raft-snap: start' in l or 'raft-snap: end' in l)]
    starts = [x for x, l in last if 'start group' in l]; ends = [x for x, l in last if 'end group' in l]
    inprog = 'no'
    for x, l in last:
        if 'start group' in l and x >= t - 1:
            g = re.search(r'start group=(\d+) incl=(\d+)', l)
            if not any(f'end group={g[1]} incl={g[2]} ' in l2 for _, l2 in last): inprog = 'YES (no end)'
    in_second = [l[25:95] for x, l in last if x >= t - 1]
    print(f'l{p} {a} victim=n{v}: txn-recover after kill {len(rec)} {tally} ages {min(ag) if ag else "-"}..{max(ag) if ag else "-"} | cut in progress at kill: {inprog}; last cut line {st(last[-1][0]) if last else "-"} ({t-last[-1][0]:.2f} s before)' if last else f'l{p} {a} victim=n{v}: txn-recover {len(rec)} {tally} | no cut line')
run = '/data1/10/cut65536-2134454c/l6-head-leader2'
print('== l6-head detail: end of the three calls about 01:53:47.76')
for f in sorted(glob.glob(run + '/efs-k106-*/**/*.log', recursive=True) + glob.glob(run + '/efs-k106-*/*.log')):
    name = f.rsplit('/',1)[1]
    lines = [l.rstrip() for l in open(f, errors='replace') if (x := ep(l)) and '01:53:40.2' <= l[11:21] <= '01:53:48.2']
    keep = [l for l in lines if re.search(r'txn|retry|busy|BUSY|became leader|raft-snap: import|node-waiter|slow-ok|deadline|prepare|lock|hand', l)]
    print(name, len(lines), 'lines;', len(keep), 'of interest')
    for l in keep[:14] + (keep[-6:] if len(keep) > 14 else []): print('   ', l[11:23], l[25:215])
