# 1.0.2 joined head over a real wire: three hosts

**Verdict: PASS, 14 of 14 cells run (7 over RDMA, 7 over TCP). No failing line.** The three cells added afterwards for the
final head had one trial at `1029e4006ee3` (below); they have not run on the final head. Correctness only; no rate claim.
For 1.0.2: K594, K598, K603 and K401 together with the members and mounts on different hosts.

- Tested: `claude/102-decided` `71f6ff7dbf91` (tree `src/71f6ff7dbf91-tree`), plain build (no fault build), built once on
  the shared home. sha256: `efsd` `bc3cca11084b`, `efs-fuse` `f8b3eef7c93a`.
- Hosts, shared, activity cluster: member 1 (seed) fcstor003, member 2 fcstor004, member 3 fcstor006; mount A on
  fcstor006, mount B on fcstor004. `mlx5_2` on `ibs1f0` (172.16.223.x). Stores `/data1/12/<run>` (003, 006) and
  `/data1/14/<run>` (004), members `--quota 40G --writers 2`. Ports 25141-25143 (RDMA), 25151-25153 (TCP). Buffered I/O.
- Transport: each of the 3 member logs and 4 mount logs of a run says `transport rdma: rdma on mlx5_2` in the RDMA run
  and `transport tcp (EFS_TRANSPORT=tcp)` in the TCP run. No line with assert, abort, corrupt, checksum or panic in them.

| Cell | RDMA | TCP |
|---|---|---|
| `posix_suite.py --suite core`, mount A | 218/218 | 218/218 |
| `posix_persist.py` prepare, unmount, mount, verify | 27/27, 27/27 | 27/27, 27/27 |
| `posix_2client.py --remote`, A fcstor006, B fcstor004 | 72/72 | 72/72 |
| 4 GiB `dd bs=1M` on A, `dd bs=1M` and sha256 on B | equal | equal |
| 4 GiB `dd bs=64K` on A, `dd bs=64K` and sha256 on B | equal | equal |
| 128 KiB reads of a 1 GiB file on B while A rewrites another file: 1,500 random, 1,020 and 1,500 strided | 0 differ | 0 differ |
| 4 GiB write on A, member 2 SIGTERM and start in it; sha256 on B | equal | equal |

Member stop: SIGTERM asked at 1 GiB written; the writer waits at 2 GiB for member 2 to have exited (rc 0) and for its
new start to be launched, then goes on. Exit to new start: 4 s (RDMA), 7 s (TCP). The writer saw no error and `fsync`
returned 0. The restarted member was not separately waited for or checked beyond the read on B matching.

**Limits.** One run per transport. The cells show content and results, not which path ran: no counter shows that K594's
held send or K401's read-ahead mapping was taken, and K603's small appends are only what the suites do. The hosts
carried other sessions' load.

**Reproduce** the table: the scripts as at `c7bcb8507b5a` (the run below adds cells), the tree built as
`~/orcd/scratch/efs/wire-<commit12>/tree` (`make libfuse && make efsd efs-fuse efs-mgmt`).

## Three added cells: trial at `1029e4006ee3` (Dec 28), before K121's repair

A trial of the driver for the final 1.0.2 head, one run of each cell over RDMA and one over TCP. Members on fcstor005,
006 and 007, mount A on 006, mount B on 005, store volume `/data1/12` on each; 005 and 006 were shared with other
sessions' tests. Driver `4c2e9ef166` with `WIRE_NEW=1`. Built on fcstor007: `efsd` `af03706d12bd`, `efs-fuse`
`647e79d780c8`; path build `ea37ca231099`, `ba2cc6e0bc21`. An earlier attempt ran no cell: trees built on node9901
(another CPU, `-march=native`) died with SIGILL at `--init-cluster`, so build on a host of the run's CPU model.

| Cell | RDMA | TCP |
|---|---|---|
| `k602-listing` | PASS: 5 passes, 10,000 kept names each, none missing or twice; 2,030 other names created, 1,980 removed | PASS: the same; 2,314 created, 2,264 removed |
| `k121-truncate` | **before-figure:** 0 of 64 chunks differ on either mount; 186 `fsync()`ed chunk writes, 22 after the last shrink | **before-figure:** the same figures |
| `paths` | ran: held sends `without copy=24570 copied=6`; `efs: map 0 54`; 1,020 strided reads, 0 differ | ran: `without copy=0 copied=0` (no RDMA sends); `efs: map 0 54`; 0 differ |

