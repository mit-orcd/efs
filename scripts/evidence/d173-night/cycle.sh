#!/bin/bash
# Both drivers use the same binaries and disjoint ports and stores.
set -eu
: "${EFS_STORE_ROOT:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
make -j12 efsd efs-mgmt > ../build.log 2>&1 || { tail -40 ../build.log; exit 1; }
sha256sum efsd efs-mgmt
rc=0
for arg in direct wrapper; do
    opts=(--base 24640)
    if [ "$arg" = wrapper ]; then opts=(--base 24650 --wrapper); fi
    result=0
    timeout 900 python3 -u tests/test_d173_cycle.py "${opts[@]}" > "../$arg.log" 2>&1 || result=$?
    echo "$arg rc=$result"
    tail -24 "../$arg.log"
    if ((result)); then rc=$result; fi
done
exit "$rc"
