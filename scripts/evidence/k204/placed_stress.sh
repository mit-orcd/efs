#!/bin/sh
# K204: the 150 s stress with leadership placed, a tree before and a tree after, in pairs side by side.
#
# placed_stress.sh RUNDIR   RUNDIR/before and RUNDIR/after are built trees: each with this page's harness files
#   (scripts/evidence/k209/stress.py, k208/stuck_resolve.py, k185/gate_ports.py), after trunc_hooks.py and
#   fin_hooks.py were applied and `make all tests/faults/efsd libefs.a` ran. PKG_CONFIG_PATH and LD_LIBRARY_PATH
#   name a libfuse with fusermount3. Uses ports 19200-19299. Results: RUNDIR/res, RUNDIR/stress.txt, RUNDIR/sum.txt.
set -u
R=$(cd "$1" && pwd); O=$R/stress.txt
die() { echo "$*" >> "$O"; echo DONE >> "$O"; exit 1; }
one() { # tree layout run seconds ports leaders
  d=$R/res/$1-$2; mkdir -p "$d/log" "$d/t/$3"; cd "$R/$1" || exit 1
  TMPDIR=$d/t/$3 K204_LEADERS=$6 K208_GAP_S=0.3 K209_KEEP=1 EFS_EVIDENCE_PORTS=$5 timeout -k 30 420 \
    python3 -u scripts/evidence/k185/gate_ports.py "$PWD/scripts/evidence/k209/stress.py" "$4" 16 > "$d/log/run$3.log" 2>&1
  echo "$1 $2 $3 rc=$? $(sed -n 's/.* \([0-9]*\) shrinks.*/shrinks=\1/p' "$d/log/run$3.log" | head -1) $(date -u +%T)" >> "$O"
}
pair() { # layout run leaders: the trees swap port ranges from run to run
  a=19200-19249; b=19250-19299; [ $(($2 % 2)) = 0 ] && { a=19250-19299; b=19200-19249; }
  one before "$1" "$2" 150 $a "$3" & one after "$1" "$2" 150 $b "$3" & wait
}
# Which group holds the files' marks: does the finisher on member 1 lead its retires' group, or forward them?
one after probe 1 40 19200-19249 1,2
lead=$(grep -h 'k204fin retire' "$R"/res/after-probe/t/1/efs-k208s-*/k208s/n1.log | grep -c ' who=fin lead=1 ')
all=$(grep -h 'k204fin retire' "$R"/res/after-probe/t/1/efs-k208s-*/k208s/n1.log | grep -c ' who=fin ')
[ "$all" -gt 0 ] || die "probe: member 1 proposed no retire"
if [ $((lead * 2)) -gt "$all" ]; then SPLIT=1,2; FWD=2,1; else SPLIT=2,1; FWD=1,2; fi
echo "probe: member 1 led $lead of $all retires with leaders 1,2: split=$SPLIT forwarded=$FWD" >> "$O"
for i in 1 2 3 4 5 6 7 8 9 10; do pair one $i 1,1; done
for i in 1 2 3 4 5 6 7 8 9 10; do pair split $i $SPLIT; done
for i in 1 2 3; do pair fwd $i $FWD; done
cd "$R/res" || exit 1
for d in before-* after-one after-split after-fwd; do echo "== $d" >> "$R/sum.txt"; python3 "$R/after/scripts/evidence/k204/fin_sum.py" --runs "$d" >> "$R/sum.txt" 2>&1; done
python3 "$R/after/scripts/evidence/k204/eio_sum.py" before-one after-one before-split after-split before-fwd after-fwd >> "$R/sum.txt" 2>&1
echo DONE >> "$O"
