# K173: feed a finished d4-progress run's drain samples through the new
# drain_state(). Runs after the constants and the drain section of
# scripts/d4_progress.py, all three piped to `python3 -I - EVIDENCE_DIR`
# (command on docs/status/2026-11/k173-d4-drain-20261126.md). Read only.
# The runs predate three sample fields: the holed plus underfilled count is
# taken from the members' 30 s "packer: segments group=2" lines (group 0 holds
# nothing), one leader set and one boot id are assumed, refresh_ms is 60000.
import calendar, glob, gzip, json, re, sys, time

for run in ('q3r-d4', 'q3r-d4-try2'):
    base = sys.argv[1] + '/' + run
    t0 = json.load(open(base + '/d4-progress/d4-result.json'))['measured']['load_started_epoch_s']
    lines = []
    for path in glob.glob(base + '-members/efsd-n*.log.gz'):
        for line in gzip.open(path, 'rt', errors='replace'):
            m = re.match(r'(\S+?)\.(\d+)Z packer: segments group=2 active=([1-9]\d*) .*holes=(\d+) small=(\d+)', line)
            if m:
                at = calendar.timegm(time.strptime(m[1], '%Y-%m-%dT%H:%M:%S')) + float('0.' + m[2])
                if t0 <= at <= t0 + 1700:
                    lines.append((at, int(m[4]) + int(m[5])))
    lines.sort()
    samples = []
    for s in json.load(open(base + '/d4-progress/d4-samples.json')):
        if s['phase'] != 'drain':
            continue
        work = [w for at, w in lines if at <= t0 + s['t']]
        if s['index']:
            s['index'].update(boot_id=1, refresh_ms=60000)
        if s['pack']:
            s['pack'].update(work=work[-1], leaders=['assumed'])
        samples.append(s)
    start, end = samples[0]['t'], None
    for i in range(1, len(samples) + 1):
        st = drain_state(samples[:i])
        at = round(samples[i - 1]['t'] - start, 1)
        if st['loop']:
            print(run, 'LOOP at', at, st['loop'])
            break
        if not st['unmet'] and end is None:
            end = at
            print(run, 'ends', at, 's after the first drain sample:', st)
    print(run, 'samples', len(samples), 'summary lines', len(lines), 'replayed to', at, 's; end', end,
          '; last state', st)
