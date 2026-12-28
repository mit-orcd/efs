# Scripts behind the A11 measurements of December 18, 2026

Each result page and the scripts it used. No Makefile recipe runs any of them.

## Client call profiling

Results: [a11-client-20261218.md](../../../results/stage3/a11-client-20261218.md).

- `scripts/evidence/a11_client/a11_client_client.sh`
- `scripts/evidence/a11_client/a11_client_fsync_probe.gdb`
- `scripts/evidence/a11_client/a11_client_matrix.sh`
- `scripts/evidence/a11_client/a11_client_member.sh`
- `scripts/evidence/a11_client/a11_client_sample.sh`
- `scripts/evidence/a11_client/a11_client_summarize.py`
- `scripts/evidence/a11_client/a11_client_workload.py`
- `scripts/evidence/a11_client/a11_client_wrap.c`
- `scripts/evidence/a11_client/a11_client_wrap_analyze.py`
- `scripts/evidence/a11_client/a11_client_wrap_build.sh`
- `scripts/evidence/a11_client/a11_client_wrap_matrix.sh`
- `scripts/evidence/a11_client/a11_client_wrap_member.sh`
- `scripts/evidence/a11_client/a11_client_wrap_mounts.sh`
- `scripts/evidence/a11_client/a11_client_wrap_stop.sh`

## Checksum cost

Results: [a11-csum-20261218.md](../../../results/stage3/a11-csum-20261218.md), [a11-csum-options-20261218.md](../../../results/stage3/a11-csum-options-20261218.md).

- `scripts/evidence/a11_csum/a11_csum.c`
- `scripts/evidence/a11_csum/a11_csum.sh`
- `scripts/evidence/a11_csum/a11_csum_live_summary.py`

## Fragment sizes and small writes

Results: [a11-frag-20261218.md](../../../results/stage3/a11-frag-20261218.md).

- `scripts/evidence/a11_frag/test_a11_frag_geometry.c`
- `scripts/evidence/a11_frag/test_a11_frag_io.py`
- `scripts/evidence/a11_frag_census.py`
- `scripts/evidence/a11_frag_collect.sh`
- `scripts/evidence/a11_frag_damage.py`
- `scripts/evidence/a11_frag_map.py`
- `scripts/evidence/a11_frag_pairs.py`
- `scripts/evidence/a11_frag_reduce.py`
- `scripts/evidence/a11_frag_run_faults.sh`
- `scripts/evidence/a11_frag_run_pairs.sh`
- `scripts/evidence/a11_frag_run_put.sh`
- `scripts/evidence/a11_frag_settled_cohort.py`
- `scripts/evidence/a11_frag_settled_live.py`
- `scripts/evidence/a11_frag_settled_seed.sh`
- `scripts/evidence/a11_frag_steadycost_live.py`
- `scripts/evidence/a11_frag_steadycost_reduce.py`

## Largest-piece writeback

Results: [a11-mixed-20261218.md](../../../results/stage3/a11-mixed-20261218.md).

- `scripts/evidence/a11_mixed/bench.py`
- `scripts/evidence/a11_mixed/fault_client.py`
- `scripts/evidence/a11_mixed/fault_live.py`
- `scripts/evidence/a11_mixed/live.py`
- `scripts/evidence/a11_mixed/mixed_bench.py`
- `scripts/evidence/a11_mixed/reduce_mixed.py`

## K365 on real members

Results: [a11-proof-write-20261218.md](../../../results/stage3/a11-proof-write-20261218.md).

- `scripts/evidence/a11_proof_write/bench.py`
- `scripts/evidence/a11_proof_write/build-min.sh`
- `scripts/evidence/a11_proof_write/check_matrix.py`
- `scripts/evidence/a11_proof_write/diag-build.sh`
- `scripts/evidence/a11_proof_write/fault-build.sh`
- `scripts/evidence/a11_proof_write/fault_client.py`
- `scripts/evidence/a11_proof_write/fault_live.py`
- `scripts/evidence/a11_proof_write/followup-build.sh`
- `scripts/evidence/a11_proof_write/instrument.py`
- `scripts/evidence/a11_proof_write/largest_comparison.py`
- `scripts/evidence/a11_proof_write/live.py`
- `scripts/evidence/a11_proof_write/piece_hist.sh`
- `scripts/evidence/a11_proof_write/protection_census.py`
- `scripts/evidence/a11_proof_write/reduce.py`
- `scripts/evidence/a11_proof_write/table.py`
- `scripts/evidence/a11_proof_write/variants.py`

## Ordinary Linux programs

Results: [a11-tools-20261218.md](../../../results/stage3/a11-tools-20261218.md).

- `scripts/evidence/a11_tools/bench.py`
- `scripts/evidence/a11_tools/build_tools.sh`
- `scripts/evidence/a11_tools/inputs.py`
- `scripts/evidence/a11_tools/instrument_io.py`
- `scripts/evidence/a11_tools/live_tools.py`
- `scripts/evidence/a11_tools/owner_table.py`
- `scripts/evidence/a11_tools/read_tools.py`
- `scripts/evidence/a11_tools/reduce_read_tools.py`
- `scripts/evidence/a11_tools/reduce_tools.py`
- `scripts/evidence/a11_tools/tools_bench.py`
- `scripts/evidence/a11_tools/variants.py`
