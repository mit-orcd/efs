#!/bin/sh
# K175 before/after, run from the workstation: one capped run per ssh call, alternating the two trees.
# usage: before_after.sh HOST [tree:label:threads ...]; without the list it runs the first 26 runs of the page's series.
# HOST holds ~/efs-k175/ as run.sh expects (obs = before, fix = after). After a lost connection run it again: a run whose
# output directory exists is skipped (read its run.txt for the outcome).
host=${1:?host}
one() { # tree label threads
    ssh -o ConnectTimeout=10 "$host" "[ -e ~/efs-artifacts/k175-fix-20261127/$2 ] && { echo skip $2; exit 0; }
        cd ~/efs-k175 && K175_SECONDS=150 K175_WRITERS=$3 K175_STATTERS=$3 timeout 290 \
        ./run.sh ~/efs-k175 $1 $2 ~/efs-artifacts/k175-fix-20261127 ~/efs-k175/stress.py && uptime" \
        || { echo "stopped at $2"; exit 1; }
}
shift
if [ $# -gt 0 ]; then
    for r in "$@"; do IFS=: read -r tree label threads <<END
$r
END
        one "$tree" "$label" "$threads" </dev/null; done
    echo before_after done; exit 0
fi
for i in 1 2 3 4 5 6; do one fix fix-$i 8; one obs obs-$i 8; done
for i in 1 2 3 4; do one fix fixheavy-$i 32; one obs obsheavy-$i 32; done
for i in 7 8 9 10 11 12; do one fix fix-$i 8; done
echo before_after done
