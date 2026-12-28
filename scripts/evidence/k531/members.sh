# Three efsd on one host, two numbered slots each (correctness only). IP=addr PORT=base TAG=-run T=built-tree
# K531_TREE=log-tree members.sh start|stop. Stores: /data1/NN/k531<TAG> in slots 02-07.
# start ends with an error, its own members stopped, unless every member logs that it listens; it prints MEMBERS_UP only then.
# The caller starts no client without that line.
set -uo pipefail
R=${K531_TREE:?}; D=k531${TAG:?}
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
P=$R/members${TAG}.pids
own() { grep -qa "$D/store" /proc/$1/cmdline 2>/dev/null; }
stop() {
  [ -f $P ] || return 0
  for p in $(cat $P); do own $p && kill $p; done
  for p in $(cat $P); do for _ in $(seq 300); do own $p || break; sleep 0.1; done; ! own $p || { echo "member pid $p still running"; return 1; }; done
}
case $1 in
start)
  ip=${IP:?} base=${PORT:?} T=${T:?}
  for p in $base $((base+1)) $((base+2)); do
    { [ $p -lt 17000 ] || [ $p -gt 17999 ]; } && [ $p != 27432 ] && [ $p != 27433 ] && [ $p != 19641 ] && [ $p != 1981 ] && [ $p != 29641 ] || { echo "port $p is reserved or the shared default"; exit 1; }
    ! ss -ltn | grep -q ":$p " || { echo "port $p is taken"; exit 1; }
  done
  : > $P; i=0
  for pr in "02 03" "04 05" "06 07"; do
    port=$((base + i)); stores=""
    for s in $pr; do
      d=/data1/$s/$D
      mountpoint -q /data1/$s && [ ! -e $d ] || { echo "slot $s unmounted or $d exists"; stop; exit 1; }
      mkdir $d $d/store || { stop; exit 1; }; stores=$stores${stores:+,}$d/store
    done
    log=$R/efsd$i${TAG}.log
    if [ $i = 0 ]; then $T/efsd --init-cluster $ip:$port $stores --quota 60G --discovery-port 0 > $R/init${TAG}.log 2>&1 < /dev/null || { echo "init failed"; exit 1; }; args="$ip:$port"
    else args="--join $ip:$base --listen $ip:$port"; fi
    nohup $T/efsd $args $stores --quota 60G --discovery-port 0 > $log 2>&1 < /dev/null &
    pid=$!; echo $pid >> $P
    i=$((i+1))
  done
  # All three first: a cluster forms only with all of them, and a joiner logs that it listens after that.
  i=0
  for pid in $(cat $P); do
    log=$R/efsd$i${TAG}.log
    for _ in $(seq 600); do grep -q "listening on $ip:$((base + i))" $log && break; kill -0 $pid 2>/dev/null || break; sleep 0.1; done
    grep -q "listening on $ip:$((base + i))" $log && kill -0 $pid 2>/dev/null || { echo "member $i did not start"; tail -5 $log; stop; exit 1; }
    i=$((i+1))
  done
  for t in 1 2 3; do $T/efs-mgmt raft-mkfs $ip:$base && break; [ $t = 3 ] && { echo "mkfs failed"; stop; exit 1; }; sleep 12; done
  for p in $(cat $P); do kill -0 $p 2>/dev/null || { echo "member pid $p is gone"; stop; exit 1; }; done
  echo "MEMBERS_UP $ip:$base"
  ;;
stop) stop && echo STOPPED ;;   # stores are kept
esac
