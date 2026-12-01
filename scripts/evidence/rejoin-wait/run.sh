#!/bin/bash
# run.sh: the interruptible rejoin wait: units, two mutants, member stop times against the base commit (alternated),
# TSan entries. Loopback in private network namespaces; not on a gate host. In $RJ_W (default /tmp/efs-gate-rejoin):
#   devel.gz  git diff --binary 6ede10a1e 57058bbe5 | gzip -9
#   rj.gz     git diff --binary 57058bbe5 <branch commit> -- src tests | gzip -9
#   probe.py  git show 804eaea3e:scripts/evidence/k96/k96-setup-probe.py
# and $HOME/efs-base-6ede10a1e.tar.gz, libfuse under $EFS_FUSE_PREFIX.
W=${RJ_W:-/tmp/efs-gate-rejoin}; cd $W || exit 2
export EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:-$HOME/efs-deps/libfuse}
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
mkdir -p base br log tmp || exit 2
export TMPDIR=$W/tmp
for t in base br; do
    tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C $t && (cd $t && zcat ../devel.gz | git apply --binary -p1) || { echo apply-failed $t; exit 2; }
    [ $t = base ] || (cd $t && zcat ../rj.gz | git apply --binary -p1) || { echo apply-failed rj; exit 2; }
    (cd $t && make -j24 FUSE_LIBS="$(pkg-config --libs fuse3) -Wl,-rpath,$libdir" efsd efs-mgmt > ../log/build-$t.log 2>&1) || { echo build-failed $t; exit 2; }
done
cd br
for t in heartbeat_shutdown shutdown_bounded; do
    timeout 200 python3 tests/test_$t.py > ../log/unit-$t.log 2>&1; echo "$t rc=$? $(tail -1 ../log/unit-$t.log)"
done
for v in TSAN SANITIZE; do
    env EFS_TEST_$v=1 timeout 300 python3 tests/test_heartbeat_shutdown.py > ../log/unit-hb-$v.log 2>&1
    echo "heartbeat $v rc=$? reports=$(grep -c 'WARNING: ThreadSanitizer\|ERROR: .*Sanitizer\|runtime error' ../log/unit-hb-$v.log)"
done
for pin in "" "taskset -c 0"; do
    ok=0; for i in $(seq 20); do timeout 100 $pin python3 tests/test_heartbeat_shutdown.py > ../log/unit-hb-rep.log 2>&1 && ok=$((ok+1)); done
    echo "heartbeat repeats ${pin:-all cores}: $ok of 20 pass"
done
mut() { # name, sed script: the unit must fail
    sed "$2" src/server/cluster.c > ../tmp/mut-$1.c
    ! cmp -s src/server/cluster.c ../tmp/mut-$1.c || { echo "mutant $1 not applied"; return; }
    EFS_HEARTBEAT_SOURCE=$W/tmp/mut-$1.c timeout 100 python3 tests/test_heartbeat_shutdown.py > ../log/mut-$1.log 2>&1
    echo "mutant $1 rc=$? $(grep -o -m1 'Assertion .*failed\|TimeoutExpired.*seconds' ../log/mut-$1.log)"
}
mut nowake '/stop_wake(&s->rejoin_lock, &s->rejoin_wake);/d'
mut nostore '/^void server_stop_rejoin/,$ s/__atomic_store_n(&s->running, 0, __ATOMIC_RELEASE);//'
cd ..
for r in $(seq 10); do
    for mode in seq together; do
        order="base br"; [ $((r % 2)) = 0 ] && order="br base"
        for t in $order; do
            setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
                sh -c 'ip link set lo up && exec timeout 100 python3 -u probe.py '$t' 1 '$mode > log/p-$t-$mode-$r.log 2>&1 || echo "probe $t $mode $r rc=$?"
        done
    done
done
python3 - <<'PY'
import re, statistics, pathlib
for mode in ('seq', 'together'):
    for name in ('stop 1', 'stop 2', 'stop 3', 'total'):
        v = {}
        for t in ('base', 'br'):
            v[t] = [float(re.search(r'^%s\s+([\d.]+) \(' % name, pathlib.Path('log/p-%s-%s-%d.log' % (t, mode, r)).read_text(), re.M).group(1)) for r in range(1, 11)]
        diff = [a - b for a, b in zip(v['base'], v['br'])]
        print('%-8s %-7s' % (mode, name), ' | '.join('%s %.3f (%.3f-%.3f)' % (t, statistics.median(x), min(x), max(x)) for t, x in v.items()),
              '| pair diff %.3f, br lower %d higher %d of 10' % (statistics.median(diff), sum(d > 0 for d in diff), sum(d < 0 for d in diff)))
PY
cd br
for e in member_limit k96_status_slots_live; do
    for i in 1 2 3; do
        EFS_SAN_ONLY=$e EFS_SAN_LOGDIR=$W/log/tsan-$e-$i \
            setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
            sh -c 'ip link set lo up || exit 2; timeout 900 bash tests/sanitizer_check.sh tsan; exit $?' > ../log/tsan-$e-$i.out 2>&1
        echo "tsan $e $i rc=$? $(grep -E '^(PASS|FAIL) |^VERDICT' ../log/tsan-$e-$i.out | tr '\n' ' ')"
    done
done
echo "RJ-DONE $(date +%T) load $(cut -d' ' -f1-3 /proc/loadavg)"
