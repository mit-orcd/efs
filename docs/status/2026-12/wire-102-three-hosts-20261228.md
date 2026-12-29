# 1.0.2 joined head over a real wire: three hosts

**Verdict: PASS, 14 of 14 cells run (7 over RDMA, 7 over TCP). No failing line.** The three cells added afterwards for the
final head (below) are NOT RUN. Correctness only; no rate claim.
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

## Prepared for the final 1.0.2 head (with K121): NOT RUN

On the tech lead's word the same cells run once more on that head, with three more. Nothing below has run on a mount
over hosts; the new checks ran on the Mac against one local directory standing for both mounts, where each passes and
fails on a planted fault (a kept name removed; a byte after and a byte before the last shrink changed).

| Added cell | What it does | PASS |
|---|---|---|
| `k602-listing` | A makes 10,000 kept names, then creates and removes others sorting among them while B lists the directory 5 times | every kept name once, no name twice, the other names differ between passes |
| `k121-truncate` | A writes whole 1 MiB chunks of a 64 MiB file, each `fsync()`ed, while B cuts it to 32 MiB + 5,000 and grows it back 40 times; A pauses, B does the last cut and grow, A writes every third chunk; both mounts compare | size 64 MiB; chunks written after the last cut exact; others their last `fsync()`ed content below the cut and zeros above |
| `paths` | both mounts again with the path build's `efs-fuse`: 1 GiB written on A, strided 128 KiB reads on B | the two lines print, and over RDMA the held count is not 0 |

**Path lines** (`PATHS` in the run's output): `efs-fuse: fault: RDMA fragment sends without copy=N copied=M` (the fault
build's own K594 count) and `efs: map <asks dropped> <pulls on a read thread>` from the existing patch
`scripts/evidence/k401/count_map.py`. **Limit:** the second is not a count of reads served by a read-ahead mapping (no
such counter exists): it counts asks dropped and pulls a read did itself, to hold against the reader's count, and the
cell passes on any figures. So it does **not** show by itself that the K401 path was taken.
No product counter was added. The other cells use the plain build. `tree-paths` has not been compiled (the patch was
applied to `1029e4006e`'s `read.c` only); if it does not build, `paths` is missing from `RESULTS`. The member-stop cell
now runs after the three added ones.

**To run it** (hosts held, no other preparation): in a screen on a mount host
`scripts/evidence/tests_transport/wire_build.sh TREE_REF COMMIT12`; copy `scripts/evidence/tests_transport/wire_member.sh`
and `scripts/evidence/tests_transport/wire_data.py` into `~/orcd/scratch/efs/wire-<commit12>/` as
`scripts_wire_member.sh` and `scripts_wire_data.py`; then on the controller
`python3 scripts/evidence/tests_transport/wire_run.py COMMIT12 SRC_DIR rdma` (and `tcp`), `SRC_DIR` holding that
commit's `tests/`. Another member set: `WIRE_MEMBERS="host,ib-address,volume host,... host,..."` (mounts stay on
fcstor006 and fcstor004). There is no ssh between the hosts, so the two-client suite's controller runs on the Mac
through the `orcd` wrapper (its short remote workers are not in screens; daemons, mounts and the other cells are).

**Left.** Logs and `driver.log`: `~/orcd/scratch/efs/wire-71f6ff7dbf91/{rdma,tcp}`; tree and build log beside them.
Stores `wire-71f6ff7dbf91-{rdma,tcp}` under the volumes above, mount directories under `/tmp/efs/mounts/` on fcstor004
and 006. No process, screen or mount of this run is left.
