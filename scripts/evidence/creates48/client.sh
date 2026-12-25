#!/bin/bash
# client.sh OUT TREE smoke|probe|stock|wire   on the client host; MEMBERS="ip:port ..." (seed first), cluster started and empty.
# smoke, probe: TREE is the patched build with rpcwire.so in it, preloaded on efs-fuse; probe after smoke with
# KEEP=1 (same cluster, no mkfs) and the same OUT. stock: unpatched build, no preload.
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
pre=
if [ "$PASS" = wire ]; then # its own pass: the preload slowed the first counter pass four times
    [ -f "$TREE/rpcwire.so" ] || { echo "build $TREE/rpcwire.so first" >&2; exit 1; }
    pre="env LD_PRELOAD=$TREE/rpcwire.so RPCWIRE_LOG=$LOGDIR/rpcwire"
fi
if [ -z "${KEEP:-}" ]; then
    formed=
    for _ in $(seq 120); do "$TREE/efs-mgmt" raft-mkfs "${M[0]}" >>"$OUT/mkfs-$PASS.log" 2>&1 && { formed=1; break; }; sleep 0.5; done
    [ -n "$formed" ] || { tail -3 "$OUT/mkfs-$PASS.log"; exit 1; }
fi
"$TREE/efs-mgmt" status "${M[0]}" >"$OUT/status-$PASS-before.txt" # group leaders; the mount dials ${M[0]}
$pre "$TREE/efs-fuse" "${M[0]}" "$MNT" -f >"$LOGDIR/fuse-$PASS.log" 2>&1 </dev/null &
fuse=$!
trap '! mountpoint -q "$MNT" || fusermount3 -u "$MNT"' EXIT
for _ in $(seq 300); do mountpoint -q "$MNT" && break; kill -0 $fuse; sleep 0.1; done
mountpoint -q "$MNT"
now() { python3 -c 'import time;print(time.monotonic_ns())'; }
cell() { # name ranks mdtest-args... (the last one is the -i count)
    local name=$1 ranks=$2 t0 t1 out
    shift 2
    mkdir "$MNT/$PASS-$name"
    t0=$(now)
    out=$("$MPIRUN" --nooversubscribe -np "$ranks" "$MDTEST" -a POSIX -F -C -w 0 -b 1 -z 0 -i 1 "$@" -d "$MNT/$PASS-$name" </dev/null)
    t1=$(now)
    printf '%s\n' "$out" >"$OUT/$PASS-$name.txt"
    python3 - "$OUT/$PASS-$name.txt" "$PASS" "$name" "$ranks" "$t0" "$t1" "${!#}" >>"$OUT/runs.jsonl" <<'PY'
import json, re, sys
path, pas, name, ranks, t0, t1, iters = sys.argv[1:]
m = re.search(r'^\s*File creation\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)', open(path).read(), re.M)
print(json.dumps({'pass': pas, 'name': name, 'ranks': int(ranks), 't0': int(t0), 't1': int(t1),
                  'files': int(ranks) * 64 * int(iters), 'rate': m and float(m.group(3))}))
PY
    tail -1 "$OUT/runs.jsonl"
    sleep 12
}
sleep 12
# every cell is D4's walk (-n 64), lengthened by -i: each iteration has its own test-dir.<i>-<loop>
shared="-n 64 -I 1"
uniq="-u -n 64"
case $PASS in
smoke) cell smoke 2 $shared -i 8 ;;
probe|stock|wire) # the same four cells in every arm; the driver repeats the pair on new clusters
    cell shared48 48 $shared -i 16
    cell uniq48 48 $uniq -i 16
    cell shared1 1 $shared -i 16
    cell uniq1 1 $uniq -i 16 ;;
esac
"$TREE/efs-mgmt" status "${M[0]}" >"$OUT/status-$PASS-after.txt"
[ "$PASS" != wire ] || { fusermount3 -u "$MNT"; wait $fuse || true; } # so the preload flushes its log
