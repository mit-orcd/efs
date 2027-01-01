slot=/data1/09
mountpoint -q "$slot" && test "$(realpath "$slot")" = "$slot" && test -w "$slot" || exit 1
printf 'DEVICE '
date -u
findmnt -n -o TARGET,SOURCE,FSTYPE,OPTIONS -T "$slot"
df -B1 "$slot"
dev=$(findmnt -n -o SOURCE -T "$slot")
name=$(basename "$dev")
case "$name" in nvme[0-9]*n[0-9]*) ;; *) exit 1;; esac
disk=/sys/class/block/$name
if test -f "$disk/partition"; then disk=$(dirname "$(realpath "$disk")"); fi
lsblk -ndo NAME,MODEL,REV,SIZE,ROTA,PHY-SEC,LOG-SEC,MIN-IO,OPT-IO,DISC-GRAN,DISC-MAX "$dev" || true
for f in "$disk"/device/{model,firmware_rev,state,transport,numa_node} "$disk"/device/device/{current_link_speed,current_link_width,max_link_width,max_link_speed,numa_node} "$disk"/queue/{scheduler,nr_requests,write_cache,discard_max_bytes,discard_granularity,wbt_lat_usec,max_sectors_kb,optimal_io_size} "$disk"/stat "$disk"/device/{hwmon/,}hwmon*/temp*_{input,crit,max,label}; do
 if test -r "$f"; then echo "$f $(cat "$f")"; fi
done
for prog in xfs_info xfs_spaceman nvme smartctl fio;do command -v "$prog" || true; done
if command -v xfs_info >/dev/null; then xfs_info "$slot" || true; fi
if test -r "$dev" && command -v nvme >/dev/null; then nvme smart-log "$dev" || true; else echo 'No unprivileged SMART via nvme'; fi
date -u
