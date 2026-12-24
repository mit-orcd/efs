#!/bin/bash
# 12 mounts x 8 writers, alternating head/base on one RDMA host alone, with each run's metadata calls and waits.
# usage: pair_load.sh HEAD BASE PAIRS   (commits present in ~/orcd/scratch/efs/efs-src.git; run on node9900, node9901 or fstor007, alone)
# PAIR_TRANSPORT=tcp: calls and waits only, not the RDMA open() p99 comparison.
# Each run prints TRANSPORT from the first lines of its members and mounts; TRANSPORT-BAD: one did not say RDMA.
# And RDMA-COUNTER, what the adapter's port received during the run (port_rcv_data counts 4-byte words; the only
# counter that moves for RDMA within one host; port_xmit_data stays 0). RDMA-BAD: under 300,000,000
# (the writers write 100,663,296; PAIR_RCV_FLOOR sets another floor for a trial, refused under GATE_RELEASE), or not
# readable. Then the same length idle: a tenth of the run's bytes or more is somebody else on the port,
# quiet=no and a NOTRUN line. The counter is the whole port's, so the host is held alone.
H=$1 B=$2 N=$3
P=$HOME/orcd/scratch/efs; RUN=${PAIR_RUN:-$(date +%m%d-%H%M%S)} # a run directory is never used twice: the harness refuses it, and old results would be read again
R=$P/pairload; S=/data1/efs/runs/pairload/$RUN; M=/data1/efs/mounts/pairload/$RUN
export EFS_TRANSPORT=${PAIR_TRANSPORT:-rdma} EFS_RDMA_DEV=mlx5_0 EFS_RPC_PROF=1
mountpoint -q /data1 || { echo no /data1; exit 1; }
mkdir -p $R/out/$RUN $S $M && cd $R && : > out/$RUN/results.tsv || exit 1
for t in t-$H t-$B; do
  [ -d $t ] || { mkdir $t && git -C $P/efs-src.git archive ${t#t-} | tar -x -C $t; } || exit 1
done
mkdir -p t-$H/scripts/evidence/k465
for f in wrap_driver.py summ.py build_arm.sh; do sed 's/k465load/pairload/g' t-$H/scripts/evidence/k465/$f > $f; done
# the client prints its RPC-PROF line at most every 2 s, which loses nearly all of a short run: in both trees, print on every call
for t in t-$H t-$B; do
  sed -i 's/now - last < 2000000ull)/now - last < 1ull)/' $t/src/client/inode_rpc.c && grep -q 'now - last < 1ull)' $t/src/client/inode_rpc.c || { echo PROF-PATCH-FAILED; exit 3; }
done
for t in t-$H t-$B; do cp t-$H/scripts/evidence/k465/k387_cap_cell.py $t/tests/; bash build_arm.sh $t || { echo BUILD-FAILED; exit 3; }; done
echo "run=$RUN transport=$EFS_TRANSPORT head=$H base=$B pairs=$N"
rcv() { cat /sys/class/infiniband/$EFS_RDMA_DEV/ports/1/counters/port_rcv_data 2>/dev/null; }
floor_check() { # the floor of this run; a release run takes no other than the default
  floor=${PAIR_RCV_FLOOR:-300000000}
  [ -z "${GATE_RELEASE:-}" ] || [ "$floor" = 300000000 ] || { echo "RDMA-BAD floor: PAIR_RCV_FLOOR=$floor refused in a release run"; return 1; }
}
counter_check() { # run name, rcv before, after, after an idle of the same length, bytes written, results line yes|no, seconds
  if [ -z "$2" ] || [ -z "$3" ] || [ -z "$4" ]; then echo "RDMA-COUNTER $1 unreadable"; echo "RDMA-BAD $1"; return; fi
  local bytes=$(( ($3 - $2) * 4 )) idle=$(( ($4 - $3) * 4 )) quiet=yes
  [ $((idle * 10)) -lt $bytes ] || quiet=no
  echo "RDMA-COUNTER $1 port_rcv_bytes=$bytes seconds=$7 written=$5 idle_bytes=$idle results=$6 quiet=$quiet"
  [ $bytes -ge $floor ] || echo "RDMA-BAD $1"
  [ $quiet = yes ] || echo "NOTRUN $1: idle port_rcv_bytes $idle is a tenth or more of the run's $bytes: not alone on the port"
}
transport_check() { # run name: every member and mount log of the run says RDMA on the device; no log is bad
  local f n=0 ok=0 other=0 want="transport rdma: rdma on $EFS_RDMA_DEV"
  for f in $S/$1/*/*.log; do
    [ -f $f ] || continue   # no log at all: the pattern itself
    n=$((n + 1))
    grep -qE "(efsd|efs-fuse): $want" $f && ok=$((ok + 1))
    other=$((other + $(grep -E '(efsd|efs-fuse): transport ' $f | grep -vc "$want")))
  done
  echo "TRANSPORT $1 logs=$n rdma=$ok other=$other"
  [ $n -gt 0 ] && [ $ok -eq $n ] && [ $other -eq 0 ] || echo "TRANSPORT-BAD $1"
}
floor_check || exit 3
run_one() { # tree label pair
  local name=$2-$3 before after start=$SECONDS done=no dur
  before=$(rcv)
  echo "before $name load=$(cut -d' ' -f1-3 /proc/loadavg) busy=$(ps -eo pcpu=,user=,comm= --sort=-pcpu | awk '$1>50' | head -4 | tr -s ' \n' ' ')"
  mkdir -p $S/$name/tmp $M/$name $R/out/$RUN/$name || return 1
  (cd $R/$1 && EFS_STORE_ROOT=$S/$name EFS_MOUNT_ROOT=$M/$name TMPDIR=$S/$name/tmp K387_MOUNTS=12 K387_WRITERS=8 /usr/bin/python3 $R/wrap_driver.py $2 $3 $R/out/$RUN/$name > $R/out/$RUN/$name/driver.log 2>&1); local rc=$?
  /usr/bin/python3 $R/summ.py $R/out/$RUN/$name $1 $2 $3 $rc >> out/$RUN/results.tsv
  echo "done $name rc=$rc load=$(cut -d' ' -f1 /proc/loadavg)"
  after=$(rcv); dur=$((SECONDS - start)); sleep $dur   # the idle sample, as long as the run
  tail -1 out/$RUN/results.tsv | grep -q readback= && done=yes
  counter_check $name "$before" "$after" "$(rcv)" $((12 * 8 * 1048576)) $done $dur   # K387_MOUNTS x K387_WRITERS x 1 MiB
  transport_check $name
  tail -1 out/$RUN/results.tsv | tr '\t' ' ' | grep -o 'wall_s=.*' | cut -c1-600
  echo "counts $name $(/usr/bin/python3 $R/t-$H/scripts/evidence/k465/rpc_counts.py $S/$name)"
}
for p in $(seq $N); do
  if [ $((p % 2)) -eq 1 ]; then run_one t-$H head $p; run_one t-$B base $p; else run_one t-$B base $p; run_one t-$H head $p; fi
done
echo DONE
