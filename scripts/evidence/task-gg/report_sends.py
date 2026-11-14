#!/usr/bin/env python3
"""K106 round 8: REPORT (type 67) requests sent to the halted member, from traced runs (trace_patch.py).
Usage: report_sends.py <label-prefix>...   e.g. trace/b_def_1 trace/d_def_1 (reads <p>.ops.jsonl, <p>.mnt.log.gz, <p>.out)
Per run: ops, errors, REPORT sends to node 3 inside the stop window (stop-1 s .. stop+6.1 s, the node-waiter verdict) and their
first/last time, the async share (report-run-begin sync=0), and the PUTs that ended degraded in the window. Times are seconds
after the SIGSTOP. A summary line per tree prefix (label up to the first underscore) closes the output."""
import gzip, json, re, sys, collections
tot = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
for p in sys.argv[1:]:
    ops = [json.loads(l) for l in open(p + '.ops.jsonl')]
    out = open(p + '.out').read()
    stop = min(o[2] for o in ops) + float(re.search(r'stop at \+([\d.]+) s', out)[1])
    errs = sum(1 for o in ops if o[4])
    sends, deg, sync_of = [], 0, {}
    for l in gzip.open(p + '.mnt.log.gz', 'rt', errors='replace'):
        m = re.match(r'(?:\S+ )?TR (\d+) tid=(\d+) ino=(\d+) (.*)', l)
        if not m:
            continue
        t = int(m[1]) / 1000.0 - stop
        e = m[4]
        k = (m[2], m[3])
        if e.startswith('report-run-begin'):
            sync_of[k] = 'sync=1' in e
        elif e.startswith('rpc-pick type=67 nid=3') and -1 <= t <= 6.1:
            sends.append((t, sync_of.get(k, False)))
        elif e.startswith('degraded-record') and 0 <= t <= 6.1:
            deg += 1
    a = sum(1 for _, s in sends if not s)
    first = min((t for t, _ in sends), default=None)
    print(f'{p}: ops={len(ops)} errors={errs} report-sends-to-3-in-window={len(sends)} async={a} first={first if first is None else round(first, 2)} degraded-records={deg}')
    key = p.split('/')[-1].split('_')[0]
    for i, v in enumerate((1, errs, len(sends), a, deg)):
        tot[key][i] += v
for k, v in sorted(tot.items()):
    print(f'TOTAL {k}: runs={v[0]} errors={v[1]} report-sends-in-window={v[2]} async={v[3]} degraded-records={v[4]}')
