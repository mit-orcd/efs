#!/bin/bash
# k41_repeat.sh TREE OUT [RUNS]: serial runs (default 40) of tests/test_k41_packer_placement.py over rxe0 from the built tree TREE
# (make -j16 all tests/faults/efsd); logs, results.tsv and binary hashes go to OUT.
set -u
src=$1; out=$(mkdir -p "$2/tmp" && cd "$2" && pwd)
cd "$src"
sha256sum tests/faults/efsd efs-fuse efs-mgmt tests/test_k41_packer_placement.py > "$out/identity.txt"
uptime >> "$out/identity.txt"
printf 'run\trc\tseconds\tstep1_spares\tstep2_spares\tmember_proof_lines\n' > "$out/results.tsv"
for i in $(seq 1 "${3:-40}"); do
    t0=$(date +%s.%N)
    TMPDIR="$out/tmp" EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 MEMBER_PROOF=1 \
        timeout 300 python3 tests/test_k41_packer_placement.py > "$out/run-$i.log" 2>&1
    rc=$?
    secs=$(echo "$(date +%s.%N) - $t0" | bc)
    spare=$(sed -n 's/^1b\..*(\([0-9]*\) spare batches released).*/\1/p' "$out/run-$i.log")
    spare2=$(sed -n 's/^2\..*(\([0-9]*\) spare batches released).*/\1/p' "$out/run-$i.log")
    proof=$(grep -c '^MEMBER-TRANSPORT .*transport rdma: rdma on rxe0' "$out/run-$i.log")
    printf '%s\t%s\t%.1f\t%s\t%s\t%s\n' "$i" "$rc" "$secs" "${spare:--}" "${spare2:--}" "$proof" >> "$out/results.tsv"
done
echo done >> "$out/identity.txt"
