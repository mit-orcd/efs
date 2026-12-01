#!/bin/bash
# detection: the unfixed build, 8M copies at --io-size 64K and 128K, alternated, ten each
W=/tmp/efs-gate-k96; cd $W || exit 2
for r in $(seq 10); do for io in 64K 128K; do TMPDIR=$W/tmp K96_IO=$io timeout 400 python3 -u k96-probe.py unfixed unfixed-$r 8M 2>> log/probe3.err || echo "unfixed-$r $io probe rc=$?"; done; done
echo RUN-DONE
