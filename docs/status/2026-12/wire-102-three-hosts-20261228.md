# 1.0.2 joined head over a real wire: three hosts

**Verdict: PASS, 14 of 14 cells run (7 over RDMA, 7 over TCP). No failing line.** The cells added afterwards for the
final head (K602 listing, path lines) had one trial at `1029e4006ee3` (below); and passed on the final head `940b8f4070da`: 18 of 18 (section "Final 1.0.2 head"). Correctness only; no rate claim.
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

## Added cells: trial at `1029e4006ee3` (Dec 28), before K121's repair

The final-head run has the K602 listing and the path cell (held-send count). The K121 truncate cell was dropped after
this trial (tech lead): it cannot show the repair, and `tests/test_k121_late_truncate.py` in the release lists does.
Its trial figures stay below as the record of what ran; its code is in `4c2e9ef166`.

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

The trial's command, once per transport (`SRC_DIR` is unused with `WIRE_NEW=1`; the trial's driver still had the K121 cell); no `assert`, `abort`, `corrupt`,
`checksum mismatch`, `panic` or `fatal` line is in the trial's logs:

```
WIRE_NEW=1 WIRE_MOUNTS="fcstor006 fcstor005" \
WIRE_MEMBERS="fcstor005,172.16.223.59,/data1/12 fcstor006,172.16.223.60,/data1/12 fcstor007,172.16.223.61,/data1/12" \
python3 scripts/evidence/tests_transport/wire_run.py 1029e4006ee3-fc . rdma
```

| Added cell | What it does | PASS |
|---|---|---|
| `k602-listing` | A makes 10,000 kept names, then creates and removes others sorting among them while B lists the directory 5 times | every kept name once, no name twice, the other names differ between passes |
| `paths` | both mounts again with the path build's `efs-fuse`: 1 GiB written on A, strided 128 KiB reads on B | the two lines print, and over RDMA the held count is not 0 |

