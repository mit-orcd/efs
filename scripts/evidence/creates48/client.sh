#!/bin/bash
# client.sh OUT TREE probe|stock   on the client host; MEMBERS="ip:port ..." (seed first), cluster started and empty.
# probe: TREE is the patched build, rpcwire.so preloaded on efs-fuse. stock: unpatched build, no preload.
# One mount for the whole pass; each cell is mdtest create (0 bytes) into a fresh parent, then 12 s of idle so the
# members' 5 s counter lines separate the cells. MDTEST, MPIRUN, MROOT, RUN, LOGDIR from the environment.
set -euo pipefail
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${RDEV:-mlx5_0}
OUT=$1 TREE=$2 PASS=$3
read -ra M <<<"${MEMBERS:?}"
MDTEST=${MDTEST:?path of mdtest} MPIRUN=${MPIRUN:-mpirun}
command -v "$MDTEST" >/dev/null && command -v "$MPIRUN" >/dev/null
MNT=${MROOT:-/data1/efs/mounts}/${RUN:-creates48}
LOGDIR=${LOGDIR:-/data1/efs/runs/${RUN:-creates48}/logs}
mkdir -p "$OUT" "$MNT" "$LOGDIR"
! mountpoint -q "$MNT" || { echo "$MNT already mounted" >&2; exit 1; }
formed=
for _ in $(seq 120); do "$TREE/efs-mgmt" raft-mkfs "${M[0]}" >>"$OUT/mkfs-$PASS.log" 2>&1 && { formed=1; break; }; sleep 0.5; done
[ -n "$formed" ] || { tail -3 "$OUT/mkfs-$PASS.log"; exit 1; }
pre=
if [ "$PASS" = probe ]; then
    cc -O2 -shared -fPIC "$(dirname "$0")/rpcwire.c" -o "$OUT/rpcwire.so" -ldl -libverbs
    pre="env LD_PRELOAD=$OUT/rpcwire.so RPCWIRE_LOG=$LOGDIR/rpcwire"
fi
$pre "$TREE/efs-fuse" "${M[0]}" "$MNT" -f >"$LOGDIR/fuse-$PASS.log" 2>&1 </dev/null &
fuse=$!
trap '! mountpoint -q "$MNT" || fusermount3 -u "$MNT"' EXIT
for _ in $(seq 300); do mountpoint -q "$MNT" && break; kill -0 $fuse; sleep 0.1; done
mountpoint -q "$MNT"
now() { python3 -c 'import time;print(time.monotonic_ns())'; }
cell() { # name ranks mdtest-args...
    local name=$1 ranks=$2 t0 t1 out
    shift 2
    mkdir "$MNT/$PASS-$name"
    t0=$(now)
    out=$("$MPIRUN" -np "$ranks" "$MDTEST" -a POSIX -F -C -w 0 -b 1 -z 0 -i 1 "$@" -d "$MNT/$PASS-$name" </dev/null)
    t1=$(now)
    printf '%s\n' "$out" >"$OUT/$PASS-$name.txt"
    python3 - "$OUT/$PASS-$name.txt" "$PASS" "$name" "$ranks" "$t0" "$t1" >>"$OUT/runs.jsonl" <<'PY'
import json, re, sys
path, pas, name, ranks, t0, t1 = sys.argv[1:]
m = re.search(r'^\s*File creation\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)', open(path).read(), re.M)
print(json.dumps({'pass': pas, 'name': name, 'ranks': int(ranks), 't0': int(t0), 't1': int(t1),
                  'rate': float(m.group(3))}))
PY
    tail -1 "$OUT/runs.jsonl"
    sleep 12
}
sleep 12
if [ "$PASS" = probe ]; then
    for r in 1 2 3; do
        cell shared48-r$r 48 -n 1024 -I 16
        cell uniq48-r$r 48 -u -n 1024
    done
    cell shared1 1 -n 1024 -I 16
    cell uniq1 1 -u -n 1024
    cell tie48 48 -n 64 -I 1   # D4's own shape, to tie the rate to 2,156/s
else
    cell shared48 48 -n 1024 -I 16
    cell uniq48 48 -u -n 1024
fi
