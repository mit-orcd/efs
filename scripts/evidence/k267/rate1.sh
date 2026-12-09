#!/bin/bash
# K267: one-reader rate, base against head by leader placement. usage: rate1.sh BASE STORE MNT [ROUNDS] [PLACEMENTS]
# BASE/{base,head} are built trees (make all efsd). Rule: for cold and warm, in every placement with 3 or more
# runs a side, head's median rate is at or above base's 25th percentile. Env as drive.py. Results in BASE/out1.
set -eu
B=$1; S=$2; M=$3; R=${4:-8}
P=${5:-"2,2 2,3"}   # leaders of groups 0 and 2; the mount is on member 1
H=$B/head/scripts/evidence/k267
[ -d "$S" ] && [ -w "$S" ] || { echo "store directory $S missing or unwritable" >&2; exit 1; }
mkdir -p "$B/out1" "$M"
for r in $(seq 1 "$R"); do
    order="base head"; [ $((r % 2)) = 0 ] && order="head base"
    for p in $P; do for t in $order; do
        { uptime; K267_LEADERS=$p K267_READERS=1 K267_MOUNTS=$M python3 "$H/drive.py" "$B/$t" "$S/w" || echo FAILED; } >"$B/out1/$t-$r-$p.txt" 2>&1
        "$HOME/bin/edelete" --force --delete "$S/w" >/dev/null
        rmdir "$M"/m*
    done; done
done
python3 - "$B/out1" <<'PY'
import re, statistics as st, sys
from pathlib import Path
res = {}
for f in Path(sys.argv[1]).glob('*.txt'):
    side, text, lead = f.name.split('-')[0], f.read_text(), {}
    for m in re.finditer(r'^leaders readers=1 (\w+) (.*) mount', text, re.M):
        lead[m[1]] = m[2]
    for m in re.finditer(r'== readers=1 (\w+): .*= ([\d.]+) GiB/s\n.*= ([\d.]+) CPU s/GiB', text):
        res.setdefault((m[1], lead[m[1]]), {}).setdefault(side, []).append((float(m[2]), float(m[3])))
for key in sorted(res):
    print(key)
    for side, v in sorted(res[key].items()):
        print('  %s n=%d rate med %.2f cpu med %.2f rates %s' % (side, len(v), st.median(x[0] for x in v),
              st.median(x[1] for x in v), ' '.join('%.2f' % x[0] for x in sorted(v))))
    b, h = res[key].get('base', []), res[key].get('head', [])
    if len(b) >= 3 and len(h) >= 3:
        q1 = st.quantiles([x[0] for x in b], n=4)[0]
        print('  rule: head median %.3f, base q1 %.3f: %s' % (st.median(x[0] for x in h), q1,
              'PASS' if st.median(x[0] for x in h) >= q1 else 'FAIL'))
PY
