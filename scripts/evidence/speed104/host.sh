#!/bin/bash
# One host's part of the 1.0.4 comparison. Lives in ~/efs/speed104-d253 with speed.py and probe. Deletes nothing.
#   host.sh build ARM REF            (fcstor004) build the tree REF (a send-src.sh ref) into bin-ARM and the probe
#   host.sh member ID T RUN ARM      start member ID over T with arm ARM's efsd and a new store of run RUN
#   host.sh stop T RUN ARM           the transport line's count in that member's log, then stop it
set -u
H=$HOME/efs/speed104-d253; R=/data1/05/speed104-d253
case $(hostname -s) in fcstor007) A=10.1.223.61 ;; fcstor008) A=10.1.223.62 ;; fcstor009) A=10.1.223.63 ;; *) A= ;; esac
case $1 in
build)
  [ -e $R/tree-$2 ] && { echo "$R/tree-$2 exists: take a new arm name"; exit 1; }
  mkdir -p $R/tree-$2 $H/bin-$2 && git -C ~/orcd/scratch/efs/efs-src.git archive $3 | tar -x -C $R/tree-$2 || exit 1
  cd $R/tree-$2 && timeout 900 make -j24 all > $R/build-$2.log 2>&1 || { tail -5 $R/build-$2.log; echo BUILD FAIL; exit 1; }
  cp -r efsd efs-fuse efs-mgmt scripts $H/bin-$2/ && gcc -O2 -pthread -o $H/probe $H/probe.c || exit 1
  echo "BUILD OK $2 $(sha256sum efsd efs-fuse | cut -c1-16 | tr '\n' ' ')" ;;
member)
  id=$2; export EFS_TRANSPORT=$3; [ $3 = rdma ] && export EFS_RDMA_DEV=mlx5_2; S=$R/$4/store
  [ -e $S ] && { echo "$S exists: take a new series name"; exit 1; }
  df -BG --output=size,avail /data1/05 | awk 'NR==2 { if ($2+0 < ($1+0)/5 + 100) exit 1 }' || { echo 'too little free space'; exit 1; }
  mkdir -p $S; cd $H/bin-$5 || exit 1
  if [ $id = 1 ]; then ./scripts/server.sh init $A:18900 $S:20G >/dev/null && ./scripts/server.sh $A:18900 $S:20G
  else ./scripts/server.sh $A:18900 $S:20G 10.1.223.61:18900; fi > $R/$4/start.log 2>&1
  grep -q 'efsd started' $R/$4/start.log && date +%s || { tail -3 $R/$4/start.log; exit 1; } ;;
stop)
  want="transport tcp (EFS_TRANSPORT=tcp)"; [ $2 = rdma ] && want="transport rdma: rdma on mlx5_2 "
  echo "proof $(grep -cF "$want" $R/$3/store/log/efsd.log)"; cd $H/bin-$4 && ./scripts/server.sh stop $R/$3/store 2>&1 | grep -c orderly ;;
*) echo "usage: see the head of $0"; exit 2 ;;
esac
