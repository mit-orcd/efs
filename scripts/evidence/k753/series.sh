#!/bin/bash
# Run on a booked host. The controller supplies exact private paths and endpoints.
set -euo pipefail
role=$1
head=$2
run=$3
index=$4
seed=$5
endpoint=$6
placement=$7
[[ $head =~ ^[0-9a-f]{40}$ && $run =~ ^run-[0-9]{3}$ && $index =~ ^[0-3]$ ]]
[[ $seed =~ ^10\.1\.[0-9.]+:2453[1-3]$ && $endpoint =~ ^[0-9.,:]+$ ]]
[[ $placement =~ ^[1-3],[1-3]$ ]]
tag="${head:0:12}-sol-raft-753-01a2a398"
root="$HOME/orcd/scratch/efs/$tag"
base="$root/$run"
tree="$root/source"
store="/data1/01/$tag-$run/n$index"
export TMPDIR="$root/tmp" PYTHONDONTWRITEBYTECODE=1 EFS_TRANSPORT=tcp EFS_RAFT_OBS=1 EFS_READ_PROF=1
export SCREENDIR="$HOME/efs/sol-raft-753-01a2a398-screen/$(hostname -s)"
[[ -d $TMPDIR && -d $tree && -d $base/nodes ]]
cd "$tree"

case $role in
    member-start)
        [[ $index != 0 && $endpoint =~ ^10\.1\.[0-9.]+:2453[1-3]$ ]]
        port=${endpoint##*:}
        [[ $port == "2453$index" ]]
        [[ $(findmnt -n -o TARGET -T /data1/01) == /data1/01 ]]
        [[ -z $(ss -H -ltn "sport = :$port") && -z $(ss -H -lun "sport = :$port") ]]
        mkdir -p -m 700 "$SCREENDIR"
        mkdir "${store%/*}" "$store"
        screen -L -Logfile "$base/nodes/n$index.screen.log" -dmS "k753-$run-n$index" \
            bash "$0" member "$head" "$run" "$index" "$seed" "$endpoint" "$placement"
        ;;
    member)
        [[ $index != 0 ]]
        if [[ $index == 1 ]]; then
            args=("$endpoint")
        else
            args=(--join "$seed" --listen "$endpoint")
        fi
        ./efsd "${args[@]}" "$store" --quota 16G --writers 2 --discovery-port 0 >"$base/nodes/n$index.log" 2>&1 &
        pid=$!
        printf '%s %s\n' "$pid" "$(awk '{print $22}' "/proc/$pid/stat")" >"$base/nodes/n$index.pid"
        rc=0
        wait "$pid" || rc=$?
        printf '%s\n' "$rc" >"$base/nodes/n$index.rc"
        exit "$rc"
        ;;
    member-stop)
        [[ $index != 0 ]]
        if [[ -f $base/nodes/n$index.rc ]]; then
            cat "$base/nodes/n$index.rc"
            exit
        fi
        read -r pid start <"$base/nodes/n$index.pid"
        [[ $pid =~ ^[0-9]+$ && $start =~ ^[0-9]+$ ]]
        [[ $(readlink "/proc/$pid/exe") -ef $tree/efsd ]]
        [[ $(awk '{print $22}' "/proc/$pid/stat") == "$start" ]]
        tr '\0' '\n' <"/proc/$pid/cmdline" | grep -Fx "$store" >/dev/null
        kill -TERM "$pid"
        timeout 30 tail --pid="$pid" -f /dev/null
        cat "$base/nodes/n$index.rc"
        ;;
    client-start)
        [[ $index == 0 ]]
        export K753_MOUNT_BASE="/tmp/efs/mounts/$tag-$run"
        mkdir -p -m 700 "$SCREENDIR"
        mkdir -p "$K753_MOUNT_BASE"
        screen -L -Logfile "$base/client.screen.log" -dmS "k753-$run-client" \
            bash "$0" client "$head" "$run" "$index" "$seed" "$endpoint" "$placement"
        ;;
    client)
        [[ $index == 0 ]]
        export K753_MOUNT_BASE="/tmp/efs/mounts/$tag-$run"
        export K753_NODE_LOGS="$base/nodes" K300_PLACE="$placement" K753_ENDPOINTS="$endpoint"
        printf 'head=%s host=%s endpoints=%s transport=tcp\n' "$head" "$(hostname -s)" "$endpoint"
        rc=0
        timeout --foreground 900 python3 scripts/evidence/k753/seven_mounts.py \
            --work "$base/work" >"$base/workload.log" 2>&1 || rc=$?
        printf '%s\n' "$rc" >"$base/client.rc"
        cat "$base/workload.log"
        exit "$rc"
        ;;
    *) exit 2 ;;
esac
