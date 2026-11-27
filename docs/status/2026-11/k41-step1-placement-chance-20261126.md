# K41 test step 1: one batch can miss node 6 (Nov 26 2026)

Verdict: **test defect in the step-1 assertion; not fixed.** A retry was tried, failed when forced and is backed out.
The packer's ring keeps node 6, and placement is not skewed. K41's status is unchanged. Blocks alpha: no.

**Failure** (another session's RDMA dry run, fstor007, devel `6ede10a1e`, build `dade73e1d`, 10 reps): rep 2 failed
`assert probes >= 1` in `tests/test_k41_packer_placement.py` after step 1a passed; reps 1 and 3 to 10 passed.
Member logs and stores were removed with the run, so rep 2's segment placements are not known. Logs and
`results.tsv`: shared home `~/efs-artifacts/s6-20261124/k41-rep2/`; `k41-packer-placement-2.log` sha256
`4401abc40943a93cf01db670fb23b7413f9baaeedac17e6fc0626ddb52608aaf`.

So rep 2 is not reconstructed: a chance miss fits it, and nothing left from it can show one.

**The ring keeps node 6** (read from code at `21f9cdf5d`):

- `pk_group` ([packer.c](../../../src/server/packer.c)) copies the member table, applies the K41 liveness marks, and
  then the fault `EFS_FAULT_PACK_PLACE_DOWN=6` clears node 6's mark. `pack_ring`
  ([placement.c](../../../src/common/placement.c)) drops only marked or skipped members, and `skip` starts empty for
  each segment.
- The heartbeat probes a copy of that table and writes its marks back into it ([cluster.c](../../../src/server/cluster.c),
  `heartbeat_thread`, `server_heartbeat_apply_locked`). Step 1a requires nodes 1, 2, 3 and 5 to mark node 6, so every
  node that can lead a group has node 6 in its table.
- A pass that copied the table before node 6 joined is not a path here: files are packed 20 s after their write
  (shorter only above 50 % store use), and rep 2's surviving log has node 6 added at 07:40:11.6, marked down at
  23.6, and ends at 31.3. That its connections from 31.06 are the packing is an inference.

**Placement is not skewed.** On the ring {1,2,3,5,6} a segment takes three consecutive members from a hashed start,
so three starts of five include node 6. [k41_miss_rate.c](../../../scripts/evidence/fb/k41_miss_rate.c) runs the
product function over 2,000,000 batches of time-keyed ids (Mac, Apple cc; command in its header): node 6 is in
0.59991 / 0.59999 of segments, and a batch misses it in 2.560 % (4 segments) and 1.013 % (5 segments), the
uniform values. At those rates at least one miss in 10 reps has a 23 % / 10 % chance, so one in 10 is not evidence
of a higher rate. The nine passing reps logged 25 failed probes over 44 segments (0.57).

**Retry tried, backed out.** Step 1 packing further batches until node 6 failed a probe, forced to write a second
batch, failed 4 of 4 with EIO (chunk placed on nodes 6, 2, 4 with 4 stopped and 6 silent: no quorum). It is backed
out; the test still fails on a rare miss, as before. The 4 unforced runs of the retry tree passed.

Forced runs: fstor007, Nov 26, base `6ede10a1e` plus the diff to `a40ac6f97` (its test and `k41_forced_miss.py`),
2 runs with `EFS_TRANSPORT` unset and 2 with `rdma` on `mlx5_0`; `python3 scripts/evidence/fb/k41_forced_miss.py . 10 4
tests/k41_forced_step1.py --step1`, then the file it writes. `--step1` applies only to a tree with the retry. Outputs:
shared home `~/efs-artifacts/r2-20261126-w/k41-*forced*.out`, sha256 prefixes `914303f1b953`, `db654463bf0e`,
`15ea5fc15cfe`, `fd1fda4ecb48`; the member and mount logs of each of these runs are beside them in
`k41-logs/<run>/`, all listed in `r2-20261126-w/SHA256SUMS` (sha256 `ad8951189967…`). The client's mount log of each run names chunk nodes 6, 2, 4 and ends in "no quorum" or
"cannot reach EC quorum"; why no spare took the dead members' fragments was not traced.

Reproduce the unforced test on a built Linux tree: `python3 tests/test_k41_packer_placement.py` (RDMA:
`EFS_TRANSPORT=rdma EFS_RDMA_DEV=<HCA>`). `EFS_K41_KEEP=1` keeps the work directory; remove it with
`edelete --force --delete`.
