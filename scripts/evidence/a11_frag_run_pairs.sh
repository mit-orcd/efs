#!/usr/bin/env bash
set -euo pipefail
o=${ORCD:?}
l=/tmp/efs/logs/dcf100f2bae4/a11_frag_pairs_1218
b=/tmp/efs/bin/dcf100f2bae4
r=/data1/09/a11_frag_pairs_1218
m=/tmp/efs/mounts/a11_frag_pairs_1218/reader
raw=${RAW_DIRECTORY:?}
hosts=(fcstor011 fcstor012 fcstor013)
endpoints=(10.1.223.65:23812 10.1.223.66:23812 10.1.223.67:23812)

stop_member() {
    "$o" "$1" 'set -e; screen -S a11_frag_pairs_srv -X quit; for i in $(seq 1 25); do test -z "$(ss -ltnH "sport = :23812")" && exit 0; sleep 1; done; exit 1'
}

restart_member() {
    "$o" "$1" "set -e; test -d $r; screen -dmS a11_frag_pairs_srv bash -c 'export EFS_TRANSPORT=tcp EFS_STORE_ROOT=$r; exec $b/efsd $2 $r --quota 16G --discovery-port 0 >> $l/member.log 2>&1'; for i in \$(seq 1 20); do test -n \"\$(ss -ltnH 'sport = :23812')\" && { EFS_TRANSPORT=tcp timeout 15 $b/efs-mgmt version $2; exit; }; sleep 1; done; exit 1"
}

read_case() {
    local label=$1 mode=$2 case_name=$3
    shift 3
    "$o" fcstor004 "set -e; test -d $m; if mountpoint -q $m; then echo already-mounted >&2; exit 1; fi; screen -dmS a11_frag_pairs_reader bash -c 'export EFS_TRANSPORT=tcp; exec $b/efs-fuse $* $m -f > $l/$label-mount.log 2>&1'; for i in \$(seq 1 45); do mountpoint -q $m && break; sleep 1; done; if ! mountpoint -q $m; then cat $l/$label-mount.log >&2; exit 1; fi; screen -dmS a11_frag_pairs_read bash -c 'timeout 130 python3 $l/pairs.py $m $mode $case_name > $l/$label-read.log 2>&1; echo \$? > $l/$label-read.rc'; for i in \$(seq 1 135); do test -s $l/$label-read.rc && break; sleep 1; done; cat $l/$label-read.log; rc=\$(cat $l/$label-read.rc); fusermount3 -u $m; test \"\$rc\" = 0" > "$raw/$label.log"
}

if [[ ${BASH_SOURCE[0]} != "$0" ]]; then return 0; fi

for i in 0 1 2; do
    survivors=()
    for j in 0 1 2; do
        if [ "$j" != "$i" ]; then survivors+=("${endpoints[j]}"); fi
    done
    stop_member "${hosts[i]}"
    read_case "down-${hosts[i]}" pair "" "${survivors[@]}"
    restart_member "${hosts[i]}" "${endpoints[i]}"
done
