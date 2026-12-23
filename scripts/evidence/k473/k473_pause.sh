# K473 cell devel passes: 1 MiB writer that rests between pwrite()s, reader beside it, same mount. SEED ROUNDS OUT ARMDIR LOAD PAUSES
set -uo pipefail
SEED=$1 ROUNDS=$2 OUT=$3 AB=$4 L=$5 PAUSES=$6
R=/tmp/efs/mounts/$(basename "$OUT")
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
mkdir -p $R/a $OUT
for r in $(seq $ROUNDS); do
  for P in $PAUSES; do
    for arm in base fix; do
      g=$OUT/$arm-p$P-r$r.log
      $AB-$arm/efs-fuse $SEED $R/a -f >> $g 2>&1 < /dev/null & PA=$!
      for _ in $(seq 300); do mountpoint -q $R/a && break; sleep 0.1; done
      mountpoint -q $R/a || { echo MOUNT_FAILED; exit 1; }
      f=$R/a/$arm-$P-$r
      head -c 1048576 /dev/urandom > $f && sync $f || { echo CREATE_FAILED; exit 1; }
      J=$(K473_PAUSE_US=$P K473_BYTES=1048576 timeout 600 $L 60 $f $f)
      echo "RESULT round=$r arm=$arm pause_us=$P rc=$? reached=$(grep -c k473-reached $g) read_eio=$(grep -c 'reply-eio call=ll_read' $g) close_eio=$(grep -c 'reply-eio call=ll_flush' $g) held=$(grep -c append-held $g) $J"
      rm -f $f; timeout 300 fusermount3 -u $R/a || echo UNMOUNT_FAILED; wait $PA
      echo "client_exit=$?"
    done
  done
done
echo RUN_DONE
