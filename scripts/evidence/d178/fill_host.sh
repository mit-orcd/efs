#!/bin/sh
# D178 fill, one host of three. Each role runs in its own screen:
#   sh fill_host.sh member|load|watch HOSTNO TREE STORE RUN FILES_A_DIRECTORY
# TREE: built source tree (NFS). STORE: this host's run directory on its data drive. RUN: shared NFS directory with
# dirs (32 inode numbers, one a line), progress-*, STOP and the samples. Members: member1 first, then 2 and 3.
set -u
role=$1 me=$2 tree=$3 store=$4 run=$5 each=$6
seed=10.1.223.64:23200
addr=10.1.223.$((63 + me)):23200
export EFS_STORE_ROOT="$store" EFS_TRANSPORT=tcp
case $role in
member)
    mkdir -p "$store/n$me"
    if [ "$me" = 1 ]; then set -- "$addr"; else set -- --join "$seed" --listen "$addr"; fi
    exec "$tree/efsd" "$@" "$store/n$me" --metadata-only --discovery-port 0 >> "$store/n$me.log" 2>&1
    ;;
load)
    [ -e "$run/STOP" ] && { echo "STOP exists: read it, then remove it to resume"; exit 1; }
    k=$me
    while [ "$k" -le 32 ]; do
        "$tree/fill_load" "${seed%:*}" "${seed#*:}" "$(sed -n "${k}p" "$run/dirs")" "$each" "$run/progress-$k" \
            "$run/STOP" >> "$run/load-$k.log" 2>&1 &
        k=$((k + 3))
    done
    bad=0
    for p in $(jobs -p); do wait "$p" || bad=$((bad + 1)); done
    echo "host $me loaders ended, $bad not zero"
    ;;
watch)
    while :; do
        pid=$(pgrep -f "^$tree/efsd .*$store/n$me " | head -1)
        free=$(df -B1 --output=avail "$store" | tail -1)
        echo "$(date +%s) pid=${pid:-none} free=$free used=$(du -sB1 "$store/n$me" | cut -f1)" \
            "written=$(awk '/^write_bytes/{print $2}' "/proc/${pid:-0}/io" 2>/dev/null)" \
            "rss_kb=$(awk '/^VmRSS/{print $2}' "/proc/${pid:-0}/status" 2>/dev/null)" >> "$run/host$me.samples"
        [ "$free" -lt 2000000000000 ] && echo "host $me below 2 TB free" >> "$run/STOP"
        [ "$me" = 1 ] && echo "$(date +%s) $(cat "$run"/progress-* 2>/dev/null | awk '{s += $1} END {print s + 0}')" \
            >> "$run/curve.tsv"
        sleep 60
    done
    ;;
esac
