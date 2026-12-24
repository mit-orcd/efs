# Member 2's sockets on port 19661 by state and peer, once a second. usage: bash sample-d.sh OUT
out=$1
while :; do
    pid=$(pgrep -u $USER -f "efsd --join .*:19661 ")
    [ -n "$pid" ] && echo "$(date -u +%H:%M:%S) threads=$(ls /proc/$pid/task | wc -l) $(ss -Htan "sport = :19661" | awk '{split($5,a,":"); c[$1" "a[1]]++} END {for (k in c) printf "%s=%d; ", k, c[k]}')"
    sleep 1
done > $out
