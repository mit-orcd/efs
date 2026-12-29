#!/bin/bash
set -eu
: "${EFS_STORE_ROOT:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
make -j12 tests/faults/efsd efs-mgmt tests/test_query_disk tests/test_d173_data_gate > ../build.log 2>&1 || { tail -35 ../build.log; exit 1; }
sha256sum tests/faults/efsd efs-mgmt
check() {
    local name=$1 rc=0
    shift
    timeout 600 "$@" > "../$name.log" 2>&1 || rc=$?
    echo "$name rc=$rc"
    tail -12 "../$name.log"
}
check test_d173_data_gate tests/test_d173_data_gate
check test_query_disk tests/test_query_disk
check spread python3 -u tests/test_d173_spread_dir.py
check spread-full python3 -u tests/test_d173_spread_dir.py --full
