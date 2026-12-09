#!/bin/bash
# member.sh start IP [SEED] | wipe       one efsd with an owned run directory on seven /data1/NN
set -e
RUN=k260st-20261208-gfermi PIDF=/tmp/k260st.pid BIN=$HOME/k260st/${TREE:-src}/efsd # TREE: the build of this run's side
export EFS_TRANSPORT=${TR:-rdma} EFS_RDMA_DEV=mlx5_2
case $1 in
start)
  [ -z "$(ss -ltnH 'sport = :1991')" ] || { echo "port 1991 busy"; exit 1; }
  dirs=(/data1/0[2-8])
  stores=; for d in "${dirs[@]}"; do mkdir $d/$RUN $d/$RUN/store; stores+=,$d/$RUN/store; done
  if [ -z "$3" ]; then a=($2:1991); else a=(--join $3 --listen $2:1991); fi
  nohup $BIN "${a[@]}" ${stores#,} --quota ${QUOTA:-35000000000000} --discovery-port 0 > ${dirs[0]}/$RUN/efsd.log 2>&1 < /dev/null &
  echo "$! ${dirs[*]}" > $PIDF; /bin/sleep 1; kill -0 $!
  # peak pinned/resident of this member, one line per run in ~/k260st/mem-HOST.log (VmPin falls once the client unmounts)
  (trap '' HUP; set +e; p=$! pin=0 hwm=0; while v=$(awk '/^VmPin|^VmHWM/{printf "%s ",$2}' /proc/$p/status 2>/dev/null) && [ "$v" ]; do
     read -r n h <<< "$v"; [ $n -gt $pin ] && pin=$n; [ $h -gt $hwm ] && hwm=$h; /bin/sleep 0.5; done
   echo "$(date -u +%T) ${TREE:-src} peakPinKB=$pin peakHWMKB=$hwm" >> $HOME/k260st/mem-$(hostname -s).log) < /dev/null > /dev/null 2>&1 & ;;
wipe)
  [ -f $PIDF ] || exit 0
  read -r p dirs < $PIDF
  if [ -e /proc/$p ]; then
    case "$(tr "\0" " " < /proc/$p/cmdline)" in */k260st/*/efsd\ *$RUN*) ;; *) echo "pid $p is not mine"; exit 1;; esac
    kill $p; for i in $(seq 300); do [ -e /proc/$p/exe ] || break; /bin/sleep 0.2; done
    [ -e /proc/$p/exe ] && { echo "pid $p still alive"; exit 1; }
  fi
  for d in $dirs; do [ -e $d/$RUN ] || continue; ~/bin/edelete --force --delete $d/$RUN >/dev/null || { echo "delete failed $d"; exit 1; }; done
  rm -f $PIDF ;;
esac
