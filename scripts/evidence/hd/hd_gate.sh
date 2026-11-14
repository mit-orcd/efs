#!/bin/bash
# usage: hd_gate.sh TREE LABEL -- 5 runs of each detector-wired gate test, 4 at once
T=$1; L=$2
A=$HOME/efs-artifacts/taskHD-20261114
export TMPDIR=$HOME/efs-taskHD/tmp/$L; mkdir -p $TMPDIR
cd $HOME/efs-taskHD/$T
run() { n=$1; i=$2; shift 2; ( python3 "$@" > $A/$L-$n-$i.log 2>&1; echo "rc=$?" >> $A/$L-$n-$i.log ); }
export -f run; export A L
for n in k43 k122late k122same k38press k38prot; do
  case $n in
    k43) cmd="tests/test_k43_coordinator_kill.py";;
    k122late) cmd="tests/test_k122_late_report.py";;
    k122same) cmd="tests/test_k122_same_chunk.py";;
    k38press) cmd="tests/test_k38_shared_chunk_pressure.py";;
    k38prot) cmd="tests/test_k38_protection_now.py";;
  esac
  for i in 1 2 3 4 5; do echo "$n $i $cmd"; done
done | xargs -P4 -L1 bash -c 'run $0 $1 $2'
echo done > $A/$L.done
