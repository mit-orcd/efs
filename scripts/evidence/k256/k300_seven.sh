#!/bin/bash
# K256/K300 on one host (run in screen): seven mounts each running the POSIX suite, both metadata leaders forced onto
# one member (1, 2, 3, 1, 2, 3), six runs per build, builds alternating. k300_seven.sh [RDMA ip of mlx5_0; TCP without]
# Trees ~/build/k256/{fix,devel}; stores under /data1/efs/runs/k256-k300, mounts under /data1/efs/mounts/k256-*.
B=$HOME/build/k256; NET=${1:+--rdma-dev mlx5_0 --rdma-ip $1}
L=${K256_LOGS:-$B/run}; mkdir -p $L
for r in 1 2 3 4 5 6; do
  m=$(( (r - 1) % 3 + 1 ))
  for b in fix devel; do
    S=/data1/efs/runs/k256-k300; mkdir -p $S; W=$(mktemp -d /data1/efs/mounts/k256-XXXX)
    (cd $B/$b && K300_PLACE=$m,$m EFS_STORE_ROOT=$S timeout 900 python3 scripts/evidence/k300/placed_seven_clients.py \
       --work $W $NET > $L/k300-$b-$r.log 2>&1)
    echo "$b run $r leaders=$m,$m rc=$? load=$(cut -d' ' -f1 /proc/loadavg)"
    grep '^VERDICT' $L/k300-$b-$r.log | cut -c1-200
    for t in dir_many_files names_crazy_dirs; do
      echo "  $t: $(grep -hw $t $W/results/m*.tsv | tr '\t' ' ' | tr '\n' ';' | cut -c1-600)"
    done
    echo "  waits $(python3 $B/fix/scripts/evidence/k256/apply_wait.py $W/k21)"
    if grep -q '^VERDICT .* FAIL' $L/k300-$b-$r.log; then echo "  kept $W $S"; else
      $HOME/bin/edelete --force --delete $S > /dev/null; $HOME/bin/edelete --force --delete $W > /dev/null; fi
  done
done
echo K300-DONE
