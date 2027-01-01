d=$(basename "$(findmnt -n -o SOURCE -T /data1/09)")
case "$d" in nvme[0-9]*n[0-9]*) ;; *) exit 1;; esac
echo "$d $(date -u)"
for f in /sys/class/block/"$d"/device/device/{current_link_width,current_link_speed,aer_dev_correctable,aer_dev_nonfatal,aer_dev_fatal} /sys/class/block/"$d"/inflight /sys/class/block/"$d"/queue/{wbt_lat_usec,write_cache} /sys/class/block/"$d"/device/{state,temperature}; do
 if test -r "$f"; then echo "$f $(cat "$f")"; fi
done
d=$(awk -F: '$1=="0" {print $3}' /proc/self/cgroup)
test -n "$d"
cg=/sys/fs/cgroup$d
while [[ "$cg" == /sys/fs/cgroup/* ]]; do
 for f in "$cg"/{io.max,io.latency,io.weight,io.pressure,memory.max}; do
  if test -r "$f"; then echo "$f $(cat "$f")"; fi
 done
 cg=$(dirname "$cg")
done
