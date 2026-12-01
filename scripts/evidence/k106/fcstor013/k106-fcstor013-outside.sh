#!/bin/bash
# k106-fcstor013-outside.sh <dir>: the `make test` commands that need a mount or the RDMA device, which fail inside the
# network namespace of k106-fcstor013-net.sh, one at a time outside it on <dir>/tree. test_declaration_gate is left
# out: outside the namespace it listens on a port the kernel chooses.
D=$1; cd $D/tree; export EFS_FUSE_PREFIX=$D/fuse2 LD_LIBRARY_PATH=$D/fuse2/lib TMPDIR=$D/tmp EFS_EVIDENCE_PORTS=20000-20099 EFS_RDMA_DEV=mlx5_0
pass=0 fail=0
run() { local s=$(date +%s) o; o=$(timeout -k 20 600 "$@" 2>&1 </dev/null); local rc=$?; echo "rc=$rc $(( $(date +%s)-s ))s $*"
  if [ $rc = 0 ]; then pass=$((pass+1)); else fail=$((fail+1)); grep -E 'Assert|Error|FAIL' <<<"$o" | tail -4 | cut -c1-250; fi; }
for t in k38_swept_hint_live k190_swept_base_live client_stop client_ready stop_dirty_drain; do run python3 tests/test_$t.py; done
run ./tests/test_rdma_xprt
for c in normal interrupt tcp-violation deadline burst burst-asym churn; do run ./tests/test_rdma_segmented $c; done
echo "OUTSIDE pass=$pass fail=$fail"
