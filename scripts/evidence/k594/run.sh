#!/bin/bash
# K594 mounted cells on a mount host. Usage: run.sh REF CARD_ADDRESS SLOT   (REF: the ref send-src.sh named)
# Builds a fault tree and the same tree with the held send taken out; removes nothing.
ref=$1 addr=$2 slot=$3
name=k594m-$(git -C ~/orcd/scratch/efs/efs-src.git rev-parse --short=12 "$ref^{tree}")
for k in change without; do
  D=$HOME/orcd/scratch/efs/$name-$k
  mkdir $D && git -C ~/orcd/scratch/efs/efs-src.git archive $ref | tar -x -C $D || exit 1
  [ $k = without ] && sed -i 's/efs_conn_send_msg_held(conns\[i\]/efs_conn_send_msg_parts(conns[i]/' $D/src/client/write.c
  (cd $D && timeout 900 make -j16 EFS_FAULTS=1 all tests/faults/efsd > build.log 2>&1); echo "BUILD $k rc=$? sends-held-calls=$(grep -c efs_conn_send_msg_held $D/src/client/write.c)"
done
run() { # tree transport
  R=$slot/$name-$2-$1; mkdir -p $R/tmp /tmp/efs/mounts || return 1
  (cd $HOME/orcd/scratch/efs/$name-$1 && EFS_TRANSPORT=$2 EFS_RDMA_DEV=mlx5_2 EFS_STORE_ROOT=$R TMPDIR=$R/tmp \
    EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_EVIDENCE_PORTS=21500-21699 timeout 1500 /usr/bin/python3 scripts/evidence/k594/mounted_cell.py $addr > $R/cell.log 2>&1)
  echo "RUN $1 $2 rc=$? log=$R/cell.log"; grep -E '^(CELL|MOUNT|RESULT)' $R/cell.log | cut -c1-260
}
run change rdma
run change tcp
run without rdma
echo DONE
