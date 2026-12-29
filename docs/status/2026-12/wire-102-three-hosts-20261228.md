# 1.0.2 joined head over a real wire: three hosts

**Verdict: PASS, 14 of 14 cells (7 over RDMA, 7 over TCP). No failing line.** Correctness only; no rate claim.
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

**Reproduce.** Hold the three hosts; build the tree as `~/orcd/scratch/efs/wire-<commit12>/tree`
(`make libfuse && make efsd efs-fuse efs-mgmt`); copy `scripts/evidence/tests_transport/wire_member.sh` and
`scripts/evidence/tests_transport/wire_data.py` beside it as `scripts_wire_member.sh` and `scripts_wire_data.py`; then on the controller
`python3 scripts/evidence/tests_transport/wire_run.py COMMIT12 SRC_DIR rdma` (and `tcp`), `SRC_DIR` holding that
commit's `tests/`. There is no ssh between the hosts, so the two-client suite's controller ran on the Mac through the
`orcd` wrapper (its short remote workers are not in screens; daemons, mounts and the other cells are).

**Left.** Logs and `driver.log`: `~/orcd/scratch/efs/wire-71f6ff7dbf91/{rdma,tcp}`; tree and build log beside them.
Stores `wire-71f6ff7dbf91-{rdma,tcp}` under the volumes above, mount directories under `/tmp/efs/mounts/` on fcstor004
and 006. No process, screen or mount of this run is left.
