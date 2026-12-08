#!/bin/bash
# member.sh start SIDE IP [SEED] | swap SIDE IP | stop      (SIDE = base|head)
set -e
RUN=k261-ab-20261207-gfermi BIN=$HOME/k261-ab-20261207 PIDF=/tmp/k261-ab.pid
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
stop_own() {
  read -r p rest < $PIDF
  case "$(readlink -f /proc/$p/exe)" in "$(readlink -f $BIN)"/*/efsd) ;; *) echo "pid $p is not mine"; exit 1;; esac
  kill $p; for i in $(seq 300); do [ -e /proc/$p/exe ] || return 0; /bin/sleep 0.2; done; echo "pid $p still alive"; exit 1
}
launch() { # side, dirs, efsd args...
  side=$1 dirs=$2; shift 2
  stores=; for d in $dirs; do stores+=,$d/$RUN/store; done
  log=${dirs%% *}/$RUN/efsd.log
  nohup $BIN/$side/efsd "$@" ${stores#,} --quota 35000000000000 --discovery-port 0 >> $log 2>&1 < /dev/null &
  echo "$! $dirs" > $PIDF; /bin/sleep 1; kill -0 $!; echo "$side pid=$! roots=$dirs"
}
case $1 in
start)
  [ -z "$(ss -ltnH 'sport = :1991')" ] || { echo "port 1991 busy"; exit 1; }
  dirs=(); for d in /data1/[0-9][0-9]; do [ -z "$(ls -A $d)" ] && dirs+=($d); [ ${#dirs[@]} -ge 7 ] && break; done
  [ ${#dirs[@]} -eq 7 ] || { echo "only ${#dirs[@]} empty disks"; exit 1; }
  for d in "${dirs[@]}"; do mkdir $d/$RUN $d/$RUN/store; done
  if [ -z "$4" ]; then launch $2 "${dirs[*]}" $3:1991; else launch $2 "${dirs[*]}" --join $4 --listen $3:1991; fi ;;
swap) read -r p rest < $PIDF; stop_own; /bin/sleep 3; launch $2 "$rest" $3:1991 ;;
stop) stop_own ;;
esac
