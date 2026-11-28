# K41 test step 1: one batch can miss node 6 (Nov 26 2026)

Verdict: **test defect in the step-1 assertion; fixed Nov 28** (next section; 40 of 40 on amd over `rxe0`). The slower
step-2 runs seen there are fixed too (the section after it): a forced miss proves the new path; 20 further runs show
no regression but none of them took it.
The packer's ring keeps node 6, and placement is not skewed. K41's status is unchanged. Blocks alpha: no.

## Fix: spare batches written before the faults (Nov 28 2026)

Purpose: step 1 of the packer placement test must not fail only because no segment happened to be placed on the
silent member. Test change only (`tests/test_k41_packer_placement.py`, commit `617d19104`); no product change.

- Nothing more can be written once two members are gone (below), so four spare batches of 24 files (16 KiB) are
  written before the faults and held open. The packer skips a file with an open handle.
- Step 1 waits for its first batch. While placement has never chosen node 6 (no failed placement probe), it closes
  one spare batch and waits for that one, at most four times. The bound is a count, not a time.
- Every step-1 check (three fragments on running members, nothing degraded) covers the segments of the released
  batches, and step 3 reads their files back.

This is not strictly deterministic: segment ids are time-based. A miss now needs every segment of five batches to
miss node 6; with 21 segments at a 0.4 miss chance each that is about 4 in 10^9.

Proof, amd (Ubuntu 26.04, Linux 7.0.0-43, gcc 15.2.0, 32 CPUs, NVMe ext4), software RDMA `rxe0`, mount in the
foreground as the test does it, source `git archive 617d19104`, `make -j16 all tests/faults/efsd`:

- 40 serial runs: **40 of 40 PASS**, each with eight member and mount lines `transport rdma: rdma on rxe0`. Run 2
  needed one spare batch (the old failure, met by chance). 37 runs took 49.8 to 52.4 s. Runs 23, 32 and 36 took
  70.7 to 71.4 s, over the 65 s line in `tests/budgets.tsv` (the runner lists such a run `OVERBUDGET`; its status
  does not change): step 2, which that commit did not touch, needed a second batch there (changed next section). The
  unchanged test showed the same before: 71 s in repetitions 2 and 7 of the ten in the [T4 OR series](t4-or-rerun-20261128.md).
- Forced miss (scratch copy of the test that treats the first two waits as a miss,
  `if (probes and released >= 2) or released == SPARES:`): PASS, 13 segments, 2 spare batches, 52.7 s.
- Product mutation (scratch copy only): in `src/server/packer.c`, `while (!pk_probe(nodes, count, dest[i])) {`
  made `while (0 && !pk_probe(nodes, count, dest[i])) {`, so the packer no longer replaces a destination that fails
  its placement probe. The test FAILS: `placement never chose node 6 in 21 segments, 4 spare batches`.
- Binaries (SHA-256): `tests/faults/efsd` `775702998d28ca02210c00f2b3456e7b3fd902ea3a80272bd48315228cd31392`,
  `efs-fuse` `b2b55342f960245399452d7481fa6ea0e6b3aac5e9bc0e7b1ed9b87ab59e721b`.
- Logs: `/Users/mike/efs-artifacts/test-followups-20261128/k41-40/` and `mut-probe.log` beside it (`SHA256SUMS`
  in that folder).

Reproduce (ports are chosen by the kernel; remove OUT afterwards):

```sh
bash scripts/evidence/fb/k41_repeat.sh . OUT 40
```

## Step 2 releases the spare batches step 1 left (Nov 28 2026)

Step 2 needs a segment that node 6 refuses. Without one it wrote another batch and waited the 20 s pack age again.
It now first closes a spare batch step 1 still holds (already old enough to pack) and writes a new batch only when
none is left. It still stops after four written batches, and every step-2 check covers the released segments too.
Test change only (commit `a15f902f7`); `k41_repeat.sh` now records the spare batches of both steps.

Same host and build recipe, source `git archive c092d1693` (devel `af91becf4` merged), over `rxe0`:

- 20 serial runs: **20 of 20 PASS**, 49.8 to 52.2 s, eight transport lines each. No run missed in step 1 or step 2,
  so these runs did not exercise the new path.
- Forced step-2 miss (scratch copy with `if (refused and spare2 >= 2) or rounds == 4:` for the step-2 loop's exit):
  PASS, 13 segments in 1 written batch and 2 spare batches released, 51.4 s. Transport set to `rxe0` by environment;
  this run logged no per-member transport lines.
- Binaries (SHA-256): `tests/faults/efsd` `0e760ae3c9c8292d82aae18f40bb632160ac4810b0faa1eb42ef9b87e8bb97f8`,
  `efs-fuse` `cc988a7736cbcb4c4aaf3ca3efafa8b3efa338478e0df60b042a841deccbc331`.
- Logs: `/Users/mike/efs-artifacts/test-followups-20261128/round3-wave149/out/` (`k41-20/`, `k41-forced-step2.log`).

Reproduce: `bash scripts/evidence/fb/k41_repeat.sh . OUT 20`.

## The failure and why placement was not the cause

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
out; the test went on failing on a rare miss until the Nov 28 fix above. The 4 unforced runs of the retry tree passed.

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
