#!/bin/bash
# Run in the checked out source, in a private, retained run directory.
set -eu
: "${EFS_STORE_ROOT:?}" "${TMPDIR:?}" "${EFS_EVIDENCE_PORTS:?}"
export EFS_TEST_KEEP_WORK=1 EFS_TRANSPORT=tcp PYTHONDONTWRITEBYTECODE=1
out=$PWD/..
units=(d173_wire d173_hello d173_discovery_mode d173_tool_refusal d173_data_gate d173_identity d173_delegation declaration_gate snap_import_host snap_import_pump)
bins=("${units[@]/#/tests\/test_}")
make -j12 efsd efs-mgmt efs-bench tests/faults/efsd "${bins[@]}" > "$out/build.log" 2>&1 || { tail -60 "$out/build.log"; exit 1; }
sha256sum efsd efs-mgmt tests/faults/efsd efs-bench
run() {
    local name=$1 rc=0
    shift
    timeout 600 "$@" > "$out/$name.log" 2>&1 || rc=$?
    printf '%s rc=%s\n' "$name" "$rc"
    grep -E 'NOTRUN|^FAIL' "$out/$name.log" || :
    if ((rc)); then tail -25 "$out/$name.log"; fi
}
for x in "${bins[@]}"; do run "${x##*/}" "$x"; done
for x in d173_lifecycle d173_refusal_table d173_full_member_only declaration_gate_handler err_values make_test_recipe apply_unsupported d173_start_order d173_shutdown_barrier server_processes; do
    run test_$x.py python3 tests/test_$x.py
done
run test_d173_refusals.py python3 tests/test_d173_refusals.py --no-mount
run docs-check make docs-check
echo 'part2 finished'
