#!/bin/sh
# A create-built rung by the loader, profiled along the way and stopped by rule:
# sh run1b.sh BINDIR RUNDIR FILES BIGDIRS
# Profiles at 8, 25, 50 and 95 % of FILES. Stops the loader (its own pid) when the free space of the
# volume falls under 50 TiB or the remainder, at the last step's rate, would take over 24 h.
# Then two timed exports of each group, the first after dropping the store's files from page cache.
set -u
b=$1; r=$2; files=$3; big=$4
mkdir -p "$r" && cd "$r" || exit 1
ulimit -n "$(ulimit -Hn)"
{ uname -r; findmnt -T "$r"; nproc; free -g; ulimit -Hn; df -B1G "$r"; } >host.txt 2>&1
"$b/efs-kv-bench" load real "$r/store" "$files" "$big" >real.log 2>&1 &
p=$!
( for pc in 8 25 50 95; do sh "$b/sample.sh" "$p" real.log $((files / 100 * pc)) "$r/at$pc" || break; done ) &
s=$!
while kill -0 "$p" 2>/dev/null; do
    free_g=$(df -B1G --output=avail "$r" | tail -n 1 | tr -d ' ')
    left=$(grep '^PROG' real.log | tail -n 1 | awk -v n="$files" '{for (i = 2; i <= NF; i++) { split($i, a, "="); v[a[1]] = a[2] }
        if (v["rate"] > 0) printf "%d", (n - v["done"]) / v["rate"]}')
    echo "$(date +%T) free_GiB=$free_g left_s=${left:-?}" >>monitor.log
    if [ "$free_g" -lt 51200 ] || [ "${left:-0}" -gt 86400 ]; then
        echo "STOP rule: free_GiB=$free_g left_s=${left:-?}"; kill "$p"; break
    fi
    sleep 60
done
wait "$p"; rc=$?
wait "$s"
grep -h '^PLAN\|^MKDIR\|^LOADED\|^DONE' real.log | cut -c1-250
[ "$rc" = 0 ] || { echo "FAIL real rc=$rc"; tail -n 5 real.log; echo "DONE rung FAIL"; exit 1; }
du -sb store; ls store | wc -l
for f in "$r"/store/*; do dd of="$f" oflag=nocache conv=notrunc,fdatasync count=0 status=none; done
for pass in cold warm; do
    "$b/efs-kv-bench" load export "$r/store" "$r/export-$pass" >export-$pass.log 2>&1 || echo "FAIL export $pass"
    echo "== export $pass"; grep -h '^OPEN\|^EXPORT' export-$pass.log
    rm -f "export-$pass.g0" "export-$pass.g2"
done
echo "DONE rung"
