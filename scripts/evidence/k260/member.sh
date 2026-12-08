#!/bin/bash
# member.sh start IP [SEED] | wipe       one efsd (same build for both sides) on seven empty /data1/NN
set -e
RUN=k260ab-20261208-gfermi PIDF=/tmp/k260ab.pid BIN=$HOME/k260ab/base/efsd
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
case $1 in
start)
  [ -z "$(ss -ltnH 'sport = :1991')" ] || { echo "port 1991 busy"; exit 1; }
  dirs=(); for d in /data1/[0-9][0-9]; do [ -d $d ] && [ -z "$(ls -A $d)" ] && dirs+=($d); [ ${#dirs[@]} -ge 7 ] && break; done
  [ ${#dirs[@]} -eq 7 ] || { echo "only ${#dirs[@]} empty disks"; exit 1; }
  stores=; for d in "${dirs[@]}"; do mkdir $d/$RUN $d/$RUN/store; stores+=,$d/$RUN/store; done
  if [ -z "$3" ]; then a=($2:1991); else a=(--join $3 --listen $2:1991); fi
  nohup $BIN "${a[@]}" ${stores#,} --quota 35000000000000 --discovery-port 0 > ${dirs[0]}/$RUN/efsd.log 2>&1 < /dev/null &
  echo "$! ${dirs[*]}" > $PIDF; /bin/sleep 1; kill -0 $! ;;
wipe)
  [ -f $PIDF ] || exit 0
  read -r p dirs < $PIDF
  if [ -e /proc/$p ]; then
    case "$(tr "\0" " " < /proc/$p/cmdline)" in */k260ab/base/efsd\ *$RUN*) ;; *) echo "pid $p is not mine"; exit 1;; esac
    kill $p; for i in $(seq 300); do [ -e /proc/$p/exe ] || break; /bin/sleep 0.2; done
    [ -e /proc/$p/exe ] && { echo "pid $p still alive"; exit 1; }
  fi
  for d in $dirs; do ~/bin/edelete --force --delete $d/$RUN >/dev/null || { echo "delete failed $d"; exit 1; }; done
  rm -f $PIDF ;;
esac
