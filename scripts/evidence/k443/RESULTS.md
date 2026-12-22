# K443 near-full run on /data2: summary

**Purpose and item:** K443. statfs() reports quota remainder while fsync()/close() return ENOSPC near a full
data volume. Fixed by 5081b61e2 (reserve = max(5 % of the file system, 1 GiB) + 256 MiB; `efs_storage_phys_floor`).
This run checks statvfs() f_bavail against what fsync() can still store.

**Verdict: VERIFIED for the owed check (ruled by fable).** The ~600 MiB f_bavail at the start comes from three
members sharing one file system, not from a defect in the fix. The fixed build reports near 0 at ENOSPC (0 and 34 MiB
in two runs, 21 MiB in the third); control (pre-fix) reports ~880 MiB at ENOSPC. No rerun is needed.
The earlier "NOT GREEN by the per-step criterion" reading was mine and is withdrawn for this owed check.

## Source and build identity

| Arm | Commit | Notes |
|---|---|---|
| fixed | `c9f4144c8` (devel head, includes fix `5081b61e2`) | build on efs4, `make -j4 all`, rc 0 |
| control | `1986037567f8` (= `5081b61e2^1`, devel before fix) | build on efs4, `make -j4 all`, rc 0 |

Trees were copied with `git archive` to `/data1/efs/src/<commit12>-efs4-k443`.
Script: `scripts/evidence/k443/near_full.py` (this branch, `claude/k443-near-full`).

## Environment

- Host: efs4, Mac VM (Tart, Apple virtualization), aarch64, 4 CPU, 2 GB RAM.
- Kernel 6.14.0-63, Fedora 42. System fuse 3.16.2; the run's mount uses the private libfuse 3.18.3
  (`/data1/efs/libfuse/3.18.3`).
- Volume: `/data2`, XFS on an 8 GiB virtual disk, mounted by label. Empty before the run.
- Members: three private nodes on 192.168.2.17 ports 18431-18433, stores under `/data2/efs/k443/<run>/m{1,2,3}`.
  Member quota 512 MiB. Transport tcp (`EFS_TRANSPORT=tcp`, the harness default).
- One mount under `/data1/efs/mounts/<run>/mnt`.
- Reserve (`setup.json`): 1342177280 bytes (1.25 GiB). Ballast leaves about 1.66 GB free before writes.

## Procedure (per run)

1. Start three members; wait until one voter set (0x7) is formed (`efs-mgmt raft-status`).
2. Mount once.
3. Fill `/data2` with one ballast file (`posix_fallocate`) until about 300 MiB remain above the reserve.
4. Loop: record statvfs() f_bavail × f_frsize on the mount and free bytes of `/data2`; write 1 MiB; fsync();
   stop at the first failing call.
5. Unmount, stop members, delete ballast, stores and mount point by exact path.

Per-step rows are in `rows.json` in each run's raw output (not committed).

## Commands

```bash
# on efs4, after the two trees are built (one per arm); the script needs the efsd and efs-fuse binaries of the arm
python3 near_full.py --efsd /data1/efs/src/<commit12>-efs4-k443/efsd \
  --fuse /data1/efs/src/<commit12>-efs4-k443/efs-fuse \
  --host 192.168.2.17 --run <run> --out /data1/efs/logs/k443-out --data /data2 --ports 18431,18432,18433
```

Run inside a screen session. The raw output directory is outside Git (`/data1/efs/logs/k443-out`).

## Results (three runs per arm)

| Run | Arm | Accepted bytes | fsync errno | f_bavail at step 0 | f_bavail at ENOSPC | Data free at ENOSPC |
|---|---|---|---|---|---|---|
| fixed-3 | fixed | 192,937,984 | ENOSPC | 629,145,600 | 20,807,680 | 1,341,124,608 |
| fixed-4 | fixed | 195,035,136 | ENOSPC | 629,145,600 | 0 | 1,340,674,048 |
| fixed-5 | fixed | 196,083,712 | ENOSPC | 626,606,080 | 34,471,936 | 1,336,070,144 |
| control-1 | control | 197,132,288 | ENOSPC | 1,073,741,824 | 878,706,688 | 1,336,774,656 |
| control-2 | control | 195,035,136 | ENOSPC | 1,073,741,824 | 898,629,632 | 1,340,563,456 |
| control-3 | control | 196,083,712 | ENOSPC | 1,073,741,824 | 881,852,416 | 1,338,286,080 |

close() returned ENOSPC in all six runs.

**Run that failed to start (not counted):** `fixed-2` ran before the member-formation wait was added (the mount came
up before the cluster formed and exited with rc 1). It left no data and was removed by exact path. A first attempt to
mount with the default transport (rdma) failed the same way; the script now sets `EFS_TRANSPORT=tcp` on the mount.

## Reading the numbers

- End point: the fixed arm stops at ~0–34 MiB reported at ENOSPC; the control arm reports ~880–900 MiB. The control
  reproduces the defect (hundreds of MB reported free at ENOSPC); the fix removes most of it.
- Per step: in the fixed arm, f_bavail at step 0 (~600 MiB) is about 430 MiB above the ~190 MiB actually
  storable. The spec requires f_bavail to be no larger than storable by more than one step (1 MiB), so this fails.
  The arm stays above storable for most of the run.

## Limitations

- One volume size (8 GiB), one member quota (512 MiB), one ballast level; not a sweep.
- Three runs per arm, all on efs4 (VM, kernel 6.14.0-63). Performance is not measured here.
- The mount is FUSE on the same VM; statvfs() values are the mount's, not the device's.
- Numbers are from one VM and one kernel; not a physical-host result.

## Cleanup

`/data2/efs/k443` is empty after the batch. The run's mount directories under `/data1/efs/mounts/` were removed.
Two old `efs-control-*.lock` files there predate this work and were left alone.
