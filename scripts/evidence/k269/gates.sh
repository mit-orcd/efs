#!/bin/bash
# gates.sh NAME plain[64]  on the client of scripts/evidence/k260/stages (all.sh RUNNER=gates.sh), fresh format: the K269 rows.
# Needs ~/k260st/{statrate,workload.py} beside it. Every row is one line "row NAME rc=0 secs=S" or "row NAME rc=0 rate=R".
name=$1 mode=$2
W=/tmp/k260st MNT=/tmp/k260st/mnt SRC=/tmp/k260st/src.dat OUT=/tmp/k260st/$name SEED=${SEED:?}
B=$HOME/k260st/src${mode#plain}/efs-fuse
export TMPDIR=$W EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
bad=0
mnt() { $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null && mountpoint -q $MNT || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }; }
umnt() { p=$(pgrep -f "^$B $SEED $MNT\$"); echo "  client peak: $(grep -E "^Vm(HWM|Pin)" /proc/$p/status | tr -s " \t" " " | tr "\n" " ")"
  fusermount3 -u $MNT || exit 1; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; exit 1; }
t() { local n=$1; shift; local a=$(date +%s.%N); timeout -k 10 900 bash -c "$*" > $OUT/$n.log 2>&1; local rc=$?
  echo "row $n rc=$rc secs=$(echo "$(date +%s.%N) - $a" | bc)"; [ $rc = 0 ] || { bad=1; tail -3 $OUT/$n.log; }; }
rate() { local n=$1; shift; timeout -k 10 120 "$@" > $OUT/$n.log 2>&1; local rc=$?; echo "row $n rc=$rc rate=$(sed -n 's/stat_per_s=//p' $OUT/$n.log)"; [ $rc = 0 ] || { bad=1; tail -3 $OUT/$n.log; }; }
S=$HOME/k260st/statrate
cat $SRC >/dev/null
echo "name=$name mode=$mode transport=$EFS_TRANSPORT utc=$(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
mnt; t write10g "dd if=$SRC of=$MNT/a bs=1M count=10240 conv=fsync status=none"
t stream "python3 $HOME/k260st/workload.py $MNT/stream $OUT/trace"; rm -f $OUT/trace; grep -h '^{' $OUT/stream.log | cut -c1-400
t files32 "for i in \$(seq 0 31); do dd if=$SRC of=$MNT/m\$i bs=1M skip=\$((i*64)) count=64 conv=fsync status=none; done"; umnt
mnt; t read10g "dd if=$MNT/a of=/dev/null bs=1M status=none"; umnt
mnt; files=$(for i in $(seq 0 31); do echo $MNT/m$i; done)
rate stat1 $S 1 20 same $MNT/a
rate stat32diff $S 32 20 diff $files
rate stat32same $S 32 20 same $MNT/m0
rate stat32diff2 $S 32 20 diff $files; umnt
mnt; cmp <(dd if=$SRC bs=1M count=10240 status=none) $MNT/a || { echo "a DIFFERs"; bad=1; }
for i in 0 13 31; do cmp <(dd if=$SRC bs=1M skip=$((i*64)) count=64 status=none) $MNT/m$i || { echo "m$i DIFFER"; bad=1; }; done; umnt
mnt; t rand4k "fio --name=r --end_fsync=1 --randrepeat=1 --ioengine=psync --filename=$MNT/a --rw=randwrite --bs=4k --filesize=1g --io_size=64m"; umnt
echo "client log: other_error_lines=$(grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vcE 'session revoked at unmount|dcache-pressure')"
exit $bad
