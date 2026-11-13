#!/bin/bash
# Task GH stall hunt, step 3 on intel2: bash stall_isolate.sh TREE   (all runs settled, 600 s cap, one run each, TCP)
# Names: a-faults-nokill, b-kill-nofault, b2-nopeer, c2-peer-only (no faults, no kills), c-trace (the stalling case with client traces).
# Every run adds --settle-before-fsync --post-fsync; the shared part is batch R's combined-2k command.
tree=$1; C=$HOME/efs-taskGH/ctl
base='python3 tests/live/append_failover.py --root $T/run --port 19500 --rel $F --records 2000 --writers 4'
kill='--failover kill --interval 4 --first-event 3 --down 5'
fl='--lose-reserve-every 97 --lose-reserve-max 4'
tail='--settle-before-fsync --post-fsync'
run() { GH_CMD="$2" bash $C/stall_run.sh $tree 1 600 "" "$1"; }
run a-faults-nokill "$base --peer-writers 1 $fl --failover none $tail"
run b-kill-nofault "$base --peer-writers 1 --lose-reserve-every 0 $kill $tail"
run b2-nopeer "$base --peer-writers 0 $fl $kill $tail"
run c2-peer-only "$base --peer-writers 1 --lose-reserve-every 0 --failover none $tail"
EFS_RPC_PROF=1 EFS_OPID_TRACE=1 EFS_OPID_TRACE_VERBOSE=1 run c-trace "$base --peer-writers 1 $fl $kill $tail"
echo ISOLATE-DONE
