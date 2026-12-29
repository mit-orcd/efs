#!/bin/bash
# One per member host: every second, the sectors written so far to the store drive and the number of efsd processes
# on the host, into CTL/mK/drive. netrate.py takes the difference over each timed read.
#   netwatch.sh CTL K STORE_PARENT      ends when CTL/quit exists, or after 2 h
ctl=$1 my=$1/m$2
dev=$(basename "$(findmnt -no SOURCE --target "$3")")
grep -q " $dev " /proc/diskstats || { echo "STOP no diskstats row for $dev"; exit 1; }
mkdir -p "$my" || exit 1
for _ in $(seq 7200); do
  [ -e "$ctl/quit" ] && break
  echo "$(awk -v d="$dev" '$3==d{print $10}' /proc/diskstats) $(pgrep -cx efsd)" > "$my/.drive" && mv -f "$my/.drive" "$my/drive"
  sleep 1
done
