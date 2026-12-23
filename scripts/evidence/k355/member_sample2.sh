#!/bin/bash
# member_sample2.sh RUN DIRS(comma) SECS OUT: every 0.5 s on this member, its own store drives:
# used inodes (df -Pi), used bytes (df -P -B1), efsd CPU ticks (utime+stime, all efsd on this host),
# and disk busy ms (/proc/diskstats io_ticks) summed over the store devices, and the largest single device.
RUN=$1; DIRS=$2; SECS=$3; OUT=$4
OUT="${OUT%.csv}.$(hostname -s).csv"  # per host: ~/k355 is one shared home
mkdir -p "$(dirname "$OUT")"
IFS=, read -ra D <<< "$DIRS"
DEVS=$(for d in "${D[@]}"; do df -P "$d" | awk 'NR==2{print $1}' | xargs basename; done | sort -u | tr '\n' ' ')
echo "t,inodes_used,bytes_used,efsd_cpu_ticks,io_ms_sum,io_ms_max" > "$OUT"
end=$(( $(date +%s) + SECS ))
while [ "$(date +%s)" -lt "$end" ]; do
  t=$(date +%s.%N)
  ui=$(df -Pi "${D[@]}" | awk 'NR>1{s+=$3}END{print s+0}')
  ub=$(df -P -B1 "${D[@]}" | awk 'NR>1{s+=$3}END{print s+0}')
  cpu=0; for p in $(pgrep -f '[k]355/.*efsd'); do cpu=$(( cpu + $(awk '{print $14+$15}' /proc/$p/stat 2>/dev/null || echo 0) )); done
  read -r ios iomax < <(awk -v devs=" $DEVS " 'index(devs, " "$3" ") {s+=$13; if($13>m)m=$13} END{print s+0, m+0}' /proc/diskstats)
  echo "$t,$ui,$ub,$cpu,$ios,$iomax" >> "$OUT"
  sleep 0.5
done
