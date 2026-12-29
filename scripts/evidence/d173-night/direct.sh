#!/bin/bash
set -eu
: "${EFS_STORE_ROOT:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
make -j12 efsd efs-mgmt efs-bench > ../build.log 2>&1 || { tail -35 ../build.log; exit 1; }
sha256sum efsd efs-bench efs-mgmt
for trial in bench mgmt close; do
    rc=0
    timeout 900 python3 -u tests/test_d173_direct.py "$trial" > "../$trial.log" 2>&1 || rc=$?
    echo "$trial rc=$rc"
    tail -24 "../$trial.log"
done
