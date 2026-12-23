# run-a.sh ARM TAG on the mount host: 12 mounts (tree ARM-c) write 8 files of 8 MiB each with fsync; then status
# until no chunk is degraded (300 s at most).
set -u
R=$HOME/orcd/scratch/efs/9f247620a-k516a; arm=$1; tag=$2; T=$R/$arm-c
export EFS_RDMA_DEV=mlx5_0 EFS_TRANSPORT=rdma K516_SENDS=1
seed=$(cat $R/seed); M=/data1/efs/mounts/$tag; O=/data1/efs/runs/$tag; [ ! -e $O ] || exit 1
mountpoint -q /data1 && mkdir -p $O $M || exit 1
now() { date -u +%H:%M:%S.%3N; }
status() { echo "$(now) $(timeout 40 $T/efs-mgmt status $seed 2>&1 | grep -E '^ *Degraded chunks' | cut -c1-120)"; }
for _ in $(seq 120); do $T/efs-mgmt raft-mkfs $seed >>$O/mkfs.log 2>&1 && break; sleep 0.5; done
for i in $(seq 12); do mkdir -p $M/m$i; $T/efs-fuse $seed $M/m$i -f >$O/fuse-$i.log 2>&1 </dev/null &
    for _ in $(seq 600); do mountpoint -q $M/m$i && break; sleep 0.1; done; mountpoint -q $M/m$i || exit 1; done
head -c $((8 << 20)) /dev/urandom >$O/src
echo "$(now) write start" >>$O/events
jobs=(); for i in $(seq 12); do for w in $(seq 8); do dd if=$O/src of=$M/m$i/f$i-$w bs=1M conv=fsync status=none 2>>$O/dd.err & jobs+=($!); done; done
bad=0; for p in "${jobs[@]}"; do wait $p || bad=$((bad + 1)); done
echo "$(now) write done failed=$bad" >>$O/events
for _ in $(seq 220); do s=$(status); echo "$s" >>$O/events; case "$s" in *"Degraded chunks: 0 "*) break;; esac; sleep 3; done
cmpbad=0; for i in $(seq 12); do for w in $(seq 8); do cmp -s $O/src $M/m$(( i % 12 + 1 ))/f$i-$w || cmpbad=$((cmpbad + 1)); done; done
echo "$(now) read back from another mount: differ=$cmpbad" >>$O/events
for i in $(seq 12); do fusermount3 -u $M/m$i; done
echo "$(now) unmounted" >>$O/events
