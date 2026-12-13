#!/bin/sh
# K369 mounted create storm, head against devel, on one host. Build each commit in /data1/efs/src/<commit>
# (make efsd efs-fuse efs-mgmt tests/faults/efsd), copy the four binaries to /data1/efs/bin/<commit>/ (the fault
# build as efsd-faults) and this directory's storm.py beside each tree, then: storm.sh RUN HEAD DEVEL
set -u
R=/data1/efs/runs/$1
mkdir -p "$R"
export EFS_STORE_ROOT="$R" EFS_EVIDENCE_PORTS=21000-21999 EFS_EVIDENCE_REUSE=1
FORCED="--seconds 240 --faults EFS_FAULT_L0_BYTES=2097152 EFS_FAULT_MEMTABLE_BYTES=262144 --stall 40:20 130:60"
for arm in natural forced; do
    for c in "$2" "$3"; do
        out=/data1/efs/logs/$c/$1/$arm
        mkdir -p "/data1/efs/logs/$c/$1"
        if [ "$arm" = natural ]; then extra="--seconds 600"; else extra="$FORCED"; fi
        echo "== $arm $c $(date -u +%T)"
        (cd "/data1/efs/src/$c" && timeout 1500 python3 scripts/evidence/k369/storm.py --bin "/data1/efs/bin/$c" \
            --out "$out" $extra > "/data1/efs/logs/$c/$1/$arm.out" 2>&1)
        echo "rc=$? $(tail -1 "/data1/efs/logs/$c/$1/$arm.out" | cut -c1-900)"
    done
done
echo DONE
