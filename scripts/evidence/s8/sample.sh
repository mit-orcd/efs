#!/bin/bash
# Read-only sampler beside a soak: bash sample.sh WORKDIR STOPFILE INTERVAL_S
# Prints member store KiB, per-process RSS/peak/threads/fds, free disk and load
# until STOPFILE exists. Only processes whose binary is under ~/efs-s8.
work=$1 stop=$2 interval=$3
while [ ! -e "$stop" ]; do
    t=$(date -u +%FT%TZ)
    du -sk "$work"/cluster/n[0-9] 2>/dev/null | while read -r k d; do echo "$t disk ${d##*/} $k"; done
    for p in $(pgrep -u "$(id -u)" -x 'efsd|efs-fuse'); do
        case $(readlink "/proc/$p/exe") in "$HOME"/efs-s8/*) ;; *) continue ;; esac
        role=$(tr '\0' '\n' < "/proc/$p/cmdline" | grep -oE '(/cluster/(n[0-9]|mnt-[a-z0-9-]+))$' | head -1)
        awk -v t="$t" -v p="$p" -v r="${role##*/}" -v f="$(ls "/proc/$p/fd" 2>/dev/null | wc -l)" \
            '/^(VmRSS|VmHWM|Threads):/{v[$1]=$2} END{print t, "proc", r, p, "rss", v["VmRSS:"], "hwm", v["VmHWM:"], "threads", v["Threads:"], "fds", f}' \
            "/proc/$p/status" 2>/dev/null
    done
    df -Pk "$HOME" | awk -v t="$t" 'NR==2{print t, "df_used_avail_kib", $3, $4}'
    awk -v t="$t" '{print t, "load", $1, $2, $3}' /proc/loadavg
    sleep "$interval"
done
