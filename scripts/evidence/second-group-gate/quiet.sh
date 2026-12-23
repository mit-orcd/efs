#!/bin/bash
# Retry until the tracker grants one mount host alone, then start perf.sh there. Gives up after 3 h.
C=/Users/mike/git/efs/.claude/coord-scripts; S=local_e9560c64-0461-4ad2-8f8d-c0e28e45de33
for n in $(seq 1 36); do
  for h in fcstor005 fcstor006 node9900 fcstor003 fcstor004 node9901 fstor007; do
    $C/checkout.sh $S "second-group joint gate (quiet)" "K262 counted and 12-mount load pairs, need a quiet host" $h performance >/dev/null 2>&1 || continue
    case $h in fcstor*) W=/data1/04/dce4e254f-second/perf; M=/tmp/efs/mounts/dce4e254f-second-perf;; *) W=/data1/efs/runs/dce4e254f-second/perf; M=/data1/efs/mounts/dce4e254f-second/perf;; esac
    echo "GOT $h $(date +%T) store=$W mounts=$M"
    $C/orcd $h "uptime; screen -dmS g2perf bash -c 'bash ~/orcd/scratch/efs/dce4e254f-second/perf.sh $W $M > ~/orcd/scratch/efs/dce4e254f-second/logs-perf.txt 2>&1'" || { echo "start failed on $h"; exit 1; }
    until [ "$($C/orcd $h 'grep -c ALLDONE ~/orcd/scratch/efs/dce4e254f-second/logs-perf.txt' 2>/dev/null)" = 1 ]; do sleep 60; done
    $C/orcd $h 'cat ~/orcd/scratch/efs/dce4e254f-second/logs-perf.txt'
    exit 0
  done
  sleep 300
done
echo "no quiet host in 3 h"
