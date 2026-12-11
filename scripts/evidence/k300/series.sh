#!/bin/bash
# usage: series.sh <cand|devel> <series name> <runs> <rdma|tcp> [extra watch.py args]
N=$1; NAME=$2; RUNS=$3; T=$4; shift 4
R=/data1/02/k300; mkdir -p $R /tmp/efs-k300
export PATH=$HOME/bin:$PATH TMPDIR=/tmp/efs-k300
IP=$(ip -4 -o addr show ens10f0np0 | awk '{print $4}' | cut -d/ -f1)
NET=; [ $T = rdma ] && NET="--rdma-dev mlx5_0 --rdma-ip $IP"
python3 $HOME/build/k300/tools/k300/watch.py --tree $HOME/build/k300/$N/faults --root $R --name $NAME --runs $RUNS $NET "$@" >> $R/$NAME.out 2>&1
