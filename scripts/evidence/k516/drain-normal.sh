# run.sh on the mount host: 12 writing mounts, a probe mount and status while they write, then status until
# $R/stop-run. Mounts and members stay up after the writes.
set -u
R=$HOME/orcd/scratch/efs/090704361582-k516; T=$R/tree
export EFS_RDMA_DEV=mlx5_0 EFS_TRANSPORT=rdma
seed=$(cat $R/seed-e); M=/data1/efs/mounts/k516e; O=/data1/efs/runs/k516e; [ ! -e $O ] || exit 1; mountpoint -q /data1 && mkdir -p $O $M || exit 1
now() { date -u +%H:%M:%S.%3N; }
status() { local t0=$(date +%s%3N); s=$(timeout 40 $T/efs-mgmt status $seed 2>&1); rc=$?; echo "$(now) status rc=$rc ms=$(($(date +%s%3N) - t0)) $(echo "$s" | grep -E "^ *(Degraded chunks|Protection)" | tr '\n' ' ')"; [ -n "${1:-}" ] && echo "$s" >>$O/status-full.txt; }
mnt() { mkdir -p $M/m$1; $T/efs-fuse $seed $M/m$1 -f >$O/fuse-$1.log 2>&1 </dev/null & for _ in $(seq 600); do mountpoint -q $M/m$1 && return 0; sleep 0.1; done; return 1; }
for _ in $(seq 120); do $T/efs-mgmt raft-mkfs $seed >>$O/mkfs.log 2>&1 && break; sleep 0.5; done
for i in $(seq 12); do mnt $i || exit 1; done
head -c $((8 << 20)) /dev/urandom >$O/src
echo "$(now) write start" >>$O/events
jobs=(); for i in $(seq 12); do for w in $(seq 8); do dd if=$O/src of=$M/m$i/f$i-$w bs=1M conv=fsync status=none 2>>$O/dd.err & jobs+=($!); done; done
( n=0; while [ ! -e $O/written ]; do
    n=$((n + 1)); t0=$(date +%s%3N); mnt 13; rc=$?; t1=$(date +%s%3N)
    timeout 90 dd if=/dev/zero of=$M/m13/probe$n bs=64k count=1 conv=fsync status=none 2>>$O/dd.err; wrc=$?; t2=$(date +%s%3N)
    echo "$(now) probe $n mount rc=$rc ms=$((t1 - t0)) write+fsync rc=$wrc ms=$((t2 - t1))" >>$O/events
    cp $O/fuse-13.log $O/probe-$n.log; fusermount3 -u $M/m13; while mountpoint -q $M/m13; do sleep 0.2; done
    status >>$O/events; sleep 2
  done ) & probe=$!
bad=0; for p in "${jobs[@]}"; do wait $p || bad=$((bad + 1)); done
echo "$(now) write done failed=$bad" >>$O/events; touch $O/written; wait $probe
echo normal >$R/normal-e; echo "$(now) drive normal" >>$O/events
status full >>$O/events
while [ ! -e $R/stop-run ]; do sleep 5; status >>$O/events; done
status full >>$O/events
for i in $(seq 12); do fusermount3 -u $M/m$i; done
echo "$(now) unmounted" >>$O/events
