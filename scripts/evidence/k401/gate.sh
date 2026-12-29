#!/bin/bash
# K401 gate, on the client host. gate.sh OUT ROUNDS SECONDS NAME=TREE...
# The members run the first tree's efsd; each cell runs once per tree per round, the trees alternating, each on a
# fresh mount. MEMBERS="ip:port ..." (first is the seed), cluster already started and empty. One JSON line per run
# in OUT/runs.jsonl: client CPU seconds per delivered GiB, fragment GETs per delivered GiB, member disk bytes.
# Round 0 is a discarded warm pass (members' page cache cannot be dropped). The cell order rotates by round.
# In pieces, so the client host can be given back between them: FIRST=r runs rounds r..ROUNDS, KEEP=1 uses the
# cluster and file an earlier piece left (no mkfs, no fill), ONLY="cell ..." picks cells. MOUNTS=n: n mounts read
# at once, each running the cell; bytes and reads are their sum, the times their mean (max: the largest).
set -euo pipefail
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${RDEV:-mlx5_2} # node9900: RDEV=mlx5_0 MROOT=/data1/efs/mounts
OUT=$1 ROUNDS=$2 SECS=$3
shift 3
TREES=("$@")
BASE=${TREES[0]#*=}
read -ra M <<<"${MEMBERS:?}"
SEED=${M[0]}
W=${LOGDIR:-/tmp/efs/logs/k401-gate} # node9900: a directory under its run
MNT=${MROOT:-/tmp/efs/mounts}/${RUN:-k401-gate}
SPAN=$((16 << 30))
CLK=$(getconf CLK_TCK)
mkdir -p "$W" "$MNT" "$OUT"
cc -O2 -Wall -Wextra -Werror -pthread "$(dirname "$0")/cells.c" -o "$OUT/cells"

FUSE_PID=
mnt() { # tree
    ! mountpoint -q $MNT || { echo "$MNT already mounted" >&2; exit 1; }
    "$1/efs-fuse" "$SEED" $MNT -f >$W/fuse-${MNT##*/}.log 2>&1 </dev/null &
    FUSE_PID=$!
    for _ in $(seq 300); do mountpoint -q $MNT && return; kill -0 $FUSE_PID; sleep 0.1; done
    return 1
}
unmnt() { fusermount3 -u $MNT; wait $FUSE_PID; FUSE_PID=; }
trap 'for m in $MNT $MNT-*; do ! mountpoint -q $m || fusermount3 -u $m || true; done' EXIT
counters() { # fragment GETs and disk read bytes, summed over the members
    for m in "${M[@]}"; do "$BASE/efs-mgmt" io-stats "$m"; done |
        awk '$1=="get_chunk"{split($2,a,"=");g+=a[2]} $1=="disk_read"{split($3,a,"=");d+=a[2]} END{printf "%.0f %.0f\n",g,d}'
}
ticks() { awk '{print $14+$15}' /proc/$FUSE_PID/stat; }
all_ticks() { local p t=0; for p; do t=$((t + $(FUSE_PID=$p; ticks))); done; echo $t; }

if [ -z "${KEEP:-}" ]; then
formed=
for _ in $(seq 120); do "$BASE/efs-mgmt" raft-mkfs "$SEED" >>"$OUT/mkfs.log" 2>&1 && { formed=1; break; }; sleep 0.5; done
[ -n "$formed" ] || { tail -3 "$OUT/mkfs.log"; exit 1; }
mnt "$BASE"
"$OUT/cells" fill $MNT/big $SPAN # a pattern cells checks on every read
unmnt
echo filled
fi

# name mode readers block-or-stride-or-streams [span in MiB, default the whole file]
# The 1 MiB, 16-reader over 8 GiB and 64 MiB re-read cells are K265's earlier gate arms; 2 and 4 streams on one
# descriptor and the strided ones are wave 819/847's.
CELLS=(
    "seq-r1-4k seq 1 4096" "seq-r8-4k seq 8 4096" "seq-r32-4k seq 32 4096"
    "seq-r1-32k seq 1 32768" "seq-r8-32k seq 8 32768" "seq-r32-32k seq 32 32768"
    "seq-r1-64k seq 1 65536" "seq-r8-64k seq 8 65536"
    "abandon-r32 abandon 32 0"
    "stride-2 stride 1 2" "stride-4 stride 1 4" "stride-8 stride 1 8" "stride-12 stride 1 12" "stride-20 stride 1 20" "stride2-12 stride2 1 12"
    "rand-r1-128k rand 1 0" "rand-r32-128k rand 32 0" "rand1m-malloc-r8 rand1m 8 0"
    "streams2-1fd streams 1 2" "streams4-1fd streams 1 4" "streams5-1fd streams 1 5" "streams8-1fd streams 1 8" "streams9-1fd streams 1 9" "streams17-1fd streams 1 17"
    "stride-12h stridekib 1 1600" "slow21 sparse 1 21"
    "seq-r1-1m seq 1 1048576" "seq-r8-1m seq 8 1048576" "seq-r16-1m seq 16 1048576" "seq-r32-1m seq 32 1048576"
    "seq-r16-1m-8g seq 16 1048576 8192" "reread-64m seq 1 1048576 64"
    "shuf-r1-128k shuffle 1 131072"
)
cell() { # round tree-name tree name mode readers arg span-MiB
    local g0 d0 c0 g1 d1 c1 out
    local n=${MOUNTS:-1} i pids=() base=$MNT fpids=()
    for i in $(seq $n); do
        [ $n = 1 ] || MNT=$base-$i
        mkdir -p $MNT; mnt "$3"; fpids[i]=$FUSE_PID
    done
    MNT=$base
    read -r g0 d0 <<<"$(counters)"
    c0=$(all_ticks "${fpids[@]}")
    for i in $(seq $n); do
        [ $n = 1 ] || MNT=$base-$i
        "$OUT/cells" "$5" $MNT/big $((${8:-$((SPAN >> 20))} << 20)) "$SECS" "$6" $([ "$7" = 0 ] || echo "$7") >$W/cells-$i.json &
        pids+=($!)
    done
    MNT=$base
    for i in "${pids[@]}"; do wait $i; done
    out=$(python3 -c '
import json,sys
a=[json.load(open(f)) for f in sys.argv[1:]]
j={k:sum(x[k] for x in a) for k in ("bytes","reads","gib_s","stream_reads")}
j.update({k:sum(x[k] for x in a)/len(a) for k in ("seconds","p50_ms","p99_ms","stream_ms")},max_ms=max(x["max_ms"] for x in a),mounts=len(a))
print(json.dumps(j))' $(for i in $(seq $n); do echo $W/cells-$i.json; done))
    c1=$(all_ticks "${fpids[@]}")
    read -r g1 d1 <<<"$(counters)"
    for i in $(seq $n); do
        [ $n = 1 ] || MNT=$base-$i
        FUSE_PID=${fpids[i]}; unmnt
    done
    MNT=$base
    # count_map.py and waits_patch.py trees only: each mount's exit line, summed; absent without the patch
    out=$(python3 -c 'import json,re,sys
j=json.loads(sys.argv[1]); m=[x for f in sys.argv[2:] for x in re.findall(r"efs: map (\d+) (\d+)$",open(f).read(),re.M)]
if m: j.update(map_drops=sum(int(a) for a,b in m),read_map_pulls=sum(int(b) for a,b in m))
w=[x for f in sys.argv[2:] for x in re.findall(r"efs: waits (\d+) (\d+)$",open(f).read(),re.M)]
if w: j.update(waits_fetched=sum(int(a) for a,b in w),waits_blocked=sum(int(b) for a,b in w))
print(json.dumps(j))' "$out" $(for i in $(seq ${MOUNTS:-1}); do [ ${MOUNTS:-1} = 1 ] && echo $W/fuse-${MNT##*/}.log || echo $W/fuse-${MNT##*/}-$i.log; done))
    python3 -c '
import json,sys
j=json.loads(sys.argv[1]); r,tree,cell=sys.argv[2:5]; g0,g1,d0,d1,c0,c1,clk=map(float,sys.argv[5:12])
gib=j["bytes"]/2**30
j.update(round=int(r),tree=tree,cell=cell,client_cpu_s_per_gib=(c1-c0)/clk/gib,gets_per_gib=(g1-g0)/gib,
         disk_bytes_per_byte=(d1-d0)/j["bytes"])
print(json.dumps(j))' "$out" "$1" "$2" "$4" $g0 $g1 $d0 $d1 $c0 $c1 $CLK >>"$OUT/runs.jsonl"
    tail -1 "$OUT/runs.jsonl"
}
if [ -n "${ONLY:-}" ]; then
    all=("${CELLS[@]}"); CELLS=()
    for c in "${all[@]}"; do [[ " $ONLY " != *" ${c%% *} "* ]] || CELLS+=("$c"); done
    [ ${#CELLS[@]} = $(wc -w <<<"$ONLY") ] || { echo "unknown cell in ONLY" >&2; exit 1; }
fi
n=${#CELLS[@]}
for r in $(seq "${FIRST:-0}" "$ROUNDS"); do
    for i in $(seq 0 $((n - 1))); do
        read -r name mode readers arg span <<<"${CELLS[$(((i + r * (n > 6 ? 6 : 1)) % n))]}"
        for k in $(seq 0 $((${#TREES[@]} - 1))); do
            t=${TREES[$(((k + r) % ${#TREES[@]}))]}
            cell "$r" "${t%%=*}" "${t#*=}" "$name" "$mode" "$readers" "$arg" "$span"
        done
    done
done
echo GATE-DONE
