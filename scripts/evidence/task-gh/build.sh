#!/bin/bash
# Task GH build on fcstor012: bash -s < build.sh, with GH_ID (full commit) set by the caller via env prefix.
# Extracts /tmp/efs-taskGH/efs-gh.tar (git archive of the tested commit) to ~/work/efs-taskGH-fcstor012/src,
# copies the shared libfuse prefix and patches the copy (fuse3.pc prefix; the compiled-in non-setuid
# fusermount3 path replaced by a same-length non-existent one, so the setuid /usr/bin/fusermount3 is used).
set -eu
W=$HOME/work/efs-taskGH-fcstor012; mkdir -p $W/src; cd $W
tar -C src -xf /tmp/efs-taskGH/efs-gh.tar
cp -a $HOME/w123-deps-20261108-v2/libfuse $W/libfuse
sed -i "s#^prefix=.*#prefix=$W/libfuse#" $W/libfuse/lib/pkgconfig/fuse3.pc
old=$HOME/w123-deps-20261108-v2/libfuse/bin/fusermount3; new=$HOME/w123-deps-20261108-v2/libfuse/xxx/fusermount3
[ ${#old} -eq ${#new} ]
python3 - "$W/libfuse/lib/libfuse3.so.3.16.2" "$old" "$new" <<'PY'
import sys
p, o, n = sys.argv[1:]
b = open(p, 'rb').read(); assert b.count(o.encode()) == 1
open(p, 'wb').write(b.replace(o.encode(), n.encode()))
PY
# Fault tree (combined-2k needs EFS_FAULTS=1 clients): a second extraction of the same archive, built with EFS_FAULTS=1.
mkdir -p $W/faults; tar -C faults -xf /tmp/efs-taskGH/efs-gh.tar
(cd faults && make -j24 EFS_FAULTS=1 EFS_GIT_ID=$GH_ID EFS_GIT_DESCRIBE=v0.3.2-pre-alpha-g${GH_ID:0:9} EFS_GIT_BRANCH=devel EFS_FUSE_PREFIX=$W/libfuse efsd efs-fuse efs-mgmt && sha256sum efsd efs-fuse efs-mgmt)
cd src
make -j24 EFS_GIT_ID=$GH_ID EFS_GIT_DESCRIBE=v0.3.2-pre-alpha-g${GH_ID:0:9} EFS_GIT_BRANCH=devel EFS_FUSE_PREFIX=$W/libfuse test-bins
ls -l efsd efs-fuse efs-mgmt scripts/client.sh; sha256sum efsd efs-fuse efs-mgmt
