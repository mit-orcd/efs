#!/bin/bash
# usage (in screen): k191_load.sh  -- tests/test_k191_late_reserve.py beside load (12 runs in ~/efs-k171/src-k191w,
# four at once, an O_DIRECT disk writer and 8 busy loops), then 2 runs in ~/efs-k171/src-k191d (a tree without K191,
# which must fail). Both trees need `make efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client`. Ends within
# 290 s. Results: ~/efs-k171/logs/k191/load.summary
L=$HOME/efs-k171/logs/k191; W=$HOME/efs-k171/tmp/k191; D=$HOME/efs-k171/tmp/k191-load; mkdir -p "$L" "$W" "$D"; : >"$L/load.summary"
run() { local n=$1 t=$HOME/efs-k171/$2 s=$(date +%s); (cd "$t" && TMPDIR="$W" timeout -s INT -k 10 80 python3 tests/test_k191_late_reserve.py) >"$L/$n.out" 2>&1
    echo "$n rc=$? seconds=$(($(date +%s) - s)) $(grep -h 'append-late (' "$L/$n.out")" >>"$L/load.summary"; }
( while [ ! -e "$D/stop" ] && [ $SECONDS -lt 170 ]; do timeout 40 dd if=/dev/zero of="$D/f" bs=4M count=256 oflag=direct conv=fsync status=none; echo dd rc=$? >>"$L/load.dd"; done ) & disk=$!
spin=(); for i in 1 2 3 4 5 6 7 8; do timeout 170 sh -c 'while :; do :; done' & spin+=($!); done
for r in 1 2 3; do
    p=(); for i in 1 2 3 4; do run load-$r-$i src-k191w & p+=($!); done; wait "${p[@]}"
    echo "round $r load $(cut -d' ' -f1-3 /proc/loadavg) t=$SECONDS" >>"$L/load.summary"
done
touch "$D/stop"; kill "${spin[@]}" 2>/dev/null; wait "$disk" "${spin[@]}" 2>/dev/null; rm -f "$D/f" "$D/stop"
[ $SECONDS -lt 190 ] && { run red-l105-1 src-k191d; run red-l105-2 src-k191d; }
echo "t=$SECONDS" >>"$L/load.summary"; touch "$L/load.done"
