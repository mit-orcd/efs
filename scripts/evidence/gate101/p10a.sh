#!/bin/bash
# Part 10a of the 1.0.1 gate: the short groups of the 1.0 gate that no other part runs, SC once, the K403 tests, and
# K106 and K111 on the plain tree. One mount host. --small: group K330 and one K106 run.
# Usage: p10a.sh COMMIT [HOST] [--small]; GATE_SLOT on a host with numbered data slots (default host fcstor006).
. "$(dirname "$0")/common.sh"
GATE_EXTRA=(p10_groups.py k510_judge.py p3_judge.py)

body() {
    # candidate_run needs a plain tree with the test helpers and a fault tree, one libfuse each
    make -j16 all $(sed -n 's/^TEST_SPECIAL_BINS = //p' Makefile) > $D/build.log 2>&1 || return 1
    gate_faults || return 1
    make -j16 -C "$FAULTS" fault-gate-bins > $D/faults-build.log 2>&1 || return 1
    # the clean removed the special test helpers fault-gate-bins does not build (RH, RN need one)
    make -j16 -C "$FAULTS" EFS_FAULTS=1 $(sed -n 's/^TEST_SPECIAL_BINS = //p' Makefile) >> $D/faults-build.log 2>&1 || return 1
    gate_hooks faults $FAULTS/efs-fuse $FAULTS/efsd $FAULTS/tests/faults/efsd || return 1
    # the plain arms (K106, K111) start this client and daemon; K106's tests/faults/efsd is a fault binary by design
    gate_hooks plain $T/efs-fuse $T/efsd && gate_hooks faults $T/tests/faults/efsd || return 1
    # short paths (control sockets are Unix sockets); a numbered slot mounts under /tmp/efs/mounts
    export TMPDIR=$(dirname $STORE)/t$RUNID; mkdir -p $TMPDIR
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac
    local items=()
    if [ "$SMALL" = 1 ]; then
        items=(--groups tcp:K330 --item K106-1 "K106_QUOTA=16G python3 tests/test_k106_halt_fsync_live.py")
    else
        items=(--groups tcp:K379C,K383C,K387C,K398C,K272,K273,K280,K283,K283C,K284,K289,K293,K293C,K255,K298,K297,K236,K125,K330,Ha,Hb,Hc,He,Hd,Hi,IN,PN,RH,RN,ML,LF)
        # SC once (1.0 ran ten); K403C has no command in the table: its two tests
        items+=(--item SC "python3 tests/test_k38_shared_chunk_pressure.py --clients 1 --writers 48")
        items+=(--item K403-cells "python3 tests/test_k403_cells.py")
        items+=(--item K403-latch "python3 tests/test_k403_write_latch.py")
        # K106 and K111 plain, as 1.0 ran them (6c and 6e build the client with the hooks): five runs, five rounds
        local i; for i in 1 2 3 4 5; do items+=(--item K106-$i "K106_QUOTA=16G python3 tests/test_k106_halt_fsync_live.py"); done
        items+=(--item K111-m3 "python3 -u scripts/evidence/k111/second_kill.py --rel $T --root {DIR}/run --port 19600 --members 3 --rounds 5")
        items+=(--item K111-m5 "python3 -u scripts/evidence/k111/second_kill.py --rel $T --root {DIR}/run --port 19650 --members 5 --rounds 5")
    fi
    local rc=0
    python3 $D/p10_groups.py --src $T --faults $FAULTS --sha $C --dir $STORE/c --out $D "${items[@]}" > $D/p10.out 2>&1 || rc=$?
    cat $D/p10.out
    [ $rc -eq 3 ] && grep -E '^ITEM .* NOTRUN ' $D/p10.out > $D/notrun.txt
    # the one allowed red: K387C only in the shape of K510 or K395, judged from the cell's own logs; never counted as a pass
    if [ "$SMALL" != 1 ] && [ $rc -eq 1 ]; then
        python3 $D/k510_judge.py $D/p10.out $STORE/c/tcp > $D/judge.out 2>&1 && rc=0
        cat $D/judge.out
        sed -n "s/^ALLOWED /allowed: /p" $D/judge.out > $D/allowed.txt
    fi
    return $rc
}
case "${2:-}" in ""|--small) HOST_ARG=fcstor006;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p10a "$HOST_ARG" cluster 120 "1.0.1 gate part 10a: short groups of the 1.0 gate, plain arms of K106 and K111" body "$@"
