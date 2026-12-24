# K473 members on fcstor008: three base efsd, two slots each (co-located, correctness only). members.sh start|stop
set -uo pipefail
R=$HOME/orcd/scratch/efs/k473g-1223; T=${T:-$R/01f280437}; D=k473g-1223${TAG:-}
LOGTAG=
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
ip=172.16.223.65; seed=$ip:19761
case $1 in
start)
  i=0
  for pr in "02 03" "04 05" "06 07"; do
    port=$((19761 + i)); stores=""
    for s in $pr; do
      d=/data1/$s/$D
      mountpoint -q /data1/$s && [ ! -e $d ] || { echo "slot $s unmounted or $d exists" >&2; exit 1; }
      mkdir $d $d/store || exit 1; stores=$stores${stores:+,}$d/store
    done
    if [ $i = 0 ]; then $T/efsd --init-cluster $ip:$port $stores --quota 60G --discovery-port 0 > $R/init${TAG:-}.log 2>&1 < /dev/null; echo "INIT rc=$?"; args="$ip:$port"; else args="--join $seed --listen $ip:$port"; fi
    nohup $T/efsd $args $stores --quota 60G --discovery-port 0 > $R/efsd$i${TAG:-}.log 2>&1 < /dev/null &
    echo $! > $R/efsd$i${TAG:-}.pid
    sleep 2; kill -0 $! || { echo "member $i died"; tail -5 $R/efsd$i${TAG:-}.log; exit 1; }
    i=$((i+1))
  done
  $T/efs-mgmt raft-mkfs $seed; echo "MKFS rc=$?"
  ;;
stop)
  for i in 0 1 2; do
    p=$(cat $R/efsd$i${TAG:-}.pid 2>/dev/null) || continue
    grep -q k473g /proc/$p/cmdline 2>/dev/null && kill $p
    for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
    ! kill -0 $p 2>/dev/null || { echo "member $i pid $p still running"; exit 1; }
  done
  # stores are kept: a hung or failed cluster is evidence (lead, Dec 23). Remove them only by "clean".
  echo STOPPED
  ;;
clean)
  for s in 02 03 04 05 06 07; do [ ! -d /data1/$s/$D ] || ~/bin/edelete --force --delete /data1/$s/$D > /dev/null; done
  echo CLEANED
  ;;
esac
