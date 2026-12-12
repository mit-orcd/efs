#!/bin/sh
# One profile window of a running loader: sh sample.sh PID LOG DONE OUTDIR
# Waits for the progress line of DONE creates in LOG, then 30 s of perf record. threads.txt: CPU seconds
# per thread alive at both ends, and the whole process (which also counts threads born and gone inside
# the window). perf-all.txt: inclusive % per symbol. perf-self.txt: self % per thread and symbol.
# window.log: the loader's lines written during the window.
set -u
p=$1; log=$2; at=$3; o=$4
while ! grep -q "^PROG done=$at " "$log" 2>/dev/null; do kill -0 "$p" 2>/dev/null || exit 1; sleep 1; done
mkdir -p "$o" || exit 1
hz=$(getconf CLK_TCK)
ticks() { sed 's/^.*) //' "$1" 2>/dev/null | awk -v hz="$hz" '{print ($12+$13)/hz}'; }
snap() { echo "process $(ticks "/proc/$p/stat")"; for t in /proc/"$p"/task/*; do echo "${t##*/} $(ticks "$t/stat") $(cat "$t/comm" 2>/dev/null)"; done; }
snap >"$o/ticks.a"; cat "/proc/$p/io" >"$o/io.a"; a=$(wc -l <"$log"); t0=$(date +%s.%N)
perf record -g -F 997 -o "$o/perf.data" -p "$p" -- sleep 30 >/dev/null 2>"$o/perf.err"
snap >"$o/ticks.b"; cat "/proc/$p/io" >"$o/io.b"; t1=$(date +%s.%N)
sed -n "$((a + 1)),$(wc -l <"$log")p" "$log" >"$o/window.log"
{ echo "main_tid $p"; echo "window_s $(echo "$t1 - $t0" | bc)"
  awk 'NR==FNR{a[$1]=$2; next} {d=$2-a[$1]; if (d>0.05) printf "%s cpu_s %.2f %s\n", $1, d, $3}' "$o/ticks.a" "$o/ticks.b"; } >"$o/threads.txt"
perf report -i "$o/perf.data" --children -g none 2>/dev/null | grep -v '^#' | grep % | head -60 >"$o/perf-all.txt"
perf report -i "$o/perf.data" --no-children -g none --sort pid,sym 2>/dev/null | grep -v '^#' | grep % | head -60 >"$o/perf-self.txt"
rm -f "$o/perf.data" "$o/ticks.a" "$o/ticks.b"
