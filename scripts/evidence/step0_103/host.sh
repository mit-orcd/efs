#!/bin/bash
# One host's part of 1.0.3 step 0. Run from the shared copy ~/efs/k103-c60d (bin/, probe, measure.py).
#   host.sh build              (fcstor004) build 1.0.2 and the probe, copy the binaries to the shared copy
#   host.sh member ID T        start member ID over transport T (1 inits a new store, 2 and 3 join)
#   host.sh mkfs T | leaders | stop T | proof T LOG
#   host.sh mount NAME T [prof] | umount NAME
#   host.sh perf T             (fcstor004) perf record under 32 reading threads; the share on the tick counter's line
#   host.sh count-build        (fcstor004) the K644 timer build, in $H/bin-count; `mount NAME T count` uses it
# SUF=2 gives a run new store and log directories.
set -u
H=$HOME/efs/k103-c60d; R=/data1/02/k103-c60d; SUF=${SUF:-}; M=/tmp/efs/mounts/k103-c60d; REF=src/4cdd730c418f-tree
ADDR1=10.1.223.61:18600
case $(hostname -s) in fcstor007) A=10.1.223.61 ;; fcstor008) A=10.1.223.62 ;; fcstor009) A=10.1.223.63 ;; *) A= ;; esac
tr_env() { export EFS_TRANSPORT=$1; [ $1 = rdma ] && export EFS_RDMA_DEV=mlx5_2; true; }
pid_of() { pgrep -u "$(id -u)" -f "efs-fuse $ADDR1 $M/$1\$"; }
case $1 in
build)
  mkdir -p $R/tree $H/bin && git -C ~/orcd/scratch/efs/efs-src.git archive $REF | tar -x -C $R/tree || exit 1
  cd $R/tree && timeout 900 make -j24 all > $R/build.log 2>&1 || { tail -5 $R/build.log; echo BUILD FAIL; exit 1; }
  cp -r efsd efs-fuse efs-mgmt scripts $H/bin/ && gcc -O2 -pthread -o $H/probe $H/probe.c || exit 1
  sha256sum efsd efs-fuse | cut -c1-16,65-; ./efs-fuse --version | head -2; gcc --version | head -1; echo BUILD OK ;;
count-build)
  mkdir -p $R/tree-count $H/bin-count && git -C ~/orcd/scratch/efs/efs-src.git archive $REF | tar -x -C $R/tree-count || exit 1
  python3 $H/timer.py $R/tree-count && cd $R/tree-count && timeout 900 make -j24 all > $R/build-count.log 2>&1 || { tail -5 $R/build-count.log; echo BUILD FAIL; exit 1; }
  cp efs-fuse $H/bin-count/ && sha256sum efs-fuse | cut -c1-16,65-; echo BUILD OK ;;
member)
  id=$2; tr_env $3; S=$R/$3$SUF/store; mkdir -p $S; cd $H/bin || exit 1
  if [ $id = 1 ]; then ./scripts/server.sh init $A:18600 $S:20G && ./scripts/server.sh $A:18600 $S:20G
  else ./scripts/server.sh $A:18600 $S:20G $ADDR1; fi 2>&1 | tail -3 ;;
mkfs)
  for i in $(seq 1 30); do r=$($H/bin/efs-mgmt raft-mkfs $ADDR1 2>&1); echo "$r" | grep -q 'raft-mkfs rc=0 ' && { echo formatted; exit 0; }; sleep 2; done
  echo "$r" | tail -3; echo MKFS FAIL; exit 1 ;;
leaders)
  for a in 61 62 63; do echo "-- member 10.1.223.$a"; timeout 20 $H/bin/efs-mgmt raft-status 10.1.223.$a:18600 2>&1 | grep -E 'role=' | cut -c1-160; done ;;
stop) cd $H/bin && ./scripts/server.sh stop $R/$2$SUF/store 2>&1 | tail -2 ;;
proof) grep -hE "transport (tcp|rdma)|RDMA transport up" $3 | head -2 | cut -c1-200 ;;
mount)
  tr_env $3; [ "${4:-}" = prof ] && export EFS_RPC_PROF=1
  mkdir -p $M/$2 $R/$3$SUF; log=$R/$3$SUF/$2${4:+-$4}.log; B=$H/bin; [ "${4:-}" = count ] && B=$H/bin-count; [ "${4:-}" = count669 ] && B=$H/bin-669; cd $B || exit 1
  timeout 60 ./efs-fuse $ADDR1 $M/$2 >>$log 2>&1
  for i in $(seq 1 60); do mountpoint -q $M/$2 && { echo "mounted $2 pid $(pid_of $2) log $log"; exit 0; }; sleep 1; done
  tail -5 $log; echo MOUNT FAIL; exit 1 ;;
umount)
  fusermount3 -u $M/$2 || { echo UMOUNT FAIL $2; exit 1; }
  for i in $(seq 1 120); do [ -z "$(pid_of $2)" ] && { echo "unmounted $2"; exit 0; }; sleep 1; done
  echo "client of $2 still running: $(pid_of $2)"; exit 1 ;;
perf)
  D=$R/$2$SUF; out=$D/perf32.data; p=$(pid_of a); echo "cores: $(nproc) logical; $(lscpu | grep -E '^(Core|Socket|Thread)' | tr -s ' ' | tr '\n' ' ')"
  $H/probe read $M/a/d/a 32 9 > $D/perf-probe.txt & sleep 1
  # system-wide with the software clock, then the client's pid alone: recording the pid lost its file twice
  timeout -s INT 40 perf record -a -e task-clock -F 999 -o $out -- sleep 6 2>&1 | tail -1; wait
  cat $D/perf-probe.txt
  python3 $H/tickshare.py $out $p $H/bin/efs-fuse
  ;;
*) echo "usage: see the head of $0"; exit 2 ;;
esac
