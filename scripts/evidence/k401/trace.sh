#!/bin/bash
# K401 point A: READs in flight and their order. On one host, script on stdin or by path:
#   trace.sh SRC.tar.gz RUN     (SRC: git archive of the commit; readers.c and trace_patch.py beside this script's
#                                copy in $K401_SCRIPTS)
# Three loopback members, one mount. Everything under /data1/efs; nothing is removed.
set -euo pipefail
src=$1 run=$2 S=${K401_SCRIPTS:?}
R=/data1/efs/runs/$run T=/data1/efs/src/$run M=/data1/efs/mounts/$run L=/data1/efs/logs/$run
mountpoint -q /data1 && [ -w /data1/efs ] || { echo "/data1/efs not usable" >&2; exit 1; }
[ ! -e "$R" ] && [ ! -e "$T" ] || { echo "$R or $T exists" >&2; exit 1; }
mkdir -p "$R" "$T" "$M" "$L"
tar -xzf "$src" -C "$T"
python3 "$S/trace_patch.py" "$T"
make -s -C "$T" -j32 efs-fuse efsd efs-mgmt >"$L/build.log" 2>&1 || { tail -20 "$L/build.log"; exit 1; }
sha256sum "$T/efs-fuse" "$T/efsd"
cc -O2 -Wall -Wextra -Werror -pthread "$S/readers.c" -o "$R/readers"

pids=()
cleanup() {
    mountpoint -q "$M" && fusermount3 -u "$M" || true
    for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
}
trap cleanup EXIT
seed=127.0.0.1:19751
for i in 1 2 3; do
    mkdir "$R/s$i"
    if [ $i = 1 ]; then args="$seed"; else args="--join $seed --listen 127.0.0.1:1975$i"; fi
    "$T/efsd" $args "$R/s$i" --quota 4G --discovery-port 0 >"$L/efsd$i.log" 2>&1 </dev/null &
    pids+=($!)
    sleep 2
done
formed=                                   # the three members form by themselves a few seconds after the last start
for _ in $(seq 60); do "$T/efs-mgmt" raft-mkfs $seed >>"$L/mkfs.log" 2>&1 && { formed=1; break; }; sleep 0.5; done
[ -n "$formed" ] || { tail -3 "$L/mkfs.log"; exit 1; }
"$T/efs-fuse" $seed "$M" -f >"$L/fuse.log" 2>&1 </dev/null &
pids+=($!)
for _ in $(seq 300); do mountpoint -q "$M" && break; sleep 0.1; done
mountpoint -q "$M"
dd if=/dev/urandom of="$M/f" bs=1M count=64 iflag=fullblock conv=fsync status=none
dev=$(mountpoint -d "$M")
echo "kernel $(uname -r) read_ahead_kb=$(cat /sys/class/bdi/$dev/read_ahead_kb)"

case_() { # name, readers arguments...
    local name=$1; shift
    local from=$(wc -l <"$L/fuse.log")
    "$R/readers" "$@" >/dev/null
    sleep 1
    tail -n +$((from + 1)) "$L/fuse.log" | sed -n 's/.*K401R /K401R /p' >"$L/$name.trace" || true
    python3 - "$name" "$L/$name.trace" <<'P'
import sys, collections
rows = [dict(x.split('=') for x in l.split()[1:]) for l in open(sys.argv[2])]
n = len(rows)
if not n:
    print(sys.argv[1], 'no READ'); raise SystemExit
inflight = collections.Counter(int(r['inflight']) for r in rows)
sizes = collections.Counter(int(r['size']) for r in rows)
end = back = 0; gap = []
for r in rows:
    off, size = int(r['off']), int(r['size'])
    d = off - end                       # from the furthest end seen before this READ
    gap.append(d)
    back += d < 0
    end = max(end, off + size)
print('%-16s READs %5d  sizes %s  in flight max %d, share with 2 or more %.0f%%  arrived behind %d (worst %d KiB), ahead %d (worst %d KiB)' % (
    sys.argv[1], n, dict(sizes.most_common(3)), max(inflight), 100.0 * (n - inflight[1]) / n,
    back, -min(gap + [0]) // 1024, sum(g > 0 for g in gap), max(gap + [0]) // 1024))
P
}
for r in 1 2 3; do
    echo "-- round $r"
    case_ seq-4k-$r seq "$M/f" 4096
    case_ seq-128k-$r seq "$M/f" 131072
    case_ seq-1m-$r seq "$M/f" 1048576
    case_ mt8-4k-$r mt "$M/f" 4096 8
    case_ mt8-128k-$r mt "$M/f" 131072 8
    case_ mt32-128k-$r mt "$M/f" 131072 32
    case_ mmap-$r mmap "$M/f" 4096
done
echo TRACE-DONE
