#!/bin/sh
# rdma-stop.sh RUNDIR RUNS: the K109 --sigstop case over RDMA on one host's loopback addresses, one cluster at a time
# (ports 19201 to 19203 and 19299), trees RUNDIR/pre and RUNDIR/head (built by scripts/evidence/k219/build.sh
# RUNDIR "pre head") interleaved. Sets the driver's transport to rdma in both trees; EFS_RDMA_DEV defaults to mlx5_0.
# No namespaces. One line a run and DONE in RUNDIR/out/series.txt: exit status and time of node 1's stop, forced stops,
# members that logged RDMA as their transport, failed upgrades. Logs stay under RUNDIR; delete it afterwards.
R=$1; . $R/env
export EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0}
f=tests/live/k109_stalled_member_unmount.py
for t in pre head; do
  sed -i "s/env\['EFS_TRANSPORT'\] = 'tcp'/env['EFS_TRANSPORT'] = 'rdma'/" $R/$t/$f
  grep -q "env\['EFS_TRANSPORT'\] = 'rdma'" $R/$t/$f || { echo "DONE no transport line in $t" >> $R/out/series.txt; exit 1; }
done
i=0
while [ $i -lt $2 ]; do
  i=$((i + 1))
  for t in pre head; do
    mkdir -p $R/tmp/$t-$i; cd $R/$t || exit 1
    TMPDIR=$R/tmp/$t-$i setpriv --pdeathsig TERM timeout -k 30 240 python3 $f --sigstop --runs 1 --port-base 19200 --keep \
      > $R/out/$t-$i.log 2>&1
    rc=$?
    c=$(echo $R/tmp/$t-$i/efs-k109-*/c)
    echo "$t $i rc=$rc $(grep -o 'node 1 stopped with .*' $R/out/$t-$i.log | grep -o 'exit .*') forced=$(grep -c 'outcome=forced' $c/n1.log) rdma_members=$(grep -l 'transport rdma' $c/n?.log | wc -l) upgrade_failed=$(cat $c/*.log | grep -c 'upgrade.*failed')" >> $R/out/series.txt
  done
done
echo DONE >> $R/out/series.txt
