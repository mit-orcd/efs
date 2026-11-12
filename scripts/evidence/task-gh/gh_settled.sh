#!/bin/bash
# Task GH follow-up runner on fcstor012: bash -s CMDFILE TRANSPORT < gh_settled.sh   (CMDFILE = k110-settled-<tcp|rdma>.cmds copied to /tmp/efs-taskGH/)
# Lines "label<TAB>repeats<TAB>command" as in task-gd/run_h.sh ($S source tree, $F fault tree, $T run dir). Run N of LABEL has
# TMPDIR=/tmp/efs-taskGH-tmp/TRANSPORT-LABEL-N; its text logs and JSON are ALWAYS kept in ~/efs-artifacts/taskGH-20261112/settled/TRANSPORT-LABEL-N/
# (passing or not), then the tmp tree is deleted. Appends to settled/runner.log.
set -u
cmds=$1; tr=$2
S=$HOME/work/efs-taskGH-fcstor012/src; F=$HOME/work/efs-taskGH-fcstor012/faults; A=$HOME/efs-artifacts/taskGH-20261112/settled
mkdir -p $A; echo $$ > /tmp/efs-taskGH/runner-$tr.pid
while IFS=$'\t' read -r label reps cmd; do
  [ -z "$label" ] && continue
  for i in $(seq 1 $reps); do
    name=$tr-$label-$i; T=/tmp/efs-taskGH-tmp/$name; mkdir -p $T $A/$name; export TMPDIR=$T EFS_TRANSPORT=$tr
    [ $tr = rdma ] && export EFS_RDMA_DEV=mlx5_2
    echo "== $name $(date -u +%FT%TZ)" | tee -a $A/runner.log
    cd $S; echo "$cmd" > $A/$name/command.txt
    ( eval "$cmd" ) > $A/$name/stdout.log 2>&1; rc=$?
    (cd $T && find . -maxdepth 6 -type f \( -name '*.log' -o -name '*.json' -o -name '*.txt' -o -name '*.tsv' \) -size -50M -exec cp --parents {} $A/$name/ \;)
    for m in $(awk -v t="$T" 'index($2,t)==1{print $2}' /proc/mounts); do fusermount3 -uz $m; echo "lazy-unmounted $m" >> $A/runner.log; done
    ~/bin/edelete --force --delete $T > /dev/null; rmdir $T 2>/dev/null
    echo "== $name rc=$rc $(date -u +%FT%TZ)" | tee -a $A/runner.log
  done
done < $cmds
echo "DONE $tr $(date -u +%FT%TZ)" >> $A/runner.log
