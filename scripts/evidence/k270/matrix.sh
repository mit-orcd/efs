#!/bin/sh
# K270/K266 runs. In a directory holding scripts/evidence/k270/ and two built
# trees: stock (probe.py stock --stock) and probe (probe.py probe).
#   sh scripts/evidence/k270/matrix.sh > matrix.log 2>&1
# RDMA device in EFS_RDMA_DEV (default mlx5_0). Stores and mounts go under ./w-*
# and are removed after each run.
set -u
export EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0}
one() { # name tree transport cases [env...]
    name=$1 tree=$2 transport=$3 cases=$4; shift 4
    echo "== $name tree=$tree transport=$transport cases=$cases $*"; uptime
    env EFS_TRANSPORT=$transport "$@" timeout 900 python3 scripts/evidence/k270/run.py $tree "$PWD/w-$name" $cases $PERF
    echo "rc=$?"; uptime
    if [ -n "$PERF" ]; then
        for p in "w-$name"/*.perf; do
            echo "-- perf $name $(basename "$p")"
            perf report -i "$p" --no-children -g none --sort dso,sym --percent-limit 2 --show-nr-samples 2>/dev/null | grep -v '^$'
            perf report -i "$p" --no-children -g none --sort dso --percent-limit 1 2>/dev/null | grep '%'
            echo "-- callers of memmove/memcpy $(basename "$p")"
            perf script -i "$p" -F ip,sym 2>/dev/null | awk 'NF==0{if (take) print chain; take=0; n=0; next}
                { n++; if (n==1) { take = ($2 ~ /memmove|memcpy_avx|memcpy_erms/); chain=$2 } else if (take && n<=4) chain = chain " <- " $2 }' |
                sort | uniq -c | sort -rn | head -8
        done
    fi
    if [ -x "$HOME/bin/edelete" ]; then "$HOME/bin/edelete" --force --delete "$PWD/w-$name" >/dev/null; else rm -rf -- "$PWD/w-$name"; fi
}
if [ "${1:-}" = max ]; then
PERF=
one max4b probe rdma d4m MOUNT_K270_MAXREAD=1
elif [ "${1:-}" != follow-up ]; then
PERF=
one stock-rdma stock rdma a1,a1,a1,a8,a8,b,b,d4k,dun,drand,c
one probe-rdma probe rdma a1,a8,b,d4k,dun,drand,verify,c
one stock-tcp stock tcp a1,a1,a1,a8,a8,b,b
one probe-tcp probe tcp a1,a8,b
one iov probe rdma a1,a1,a1,b,b
one copy probe rdma a1,a1,a1,b,b MOUNT_K270_NO_REFS=1
one splice probe rdma a1,a1,a1,b,b MOUNT_K270_SPLICE=1
one max1 probe rdma d1m,d4m,a1
one max4 probe rdma d1m,d4m,a1 MOUNT_K270_MAXREAD=1
PERF=--perf
one perf-rdma stock rdma a1,a8,b,c
one perf-splice probe rdma b MOUNT_K270_SPLICE=1
one perf-tcp stock tcp a1
else
# follow-up: the repeat-read case with a span that stays cached, splice below the
# 1 MiB pipe limit, and perf again with a per-object breakdown.
PERF=
one b-stock-rdma stock rdma b,b,b
one b-probe-rdma probe rdma b
one b-stock-tcp stock tcp b,b,b
one b-iov probe rdma b,b,b
one b-copy probe rdma b,b,b MOUNT_K270_NO_REFS=1
one s512-iov probe rdma d512,d512,d512
one s512-splice probe rdma d512,d512,d512 MOUNT_K270_SPLICE=1
PERF=--perf
one p-rdma stock rdma a1,a8,b
one p-splice probe rdma d512 MOUNT_K270_SPLICE=1
one p-tcp stock tcp a1,a8
fi
echo MATRIX-DONE
