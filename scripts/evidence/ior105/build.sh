set -eu
cd "$HOME/orcd/scratch/efs"
build() { # full-commit dir
  r=$1; d=$2; mkdir -m 700 "$d"; cd "$d"
  git -C ~/orcd/scratch/efs/efs-src.git archive "src/${r:0:12}-tree" Makefile include src tests scripts deps | tar -x
  EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" EFS_GIT_BRANCH=devel TMPDIR="$PWD" EFS_GIT_ID="${r:0:12}" EFS_GIT_DESCRIBE="${r:0:12}" \
    sh -c 'make -j8 libefs.a && make -j8 efsd efs-fuse efs-mgmt efs-bench' >build.log 2>&1
  sha256sum efsd efs-fuse efs-mgmt efs-bench scripts/evidence/ior/ior_scaling.py >binary.sha256
  sha256sum -c binary.sha256
  cd ..
}
build 7a1711b8fcea05ed47955c56dbe278e2334f2167 ior105-base-build
build 5b7c4a916bc1e65c0bca1541dd390b4140358b6f ior105-cand-build
echo BUILT
