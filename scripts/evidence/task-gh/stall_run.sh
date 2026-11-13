#!/bin/bash
# Task GH stall hunt runner on intel2 (TCP loopback only, ports 19500-19503, never 17432-17435):
#   bash stall_run.sh TREE RUN CAP 'EXTRA ARGS' [faults|nofaults] [MODE]
# MODE combined (default) = batch R's combined-2k command; sigkill = the sigkill-8k command. Appends to the command: EXTRA.
# Output (kept for every run, passing or not): ~/efs-artifacts/taskGH-20261112-stall/TREE-LABEL-RUN/{stdout.log,wall.txt,run logs/json}.
# Per-writer progress is sampled from the progress files every 30 s into progress.tsv. Processes left over are stopped by pid.
set -u
tree=$1; run=$2; cap=$3; extra=$4; label=${5:-combined}
A=${GH_ART:-$HOME/efs-artifacts/taskGH-20261112-stall}; W=$HOME/efs-taskGH/$tree; S=$W/src; F=$W/faults
name=$tree-$label-$run; T=$HOME/efs-taskGH/tmp/$name; mkdir -p $T $A/$name; export TMPDIR=$T EFS_TRANSPORT=tcp S F T
case $label in
 sigkill*) cmd="python3 tests/live/append_failover.py --root $T/run --port 19500 --rel $S --records 8000 --writers 4 --failover kill --interval 4 --first-event 3 --down 5 $extra";;
 *) cmd="python3 tests/live/append_failover.py --root $T/run --port 19500 --rel $F --records 2000 --writers 4 --peer-writers 1 --lose-reserve-every 97 --lose-reserve-max 4 --failover kill --interval 4 --first-event 3 --down 5 $extra";;
esac
[ -n "${GH_CMD:-}" ] && cmd="$GH_CMD"
cd $S; echo "$cmd" > $A/$name/command.txt; t0=$(date +%s); echo "start $(date -u +%FT%TZ)" > $A/$name/wall.txt
( while sleep 30; do echo "$(( $(date +%s)-t0 )) $(grep -ho '"completed": [0-9]*' $T/run/writer-*-progress.json 2>/dev/null | awk '{printf "%s ",$2}')" >> $A/$name/progress.tsv; done ) & samp=$!
timeout -k 30 $cap bash -c "$cmd" > $A/$name/stdout.log 2>&1; rc=$?
kill $samp 2>/dev/null
echo "rc=$rc wall=$(( $(date +%s)-t0 ))s end $(date -u +%FT%TZ)" >> $A/$name/wall.txt
cp $T/run/writer-*-progress.json $A/$name/ 2>/dev/null
(cd $T && find . -maxdepth 6 -type f \( -name '*.log' -o -name '*.json' -o -name '*.txt' -o -name '*.tsv' \) -size -50M -exec cp --parents {} $A/$name/ \;)
left=$(pgrep -u $(id -u) -f "$T/" | grep -vx "$$"); [ -n "$left" ] && { echo "stopping leftover pids: $left" >> $A/$name/wall.txt; kill $left; sleep 3; }
for m in $(awk -v t="$T" 'index($2,t)==1{print $2}' /proc/mounts); do fusermount3 -uz $m; done
~/bin/edelete --force --delete $T > /dev/null 2>&1
tail -1 $A/$name/wall.txt
