#!/bin/bash
# Task GH runner on fcstor012 (own loopback clusters of tests/live/append_failover.py, ports 19501-19503).
# usage: gh_runs.sh NAME:TRANSPORT[:EXTRA ARGS] ...   TRANSPORT = tcp | rdma
# Each run: TMPDIR=/tmp/efs-taskGH-tmp/NAME, the batch R sigkill-8k command line (+ EXTRA); the text logs and
# JSON of the run are ALWAYS kept in ~/efs-artifacts/taskGH-20261112/NAME/ (outside Git), then the tmp tree is deleted.
set -u
S=$HOME/work/efs-taskGH-fcstor012/src; A=$HOME/efs-artifacts/taskGH-20261112
echo $$ > /tmp/efs-taskGH/runner.pid
for spec in "$@"; do
  name=${spec%%:*}; rest=${spec#*:}; tr=${rest%%:*}; extra=""; [ "$rest" != "$tr" ] && extra=${rest#*:}
  T=/tmp/efs-taskGH-tmp/$name; mkdir -p $T $A/$name; export TMPDIR=$T EFS_TRANSPORT=$tr
  rdma=""; if [ $tr = rdma ]; then export EFS_RDMA_DEV=mlx5_2; rdma="--transport rdma"; fi
  echo "== $name $(date -u +%FT%TZ) EFS_TRANSPORT=$tr extra='$extra'" | tee -a $A/runner.log
  cd $S
  python3 tests/live/append_failover.py --root $T/run --port 19500 --rel $S --records 8000 --writers 4 \
    --failover kill --interval 4 --first-event 3 --down 5 $rdma $extra > $A/$name/stdout.log 2>&1
  rc=$?
  (cd $T && find . -maxdepth 6 -type f \( -name '*.log' -o -name '*.json' -o -name '*.txt' -o -name '*.tsv' \) -size -50M -exec cp --parents {} $A/$name/ \;)
  for m in $(awk -v t="$T" 'index($2,t)==1{print $2}' /proc/mounts); do fusermount3 -uz $m; echo "lazy-unmounted $m" >> $A/runner.log; done
  ~/bin/edelete --force --delete $T > /dev/null; rmdir /tmp/efs-taskGH-tmp/$name 2>/dev/null
  echo "== $name rc=$rc $(date -u +%FT%TZ)" | tee -a $A/runner.log
done
echo "ALL DONE $(date -u +%FT%TZ)" >> $A/runner.log
