#!/bin/bash
# K122 "rdma whole" (fable's rulings, Dec 28), with scripts/evidence/k122-tail/same_chunk_writers.py (local_95f118ec's,
# from 749e7de769) on one host held alone. First one run of the tested head: longest call within 1.00 s, content good
# and every efsd's and mount's log naming the transport is PASS, and 1.0.1 is not built. Over 1.00 s with nothing else
# wrong: build 1.0.1 and run 50 pairs, the order swapped in every second pair, judged by k122_judge.py; the first run is
# printed, not counted. Wrong content, a failed call or a call of 30 s: FAIL, no pairs. Transport not named: NOTRUN.
# A trial (no GATE_RELEASE) never starts the pairs. TRANSPORT rdma (default) runs on the card's address; tcp answers an
# over-bound TCP reading of part 1: no first run, the pairs straight away, on loopback. Every
# run's directory is kept (about 40 MB each). About 9 s a run. PAIRS=1 is the dry pass of the pairs (judge: NOTRUN).
# Usage: p7k122.sh COMMIT [HOST] [rdma|tcp]
. "$(dirname "$0")/common.sh"
. "$(dirname "$0")/old101.sh"
# k122_run TREE LOG: one run; k122_rc is its exit code, k122_unnamed is set if a log does not name the transport
k122_run() {
    local tree=$1 log=$2 kept n want="transport tcp (EFS_TRANSPORT=tcp)"
    [ @TR@ = tcp ] || want="transport rdma: rdma on $RDMA_DEV"
    (cd $tree && EFS_TRANSPORT=@TR@ EFS_RDMA_DEV=$RDMA_DEV K122_KEEP=1 PYTHONUNBUFFERED=1 timeout -k 30 600 \
        python3 scripts/evidence/k122-tail/same_chunk_writers.py 4 whole 0 --count 250 --check --max-call 1) > $log 2>&1
    k122_rc=$?
    echo "RUN $(basename $log .log) rc=$k122_rc $(grep -m1 '^longest call' $log)"
    kept=$(sed -n 's/^kept //p' $log | tail -1)
    for n in n1 n2 n3 ma mb; do
        [ -n "$kept" ] && grep -rqsF --include=$n.log "$want" $kept \
            || { echo "RUN $(basename $log .log): $n.log does not name @TR@"; k122_unnamed=1; }
    done
}
# k122_first LOG RC UNNAMED: prints the first run's verdict. Returns 0 PASS, 1 FAIL, 3 NOTRUN, 2 the pairs decide.
k122_first() {
    python3 - $T/scripts/evidence/gate101 "$1" "$2" "$3" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import k122_judge as j
log, rc, unnamed = sys.argv[2], int(sys.argv[3]), sys.argv[4]
r = j.read_run(open(log, errors='replace').read())


def end(code, text):
    print('FIRST ' + text)
    sys.exit(code)


if r is None:
    end(1, 'FAIL: the run did not end within 600 s') if rc in (124, 137) else end(3, 'NOTRUN: no figures in the log')
longest, over, checks, eio, other, closes, short = r
if not checks or eio or other or closes or short or longest >= j.HANG:
    end(1, 'FAIL: checks %s, EIO %d, other errors %d, close() errors %d, short pwrite()s %d, longest %.2f s'
        % ('PASS' if checks else 'not PASS', eio, other, closes, short, longest))
if unnamed:
    end(3, 'NOTRUN: a log does not name the transport')
if over:
    end(2, 'over the bound, %.2f s: the pairs against 1.0.1 decide; this run is not counted' % longest)
if rc:
    end(1, 'FAIL: within the bound but the driver exited %d' % rc)
end(0, 'PASS: one run, longest call %.2f s, bound %.2f s' % (longest, j.BOUND))
PY
}
body() {
    [ @TR@ = tcp ] || { [ -n "$RDMA_DEV" ] && [ -n "$RDMA_IP" ]; } \
        || { echo "the tracker names no RDMA card for this host" > $D/notrun.txt; return 3; }
    # 4 GB for the kept run directories, and the drive keeps a fifth of its size plus 100 GB beside them: else no run
    python3 -c 'import shutil,sys; u = shutil.disk_usage(sys.argv[1]); need = 4e9 + u.total / 5 + 100e9
print("SPACE free %.0f GB of %.0f GB, needs %.0f GB" % (u.free / 1e9, u.total / 1e9, need / 1e9)); sys.exit(u.free < need)' $STORE \
        || { echo "not enough free space under $STORE for the kept run directories" > $D/notrun.txt; return 3; }
    (cd $T && make -j16 @BINS@ > $D/build.log 2>&1) || return 1
    gate_build_check $T $C plain && gate_hooks plain $T/efsd $T/efs-fuse || return 1
    # the runs serve on the card's address; the tested tree stays as its commit, so the head runs from a copy
    cp -a $T $D/head && mkdir -p $D/logs || return 1
    if [ @TR@ = rdma ]; then
        sed -i "s/^HOST = '127.0.0.1'\$/HOST = '$RDMA_IP'/" $D/head/tests/k33_daemons.py
        grep -qx "HOST = '$RDMA_IP'" $D/head/tests/k33_daemons.py || return 1
    fi
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID ;; *) export EFS_MOUNT_ROOT=$MROOT ;; esac
    mkdir -p $EFS_MOUNT_ROOT || return 1
    local k122_rc k122_unnamed= rc
    if [ @TR@ = rdma ]; then   # tcp answers part 1's over-bound reading: straight to the pairs
        k122_run $D/head $D/first.log
        k122_first $D/first.log $k122_rc "$k122_unnamed" > $D/first.out; rc=$?
        cat $D/first.out
        [ $rc = 3 ] && cp $D/first.out $D/notrun.txt
        [ $rc = 2 ] || return $rc
        [ -n "$GATE_RELEASE" ] || { echo "over the bound in a trial: the pairs are not started" | tee $D/notrun.txt; return 3; }
    fi
    old101 @BASE@ "@BINS@" || return 1
    mkdir -p $D/old/scripts/evidence/k122-tail \
        && cp $T/scripts/evidence/k122-tail/same_chunk_writers.py $D/old/scripts/evidence/k122-tail/ || return 1
    if [ @TR@ = rdma ]; then
        sed -i "s/^HOST = '127.0.0.1'\$/HOST = '$RDMA_IP'/" $D/old/tests/k33_daemons.py
        grep -qx "HOST = '$RDMA_IP'" $D/old/tests/k33_daemons.py || return 1
    fi
    local i arm arms tree
    k122_unnamed=
    for i in $(seq -f %02g 1 ${PAIRS:-50}); do
        arms='base head'; [ $((10#$i % 2)) = 0 ] && arms='head base'
        for arm in $arms; do
            tree=$D/head; [ $arm = base ] && tree=$D/old
            k122_run $tree $D/logs/$arm-$i.log
        done
    done
    python3 $T/scripts/evidence/gate101/k122_judge.py $D/logs > $D/judge.out 2>&1
    rc=$?
    cat $D/judge.out
    if [ -n "$k122_unnamed" ]; then echo "a run does not show @TR@: the comparison was not made" > $D/notrun.txt; return 3; fi
    [ $rc = 3 ] && head -1 $D/judge.out > $D/notrun.txt
    return $rc
}
TR=rdma
case "${!#}" in rdma|tcp) TR=${!#}; set -- "${@:1:$#-1}";; esac
case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
eval "$(declare -f body k122_run | sed "s/@BASE@/$BASE/g; s,@BINS@,$BINS,g; s/@TR@/$TR/g")"
gate_main p7k122 "$HOST_ARG" performance 20 "1.0.2 gate: K122 $TR whole, one run, 50 pairs against 1.0.1 if over" body "$@"
