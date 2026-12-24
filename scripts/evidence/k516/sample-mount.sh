# every 2 s on the mount host: established sockets per mount process and member port
while :; do
    echo "$(date -u +%H:%M:%S) $(ss -Htnp "( dport >= :19660 and dport <= :19662 )" 2>/dev/null | awk '{split($5,a,":"); match($0,/pid=[0-9]+/); c[substr($0,RSTART+4,RLENGTH-4)" "a[length(a)]" "$1]++} END {for (k in c) {split(k,f," "); key=f[2]" "f[3]; n[key]++; sum[key]+=c[k]; if (c[k]>mx[key]) mx[key]=c[k]} for (k in n) printf "port %s mounts=%d total=%d max_per_mount=%d; ", k, n[k], sum[k], mx[k]}')"
    sleep 2
done > $1
