#!/bin/bash
# alternating pairs: base, fix, base, fix, ... one run alone each
for i in 1 2 3; do
  for t in v0 v1; do
    ~/efs-taskHD/hd_run.sh $t tp-$t-$i 1 tests/test_k136_replica_digest.py 240 30
  done
done
echo done > ~/efs-artifacts/taskHD-20261114/tp.done
