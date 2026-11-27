#!/bin/bash
# RDMA unit tests that need a device, on a built tree:
#   bash rdma_tests.sh SOURCE_DIR OUT_DIR DEVICE
# Each runs under its 30 s budget (tests/budgets.tsv). Logs go to OUT_DIR.
src=$1 out=$2
export EFS_RDMA_DEV=$3 EFS_TRANSPORT=rdma
mkdir -p "$out" && cd "$src" || exit 1
n=0
run() {
    n=$((n + 1))
    start=$(date +%s.%N)
    timeout -k 5 30 "$@" > "$out/$n.log" 2>&1
    rc=$?
    printf '%s\trc=%s\t%.1fs\t%s\t%s\n' "$n" "$rc" "$(echo "$(date +%s.%N) - $start" | bc)" "$*" \
        "$(grep -m3 -E 'NOTRUN|FAIL|PASS|OK' "$out/$n.log" | tr '\n' ' ' | cut -c1-200)" | tee -a "$out/summary.tsv"
}
run ./tests/test_rdma_xprt
for mode in normal interrupt tcp-violation deadline burst burst-asym churn; do
    run ./tests/test_rdma_segmented "$mode"
done
run ./tests/test_declaration_gate
for t in reply_budget progress_ready arena gid setup_reentry handler_alignment handoff registry_probe trace memcheck fork_poller; do
    run python3 "tests/test_rdma_$t.py"
done
# These two set EFS_TRANSPORT themselves or are hardware-free.
unset EFS_TRANSPORT
run python3 tests/test_transport_select.py
run python3 tests/test_qualify_rdma_live.py
