#!/bin/sh
# Profile a create burst on a filled store: sh prof.sh BINDIR STORE FILES BIGDIRS COUNT OUTDIR
# After a third of COUNT: per-thread CPU ticks and process io before and after a 30 s perf record.
# threads.txt: tid comm cpu_seconds. perf-all.txt: inclusive % per symbol. perf-self.txt: self % per
# thread and symbol. burst.log holds progress (with the writer's time split) and the merge lines.
set -u
b=$1; s=$2; files=$3; big=$4; count=$5; o=$6
mkdir -p "$o" && cd "$o" || exit 1
ulimit -n "$(ulimit -Hn)"
"$b/kv_scale_load" burst "$s" "$files" "$big" "$count" >burst.log 2>&1 &
p=$!
while ! grep -q "^PROG done=$((count / 3)) " burst.log 2>/dev/null; do kill -0 $p 2>/dev/null || exit 1; sleep 1; done
snap() { for t in /proc/$p/task/*; do awk -v tid="${t##*/}" -v hz="$(getconf CLK_TCK)" '{sub(/^.*\) /,""); print tid, ($12+$13)/hz}' "$t/stat" 2>/dev/null; done; }
snap >ticks.a; cat /proc/$p/io >io.a; grep -c . burst.log >lines.a; t0=$(date +%s.%N)
perf record -g -F 997 -o perf.data -p $p -- sleep 30 >/dev/null 2>perf.err
snap >ticks.b; cat /proc/$p/io >io.b; t1=$(date +%s.%N)
sed -n "$(($(cat lines.a) + 1)),$(grep -c . burst.log)p" burst.log >window.log
{ echo "main_tid $p"; echo "window_s $(echo "$t1 - $t0" | bc)"; awk 'NR==FNR{a[$1]=$2;next}{d=$2-a[$1]; if(d>0.05) printf "tid %s cpu_s %.2f\n",$1,d}' ticks.a ticks.b; } >threads.txt
wait $p
perf report -i perf.data --children -g none 2>/dev/null | grep -v '^#' | grep % | head -60 >perf-all.txt
perf report -i perf.data --no-children -g none --sort pid,sym 2>/dev/null | grep -v '^#' | grep % | head -60 >perf-self.txt
rm -f perf.data ticks.a ticks.b
echo "DONE prof"
