#!/bin/bash
# k106-fcstor013-forced.sh <dir> <tag>: the forced runs of the reproduction on <dir>/tree: open after abort (6 rounds,
# TCP and RDMA), write_fsync D5 with all calls started together (5 runs each) and alone (5), then alone with the second
# fsync() 40, 45, 50 s (2 each) and 60 s (3) after the stop (one constant of the tree's harness, restored).
D=$1 TAG=$2
export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib
export EFS_RDMA_DEV=mlx5_0 EFS_HALT_RM="$HOME/bin/edelete --force --delete" EFS_EVIDENCE_PORTS=20000-20099
H=scripts/evidence/halted-member; O=$D/$TAG; mkdir -p $O; cd $D/tree; date -u; uptime
sh $H/run_open_after_abort.sh $D/tree $O/open 6 20000-20099
sh $H/run_halted.sh $D/tree $O/d5full 5 "tcp:6:D5 rdma:6:D5"
EFS_HALT_TAG=d5 sh $H/run_halted.sh $D/tree $O/d5 5 "tcp:6:D5 rdma:6:D5" write_fsync
cp $H/halted_calls.py $D/halted_calls.py.orig
for s in 40 45 50 60; do
  n=2; [ $s = 60 ] && n=3
  sed "s/^MB, CAP, SECOND = 1 << 20, 120.0, 20.0\$/MB, CAP, SECOND = 1 << 20, 120.0, $s.0/" $D/halted_calls.py.orig > $H/halted_calls.py
  echo "SECOND=$s patched=$(grep -c "^MB, CAP, SECOND = 1 << 20, 120.0, $s.0\$" $H/halted_calls.py)"
  EFS_HALT_TAG=late$s sh $H/run_halted.sh $D/tree $O/late$s $n "tcp:6:D5 rdma:6:D5" write_fsync
done
cp $D/halted_calls.py.orig $H/halted_calls.py; sha256sum $H/halted_calls.py $D/halted_calls.py.orig
echo "dial-silent lines per run directory:"; grep -rc --include='*.log' node-dial-silent $O | awk -F: '$2>0' | wc -l
date -u; uptime; echo "FORCED-DONE"
