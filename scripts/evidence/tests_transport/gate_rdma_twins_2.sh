#!/bin/bash
# usage: gate_rdma_twins_2.sh RUN /data1/NN COMMIT12, after gate_rdma_twins.sh with the same RUN and build: the TCP twins at 6 and 9 members (--skip replaces the matrix's skip list), then d5-expiry on 3 members three times.
R=${1:?run}; V=${2:?store volume}; C=${3:?commit}
S=/tmp/efs/runs/$R/src; D=$V/$R; O=/tmp/efs/logs/$R; cd $S || exit 1
exec > $O/run2.log 2>&1
export TMPDIR=$D/tmp EFS_STORE_ROOT=$D EFS_MOUNT_ROOT=/tmp/efs/mounts/$R
one() { tag=$1; n=$2; gates=$3
  timeout -k 60 3600 python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-$n --candidate $C \
      --work $D/$tag/w --out $D/$tag/o --rdma-dev mlx5_2 --port-base 24140 --private-port-base 24300 --gates $gates --skip soak \
      </dev/null > $O/qualify-$tag.out 2>&1
  echo "QUALIFY $tag rc=$?"; }
for n in 6 9; do one t$n $n identity,topology,k13-tickets,d5-expiry; done
for i in 1 2 3; do one r$i 3 identity,topology,d5-expiry; done
echo DONE
