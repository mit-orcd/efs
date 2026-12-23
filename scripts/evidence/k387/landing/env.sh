R=$HOME/orcd/scratch/efs/k387land
D=/data1/efs/runs/k387land
export TMPDIR=$D/tmp EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
arm() { case $1 in head) T=$HOME/orcd/scratch/efs/434bd8121c-k387;; base) T=$HOME/orcd/scratch/efs/9f247620a-k387base;; esac; export EFS_STORE_ROOT=$D/$1; mkdir -p "$TMPDIR" "$EFS_STORE_ROOT" "$R"; cd "$T" || exit 9; }
