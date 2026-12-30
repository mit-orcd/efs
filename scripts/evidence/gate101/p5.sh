#!/bin/bash
# Part 5 of the 1.0.1 gate: POSIX suites over RDMA (Q3R), once. Host node9901 (mlx5_0, RDMA hardware).
# About 90 min (89 measured Dec 29). --small: the identity gate only. P5_GATES=a,b: those gates only, with
# EFS_RDMA_DEV=<the host's device> in their environment (the a13 servers and mount would else take the first card). The tracker's rdma_dev and rdma_addr.
. "$(dirname "$0")/common.sh"
body() {
    local s=$STORE/q3r/w/live/o/k269-getattr-reuse/run/efs-control-0123456789abcdef.sock
    [ ${#s} -le 107 ] || { echo "k269 control socket path would be ${#s} bytes, over sun_path's 107: shorten $STORE" > $D/notrun.txt; return 3; }
    make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd > $D/build.log 2>&1 || return 1   # qualify: ao-readdir and soak need the fault server
    [ -n "$RDMA_DEV" ] && [ -n "$RDMA_IP" ] || { echo "no RDMA device or address on this host" > $D/notrun.txt; return 3; }
    # the suites run on the plain tree; only ao-readdir and soak start the fault server
    gate_hooks plain $T/efs-fuse $T/efsd && gate_hooks faults $T/tests/faults/efsd || return 1
    case $STORE in /data1/[0-9][0-9]/*) export EFS_MOUNT_ROOT=/tmp/efs/mounts/p$RUNID; mkdir -p $EFS_MOUNT_ROOT;; esac   # D117
    local only; only=$(p5_only)
    [ "$SMALL" = 1 ] && only="--gates identity"
    p5_env
    local rc=0
    python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --private-port-base 18900 --port-base 18940 --candidate $C \
        --work $STORE/q3r/w --out $STORE/q3r/o --rdma-dev $RDMA_DEV --rdma-ip $RDMA_IP $only > $D/qualify.out 2>&1 || rc=$?
    tail -1 $D/qualify.out
    # --out is on the local store: the soak step keeps its members and mounts under it, and $D is NFS. Its evidence comes back here
    mkdir -p $D/q3r && tar -C $STORE/q3r --exclude=runtime -cf - o | tar -C $D/q3r -xf - || { [ $rc -eq 0 ] && rc=1; }
    gate_count_qualify "$D/q3r/o" || { [ $rc -eq 0 ] && rc=1; }
    gate_rdma "$D" "$RDMA_DEV" || { [ $rc -eq 0 ] && rc=1; }   # a fall back to TCP is not a pass
    [ $rc -eq 3 ] && echo "qualify returned NOTRUN: see $D/qualify.out" > $D/notrun.txt
    return $rc
}
# gate_main ships functions, not variables, to the host: the gate list goes in one
P5_GATES=${P5_GATES:-}; [[ $P5_GATES =~ ^[a-z0-9,-]*$ ]] || gate_fail "P5_GATES: gate names and commas only"
eval "p5_only() { echo '${P5_GATES:+--gates $P5_GATES}'; }"
eval "p5_env() { ${P5_GATES:+export EFS_RDMA_DEV=\$RDMA_DEV;} :; }"
# HOST: the second argument (COMMIT HOST [--small]); the default is the host the part was measured on
case "${2:-}" in ""|--small) HOST_ARG=node9901;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
# held alone: the soak step is NOTRUN beside any other efsd or make of this user
# qualify.py: the longest TMPDIR of its live gates, from the tested commit's matrix: k269 runs in <gate>/run, the -rdma
# twins of k13 and d5 in <gate>/run/tmp (fragment-integrity's own is <gate>/tmp, shorter)
GATE_DEEPEST=/q3r/w/live/o/$(git -C "$GATE_ROOT" show "$1:scripts/qualify_matrix.json" | /usr/bin/python3 -c '
import json,re,sys
n=set(re.findall(r"\x22((?:k13|d5)-[a-z-]*-rdma)\x22", sys.stdin.read()))
print(max(["k269-getattr-reuse/run"] + [x + "/run/tmp" for x in n], key=len))')
gate_main p5 "$HOST_ARG" performance 90 "1.0.1 gate part 5: POSIX suites over RDMA (Q3R)" body "$@"
