#!/bin/bash
# reads.sh NAME plain[64]   on the client, fresh format: write 10 GiB (a) and eight 1280 MiB files, then each read row on its own fresh mount.
name=$1 mode=$2
W=/tmp/k260st MNT=/tmp/k260st/mnt SRC=/tmp/k260st/src.dat OUT=/tmp/k260st/$name SEED=${SEED:?}
B=$HOME/k260st/src${mode#plain}/efs-fuse
export TMPDIR=$W EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
mkdir -p $MNT; mkdir -m 700 $OUT || exit 1
bad=0
mnt() { $B $SEED $MNT >>$OUT/fuse.log 2>&1 </dev/null && mountpoint -q $MNT || { echo MOUNT FAIL; tail -5 $OUT/fuse.log; exit 1; }; }
# client peak, and the largest resident part of any 8 MiB thread stack (what the readers' jobs[] arrays sit on)
umnt() { p=$(pgrep -f "^$B $SEED $MNT\$"); echo "  client peak: $(grep -E "^Vm(HWM|Pin)" /proc/$p/status | tr -s " \t" " " | tr "\n" " ")ulimit_stack_kb=$(ulimit -s) stack_rss_kb_max=$(awk '/^[0-9a-f]+-[0-9a-f]+ /{s=0} /^Size:/{s=$2} /^Rss:/{if(s>=8188&&s<=8196&&$2>m)m=$2} END{print m+0}' /proc/$p/smaps)"
  fusermount3 -u $MNT || exit 1; for i in $(seq 600); do kill -0 $p 2>/dev/null || return 0; /bin/sleep 0.1; done; echo "fuse $p still alive"; exit 1; }
t() { local n=$1; shift; local a=$(date +%s.%N); timeout -k 10 600 bash -c "$*" > $OUT/$n.log 2>&1; local rc=$?
  echo "row $n rc=$rc secs=$(echo "$(date +%s.%N) - $a" | bc)"; [ $rc = 0 ] || { bad=1; tail -3 $OUT/$n.log; }; }
cat $SRC >/dev/null
echo "name=$name mode=$mode transport=$EFS_TRANSPORT utc=$(date -u +%T) load=$(cut -d' ' -f1-3 /proc/loadavg)"
mnt; t setup "dd if=$SRC of=$MNT/a bs=1M count=10240 conv=fsync status=none; for i in 0 1 2 3 4 5 6 7; do dd if=$SRC of=$MNT/e\$i bs=1M skip=\$((i*1280)) count=1280 conv=fsync status=none; done"; umnt
mnt; t read10g "dd if=$MNT/a of=/dev/null bs=1M status=none"; umnt
mnt; t same32 "for i in \$(seq 0 31); do dd if=$MNT/a of=/dev/null bs=1M skip=\$((i*320)) count=320 status=none & p[i]=\$!; done; rc=0; for x in \${p[@]}; do wait \$x || rc=1; done; exit \$rc"; umnt
mnt; t files8 "for i in 0 1 2 3 4 5 6 7; do dd if=$MNT/e\$i of=/dev/null bs=1M status=none & p[i]=\$!; done; rc=0; for x in \${p[@]}; do wait \$x || rc=1; done; exit \$rc"; umnt
mnt; t rand4kr "fio --name=r --randrepeat=1 --ioengine=psync --filename=$MNT/a --rw=randread --bs=4k --filesize=1g --io_size=64m"; umnt
mnt; for i in 0 3 7; do cmp <(dd if=$SRC bs=1M skip=$((i*1280)) count=1280 status=none) $MNT/e$i || { echo "e$i DIFFER"; bad=1; }; done
cmp <(dd if=$SRC bs=1M count=10240 status=none) $MNT/a || { echo "a DIFFERs"; bad=1; }; umnt
echo "client log: other_error_lines=$(grep -iE 'error|fail|refus|EIO' $OUT/fuse.log | grep -vcE 'session revoked at unmount')"
exit $bad
