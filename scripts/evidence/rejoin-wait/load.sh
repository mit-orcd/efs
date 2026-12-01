#!/bin/bash
# load.sh: the 100 ms stop bound under load: PAR copies of test_heartbeat_shutdown.py at once, ROUNDS rounds, plain,
# TSan and ASan + UBSan flags, then the unit's TSan and ASan list entries. In $RJ_W/br (the tree run.sh built).
W=${RJ_W:-/tmp/efs-gate-rejoin}; cd $W/br || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir TMPDIR=$W/tmp
PAR=${PAR:-48} ROUNDS=${ROUNDS:-5}
mkdir -p ../log/load
for v in plain TSAN SANITIZE; do
    for r in $(seq $ROUNDS); do
        for i in $(seq $PAR); do
            ( env EFS_TEST_$v=1 timeout 600 python3 tests/test_heartbeat_shutdown.py > ../log/load/$v-$r-$i.log 2>&1; echo $? > ../log/load/$v-$r-$i.rc ) &
        done
        wait
    done
    bad=$(grep -L '^0$' ../log/load/$v-*.rc | wc -l)
    echo "load $v: $((PAR * ROUNDS - bad)) of $((PAR * ROUNDS)) pass ($PAR at once)"
    for f in $(grep -L '^0$' ../log/load/$v-*.rc); do grep -o -m1 'Assertion .*failed\|TimeoutExpired.*seconds\|WARNING: ThreadSanitizer.*\|ERROR: .*Sanitizer.*' ${f%.rc}.log | sed 's|/tmp/[^ ]*/||' ; done | sort | uniq -c
done
for k in tsan asan; do
    for i in 1 2 3; do
        EFS_SAN_ONLY=heartbeat_shutdown EFS_SAN_LOGDIR=$W/log/$k-hb-$i timeout 900 bash tests/sanitizer_check.sh $k > ../log/$k-hb-$i.out 2>&1
        echo "$k heartbeat_shutdown $i rc=$? $(grep -E '^(PASS|FAIL) |^VERDICT' ../log/$k-hb-$i.out | tr '\n' ' ')"
    done
done
echo "LOAD-DONE $(date +%T)"
