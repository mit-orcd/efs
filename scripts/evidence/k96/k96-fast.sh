#!/bin/bash
# detection with fast storage: the unfixed build with its stores on tmpfs, 8M copies at --io-size 64K and 128K, alternated
if [ "$1" != inside ]; then setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && exec bash k96-fast.sh inside'; exit $?; fi
W=/tmp/efs-gate-k96; cd $W || exit 2
mkdir -p shm && mount -t tmpfs -o size=8g tmpfs shm || exit 2
for r in $(seq 10); do for io in 128K 64K; do TMPDIR=$W/shm K96_IO=$io timeout 400 python3 -u k96-probe.py unfixed fast-$r 8M 2>> log/probe-fast.err || echo "fast-$r $io probe rc=$?"; done; done
echo RUN-DONE
