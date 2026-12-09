# Test daemon stores under `EFS_STORE_ROOT` (December 8, 2026)

**Purpose.** `AGENTS.md` ("EFS backing storage") requires every daemon store,
test fixtures included, on the host's data volume. On devel `make test` could
not pass that way. **Verdict:** the harness part is VERIFY on
`claude/harness-store-root`; the tree is not green on either host (reds below
that devel also has). Not merged.

## What was wrong

- `tests/faults/harness.py` refused any storage under `/data1`.
- `scripts/qualify.py` refused stores under `/data1/efs`, `runs/` included;
  `tests/test_qualify_driver.py` failed there with "private harness stores may
  not live under /data1/efs".
- On one host AppArmor refused FUSE mounts under `/data1/efs/runs`
  (`fusermount3: mount failed: Permission denied`), where devel's fixtures put
  mounts beside stores. The host's local rule was changed at 16:55 local time on
  December 8, between the runs below and not by this work.

## What changed

`tests/store_root.py` takes the run's store directory from `EFS_STORE_ROOT`.
It accepts `/data1/efs/runs/<run>` and `/data1/NN` on the mounted data volume
and refuses everything else, tmpfs, NFS and an unset variable. The fixtures
(`tests/k33_daemons.py`, `tests/live/ticket_put.py`, `tests/faults/harness.py`,
`tests/posix/posix_expiry.py --private`) put stores there, link them from the
test's work directory, and keep mount points under `TMPDIR`. Tests that start
`efsd` themselves take the same root. `EFS_TEST_STORAGE_TMPDIR` is gone.
`scripts/qualify.py` now refuses only the part of `/data1/efs` outside `runs/`.

## Reproduction

On a Linux host with FUSE, as the account that owns `/data1/efs`, in a copy of
the tree (`git archive <commit>`):

```sh
mkdir /data1/efs/runs/$RUN
mkdir -p $HOME/tmp-$RUN
make test-bins
EFS_STORE_ROOT=/data1/efs/runs/$RUN TMPDIR=$HOME/tmp-$RUN make -i test
EFS_STORE_ROOT=/data1/efs/runs/$RUN TMPDIR=$HOME/tmp-$RUN EFS_TEST_TARGET=test-long EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh
```

For devel (before), drop `EFS_STORE_ROOT` and set `TMPDIR` to a directory under
`/data1/efs/runs/$RUN`; for the old way set `TMPDIR` under `$HOME`. Remove the
run directory afterwards with `edelete --force --delete`.

To check where stores land, a scratch copy had one line added at the top of
`main()` in `src/server/efsd.c` that appends `argv`, the parent's command line
and the working directory to a log; every store argument must start with the
store root.

## Results

Hosts: amd (32 threads, ext4 home, XFS on a consumer NVMe at `/data1`, soft RoCE) and
nuc (8 threads, `/data1` on a SATA disk). Loopback TCP or `auto` transport,
O_DIRECT stores, 1 GiB quota per member. Builds carry no git metadata. Base is
devel `1f28b0e28`; the change is `3e489c065`, then `db2f7264d` (two tests only).
Both hosts ran other work at times, amd heavily (load up to 80).

| Run | amd `make -i test` | amd `test-long` (278) | nuc `make -i test` | nuc `test-long` (278) |
| --- | --- | --- | --- | --- |
| devel, `TMPDIR` on `/data1` | 7 failed | 23 failed | 2 failed | 1 failed |
| devel, `TMPDIR` in `$HOME` | 0 failed | not usable, see below | 0 failed | 28 failed |
| change | 1 failed | 21 failed | 1 failed | 2 failed |

- devel on `/data1`, `make test`: both hosts fail the harness self-test and
  `test_qualify_driver.py`. amd also fails the five mounted tests
  (`test_k38_swept_hint_live`, `test_k190_swept_base_live`,
  `test_k90_unmount_enospc`, `test_k102_removed_inode_flush`,
  `test_b6_room_claimant`; before the AppArmor change).
- change, `make test`: only `test_k33_setup.py` (a stub cluster without the new
  mount directory), fixed in `db2f7264d` and passing on both hosts.
- change, `test-long`: `test_make_test_summary_runner.py` inherited
  `EFS_STORE_ROOT`, fixed in `db2f7264d` and passing on both hosts. The whole
  targets were not run again on `db2f7264d` or after merging devel.
- nuc's other red, `test_k122_same_chunk.py`, fails on devel too.
- amd's other 20 reds: 18 are also in devel's `/data1` run (disk and load
  deadlines: `test_k122_same_chunk` ×5, `test_k190_unmount_hold`,
  `test_k190_wave skew`, `test_k236_cross_mount` ×2, `test_k41_packer_placement`,
  `test_k131_rename_open`, `test_k128_utimens_writer`,
  `test_k54_member_down_fence`, `test_k38_shared_chunk_pressure`,
  `test_d4_plateau`, `test_k192_mknod_burst`, `test_report_stepdown`,
  `test_k148_dead_coordinator`). `test_k136_utimens_lanes` and
  `test_k236_cross_mount --fence-receipt-restart` were not; each then passed
  3/3 on the change and 3/3 on devel.
- amd old-way `test-long`: 225 failed because the home file system had too
  little headroom and `efsd` refused to start ("cannot establish safe
  headroom"). An earlier old-way run that day (devel plus the logging line) had
  2 failures.
- nuc's old-way `test-long` ran under outside load (4294 s against 1154 s).
- Store audit, change, `test` and `test-long` on both hosts: every `efsd` store
  was under the store root except the deliberate refusal case of
  `test_direct_io_required.py`, a root on its own no-O_DIRECT mount whose
  backing directory is under the store root.
- Without the variable: `EFS_STORE_ROOT is not set: ...` and no daemon starts.

## Limitations

- `test_k54_member_down_fence.py` step (i) checks the returned member's seal
  without the wait that step (ii) has; it failed here on devel and on the
  change. Not changed.
- Evidence scripts under `scripts/evidence/` that override the cluster's
  `start()`, and manual tests under `tests/live/` with their own paths, were not
  converted or run.
- Not run: RDMA hardware, ORCD numbered slots (checked by the self-test only),
  `scripts/qualify.py` against a live cluster, sanitizers.
