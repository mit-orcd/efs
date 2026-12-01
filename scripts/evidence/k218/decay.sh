#!/bin/bash
# K218: utimens() calls per second against run length, devel and Fix A in turn, then a CPU profile of the busiest efsd
# late in a 60 s run (perf; kernel.perf_event_paranoid permitting). Same run directory and prerequisites as
# fixa_chain.sh, which builds the two trees.
#   bash decay.sh [run directory] [seconds list] [workers 8 on the fix too: list, may be empty]
R=${1:-/tmp/efs-k218-fixa}; ONE=${2-"3 10 30 90"}; EIGHT=${3-"3 90"}; O=$R/decay; mkdir -p $O $R/tmp
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp
one() { # tree seconds cell
  TMPDIR=$R/tmp timeout -k 30 900 python3 -u $R/$1/tree/scripts/evidence/k218/ops.py $R/$1/tree $2 $3 > $O/$1-$2-${3/:/-}.out 2>&1
  echo "DECAY $1 secs=$2 $3 rc=$? load=$(cut -d' ' -f1 /proc/loadavg) $(grep '^K205 rates' $O/$1-$2-${3/:/-}.out)"
}
for s in $ONE; do one base $s utimens:1; one fix $s utimens:1; done
for s in $EIGHT; do one fix $s utimens:8; done
for t in ${PROFILE-base fix}; do
  one $t 60 utimens:1 &
  sleep 50
  p=$(ps -u "$USER" -o pid=,pcpu=,comm= | awk '$3 ~ /efsd/' | sort -k2 -nr | head -1 | awk '{print $1}')
  echo "PERF $t pid=$p $(ps -o pcpu=,rss= -p $p)"
  perf record -g -F 499 -p $p -o $O/perf-$t.data -- sleep 8 > $O/perf-$t.rec 2>&1
  wait
  perf report -i $O/perf-$t.data --no-children -g none --percent-limit 1.5 2>/dev/null | grep -v '^#' | grep . | head -30 > $O/perf-$t.flat
  perf report -i $O/perf-$t.data --children -g none --percent-limit 6 2>/dev/null | grep -v '^#' | grep . | head -45 > $O/perf-$t.incl
  rm -f $O/perf-$t.data
  echo "PERF-FLAT $t"; cat $O/perf-$t.flat; echo "PERF-INCL $t"; cat $O/perf-$t.incl
done
echo DECAY-DONE
