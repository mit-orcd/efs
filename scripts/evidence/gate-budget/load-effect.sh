#!/bin/bash
# load-effect.sh WORK: why two unit tests slow down at the gate's tail. WORK holds
# tree/ (built, `make test-bins`), cmds.txt (timings.py --cohort), replay.py,
# nofsync.so. Writes WORK/out/. Run on a quiet host, under `unshare -cn` so that
# no cohort command can open a host port.
W=$(cd "$1" && pwd) || exit 2
cd "$W/tree" || exit 2
export TMPDIR=$W/tmp; mkdir -p "$TMPDIR" "$W/out"
Q='EFS_QUERY_DELTA_DIRS=1 ./tests/test_query_delta'; L='./tests/test_kv_lsm'
r() { n=$1; shift; echo "$(date +%T) $n load $(cut -d' ' -f1-3 /proc/loadavg)" >> "$W/out/progress"
      /usr/bin/python3 "$W/replay.py" --cmds "$W/cmds.txt" --target "$Q" --target "$L" "$@" > "$W/out/$n.tsv" 2> "$W/out/$n.err"; }
r alone --mode alone
r cpu --mode cpu
r fsync --mode fsync
iostat -y -x -d 1 md0 sda sdb > "$W/out/iostat-cohort.txt" & io=$!
vmstat -n 1 > "$W/out/vmstat-cohort.txt" & vm=$!
r cohort --mode cohort
kill $io $vm; wait $io $vm 2>/dev/null
r cohort-target-nofsync --mode cohort --wrap "env LD_PRELOAD=$W/nofsync.so"
r alone-nofsync --mode alone --wrap "env LD_PRELOAD=$W/nofsync.so"
LD_PRELOAD=$W/nofsync.so r cohort-all-nofsync --mode cohort
for m in alone cohort; do
    r strace-$m --mode $m --reps 3 --wrap "strace -f -c -w --seccomp-bpf -e trace=fsync,fdatasync,sync_file_range,msync -o $W/out/strace-$m-{rep}-{n}.txt"
done
echo done >> "$W/out/progress"
