# Second block, after the script above: the mounted U1 flush test needs a client built with EFS_FAULTS=1 (a further
# tree), and the address-set run of test_writer_fence_merge.py is compared with devel (prerequisite in $R: dev.diff.gz,
# gzipped `git diff --binary 6ede10a1e 448c7ee80 -- . ':!graphify-out'`).
R=/tmp/efs-k217; L=$R/logs-b; D=$HOME/efs-deps/libfuse; mkdir -p $L $R/gtmp
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
tree() { mkdir -p $R/$1 && (cd $R/$1 && tar xzf $HOME/efs-base-6ede10a1e.tar.gz && gzip -dc $R/$2 | git apply --binary -p1 --whitespace=nowarn); }
tree faults fix.diff.gz && tree dev dev.diff.gz || { echo TREE-FAIL; echo K217F-END2; exit 1; }
(cd $R/faults && nice -n 10 make -j16 EFS_FAULTS=1 EFS_GIT_ID=2b541483d efs-fuse efs-mgmt tests/faults/efsd > $L/build.log 2>&1); rc=$?
echo "BUILD faults rc=$rc in-write.c=$(grep -cE 'src/client/write\.c.*warning:' $L/build.log) $(cd $R/faults && sha256sum efs-fuse efs-mgmt tests/faults/efsd | cut -c1-12 | tr '\n' ' ')"
for v in plain zero restart; do
  a=; [ $v = plain ] || a=--$v; d=$R/gtmp/u1-$v; mkdir -p $d
  (cd $R/head && TMPDIR=$d EFS_EVIDENCE_PORTS=19600-19699 timeout -k 30 300 python3 -u scripts/evidence/k185/gate_ports.py tests/test_u1_flush_direct_mounted.py --work $d/efs-U1-$v --out $L/u1-$v --build-root $R/faults --source-id 2b541483d $a > $L/u1-$v.log 2>&1 < /dev/null); rc=$?
  echo "RUN u1-$v rc=$rc $(tail -n 1 $L/u1-$v.log | cut -c1-200)"
done
for s in address,undefined address undefined; do
  n=$(echo $s | tr , -); B=$R/sanb-$n; mkdir -p $B; printf '#!/bin/sh\nexec /usr/bin/cc -fsanitize=%s -fno-sanitize-recover=all -g "$@"\n' $s > $B/cc; chmod +x $B/cc
  for t in head dev; do
    (cd $R/$t && PATH=$B:$PATH CC=$B/cc TMPDIR=$R/gtmp timeout 900 python3 tests/test_writer_fence_merge.py > $L/fence-$n-$t.log 2>&1); rc=$?
    echo "SAN $t $n writer_fence_merge rc=$rc undefined-g_client=$(grep -c 'undefined reference to .g_client' $L/fence-$n-$t.log) reports=$(grep -cE 'ERROR: AddressSanitizer|runtime error:|ERROR: LeakSanitizer' $L/fence-$n-$t.log)"
  done
done
echo K217F-END2