**Path lines** (`PATHS` in the run's output): the K594 line is the fault build's own count of held sends. The K401 line,
from the existing patch `scripts/evidence/k401/count_map.py`, is `efs: map <asks dropped> <pulls on a read thread>`:
**`efs: map 0 54` proves no path** (no counter for reads served by a read-ahead mapping exists; the cell passes on any
figures). No product counter was added. The other cells use the plain build.

## Final 1.0.2 head `940b8f4070da`: PASS, 18 of 18

Run once per transport on Dec 29, 09:40 to 10:08 UTC, driver at `822c27bd7a`, hosts shared, activity cluster, buffered
I/O, ports and member arguments as above. Logs: `~/efs/wire-940b8f4070da/{rdma,tcp}`.

| Cell | RDMA | TCP |
|---|---|---|
| `posix-core` | 218/218 | 218/218 |
| `durability` (persist prepare, remount, verify) | 27/27, 27/27 | 27/27, 27/27 |
| `posix-2client` | 72/72 | 72/72 |
| `4GiB-1M`, `4GiB-64K` (sha256 on the other mount) | equal | equal |
| `k401-reads` (1,500 random, 1,020 and 1,500 strided) | 0 differ | 0 differ |
| `k602-listing` (10,000 kept names, 5 passes) | 0 missing, 0 twice | 0 missing, 0 twice |
| `member-stop-write` | equal | equal |
| `paths`: stride 1,020 reads; K594 without copy / copied | 0 differ; 24561 / 15 | 0 differ; 0 / 0 |

Each run has four member starts (members 1, 2, 3, and member 2 again at the scripted restart) and 6 mounts;
each member log and mount log says `transport rdma` or `transport tcp` accordingly (member 1 prints it twice). The
busy writer beside `k401-reads` ended rc 0 (9280 MiB written over RDMA, 7360 MiB over TCP). No line with assert, abort, corrupt,
checksum, panic, fatal or segfault in the member or mount logs. Both `paths` runs print `efs: map 0 54`, which proves no
K401 path (see the trial). No process or mount left on the three hosts; holds released. Left: the logs above, stores
`wire-940b8f4070da-{rdma,tcp}` under `/data1/12` on the three hosts, mount directories under `/tmp/efs/mounts/` on
fcstor005 and 006, the build under `/data1/05/wire-940b8f4070da` on fcstor007.

### Build and members

Product commit `940b8f4070da34ca39c27d45e68668c52bf6c34b`, built on fcstor007 (Dec 29) with
`wire_build.sh src/940b8f4070da-tree 940b8f4070da`: `efsd` `85384e106d14`, `efs-fuse` `31c0f2ca03c7`; path build
`ad2a5873273f`, `4e9c0def4d54`; libfuse 3.18.3 from `~/efs/libfuse`.

| Member | Host | RDMA address | Store volume | Mount |
|---|---|---|---|---|
| 1 | fcstor003 | 172.16.223.57 | `/data1/12` | none |
| 2 | fcstor005 | 172.16.223.59 | `/data1/12` | B |
| 3 | fcstor006 | 172.16.223.60 | `/data1/12` | A |

The full sequence without the K121 cell, once over RDMA and once over TCP:

```
WIRE_MOUNTS="fcstor006 fcstor005" \
WIRE_MEMBERS="fcstor003,172.16.223.57,/data1/12 fcstor005,172.16.223.59,/data1/12 fcstor006,172.16.223.60,/data1/12" \
python3 scripts/evidence/tests_transport/wire_run.py 940b8f4070da SRC_DIR rdma
```

**To run it** (hosts held, no other preparation): in a screen on a host with the run hosts' CPU model (an fcstor host, never another:
node9901's build dies with SIGILL there)
`scripts/evidence/tests_transport/wire_build.sh TREE_REF COMMIT12`; copy `scripts/evidence/tests_transport/wire_member.sh`
and `scripts/evidence/tests_transport/wire_data.py` into `~/efs/wire-<commit12>/` as
`scripts_wire_member.sh` and `scripts_wire_data.py`; then on the controller
`python3 scripts/evidence/tests_transport/wire_run.py COMMIT12 SRC_DIR rdma` (and `tcp`), `SRC_DIR` holding that
commit's `tests/`. Another member set: `WIRE_MEMBERS="host,ib-address,volume host,... host,..."`; other mount hosts:
`WIRE_MOUNTS="A B"` (default fcstor006 and fcstor004); only the added cells: `WIRE_NEW=1`.
The full order ran once, at the final head (above). By reading the script before that run: the
`k401` file the path cell's strided reads use is written before the listing cell and no later step changes it; the busy
writer and the listing's writer are stopped before the member stop; the path cell remounts both clients after member 2
is back and writes its own file. A cell that stops on the script itself is NOTRUN and is run again alone. There is no ssh between the hosts, so the two-client suite's controller runs on the Mac
through the `orcd` wrapper (its short remote workers are not in screens; daemons, mounts and the other cells are).
Since Dec 29 ORCD scratch takes no new files (quota): the build is on the host's
`/data1/05/wire-<commit12>/`, and the binaries, `tests/posix`, logs and flags are in `~/efs/wire-<commit12>/`.

**Left.** Logs and `driver.log`: `~/orcd/scratch/efs/wire-71f6ff7dbf91/{rdma,tcp}`; tree and build log beside them.
Stores `wire-71f6ff7dbf91-{rdma,tcp}` under the volumes above, mount directories under `/tmp/efs/mounts/` on fcstor004
and 006. No process, screen or mount of this run is left.
The trial: logs under `~/orcd/scratch/efs/wire-1029e4006ee3-fc/{rdma,tcp}`, stores `wire-1029e4006ee3-fc-{rdma,tcp}`
under `/data1/12` on fcstor005 to 007; from the failed attempt, `~/orcd/scratch/efs/wire-1029e4006ee3` (its build) and
stores `wire-1029e4006ee3-{rdma,tcp}` under `/data1/12` on the same three hosts. Mount directories
`/tmp/efs/mounts/wire-1029e4006ee3-fc-{rdma,tcp}` on fcstor005 and 006. Holds released.