**K121:** this code does not have the repair and the cell still found no difference. The cell therefore did not
reproduce the loss, and a pass of it on the repaired head does not show the repair. The loss needs a truncate whose
caller was told it failed and whose first copy is applied later (`tests/test_k121_late_truncate.py` on the repair branch
holds that copy with `EFS_FAULT_HOLD_REQUEST_FILE`); this cell injects no fault and its truncates all succeed, so it is
a regression guard only.

The trial's command, once per transport (`SRC_DIR` is unused with `WIRE_NEW=1`); no `assert`, `abort`, `corrupt`,
`checksum mismatch`, `panic` or `fatal` line is in the trial's logs:

```
WIRE_NEW=1 WIRE_MOUNTS="fcstor006 fcstor005" \
WIRE_MEMBERS="fcstor005,172.16.223.59,/data1/12 fcstor006,172.16.223.60,/data1/12 fcstor007,172.16.223.61,/data1/12" \
python3 scripts/evidence/tests_transport/wire_run.py 1029e4006ee3-fc . rdma
```

| Added cell | What it does | PASS |
|---|---|---|
| `k602-listing` | A makes 10,000 kept names, then creates and removes others sorting among them while B lists the directory 5 times | every kept name once, no name twice, the other names differ between passes |
| `k121-truncate` | A writes whole 1 MiB chunks of a 64 MiB file, each `fsync()`ed, while B cuts it to 32 MiB + 5,000 and grows it back 40 times; A pauses, B does the last cut and grow, A writes every third chunk; both mounts compare | size 64 MiB; chunks written after the last cut exact; others their last `fsync()`ed content below the cut and zeros above |
| `paths` | both mounts again with the path build's `efs-fuse`: 1 GiB written on A, strided 128 KiB reads on B | the two lines print, and over RDMA the held count is not 0 |

**Path lines** (`PATHS` in the run's output): the K594 line is the fault build's own count. The K401 line, from the
existing patch `scripts/evidence/k401/count_map.py`, is `efs: map <asks dropped> <pulls on a read thread>`: **it shows
the counts only and does not prove that the K401 path was taken** (no counter for reads served by a read-ahead mapping
exists; the cell passes on any figures). No product counter was added. The other cells use the plain build.

**To run it** (hosts held, no other preparation): in a screen on a host with the run hosts' CPU model (an fcstor host)
`scripts/evidence/tests_transport/wire_build.sh TREE_REF COMMIT12`; copy `scripts/evidence/tests_transport/wire_member.sh`
and `scripts/evidence/tests_transport/wire_data.py` into `~/orcd/scratch/efs/wire-<commit12>/` as
`scripts_wire_member.sh` and `scripts_wire_data.py`; then on the controller
`python3 scripts/evidence/tests_transport/wire_run.py COMMIT12 SRC_DIR rdma` (and `tcp`), `SRC_DIR` holding that
commit's `tests/`. Another member set: `WIRE_MEMBERS="host,ib-address,volume host,... host,..."`; other mount hosts:
`WIRE_MOUNTS="A B"` (default fcstor006 and fcstor004); only the three added cells: `WIRE_NEW=1`. There is no ssh between the hosts, so the two-client suite's controller runs on the Mac
through the `orcd` wrapper (its short remote workers are not in screens; daemons, mounts and the other cells are).

**Left.** Logs and `driver.log`: `~/orcd/scratch/efs/wire-71f6ff7dbf91/{rdma,tcp}`; tree and build log beside them.
Stores `wire-71f6ff7dbf91-{rdma,tcp}` under the volumes above, mount directories under `/tmp/efs/mounts/` on fcstor004
and 006. No process, screen or mount of this run is left.
The trial: logs under `~/orcd/scratch/efs/wire-1029e4006ee3-fc/{rdma,tcp}`, stores `wire-1029e4006ee3-fc-{rdma,tcp}`
under `/data1/12` on fcstor005 to 007; from the failed attempt, `~/orcd/scratch/efs/wire-1029e4006ee3` (its build) and
stores `wire-1029e4006ee3-{rdma,tcp}` under `/data1/12` on the same three hosts. Mount directories
`/tmp/efs/mounts/wire-1029e4006ee3-fc-{rdma,tcp}` on fcstor005 and 006. Holds released.
