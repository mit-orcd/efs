#!/bin/bash
# usage: files-job.sh SHA OLD, R = the run directory: builds both trees from the shared source repository, then, all
# side by side on their own ports: files.py (killed stop, and clean stop) and upgrade.py's damaged-store arms, each over
# TCP and over RDMA (mlx5_0). Removes nothing.
set -u
export EFS_MOUNT_ROOT=/data1/efs/mounts/$(basename $R)
mkdir -p $R/tmp $R/store $EFS_MOUNT_ROOT
G=$HOME/orcd/scratch/efs/efs-src.git
tree() { c=$2; git -C $G cat-file -e "$c^{commit}" 2>/dev/null || c=src/${2:0:12}-tree
  mkdir -p $R/$1 && git -C $G archive $c | tar -x -C $R/$1; [ -f $R/$1/Makefile ] || { echo "no source for $2"; exit 1; }; }
tree new $1; tree old $2
( cd $R/new && nice make -j8 all > $R/build-new.log 2>&1 ); echo "build-new rc=$?"
( cd $R/old && nice make -j8 all tests/faults/efsd > $R/build-old.log 2>&1 ); echo "build-old rc=$?"
( cd $R/old && gcc -std=gnu11 -O1 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -I$R/new/tests \
  $R/new/scripts/evidence/k549/pair.c libefs.a -o k549-pair -lpthread -libverbs -lrdmacm -lm > $R/build-pair.log 2>&1 ); echo "build-pair rc=$?"
port=23100
one() { name=$1 tr=$2 limit=$3; shift 3
  if [ $tr = rdma ]; then dev=mlx5_0; else dev=; fi
  mkdir -p $R/tmp/$name-$tr $R/store/$name-$tr
  env TMPDIR=$R/tmp/$name-$tr EFS_STORE_ROOT=$R/store/$name-$tr EFS_EVIDENCE_PORTS=$port-$((port+99)) EFS_TRANSPORT=$tr \
    ${dev:+EFS_RDMA_DEV=$dev} PYTHONUNBUFFERED=1 timeout -s INT -k 60 $limit "$@" > $R/$name-$tr.log 2>&1
  echo "$name-$tr rc=$?"; }
for tr in tcp rdma; do
  if [ "${ONLY:-}" = files ]; then
    one files $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old & port=$((port+100))
    one clean $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old clean & port=$((port+100))
    # the packer proofs: a slow run after the digest is red in the old order, NOTRUN in the new one
    if [ $tr = tcp ]; then
      K549_OLD_ORDER=1 K549_DELAY=75 one proof-old $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old clean & port=$((port+100))
      K549_DELAY=75 one proof-late $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old clean & port=$((port+100))
    fi
    continue
  fi
  if [ "${ONLY:-}" = two ]; then one two $tr 3000 python3 $R/new/scripts/evidence/k549/upgrade.py $R/old long two & port=$((port+100)); continue; fi
  one files $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old & port=$((port+100))
  one clean $tr 1800 python3 $R/new/scripts/evidence/k549/files.py $R/old clean & port=$((port+100))
  for arm in upgrade two; do one $arm $tr 3000 python3 $R/new/scripts/evidence/k549/upgrade.py $R/old long $arm & port=$((port+100)); done
done
wait
echo "mounts left: $(grep -c -- "$EFS_MOUNT_ROOT" /proc/mounts)"; echo done
