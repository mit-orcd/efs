#!/bin/bash
for i in 4 5; do
  for t in v1 v0; do
    ~/efs-taskHD/hd_run.sh $t tp-$t-$i 1 tests/test_k136_replica_digest.py 240 30
  done
done
echo done > ~/efs-artifacts/taskHD-20261114/tp2.done
