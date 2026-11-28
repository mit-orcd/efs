#!/bin/bash
# tests/test_k122_late_report.py (default mode) in a loop, devel and head side by side, on trees made with
# git archive and built (efs-fuse, tests/faults/efsd) at ~/efs-k171/k122-{devel,gate}. A run is cut after 120 s;
# no round starts after 170 s, so one batch ends within 300 s.   usage (in screen): k122_loop.sh <batch> [per_tree]
# Per run: slot_timeout = report-slot-timeout lines of the mount (the close waited behind another REPORT of the
# file); late_holds = REPORT copies node 3 held more than 40 s after the first failed close returned.
# Run trees stay under ~/efs-k171/tmp/k122-<batch>; delete that directory when its logs are collected.
batch=${1:?batch} per=${2:-4}
root=$HOME/efs-k171; L=$root/logs/k122-$batch; W=$root/tmp/k122-$batch; mkdir -p "$L" "$W"
for f in "$root"/k122-{devel,gate}/{efs-fuse,efs-mgmt,tests/faults/efsd}; do
    [ -x "$f" ] || { echo "not built: $f" >&2; exit 2; }
done
one() { local tree=$1 id=$2 d=$W/$1-$2 s=$(date +%s)
    mkdir -p "$d"
    (cd "$root/k122-$tree" && TMPDIR=$d K122_KEEP=1 timeout -s INT -k 30 120 python3 tests/test_k122_late_report.py) >"$L/$tree-$id.out" 2>&1
    local rc=$? secs=$(($(date +%s) - s)) c
    c=$(echo "$d"/efs-k122-*/c)
    for f in mnt n1 n2 n3; do cp "$c/$f.log" "$L/$tree-$id.$f.log" 2>/dev/null; done
    python3 - "$L/$tree-$id" "$tree" "$id" "$rc" "$secs" >>"$L/summary.txt" <<'EOF'
import datetime, re, sys
base, tree, run, rc, secs = sys.argv[1:]
def lines(name):
    try:
        return open(base + '.' + name + '.log', errors='replace').read().splitlines()
    except OSError:
        return []
def at(line):
    return datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f')
mnt = lines('mnt')
slot = sum('report-slot-timeout' in x for x in mnt)
failed = [at(x) for x in mnt if 'flush-meta stage=report' in x]
holds = [at(x) for x in lines('n3') if 'EFS_FAULT_HOLD_REQUEST_FILE holds type=67' in x]
late = sum((h - failed[0]).total_seconds() > 40 for h in holds) if failed else -1
print(f'{tree} {run} rc={rc} seconds={secs} close_failed={len(failed)} slot_timeout={slot} holds={len(holds)} late_holds={late}')
EOF
}
start=$(date +%s); round=0
while [ $(($(date +%s) - start)) -lt 170 ]; do
    round=$((round + 1))
    for i in $(seq 1 "$per"); do one devel "r$round-$i" & one gate "r$round-$i" & done
    wait
done
echo done >"$L/done"
