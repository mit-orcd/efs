#!/bin/bash
# K238/K270 merge gate on amd: mounted cases, head and base alternating, then eight readers over soft RoCE.
#   RUN=<dir under /data1/efs/runs> RIP=<rxe0 netdev address> gate_mounted.sh WORK
# WORK holds built trees head/ base/ (make all tests/faults/efsd) and probe/ (head with the placed-receive counter,
# built with AddressSanitizer); mounts and logs go to WORK/m, member stores to /data1/efs/runs/$RUN/s.
W=$(cd "$1" && pwd); H=$(cd "$(dirname "$0")" && pwd); L=$W/log
export STORE_ROOT=/data1/efs/runs/${RUN:?}/s TMPDIR=$W/m
mkdir -p "$STORE_ROOT" "$TMPDIR" "$L" || exit 2
RDMA="EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 EFS_K263_IP=${RIP:?}"
clean() { find "$STORE_ROOT" -mindepth 1 -maxdepth 1 -exec "$HOME/bin/edelete" --force --delete {} \; > /dev/null; }
paired() { # label transport-settings tree case
    mkdir -p "$W/$3/scripts/evidence/k270" && cp "$H/gate_stores.py" "$H/gate_readers.py" "$W/$3/scripts/evidence/k270/"
    ( cd "$W/$3" && env $2 timeout 1800 python3 scripts/evidence/k270/gate_stores.py scripts/evidence/k263/paired_cases.py "$4" ) > "$L/$1-$3-$4.log" 2>&1
    echo "$1 $3 $4 rc=$? load=$(cut -d' ' -f1 /proc/loadavg)"; clean
}
for case in a b d t dd; do for t in head base; do paired tcp EFS_TRANSPORT=tcp $t $case; done; done
for case in dd a b d t; do for t in head base; do paired rdma "$RDMA" $t $case; done; done
readers() { # label tree extra-settings phase...
    local label=$1 t=$2 extra=$3; shift 3
    mkdir -p "$W/$t/scripts/evidence/k270" && cp "$H/gate_stores.py" "$H/gate_readers.py" "$W/$t/scripts/evidence/k270/"
    ( cd "$W/$t" && env $RDMA $extra timeout 3600 python3 scripts/evidence/k270/gate_stores.py scripts/evidence/k270/gate_readers.py "$@" ) > "$L/readers-$label.log" 2>&1
    echo "readers $label rc=$? $(grep -h '^RESULT' "$L/readers-$label.log")"; clean
}
mkdir -p "$W/asan"
readers probe-asan probe "ASAN_OPTIONS=log_path=$W/asan/r:detect_leaks=0 PASSES=2 MIB=64" healthy flap dead
echo "asan reports: $(ls "$W/asan" | wc -l)"
echo MOUNTED-DONE
