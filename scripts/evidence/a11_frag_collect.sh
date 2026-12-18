#!/usr/bin/env bash
set -euo pipefail
orcd=${ORCD:?set ORCD to the registered ORCD wrapper}
here=$(cd "$(dirname "$0")" && pwd)
run=a11_frag_1218
log=/tmp/efs/logs/dcf100f2bae4/$run
mnt=/tmp/efs/mounts/$run
raw=${RAW_DIRECTORY:?set RAW_DIRECTORY to a local raw-evidence directory}
mkdir -p "$raw"
for host in fcstor004 fcstor011 fcstor012 fcstor013; do
    "$orcd" "$host" "cat > '$log/census.py'" < "$here/a11_frag_census.py"
done

snapshot() {
    local phase=$1 host
    local pids=()
    for host in fcstor011 fcstor012 fcstor013; do
        "$orcd" "$host" "python3 '$log/census.py' snapshot /data1/09 '$run'" > "$raw/$host-$phase.json" &
        pids+=("$!")
    done
    local pid
    for pid in "${pids[@]}"; do wait "$pid"; done
}

snapshot idle0
sleep 3
snapshot idle1
for size in 1 4095 4096 4097 16384 23552 115712 1048576; do
    snapshot "$size-before"
    "$orcd" fcstor004 "screen -dmS a11_frag_cohort bash -c 'timeout 100 python3 $log/census.py create $mnt/writer $size 16 > $log/cohort-$size.json 2> $log/cohort-$size.err; echo \$? > $log/cohort-$size.rc'; for i in \$(seq 1 105); do test -s '$log/cohort-$size.rc' && break; sleep 1; done; cat '$log/cohort-$size.err' >&2; test \"\$(cat '$log/cohort-$size.rc')\" = 0 && cat '$log/cohort-$size.json'" > "$raw/cohort-$size.json"
    snapshot "$size-after"
done
