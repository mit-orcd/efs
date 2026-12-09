#!/bin/bash
# rows.sh NAME plain[64]   on the client, fresh format: the not-slower rows, each a wall-clock time. TR=tcp: write and read only.
name=$1 mode=$2
W=/tmp/k260st MNT=/tmp/k260st/mnt SRC=/tmp/k260st/src.dat OUT=/tmp/k260st/$name SEED=${SEED:?}
B=$HOME/k260st/src${mode#plain}/efs-fuse
export TMPDIR=$W EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
bad=0
mnt() { $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null && mountpoint -q $MNT || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }; }
umnt() { p=$(pgrep -f "^$B $SEED $MNT\$"); echo "  client peak: $(grep -E "^Vm(HWM|Pin)" /proc/$p/status | tr -s " \t" " " | tr "\n" " ")"
  fusermount3 -u $MNT || exit 1; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; exit 1; }
t() { local n=$1; shift; local a=$(date +%s.%N); timeout -k 10 600 bash -c "$*" > $OUT/$n.log 2>&1; local rc=$?
  echo "row $n rc=$rc secs=$(echo "$(date +%s.%N) - $a" | bc)"; [ $rc = 0 ] || { bad=1; tail -3 $OUT/$n.log; }; }
peak() { m=0; while :; do n=$(ss -tnH state established "( dport = :1991 )" | wc -l); [ $n -gt $m ] && m=$n && echo $m > $OUT/conns; /bin/sleep 0.2; done; }
cat $SRC >/dev/null
echo "name=$name mode=$mode transport=$EFS_TRANSPORT utc=$(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
mnt; t write10g "dd if=$SRC of=$MNT/a bs=1M count=10240 conv=fsync status=none"; umnt
if [ "${ONLY:-}" = rand4k ]; then # the one row that differed: three passes of it on one fresh mount
  mnt; for i in $(seq ${PASSES:-3}); do t rand4k-$i "fio --name=r --end_fsync=1 --randrepeat=1 --ioengine=psync --filename=$MNT/a --rw=randwrite --bs=4k --filesize=1g --io_size=64m --output-format=terse"
    awk -F';' '/^3;/{print "  fio write runtime_ms=" $50}' $OUT/rand4k-$i.log; done; umnt; exit $bad
fi
mnt; t read10g "dd if=$MNT/a of=/dev/null bs=1M status=none"; umnt
if [ "${ONLY:-}" = tail ]; then # the series' last mount: 4 KiB sequential, 4 KiB random, 1 MiB random, in that order
  F="fio --name=r --end_fsync=1 --randrepeat=1 --ioengine=psync"
  mnt; t seq4k "$F --filename=$MNT/s --rw=write --bs=4k --size=512m"
  t rand4k "$F --filename=$MNT/a --rw=randwrite --bs=4k --filesize=1g --io_size=64m"
  t rand1m "$F --filename=$MNT/a --rw=randwrite --bs=1m --filesize=10g --io_size=4g"; umnt; exit $bad
fi
if [ "$EFS_TRANSPORT" = rdma ]; then
  mnt
  a=$(date +%s.%N)
  t mixed-read "dd if=$MNT/a of=/dev/null bs=1M status=none" > $OUT/mr.out & r=$!
  t mixed-write "dd if=$SRC of=$MNT/b bs=1M count=10240 conv=fsync status=none"; wait $r; cat $OUT/mr.out; grep -q "rc=0" $OUT/mr.out || bad=1
  umnt
  mnt; peak & pk=$!
  t eight "for i in 0 1 2 3 4 5 6 7; do dd if=$SRC of=$MNT/e\$i bs=1M skip=\$((i*1280)) count=1280 conv=fsync status=none & p[i]=\$!; done; rc=0; for x in \${p[@]}; do wait \$x || rc=1; done; exit \$rc"
  kill $pk; wait $pk 2>/dev/null; echo "  eight writers peak connections: $(cat $OUT/conns) to all members (cap 256 per member)"
  umnt
  mnt
  for i in 0 3 7; do cmp <(dd if=$SRC bs=1M skip=$((i*1280)) count=1280 status=none) $MNT/e$i || { echo "e$i DIFFER"; bad=1; }; done
  F="fio --name=r --end_fsync=1 --randrepeat=1 --ioengine=psync"
  t seq4k "$F --filename=$MNT/s --rw=write --bs=4k --size=512m"
  t rand4k "$F --filename=$MNT/a --rw=randwrite --bs=4k --filesize=1g --io_size=64m"
  t rand1m "$F --filename=$MNT/a --rw=randwrite --bs=1m --filesize=10g --io_size=4g"
  umnt
fi
echo "client log: pressure=$(grep -c dcache-pressure $OUT/fuse.log) other_error_lines=$(grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vcE 'dcache-pressure|session revoked at unmount')"
exit $bad
