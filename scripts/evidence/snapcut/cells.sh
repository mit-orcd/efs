#!/bin/bash
# usage: cells.sh BYTES   Member-fault cells with the Raft log cut every BYTES (EFS_FAULT_SNAP_BYTES), a91858deaf7f
# (head) against d051859e2379 (ctl), two rounds, alternating. fcstor004, alone, make_cells.py beside this file. Every
# store is kept. Stops after the first pair if a living member saw fewer than 20 cuts.
set -u
N=${1:?usage: cells.sh BYTES}; HERE=$(cd "$(dirname "$0")" && pwd); TAG=cut$N-2134454c
R=$HOME/orcd/scratch/efs; S=/data1/10/$TAG
die() { echo "$*"; echo ALLDONE; exit 1; }
mountpoint -q /data1/10 && [ -w /data1/10 ] || die "no writable /data1/10"
[ -e $S ] && die "$S exists"
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 EFS_MOUNT_ROOT=/tmp/efs/mounts/$TAG
mkdir -p $S $EFS_MOUNT_ROOT || die mkdir
tree() { case $1 in head) echo $R/a91858deaf7f-$TAG;; ctl) echo $R/d051859e2379-$TAG;; esac; }
for a in head ctl; do
  T=$(tree $a); c=a91858deaf7f; [ $a = ctl ] && c=d051859e2379
  [ -e $T ] && die "$T exists"
  mkdir -p $T && git -C $R/efs-src.git archive $c | tar -x -C $T || die "archive $c"
  (cd $T && EFS_GIT_ID=$c EFS_GIT_DESCRIBE=$c EFS_GIT_BRANCH=gate101 make EFS_FAULTS=1 -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd > $S/build-$a.log 2>&1) || die "build $a"
  python3 $HERE/make_cells.py $T $N || die "make cells $a"
  echo "built $a $($T/efsd --version)"
done
one() { # round arm cell
  cd $(tree $2) || die cd; D=$S/r$1-$2-$3; mkdir -p $D; export TMPDIR=$D EFS_STORE_ROOT=$D; L=$D/out.log; s=$(date +%s)
  [ $(pgrep -c -x efsd) = 0 ] || die "efsd running before $1 $2 $3"
  load=$(cut -d' ' -f1 /proc/loadavg)
  case $3 in
    stalled)  K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut.py > $L 2>&1;;
    frozen-t) K106_KEEP=1 K106_HOLD=60 K106_TRUNC=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut.py > $L 2>&1;;
    frozen-m) K106_KEEP=1 K106_HOLD=60 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut.py > $L 2>&1;;
    killed)   K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_cut_killed.py > $L 2>&1;;
  esac
  rc=$?
  logs=$(find $D -type f -name 'n[0-9].log' | sort)
  cuts=; for f in $logs; do cuts="$cuts $(basename $f .log)=$(grep -c 'raft-snap: start group=' $f)"; done
  echo "== round $1 $2 $3 rc=$rc secs=$(($(date +%s)-s)) load=$load cuts:$cuts elections=$(cat $logs | grep -c ' became leader term=') wal_sync_failed=$(cat $logs | grep -c 'kv wal sync failed') installs=$(cat $logs | grep -c 'import installed') advance_over_20ms=$(cat $logs | grep -c 'raft-snap: advance') import_lines=$(cat $logs | grep -c 'raft-snap: import')"
  grep -E "^K106|slowest:|member killed|Error" $L | head -8 | cut -c1-240
  echo "  error_lines=$(grep -c '^  error' $L)"
  cat $logs | grep 'raft-snap: advance' | sed 's/.*elapsed_us=\([0-9]*\).*/\1 &/' | sort -rn | head -3 | cut -d' ' -f2- | cut -c1-200
}
for r in 1 2; do
  arms="head ctl"; [ $r = 2 ] && arms="ctl head"
  for c in stalled frozen-t frozen-m killed; do for a in $arms; do one $r $a $c; done
      [ $r$c = 1stalled ] || continue
      for a in head ctl; do for n in 1 2; do
          k=$(cat $(find $S/r1-$a-stalled -type f -name n$n.log) | grep -c 'raft-snap: start group=')
          [ $k -ge 20 ] || die "first pair: $a living member n$n has $k cuts, under 20: stopped"
      done; done
  done
done
echo ALLDONE
