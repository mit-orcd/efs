#!/bin/bash
# K191: check_session + check_sess_fence, sourced unmodified from tests/stress/raft_host_smoke.sh (which cannot start a
# daemon any more), against three local daemons on 127.0.0.1:18841-18843.
#   bash scripts/evidence/k191/fence_smoke.sh BUILT_TREE EMPTY_RUNDIR
# SMOKE=<file> takes the functions from another copy of the script. Exit 0 when every check of the two passes.
set -eu
TREE=$1; R=$2; PORT=18840
F=${SMOKE:-$TREE/tests/stress/raft_host_smoke.sh}
HOSTS=(n1 n2 n3); ADDRS=(127.0.0.1:18841 127.0.0.1:18842 127.0.0.1:18843); FAIL=0
export EFS_TRANSPORT=tcp
eval "$(grep -E '^(say|bad)\(\)|^SESS_UUID=|^export EFS_MGMT_SESSION|^SESS_EPOCH=' "$F")"
for fn in g0_leader g0_serving g0_mgmt check_session check_sess_fence; do
    eval "$(sed -n "/^$fn() {/,/^}/p" "$F")"; declare -F $fn >/dev/null || { echo "missing $fn"; exit 2; }
done
# stands in for ssh: same command, local tree, per-node port already in ADDRS
ssh_to() { local t=$1; shift 2; local c="$*"; c=${c//cd \/tmp\/efs/cd $TREE}; c=${c//:$PORT/}; timeout $t bash -c "$c"; }
pids=()
trap 'for p in "${pids[@]}"; do kill -9 $p 2>/dev/null || true; done' EXIT
for i in 0 1 2; do
    d=$R/n$((i+1)); mkdir -p $d/store; a=${ADDRS[$i]}
    if [ $i = 0 ]; then args=($a $d/store); else args=(--join ${ADDRS[0]} --listen $a $d/store); fi
    "$TREE/efsd" "${args[@]}" --quota 1G --discovery-port 0 >$d/log 2>&1 </dev/null & pids+=($!)
    # a member of a forming cluster is not in `status` yet: wait for its own join line, so ids follow this order
    case $i in 0) want='Cluster nodes (1)'; file= ;; 1) want='(2 joined'; file=$d/log ;; 2) want='Cluster nodes (3)'; file= ;; esac
    ok=0; for n in $(seq 1 100); do
        if [ -n "$file" ]; then grep -qF "$want" "$file" && { ok=1; break; }
        else "$TREE/efs-mgmt" status ${ADDRS[0]} 2>/dev/null | grep -qF "$want" && { ok=1; break; }; fi
        sleep 0.2; done
    [ $ok = 1 ] || { echo "node $((i+1)) did not join"; tail -20 $d/log; exit 2; }
done
# as the smoke script: try the members until one accepts
ok=0; for n in $(seq 1 50); do
    out=$("$TREE/efs-mgmt" raft-mkfs ${ADDRS[$((n % 3))]} 2>&1) || true
    echo "mkfs $((n % 3)): $out"; echo "$out" | grep -q 'rc=0' && { ok=1; break; }; sleep 0.5; done
[ $ok = 1 ] || { echo "raft-mkfs not accepted"; exit 2; }
leader=-1; for n in $(seq 1 100); do leader=$(g0_serving); [ "$leader" != -1 ] && break; sleep 0.2; done
[ "$leader" != -1 ] || { echo "no serving leader"; exit 2; }
SESS_SHARD=""
check_session "$leader" fresh
check_sess_fence "$leader" fresh
echo "FAIL count=$FAIL"; [ $FAIL = 0 ]
