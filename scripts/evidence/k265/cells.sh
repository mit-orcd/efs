#!/bin/bash
# K265: random and mixed read cells, devel against the branch. ORCD, fcstor. Members: landing.sh start/stop with
# SUF=k265c. Trees $S/<commit>-k265c: a copy of the commit's tree with count_cache.py applied.
#   cells.sh build DEVEL HEAD            (client host; also builds the load program from K401's cells.c in HEAD's tree,
#                                         copied to $S/<head>-k265c/cells.c, with a block size for its random mode)
#   OUTNAME=.. CELLS=".." ROUNDS=3 cells.sh client RUN DEVEL HEAD SEED "MEMBER..."
#   In pieces: FIRST=r runs rounds r..ROUNDS; KEEP=1 uses the cluster and files an earlier piece left (no mkfs, no fill).
set -euo pipefail
S=$HOME/orcd/scratch/efs
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=${RDEV:-mlx5_2}   # node9900: RDEV=mlx5_0 MROOT=/data1/efs/mounts
case $1 in
build)
    for c in $2 $3; do
        t=$S/$c-k265c
        (cd $t && python3 scripts/evidence/k265/count_cache.py)
        make -C $t FUSE_ROOTS=$HOME/efs/libfuse -j32 all efsd > $t/build.log 2>&1
        echo "commit=$c efs-fuse=$(sha256sum $t/efs-fuse | cut -c1-16) host=$(hostname -s)" | tee $t/build.id
    done
    H=$S/$3-k265c
    python3 - $H/cells.c <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
for a, b in (('if (strcmp(mode, "seq"))\n        block', 'if (strcmp(mode, "seq") && strcmp(mode, "rand"))\n        block'),
             ('? 8 * CHUNK : CHUNK;', '? 8 * CHUNK : block;'),
             ('((span - len) / CHUNK) * CHUNK;', '((span - len) / len) * len;')):
    assert s.count(a) == 1, a
    s = s.replace(a, b)
open(p, "w").write(s)
PY
    cc -O2 -Wall -Wextra -Werror -pthread $H/cells.c -o $H/cells
    ;;
client)
    run=$2 D=$S/$3-k265c H=$S/$4-k265c SEED=$5 MEMBERS=$6
    OUT=$H/${OUTNAME:-cells1}; M=${MROOT:-/tmp/efs/mounts}/$run; CLK=$(getconf CLK_TCK); SECS=15
    mkdir -p $OUT $M
    findmnt -rn $M && { echo "$M already mounted" >&2; exit 1; }
    mnt() {
        $1/efs-fuse $SEED $M -f > $OUT/fuse.log 2>&1 < /dev/null & FUSE_PID=$!
        for _ in $(seq 300); do mountpoint -q $M && return 0; kill -0 $FUSE_PID; sleep 0.1; done
        return 1
    }
    unmnt() { fusermount3 -u $M; wait $FUSE_PID; }
    stats() { for m in $MEMBERS; do $D/efs-mgmt io-stats $m; done | awk '$1=="get_chunk"{split($2,a,"=");g+=a[2]}END{printf "%.0f\n",g}'; }
    if [ -z "${KEEP:-}" ]; then
        $D/efs-mgmt raft-mkfs $SEED
        mnt $D
        $H/cells fill $M/big $((16 << 30))  # patterns cells checks on every read
        $H/cells fill $M/hot $((64 << 20))
        unmnt
    fi
    big=$((16 << 30)) hot=$((64 << 20))
    all=($D $H); for c in ${MORE:-}; do all+=($S/$c-k265c); done; n_t=${#all[@]}   # MORE="commit ..": more trees, in rotation
    # name: load(s), each "file span readers block"; mode is rand but for the mixed cell's sequential half
    for r in $(seq ${FIRST:-1} ${ROUNDS:-3}); do
        for cell in ${CELLS:-c128-8 c128-32 c4-8 c4-32 h128-8 h128-32 h4-8 h4-32 mix}; do
            for k in $(seq 0 $((n_t - 1))); do
                t=${all[$(((k + r - 1) % n_t))]}; name=${t##*/}; name=${name%-k265c}; if [ $t = $D ]; then name=devel; fi
                mnt $t; g0=$(stats)
                n=${cell##*-}
                case $cell in
                c128-*) a=$($H/cells rand $M/big $big $SECS $n 131072) b= ;;
                c4-*)   a=$($H/cells rand $M/big $big $SECS $n 4096) b= ;;
                h128-*) a=$($H/cells rand $M/hot $hot $SECS $n 131072) b= ;;
                h4-*)   a=$($H/cells rand $M/hot $hot $SECS $n 4096) b= ;;
                mix)    $H/cells seq $M/big $big $SECS 16 1048576 > $OUT/seq.json & SP=$!
                        a=$($H/cells rand $M/hot $hot $SECS 16 131072); wait $SP; b=$(cat $OUT/seq.json) ;;
                esac
                g1=$(stats); unmnt
                rdc=$(grep -o 'efs: rdc .*' $OUT/fuse.log | tail -1)
                python3 -c '
import json,sys
a,b,cell,r,tree,g0,g1,rdc=sys.argv[1:9]
a=json.loads(a); b=json.loads(b) if b else None
gib=(a["bytes"]+(b["bytes"] if b else 0))/2**30
c=[int(x) for x in rdc.split()[2:6]]
o=dict(cell=cell,round=int(r),tree=tree,gib_s=a["gib_s"],gets_per_gib=round((float(g1)-float(g0))/gib,1),
       copy_hit=c[0],copy_miss=c[1],acq_hit=c[2],acq_miss=c[3])
if b: o["seq_gib_s"]=b["gib_s"]
print(json.dumps(o))' "$a" "$b" $cell $r $name $g0 $g1 "$rdc" | tee -a $OUT/runs.jsonl
            done
        done
    done
    echo CLIENT_DONE
    ;;
esac
