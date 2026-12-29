# On the mount host, in a screen: netrun.sh RUNDIR SHARED EPS_TCP EPS_RDMA
R=$1 S=$2
say() { echo "$*" >> $R/out; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/$(basename $R) PATH=$R/bin:$PATH
F=$HOME/efs/libfuse/3.18.3; export LD_LIBRARY_PATH=$F/lib:$F/lib64
for t in ${TRANSPORTS:-tcp rdma}; do
  eps=$3; [ $t = rdma ] && eps=$4
  say "start $t $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
  timeout 3000 /usr/bin/python3 $R/${DRIVER:-netrate.py} $R $S/ctl-$t $t $eps > $R/rate-$t.out 2>&1 < /dev/null
  say "$t rc=$? load $(cut -d' ' -f1-3 /proc/loadavg) mounts left $(grep -c /tmp/efs/mounts/$(basename $R) /proc/mounts)"
  touch $S/ctl-$t/quit
  grep -q DONE-ok $R/rate-$t.out || break
done
for t in ${TRANSPORTS:-tcp rdma}; do  # a transport that did not run: end its agents and watchers too
  touch $S/ctl-$t/quit
  for i in 0 1 2; do [ -e $S/ctl-$t/m$i/step-0001 ] || echo end > $S/ctl-$t/m$i/step-0001; done
done
say DONE
