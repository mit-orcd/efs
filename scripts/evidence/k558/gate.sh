# K558 on fcstor006: make -i test head beside base, then the member cells alone (head; base only for a red cell)
H=25ecba6e2925; B=fc76d414e1eb; R=$HOME/orcd/scratch/efs/$H-k558gate; S=/data1/03/k558g-$H
die() { echo "$*"; echo ALLDONE; exit 1; }
mountpoint -q /data1/03 && [ -w /data1/03 ] || die "no writable /data1/03"
[ -e $S ] && die "$S exists"
mkdir -p $S/t /tmp/efs/mounts || die mkdir
export EFS_STORE_ROOT=$S TMPDIR=$S/t EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
for t in head base; do
  c=$H; [ $t = base ] && c=$B; D=$R/$t; mkdir -p $D
  git -C $HOME/orcd/scratch/efs/efs-src.git archive $c | tar -x -C $D || die "archive $t"
  cd $D; nice make -j16 > $R/build-$t.log 2>&1 || die "build $t"
  echo "$(date +%T) built $t"
  nice make -i test > $R/test-$t.log 2>&1; echo "$(date +%T) test $t done ignored=$(grep -c '(ignored)' $R/test-$t.log)"
done
cell() { # arm name
  cd $R/$1; export TMPDIR=$S/$1-$2 EFS_STORE_ROOT=$S/$1-$2; mkdir -p $TMPDIR; L=$TMPDIR/out.log; s=$(date +%s)
  case $2 in
    k106) K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/test_k106_halt_fsync_live.py > $L 2>&1;;
    killed) K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/cell_killed.py > $L 2>&1;;
    k109) timeout 600 python3 tests/test_k109_stalled_member_unmount.py $R/$1 > $L 2>&1;;
  esac
  echo "cell $1 $2 rc=$? secs=$(($(date +%s)-s)) load=$(cut -d' ' -f1 /proc/loadavg)"
  grep -E "^K106|slowest:|error thread|member killed|^K109|Error|PASS|FAIL" $L | head -12 | cut -c1-260
}
for a in head base; do
  cd $R/$a && nice make -j16 all tests/faults/efsd tests/faults/fullwait-client > $R/cells-build-$a.log 2>&1 || die "cells build $a"
  python3 - <<'PY' || die "make cell_killed"
from pathlib import Path
src = Path('tests/test_k106_halt_fsync_live.py').read_text()
a, b = 'c.procs[STOP].send_signal(signal.SIGSTOP)', 'c.procs[STOP].send_signal(signal.SIGCONT)\n        th.join'
assert src.count(a) == 1 and src.count(b) == 1
Path('tests/cell_killed.py').write_text(
    src.replace(a, "c.stop(STOP, signal.SIGKILL); print('  member killed', flush=True)").replace(b, 'pass\n        th.join'))
PY
done
for c in k106 killed k109; do cell head $c; cell base $c; done
echo ALLDONE
