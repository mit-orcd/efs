#!/bin/bash
# Part 6e of the 1.0.1 gate: killed member cell K111, 3 and 5 members. Host fcstor004 (ORCD).
# Driver: scripts/evidence/k111/second_kill.py, unchanged. Each arm runs the driver until 60 rounds have reached the
# state (a put in flight at the kill, the member killed, the write ok), at most 75 rounds in all (the cap). A missing
# count is asked again from the driver with the same settings, for the rounds still missing; each call's output is kept.
# A failure in ANY round, reached or not, is a failure. Short at the cap is NOTRUN. Counting: k111_arms.py (shipped with
# the run). Minutes: 5 measured on 73b3bbaf1ece (before the re-ask rule). --small: one round per arm, target 1, cap 1.
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(k111_arms.py)
arm_run() {
    local m=$1 base=$2 target=$3 cap=$4 next=$5 a=0 dir=$D/k111/arm$1 files=() crc=0
    mkdir -p "$dir"
    while :; do
        a=$((a+1)); local out=$dir/call$a.out port=$((base + 8*a))
        ( cd "$T" && python3 -u scripts/evidence/k111/second_kill.py --rel "$T" --root "$STORE/k111-m$m-c$a/run" \
            --port $port --members $m --rounds $next ) > "$out" 2>&1; echo "RC $?" >> "$out"
        files+=("$out")
        python3 -u "$D/k111_arms.py" --target $target --cap $cap --arm $m "${files[@]}" > "$dir/count.txt"; crc=$?
        [ $crc -eq 2 ] || break
        next=$(tail -1 "$dir/count.txt" | awk '{print $2}')
        [ $a -lt 10 ] || break
    done
    cat "$dir/count.txt"
    return $crc
}
body() {
    export EFS_TRANSPORT=tcp   # 1.0.2: the part claims TCP only
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    gate_faults || return 1
    make -j16 EFS_FAULTS=1 -C "$T" all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client > $D/build.log 2>&1 || return 1
    gate_hooks faults $T/efs-fuse $T/efsd $T/tests/faults/efsd || return 1
    local t=60 cap=75 first=60 rc3=0 rc5=0
    if [ "$SMALL" = 1 ]; then t=1; cap=1; first=1; fi
    arm_run 3 19600 $t $cap $first || rc3=$?
    arm_run 5 19800 $t $cap $first || rc5=$?
    [ $rc3 -eq 0 ] && [ $rc5 -eq 0 ] && return 0
    [ $rc3 -eq 1 ] || [ $rc5 -eq 1 ] && return 1
    echo "a count is short at the cap: see count.txt per arm" > $D/notrun.txt
    return 3
}
gate_main p6e fcstor004 cluster 5 "1.0.1 gate part 6e: killed member cell K111 (3 and 5 members; 60 rounds reached per arm, cap 75)" body "$@"
