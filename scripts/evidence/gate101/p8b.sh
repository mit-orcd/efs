#!/bin/bash
# Part 8b of the release gate: 1.0.1 stores taken over (scripts/evidence/k102-take-over/cell.py): three members on one
# host, no mount, killed while writing (and killed again, stopped cleanly, cut in the first start). Host fcstor008.
# Usage: GATE_SLOT=NN p8b.sh COMMIT [HOST]
. "$(dirname "$0")/common.sh"
. "$(dirname "$0")/old101.sh"
body() {
    export EFS_TRANSPORT=tcp
    old101 @BASE@ "@BINS@" || return 1
    local arm r rc=0
    for arm in kill rekill clean cleancut; do
        r=$STORE/$arm; mkdir -p $r/tmp && ln -s $D/old $r/old && ln -s $T $r/new || return 1
        EFS_STORE_ROOT=$r/tmp TMPDIR=$r/tmp timeout -k 30 900 python3 $T/scripts/evidence/k102-take-over/cell.py $r 4 $arm > $D/$arm.log 2>&1
        local x=$?
        echo "ARM $arm rc=$x $(grep -E '^(CELL PASS|NOTRUN)' $D/$arm.log | tail -1)"
        if [ $x = 77 ]; then echo "$arm: the kill did not reach the asked state" >> $D/notrun.txt; [ $rc = 1 ] || rc=3
        elif [ $x != 0 ] || ! grep -q '^CELL PASS' $D/$arm.log; then rc=1; fi
    done
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fcstor008;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
eval "$(declare -f body | sed "s/@BASE@/$BASE/g; s,@BINS@,$BINS,g")"
gate_main p8b "$HOST_ARG" cluster 10 "1.0.2 gate part 8b: take-over of 1.0.1 stores" body "$@"
