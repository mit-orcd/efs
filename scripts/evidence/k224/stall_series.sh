#!/bin/bash
# stall_series.sh HEADTREE DEVELTREE OUT: the K224 table-lock cost series. Both trees are measurement builds:
#   python3 scripts/evidence/k224/stall.py patch <tree> && make -C <tree> efsd efs-fuse efs-mgmt
# 4 alternating rounds of `stall.py stall` with 1,000 and 1,300 files (3 report rounds each), 6 alternating rounds of
# `stall.py contend` (20 s per cell). EFS_EVIDENCE_PORTS=lo-hi is required; run on a quiet host; stores go under TMPDIR.
set -u
head_=$(cd "$1" && pwd) devel=$(cd "$2" && pwd) out=${3:?usage: stall_series.sh HEADTREE DEVELTREE OUT}
D=$(cd "$(dirname "$0")" && pwd)/stall.py
mkdir -p "$out" || exit 2
out=$(cd "$out" && pwd)
pgrep -u "$(id -u)" -x 'efsd|efs-fuse' > /dev/null && { echo "HOST NOT QUIET"; exit 3; }
one() { # name tree mode args...
    local name=$1 tree=$2 mode=$3; shift 3
    timeout -k 30 900 python3 "$D" "$mode" "$tree" "$out/$name" "$@" > "$out/$name.log" 2>&1
    local r=$?
    echo "$(date +%T) $name rc=$r $(grep '^RESULT' "$out/$name.log" | cut -c8-)"
}
for i in 1 2 3 4 5 6; do
    order="devel head"; [ $((i % 2)) = 0 ] && order="head devel"
    if [ "$i" -le 4 ]; then
        for n in 1000 1300; do
            for t in $order; do
                tree=$devel; [ $t = head ] && tree=$head_
                one "stall-$t-$n-$i" "$tree" stall $n 3
            done
        done
    fi
    for t in $order; do
        tree=$devel; [ $t = head ] && tree=$head_
        one "contend-$t-$i" "$tree" contend 20
    done
done
echo "left: procs [$(pgrep -u "$(id -u)" -x 'efsd|efs-fuse' | tr '\n' ' ')] mounts $(grep -c efs-k /proc/mounts)"
echo SERIES-DONE
