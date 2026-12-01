#!/bin/bash
# the same 8M copies at --io-size 64K and 128K, disk then tmpfs, alternated
W=/tmp/efs-gate-k96; cd $W || exit 2
mount -t tmpfs -o size=8g tmpfs shm || echo no-tmpfs
probe() { TMPDIR=$1 K96_IO=$3 timeout 300 python3 -u k96-probe.py head $2 8M 2>> log/probe.err; }
for r in 1 2 3 4 5; do for io in 64K 128K; do probe $W/tmp disk $io; done; done
for io in 64K 128K; do probe $W/shm tmpfs $io; done
echo RUN-DONE
