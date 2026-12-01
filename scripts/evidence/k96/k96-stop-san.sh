#!/bin/bash
# k96-stop-san.sh: the TSan list entry of test_k96_status_slots_live (members now stop together), three runs. Not for a
# gate host. The ASan list has no such entry. In $K96_W: k96san.gz (`git diff --binary 6ede10a1e <commit> | gzip -9`).
W=${K96_W:-/tmp/efs-gate-k96san}; cd $W || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
mkdir -p tree log tmp && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C tree || exit 2
(cd tree && zcat ../k96san.gz | git apply --binary -p1) > log/apply.log 2>&1 || { echo apply-failed; exit 2; }
for i in 1 2 3; do
    (cd tree && TMPDIR=$W/tmp EFS_SAN_ONLY=k96_status_slots_live EFS_SAN_LOGDIR=$W/log/tsan-$i \
        setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
        sh -c 'ip link set lo up || exit 2; timeout 900 bash tests/sanitizer_check.sh tsan; exit $?') > log/tsan-$i.out 2>&1
    echo "tsan $i rc=$? $(grep -E '^(PASS|FAIL) |^VERDICT' log/tsan-$i.out | tr '\n' ' ')"
done
echo SAN-DONE $(date +%T)
