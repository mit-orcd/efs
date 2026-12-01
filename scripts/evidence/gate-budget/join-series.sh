#!/bin/bash
# join-series.sh WORK: cluster start of built trees, arms alternated, every run in
# private network and mount namespaces: WORK/dev (before) and WORK/head, or the
# trees named in ARMS (head must be one: its k33-phases.py runs all). The K96 test
# RUNS times and the K131 rename and unlink drivers RUNS2 times, each under
# k33-phases.py; logs, rc.txt and medians (also printed) go to WORK/$OUT.
W=$(cd "$1" && pwd) || exit 2
RUNS=${RUNS:-15}; RUNS2=${RUNS2:-8}; OUT=$W/${OUT:-series}; ARMS=${ARMS:-dev head}
K=$W/head/scripts/evidence/gate-budget/k33-phases.py
mkdir -p "$OUT" "$W/tmp"
one() { # arm name script [VAR=value...]
    local arm=$1 n=$2 t=$3; shift 3
    mkdir -p "$W/tmp/$n"
    (cd "$W/$arm" && exec env "$@" TMPDIR="$W/tmp/$n" PYTHONUNBUFFERED=1 setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c \
        'ip link set lo up && timeout 120 python3 -u "$0" "$1"; exit $?' "$K" "$t") > "$OUT/$n.log" 2>&1
    echo "$n rc=$?" >> "$OUT/rc.txt"
}
for i in $(seq "$RUNS"); do
    for a in $ARMS; do one $a k96-$a-$i tests/test_k96_status_slots_live.py; done
    uptime >> "$OUT/load.txt"
done
for i in $(seq "$RUNS2"); do
    for a in $ARMS; do
        one $a ren-$a-$i scripts/evidence/k126/rename_open.py K131_MODES=rdonly,wronly,trunc,creat K126_ROUNDS=500
        one $a unl-$a-$i scripts/evidence/k131/unlink_open.py
    done
    uptime >> "$OUT/load.txt"
done
/usr/bin/python3 - "$OUT" <<'P' | tee "$OUT/medians.txt"
import re, statistics as st, sys
from pathlib import Path
out = Path(sys.argv[1])
rc = dict(l.split(' rc=') for l in (out / 'rc.txt').read_text().split('\n') if l)
got, join = {}, {}
for n in sorted(rc):
    test, arm, _ = n.split('-')
    if rc[n] != '0':
        print('FAILED', n, rc[n])
        continue
    steps = re.findall(r'^STEP +([\d.]+) +([\d.]+) +(\S+)', (out / (n + '.log')).read_text(), re.M)
    first = {}
    for a, b, s in steps:
        first.setdefault(s, (float(a), float(b)))
    row = {'total': first['end'][0]}
    if 'place_leaders' in first:
        row['placed'] = sum(first['place_leaders'])
    if 'wait_members' in first:  # not every driver calls it
        row['wait_members'] = first['wait_members'][1]
    for k, v in row.items():
        got.setdefault((test, k, arm), []).append(v)
    for retries, held in re.findall(r'^JOIN retries (\d+) held (\d+)', (out / (n + '.log')).read_text(), re.M)[:1]:
        join.setdefault((test, arm), []).append((int(retries), int(held)))
for (test, k, arm), x in sorted(got.items()):
    print('%s %-12s %-4s n=%2d median %.2f mean %.2f min %.2f max %.2f' %
          (test, k, arm, len(x), st.median(x), st.mean(x), min(x), max(x)))
for arm in sorted({a for _, _, a in got}):
    x = [v for (test, k, a), xs in got.items() if a == arm and k == 'placed' for v in xs]
    if x:
        print('all  placed       %-4s n=%2d mean %.2f' % (arm, len(x), st.mean(x)))
for (test, arm), x in sorted(join.items()):
    print('%s join %-4s runs with a joiner retry %d of %d, runs with a held answer %d' %
          (test, arm, sum(r > 0 for r, h in x), len(x), sum(h > 0 for r, h in x)))
P
