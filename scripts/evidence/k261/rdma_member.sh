#!/bin/bash
# SIDE=probe|base|head|phead rdma_member.sh start IP [SEED_IP] | stop      one efsd of the probe build on seven empty /data1/NN (fcstor003-005)
# Port 21991 (never 1981, 1991 or 17000-17999). Stores /data1/NN/$RUN/store. stop kills only the pid it wrote and
# removes only $d/$RUN of the roots it took, with edelete.
set -e
RUN=k261split-20261209 PORT=21991 BIN=$HOME/k261-split-20261209/${SIDE:-probe} PIDF=/tmp/k261split.pid
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
case $1 in
start)
  [ -z "$(ss -ltnH "sport = :$PORT")" ] || { echo "port $PORT busy"; exit 1; }
  dirs=(); for d in /data1/[0-9][0-9]; do [ -d $d ] && [ -w $d ] && [ -z "$(ls -A $d)" ] && dirs+=($d); [ ${#dirs[@]} -ge 7 ] && break; done
  [ ${#dirs[@]} -eq 7 ] || { echo "only ${#dirs[@]} empty writable disks"; exit 1; }
  stores=; for d in "${dirs[@]}"; do mkdir $d/$RUN $d/$RUN/store; stores+=,$d/$RUN/store; done
  if [ -z "$3" ]; then a=($2:$PORT); else a=(--join $3:$PORT --listen $2:$PORT); fi
  nohup $BIN/efsd "${a[@]}" ${stores#,} --quota 35000000000000 --discovery-port 0 > ${dirs[0]}/$RUN/efsd.log 2>&1 < /dev/null &
  echo "$! ${dirs[*]}" > $PIDF; /bin/sleep 1; kill -0 $!; echo "started pid=$! roots=${dirs[*]}" ;;
log) read -r p dirs < $PIDF; d=${dirs%% *}; cat $d/$RUN/efsd.log ;;
stop)
  [ -f $PIDF ] || exit 0
  read -r p dirs < $PIDF
  if [ -e /proc/$p ]; then
    case "$(readlink -f /proc/$p/exe)" in "$(readlink -f $HOME/k261-split-20261209)"/*/efsd) ;; *) echo "pid $p is not mine"; exit 1;; esac
    kill $p; for i in $(seq 300); do [ -e /proc/$p/exe ] || break; /bin/sleep 0.2; done
    [ -e /proc/$p/exe ] && { echo "pid $p still alive"; exit 1; }
  fi
  for d in $dirs; do ~/bin/edelete --force --delete $d/$RUN >/dev/null || { echo "delete failed $d"; exit 1; }; done
  rm -f $PIDF; echo stopped ;;
esac
