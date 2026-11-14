#!/usr/bin/env python3
"""K106 round 6: per failing operation timeline from a traced run (see trace_patch.py).
Usage: trace_timeline.py <label-prefix-path>   e.g. runs/def_7   (reads <p>.ops.jsonl, <p>.mnt.log.gz, <p>.out)
Times are seconds after the SIGSTOP (the stop is the first operation + the 'stop at +x s' of the test output).
Prints, for each failed operation, the PUTs of its inode (begin, end, rc), every dial of a member made inside them
(start, duration, outcome), every down mark (any thread), the K35 decisions, the degraded records and where the budget ended."""
import gzip, json, re, sys
from pathlib import Path

p = sys.argv[1]
ops = [json.loads(l) for l in open(p + '.ops.jsonl')]
out = open(p + '.out').read()
stop = min(o[2] for o in ops) + float(re.search(r'stop at \+([\d.]+) s', out)[1])
errs = [o for o in ops if o[4]]
log = gzip.open(p + '.mnt.log.gz', 'rt', errors='replace').read().splitlines()
TR = []
for l in log:
    m = re.match(r'(?:\S+ )?TR (\d+) tid=(\d+) ino=(\d+) (.*)', l)
    if m:
        TR.append((int(m[1]) / 1000.0 - stop, int(m[2]), int(m[3]), m[4]))
print(f'== {Path(p).name}: {len(ops)} ops, {len(errs)} errors, TR lines {len(TR)}')
marks = [(t, e) for t, _, _, e in TR if e.startswith('mark ')]
print('   marks:', '; '.join(f'{t:+.2f} {e}' for t, e in marks) or '-')
for o in errs:
    end = o[2] + o[3] - stop
    start = o[2] - stop
    # the inode: the flush-fail line closest to the end of this operation
    ff = [(abs(t - end), i) for t, _, i, e in TR if e.startswith(('flush-fail', 'report-slot-timeout'))]
    ino = min(ff)[1] if ff and min(ff)[0] < 0.2 else None
    print(f'-- {o[1]} thread {o[0]} start {start:+.2f} end {end:+.2f} dur {o[3]:.2f} errno {o[4]} ino {ino}')
    if ino is None:
        print('     (no flush-fail or report-slot-timeout line near the end of this operation)')
        continue
    rows = [(t, tid, e) for t, tid, i, e in TR if i == ino and (start - 30 <= t <= end + 1)]
    for t, tid, e in rows:
        print(f'     {t:+8.3f} tid={tid} {e}')
