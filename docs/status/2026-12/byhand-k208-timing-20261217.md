# K208 and timing runs on devel e34ed47b9 (2026-12-17)

Verdict: K208 `mounted.py` PASS both placements; `tests/test_k208_shrink_beside_fsync.py` FAIL 21/21 on its own "tested nothing" check (fixture defect, not slowness). K171, K249, K220, K282, K335, K338 PASS.

- Source: devel `e34ed47b9` (tree `e34ed47b9da0`), built on xefs2 (x86_64, 2 cpu, 2 GB, Fedora 42, gcc 15.2.1, py 3.13.13), TCP loopback, FUSE, one run at a time. K208 build: `make all tests/faults/efsd tests/faults/fullwait-client`; timing runs: the same with `EFS_FAULTS=1`.
- Stores under `/data1/efs/runs/<run>`, mounts under `/data1/efs/mounts/<run>`, both removed afterwards. Raw logs tarballs are outside Git: K208 sha256 `da79218a18a09fa5cfaba6774e97875a0497f7773de104a5f1ba820f459990c9`, timing runs `d52ed9a2392932aff7733ce77b8feae26c683d49d5e06d6eeb38bbdf96effa06`.

## K208

Command: `EFS_STORE_ROOT=<run>/store TMPDIR=<run>/tmp python3 scripts/evidence/k208/mounted.py together|split` (no cell argument).

| placement | ok lines | RED | wall |
|---|---|---|---|
| together | 33 | 0 | ~264 s |
| split | 33 | 0 | ~265 s |

Each placement's cleanup printed two `fusermount3 -u failed (efs-fuse exit None, users [pid])` lines (mounts a and b; 4 in all), the same lazy-unmount fallback as K282/K338; the mounts were gone afterwards.

`tests/test_k208_shrink_beside_fsync.py`, 18 runs six at a time (3 batches) then 3 alone: 21/21 rc=1, every one on "A logged 0 stale rounds, under N: the cell tested nothing" (single 21, large 21, chunk 21, burst 18, storm over 15, storm first 2 of 21). Longest stale-round pull 83 ms, longest fsync() 0.088 s over all runs; no round near 2,000 ms, so the two possible waits (writer-view wait removed by 0ac5c6451, K336 other-group lane wait) were not distinguished. The test prints per cell only the longest fsync and longest pull. The oracle for K208 is `mounted.py`; this test's fixture produces too few refused rounds on this build.

## Timing runs (EFS_FAULTS=1 build)

| row | command | result | wall per run |
|---|---|---|---|
| K171 | `tests/test_k171_close_slow_put.py` x5 | PASS x5 (close errno 0 after 20.0 s, report_ms 10010) | 23 s |
| K249 | `tests/test_k249_slot_put_mounted.py --work <TMPDIR>/efs-K249-N --out <new dir> --source-id e34ed47b9da0` x5 | PASS x5 ({'stored': 10}) | 6-8 s |
| K220 | `EFS_EVIDENCE_PORTS=19600-19699 scripts/evidence/k220/mount_check.py <tree> --check` x3 | PASS x3; six `mount -t`/fstab cells NOTRUN (need uid 0, ran as admin) | 4-5 s |
| K282 | `tests/test_k_repeat_shrink.py` x2 | PASS x2 (slowest ftruncate 0.13 s); plain umount both runs | 8 s |
| K335 | `scripts/evidence/k208/mounted.py together pinned` x3 | 0 RED x3 | 12 s |
| K338 | `tests/test_k338_hidden_write.py` x3 | PASS x3 (write waited 3.0 s, returned 131072); lazy-unmount fallback 2 lines per run (6 in all) | 16-17 s |

Limits: single host, no RDMA; remaining gates are K018 (RDMA, waiting for hosts) and the WSL2 `make -i test`.

## K018 RDMA concurrent run (2026-12-18): RED

Devel `866fc027a547`, tagged build `866fc027a547-d1be44a9`; members fcstor012 (node 1, leads both metadata groups), fcstor013, fcstor011, client fcstor006, slot 05, hardware `mlx5_2` (every efsd and efs-fuse printed `transport rdma: rdma on mlx5_2`). Command: `EFS_SESSION_ID=<id> M3=fcstor011 CL=fcstor006 SLOT=05 SEED=18 scripts/evidence/k018/rdma_gate.sh HEAD c1 build start mount small packed mix compact cold scan stop` from a clean worktree at the commit; host commands go through `scripts/evidence/k018/onhost-orcd.sh` (onhost.sh with the session id). Steps up to `compact` exit 0: 1,600 files packed, live 2,750,109,431 bytes, no errno to a writer, packer read/put/admit errors 0. `cold` failed on the reclaim counters: fcstor012 `ack_errors=1` (first gc-health line with it at 04:28:39Z during mix; delete/sweep/reap/scan errors and missing_exports 0; members 2 and 3 ack_errors=0). The counter is the fall-through of `host_gc_propose` (raft_host.c) for a failed command that is neither sweep nor reap; no log line names the command or rc. Cold read and scan did not run. One run, no rerun. Logs outside Git, sha256 `57e832fdd9a2b31f240768f15eb6dad0ddee312a1606bbbfae66bf5a77d6c69c`.
