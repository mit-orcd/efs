#!/bin/bash
# Part 8c of the release gate: K549's upgrade runs from 1.0.1 (scripts/evidence/k549/upgrade.py): three members and a
# mount on one mount host. "two" is an observation: it passes when the cell reaches its end. Host fcstor006.
# Usage: p8c.sh COMMIT [HOST]
. "$(dirname "$0")/common.sh"
. "$(dirname "$0")/old101.sh"
body() {
    export EFS_TRANSPORT=tcp
    export EFS_MOUNT_ROOT=$MROOT
    old101 @BASE@ "@BINS@" || return 1
    (cd $D/old && cc -Iinclude -Isrc/common -Ideps/blake3 -I$T/tests $T/scripts/evidence/k549/pair.c libefs.a -lpthread -o k549-pair) || return 1
    local run load arm r x want rc=0 runs="long-clean deletes-clean churn-clean long-upgrade long-two"
    [ "$SMALL" != 1 ] || runs=long-upgrade
    for run in $runs; do
        load=${run%-*} arm=${run#*-} r=$STORE/$run
        want="^PASS $arm"; [ $arm != two ] || want='^DONE two'
        mkdir -p $r/tmp $MROOT/$run || return 1
        EFS_STORE_ROOT=$r TMPDIR=$r/tmp EFS_MOUNT_ROOT=$MROOT/$run timeout -k 30 3600 python3 $T/scripts/evidence/k549/upgrade.py $D/old $load $arm > $D/$run.log 2>&1
        x=$?
        echo "ARM $run rc=$x $(grep -E '^(PASS|DONE)' $D/$run.log | tail -1)"
        [ $x = 0 ] && grep -q "$want" $D/$run.log || rc=1
    done
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fcstor006;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
eval "$(declare -f body | sed "s/@BASE@/$BASE/g; s,@BINS@,$BINS,g")"
gate_main p8c "$HOST_ARG" cluster 60 "1.0.2 gate part 8c: K549 upgrade from 1.0.1" body "$@"
