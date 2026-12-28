#!/usr/bin/env bash
set -euo pipefail
l=/tmp/efs/logs/7255fc82bc37/a11_proof_write_1218
sha256sum "$l/k365-write-backup.c" "$l/gate-source.c"
for pair in diag16:16384 decision:102400; do
    group=${pair%:*}
    size=${pair#*:}
    phase=diag16
    if [ "$group" = decision ]; then phase=diag-decision; fi
    for transport in tcp rdma; do
        attempt=2
        for variant in k365 gate16; do
            path="$l/a11_proof_write_${group}_${transport}_${attempt}/$transport-$phase-$size-1-1-$variant.log"
            printf '%s\n' "$transport $size one-writer $variant finishing-piece bytes count"
            awk '/A11_PIECE / {for(i=1;i<=NF;i++) if($i~/^piece=/) {split($i,a,"="); counts[a[2]]++}} END {for(k in counts) print k,counts[k]}' "$path" | sort -n
        done
    done
done
