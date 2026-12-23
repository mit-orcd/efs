# K256: where the time of one create goes (Dec 23, 2026)

Purpose: a 1.1 measurement on [K256](../k/K256.md). On fcstor006, 8 processes took about 50 ms for each
`open(O_CREAT)` (158 files a second, wave 1785). Verdict: **measured, explained; no code changed.**

## Answer

In one directory, creates run one at a time, so N processes wait in line behind about 7 ms per `open()`; that 7 ms is
two Raft commits in a row (create the file, then register it as open), mostly waiting on log `fdatasync()` on one
NVMe shared by three members. It is not a timer, not a server queue and not the fault build.

## Result

Medians of three rounds (two for one arm); range in brackets. "Leaders" is the member leading each of the two
metadata groups; the mount is on member 1 in every run.

| processes | directory | leaders | files/s fault | files/s plain | `open()` mean / p99 ms (plain) |
|---|---|---|---|---|---|
| 1 | one | 1, 1 | 144 (144-144), n=2 | 143 (142-143) | 7.0 / 8.4 |
| 1 | one | 1, 2 | 151 (134-152) | 134 (131-135) | 7.5 / 9.5 |
| 8 | one | 1, 1 | 144 (143-145) | 144 (144-146) | 55 / 58 |
| 8 | one | 1, 2 | 156 (153-157) | 156 (155-158) | 51 / 57 |
| 32 | one | 1, 1 | 144 (144-146) | 145 (144-145) | 218 / 228 |
| 32 | one | 1, 2 | 154 (153-157) | 156 (155-156) | 203 / 216 |
| 8 | one each | 1, 1 | 936 (934-938) | 944 (934-954) | 8.5 / 16 |
| 8 | one each | 1, 2 | 816 (815-836) | 822 (812-834) | 9.7 / 17 |

- **One directory:** the rate does not rise with processes, and no member ever serves more than one create at a time
  (mean 0.5, maximum 1, at 8 and 32 processes). With a directory each, up to 8 are served together. The holder is
  most likely the kernel's lock on the parent directory, which `open(O_CREAT)` takes; the client was not traced.
- **The amd figure** (about 710 files/s, 8 threads, Dec 6) used a directory per thread and wrote 4 KiB
  (`scripts/evidence/k256/create_rate.py`); it does not compare with one directory.
- **Inside one `open()`** (one process, leaders 1, 1, sample spans): two LOOKUPs and a GETATTR, about 0.2 ms together;
  CREATE_RETAINED, about 3.5 ms; then the session command LEASE_EDGE_DEFERRED, about 3.4 ms. The `open()` returns
  about 25 µs after that last request ends (in 90 to 93 % of 200 traced calls; the rest end on a delegation request).
- **Inside the create** (leader): ReadIndex, admission and reply under 0.01 ms; append (`host_propose`) about 2 ms;
  wait for commit and apply about 1.1 ms. `close()` is 0.015 ms.
- **The drive.** Bare 4 KiB `fdatasync()`: 0.26 ms with one writer, median 1.4 to 1.6 ms with six writers (three
  members have a Raft log and a KV WAL each on this drive). The daemons' own log syncs averaged 1.2 to 1.4 ms with
  one create at a time. A file costs about 5 Raft log syncs on each member with one directory and about 1 with a
  directory each (group commit).
- **No round-number wait.** Followers' inbox age (about 1.0 to 1.3 ms) spreads over the same range as their syncs;
  nothing sits at a tick.
- With leaders 1, 2 and one process, some runs send one LOOKUP per `open()` to the other member at about 1 ms
  instead of 0.05 ms (134 against 151 files/s). Not traced further.

## For 1.1 (not done)

One commit in `open()` instead of two (the open lease carried by the create entry) would remove about 3.4 of 7 ms;
the gain in one directory is an estimate from these stages, not measured. No K row for it was found (K pages searched
for "lease edge", "adopt", "commits per open").

## Method

- Source: devel `047622f79d04` plus `scripts/evidence/k256/create_steps_patch.py` (timing only) and the driver
  `create_steps.py` of `72d503694`. Binaries (sha256, first 16): `efsd` `3e926c5eba317873`, `tests/faults/efsd`
  `40095096306126ff`, `efs-fuse` `edfe82476eb5a1c4`; gcc 11.5.0, private libfuse 3.18.3. The mount is the plain
  `efs-fuse` in both arms: "fault" and "plain" differ in `efsd` only.
- Host: fcstor006 held alone, EPYC 7402P (24 CPUs), RHEL 9.8, kernel 5.14.0-687.39.1. Three members and the mount on
  this host, **TCP**; its RDMA devices (`mlx5_0` Ethernet, `mlx5_2` InfiniBand, both active) were not used. All
  three stores on one drive: KCD6XLUL7T68 NVMe, xfs, `/data1/02`. Buffered. 8 GiB quota per member.
- Load average at start / end: series 0.00 / 0.56 (1 min; 15 min 3.95 / 4.02), third round 0.20 / 1.16
  (15 min 3.77 / 3.73). No other `efsd` or `efs-fuse` on the host.
- Each run: a new cluster; leaders placed with `raft-step-down`; 8 s of `open(O_CREAT|O_EXCL)` + `close()`; one
  fdatasync probe per series. The daemons ran with `EFS_BATCH_OBS=1` and one timing line per client request.
- 47 of 48 runs: in the first series 17 runs failed at set-up with "no free port left in 19800..19899" (the script's
  port range was too small); the third round, with 19000-19999, filled them but for one (fault, 1 process, one
  directory, leaders 1, 1, round 2).

Reproduce (tree built with the patch: `make all efsd tests/faults/efsd`):

```
python3 scripts/evidence/k256/create_steps_patch.py TREE
EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/data1/NN/<run>/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts/<run> \
EFS_EVIDENCE_PORTS=19000-19999 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib64 \
python3 scripts/evidence/k256/create_steps.py TREE OUT.jsonl --rounds 3 --seconds 8
python3 scripts/evidence/k256/create_steps.py --fsync /data1/NN/<run>/tmp
```

Raw data: `~/orcd/scratch/efs/047622f79d04-k256s/` on ORCD, `run-fcstor006.jsonl` (sha256 `4610a7fea891ec08`),
`run3-fcstor006.jsonl` (`c6ff61a1436cc776`) and their `.log` files. The hold is released; run directories
`/data1/02/k256s-*` on fcstor006 and fcstor003 are kept.
