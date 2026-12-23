# every 2 s: member 2 (port 19661) sockets by state and peer, its threads, fds; stack dumps (eu-stack, thread by thread, not one instant) above 1500 and 3000 threads
out=$1
dumped=0
while :; do
    pid=$(pgrep -u $USER -f "efsd --join .*:19661 ")
    if [ -n "$pid" ]; then
        s=$(ss -Htan "sport = :19661" | awk '{split($5,a,":"); c[$1" "a[1]]++} END {for (k in c) printf "%s=%d; ", k, c[k]}')
        t=$(ls /proc/$pid/task | wc -l)
        echo "$(date -u +%H:%M:%S) threads=$t fds=$(ls /proc/$pid/fd | wc -l) $s"
        if [ $dumped -lt 2 ] && [ $t -gt $((1500 + dumped * 1500)) ]; then
            eu-stack -p $pid > $out.stacks$dumped 2>&1; dumped=$((dumped + 1))
        fi
    fi
    sleep 2
done > $out
