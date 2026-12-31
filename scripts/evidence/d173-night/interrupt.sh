#!/bin/bash
set -eu
: "${EFS_STORE_ROOT:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
binary=${1:-tests/faults/efsd}
make -j12 "$binary" efs-mgmt efs-bench > ../build.log 2>&1 || { tail -35 ../build.log; exit 1; }
sha256sum "$binary" efs-bench efs-mgmt
trial() {
    local rc=0
    timeout 760 python3 -u tests/test_d173_interrupt.py "$1" --base "$2" --binary "$binary" > "../$1.log" 2>&1 || rc=$?
    echo "$1 rc=$rc"
    tail -15 "../$1.log"
}
trial kill 24610
trial transfer 24620
trial image 24630
