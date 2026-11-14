#!/bin/bash
# usage: hd_round2.sh TREE -- gates (5 tests x 5 runs, 4 at once), then replica_digest x3 at once, then utimens churn x4 at once
T=${1:-v3}; A=$HOME/efs-artifacts/taskHD-20261114
D=$HOME/efs-taskHD
$D/hd_gate.sh $T r2gate
$D/hd_run.sh $T r2digest 3 tests/test_k136_replica_digest.py
$D/hd_run.sh $T r2churn 4 tests/test_k136_utimens_lanes.py 90 churn
echo done > $A/r2.done
