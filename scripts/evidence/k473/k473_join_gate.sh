# K473 on claude/k473-on-join: units beside the base, sanitizer entries by name, member-fault cells.
set -u
R=$HOME/orcd/scratch/efs/k473g-1223; T=$R/kj-join; B=$R/kc-base
[ -d $T ] || { mkdir $T; git -C $HOME/orcd/scratch/efs/efs-src.git archive 09f618dce869bd85463bdddf4593f0c2e7cdfb04 | tar -x -C $T; }
export LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
cd $T && make -j12 FUSE_ROOTS=$HOME/efs/libfuse all efsd tests/faults/efsd > build.log 2>&1 && echo BUILD ok || { echo BUILD FAIL; grep -m5 -E 'error|\*\*\*' build.log; exit 1; }
list=$(cd $T && grep -lE 'K473|efs_dcache_copy|read_lost_fetch|put_win_|chunk_get_worker' tests/test_*.py | grep -v mounted | sort)
n=0; bad=0
for t in $list; do
  n=$((n+1)); (cd $T && timeout 900 python3 $t > $R/kj-u.log 2>&1); a=$?
  [ $a = 0 ] && continue
  if [ -f $B/$t ]; then (cd $B && timeout 900 python3 $t > $R/kj-ub.log 2>&1); b=$?; else b=absent; fi
  bad=$((bad+1)); echo "UNIT $t join=$a base=$b :: $(grep -m1 -E 'error:|Error|FAIL' $R/kj-u.log | cut -c1-200)"
done
echo "UNITS ran=$n nonzero=$bad"
names=$(cd $T && for t in $list; do grep -E "^[a-z0-9_]+\|.*$t( |$)" tests/sanitizer_check.sh | cut -d'|' -f1; done | sort -u | tr '\n' ' ')
echo "ENTRIES $names"
for m in asan tsan; do (cd $T && EFS_SAN_ONLY="$names" EFS_SAN_LOGDIR=$R/kj-san-$m bash tests/sanitizer_check.sh $m > $R/kj-$m.log 2>&1); echo "SAN $m rc=$?"; grep -E 'PASS|FAIL|NOTRUN' $R/kj-$m.log | tail -25 | cut -c1-160; done
export EFS_STORE_ROOT=/data1/02/k473g-1223-kj TMPDIR=/tmp/efs/mounts/k473g-1223-kj
mountpoint -q /data1/02 && mkdir $EFS_STORE_ROOT && mkdir -p $TMPDIR || { echo STORE_OR_MOUNT_UNUSABLE; exit 1; }
for c in test_k106_halt_fsync_live test_k109_stalled_member_unmount; do (cd $T && timeout 900 python3 tests/$c.py > $R/kj-$c.log 2>&1); echo "CELL $c rc=$?"; tail -4 $R/kj-$c.log | cut -c1-300; done
echo KJ_DONE
