#!/bin/bash
# one 32 KiB probe round, the TSan list entry, then four whole gates alternated: devel, head, devel, head
# needs k96gdev.gz and k96ghead.gz (git diff --binary 6ede10a1e <commit> | gzip -9) in $W beside k96-probe.py
W=/tmp/efs-gate-k96; cd $W || exit 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
FL="$(pkg-config --libs fuse3) -Wl,-rpath,$libdir"
mkdir -p log tmp
for t in dev head; do
    mkdir -p $t && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $t || exit 2
    (cd $t && zcat ../k96g$t.gz | git apply --binary -p1) > log/apply-$t.log 2>&1 || { echo apply-failed $t; exit 2; }
done
cp -a head san || exit 2
(cd head && make -j24 FUSE_LIBS="$FL" efsd efs-bench efs-mgmt > ../log/build-head.log 2>&1) || { echo build-failed head; exit 2; }
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && TMPDIR=/tmp/efs-gate-k96/tmp K96_IO=32K timeout 400 python3 -u k96-probe.py head io32 8M; exit $?'
(cd san && EFS_SAN_ONLY=k96_status_slots_live EFS_SAN_LOGDIR=$W/log/tsan bash tests/sanitizer_check.sh tsan > $W/log/tsan.out 2>&1); echo "tsan rc=$?"; tail -3 log/tsan.out
for r in 1 2; do
    for t in dev head; do
        mkdir -p w-$t-$r
        bash head/scripts/evidence/gate-budget/gate-sampled.sh $W/w-$t-$r $W/$t > log/gate-$t-$r.out 2>&1; rc=$?
        echo "gate $t $r rc=$rc $(head -1 w-$t-$r/gate/summary.txt) k96: $(grep test_k96 w-$t-$r/gate/timings.tsv | cut -f2,3 | tr '\t' ' ')"
    done
done
echo GATES-DONE
