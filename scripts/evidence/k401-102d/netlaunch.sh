#!/bin/bash
# From the Mac, once: netlaunch.sh RUN SLOT MOUNT_HOST M0 M1 M2   (hosts held by the caller; BUILDS = a directory on
# the mount host with base/{efs-fuse,efsd,efs-mgmt,tests}, head/efs-fuse and cells). Starts, each in its own screen:
# one agent and one drive watcher per member host, and netrun.sh on the mount host. Then only look. Nothing is removed;
# every directory of RUN must be new. K594's agent.sh and member.sh are taken unchanged from K594=64cf68c975.
# The same member host may be named more than once (a dry run of the driver).
set -eu
run=$1 slot=$2 mh=$3; shift 3; hosts=("$@")
O=$(git rev-parse --show-toplevel); E=$O/scripts/evidence/k401-102d
orcd=$(git rev-parse --path-format=absolute --git-common-dir)/../.claude/coord-scripts/orcd
K594=64cf68c975
BUILDS=${BUILDS:-/data1/07/k401r}
S='$HOME/efs/k401-net/'$run R=/data1/$slot/$run   # small files only: steps, acks, logs, one efsd
$orcd $mh "test ! -e $S && test ! -e $R && test ! -e /tmp/efs/mounts/$run && \
  mkdir -p $S/base $S/head $S/scripts/evidence/k594 $R/store $R/bin $R/screen /tmp/efs/mounts/$run && chmod 700 $R/screen && \
  ln -s /usr/bin/fusermount3 $R/bin/fusermount3 && cp -r $BUILDS/base/tests $R/ && mkdir $R/base $R/head && mv $R/tests $R/base/ && \
  cp $BUILDS/base/efs-fuse $BUILDS/base/efsd $BUILDS/base/efs-mgmt $R/base/ && cp $BUILDS/head/efs-fuse $R/head/ && \
  cp $BUILDS/base/efsd $S/base/ && cp ${CELLS_BIN:-/data1/07/k401t2/cells} $R/cells && sha256sum $R/base/efs-fuse $R/base/efsd $R/head/efs-fuse"
for f in agent.sh member.sh; do git -C $O show $K594:scripts/evidence/k594/$f | $orcd $mh "cat > $S/scripts/evidence/k594/$f"; done
$orcd $mh "cat > $S/netwatch.sh" < $E/netwatch.sh
$orcd $mh "cat > $R/netrate.py" < $E/netrate.py
$orcd $mh "cat > $R/netrun.sh" < $E/netrun.sh
for a in ${ARMS:-}; do $orcd $mh "mkdir $R/$a && cp $BUILDS/$a/efs-fuse $R/$a/ && sha256sum $R/$a/efs-fuse"; done
[ -z "${ARMS:-}" ] || $orcd $mh "cat > $R/seq8.py" < $E/seq8/seq8.py
ip=(); for h in "${hosts[@]}"; do ip+=($($orcd $h "ip -4 -o addr show ibs1f0 | awk '{split(\$4,a,\"/\"); print a[1]}'")); done
for t in ${TRANSPORTS:-tcp rdma}; do
  base=22400; [ $t = rdma ] && base=22500
  eps="${ip[0]}:$base,${ip[1]}:$((base+1)),${ip[2]}:$((base+2))"; eval eps_$t=$eps
  for i in 0 1 2; do
    h=${hosts[$i]}; C=$S/ctl-$t
    $orcd $h "mkdir -p $C/m$i /data1/$slot/$run-screen && chmod 700 /data1/$slot/$run-screen && export SCREENDIR=/data1/$slot/$run-screen && \
      screen -dmS k401-w-$t-$i bash -c \"bash $S/netwatch.sh $C $i /data1/$slot > $C/m$i/watch.log 2>&1\" && \
      screen -dmS k401-a-$t-$i bash -c \"bash $S/scripts/evidence/k594/agent.sh $C $i ${ip[$i]} $((base+i)) ${ip[0]}:$base /data1 $slot $S mlx5_2 $S/base - - - 4000 > $C/m$i/agent.log 2>&1\""
  done
done
$orcd $mh "export SCREENDIR=$R/screen; screen -dmS k401net bash -c '${NET_ENV:-} bash $R/netrun.sh $R $S $eps_tcp ${eps_rdma:--} > $R/nohup 2>&1'"
echo "launched $run: $mh reads $R/out; members ${hosts[*]}"
