# Fault gates through scripts/qualify.py, one owned loopback-3 cluster per gate. usage: posix.sh REF SHA12 RUN TRANSPORTS GATES
REF=$1; SHA=$2; RUN=$3; TRANSPORTS=$4; GATES=$5
D=$HOME/orcd/scratch/efs/$RUN; W=/data1/14/$RUN
export EFS_STORE_ROOT=$W/store
mkdir "$D" "$D/src" "$D/out" "$W" "$W/store" || { echo "RESULT run directory exists or not writable"; exit 1; }
git -C $HOME/orcd/scratch/efs/efs-src.git archive $REF Makefile include src tests scripts deps | tar -x -C $D/src || exit 1
cd $D/src
export EFS_GIT_ID=$SHA EFS_GIT_DESCRIBE=$SHA EFS_GIT_BRANCH=member-fault-102
{ timeout 900 make libfuse && timeout 900 make -j8; } > $D/build.log 2>&1
rc=$?; echo "RESULT build rc=$rc"; [ $rc = 0 ] || exit 1
i=0
for t in $TRANSPORTS; do
  r=""; [ $t = rdma ] && r="--rdma-dev mlx5_2 --rdma-ip 172.16.223.57"
  for g in $GATES; do
    i=$((i+1)); n=$t-$g; k=r$i
    echo "DIR $k $n"
    timeout 7500 python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 \
      --gates identity,$g --candidate $SHA --port-base 23800 --private-port-base 23900 $r \
      --work $W/$k --out $D/out/$k --keep-work > $D/$n.log 2>&1
    echo "RESULT $n rc=$? $(date +%H:%M:%S)"
  done
done
echo "RESULT done"
