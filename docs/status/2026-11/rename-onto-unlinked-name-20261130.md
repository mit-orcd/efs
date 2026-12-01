# `rename()` returns `ENOENT` when another mount `unlink()`s the destination during the call (Nov 30)

The two-mount suite's `peer_rename_vs_unlink_dst` was seen to fail once in 6 suite runs on devel `0ab43251a`, a build
without trace lines ([K212 page](k212-append-read-20261130.md), "Two-mount suite"). This page repeats it on devel
`d60ecf587`; `042fdb605` (wave 186), merged afterwards, changes `raft_host.c` only in the proposal check, not in the
rename, and was not run. No product change, no release gate; **no K row or decision covers it**.

**Verdict: FAIL, reproduced without any hold: 3 of 212 runs of the whole two-mount suite** (a fresh cluster each), the
sighting's setting, with trace lines in the daemon. With the leader's rename held after it has read the destination's
inode row, and the destination unlinked from the other mount meanwhile, `rename("a","b")` returns `ENOENT` in **9 of 9**
forced runs. Two different reads inside the rename can produce it. The case alone (80 runs) and a 60 s paired loop of
the two calls (8,651 rounds, two runs) did not hit it; they ran the daemon without trace lines on one long-lived cluster
each, the suite runs a traced daemon on a fresh cluster, and those differences were not separated. The sighting kept no
daemon or mount log, so which of the two reads it took cannot be told.

## In POSIX terms

Process A, on one mount, calls `rename("a","b")`; `a` and `b` exist. Process B, on another mount, calls `unlink("b")`
at the same time. POSIX: both succeed in either order. `rename()` replaces `b` if it is there and creates the name if it
is not; its `ENOENT` is for a source that does not exist (or a missing path prefix, or an empty string), and `a` exists
throughout.

Observed: `unlink("b")` returns 0 and `rename("a","b")` returns -1, **`ENOENT`**. On disk afterwards: **`a` is still
there, `b` does not exist** (forced runs: seen from both mounts, `a` with its content; suite failures: the case's cleanup
then unlinked `a` with success, its content was not read). The rename had no effect. The mount does not retry: the
application gets the error from one request.

## Forced

`force.py`: the leader holds the rename at one of four test holds of the fault build, mount B unlinks `b`, the hold is
released. 5 runs per hold (plain build); 2 more per hold with each
of two trace versions agree.

| Where the rename is held | `unlink("b")` | `rename("a","b")` | Afterwards |
|---|---|---|---|
| after reading the destination's inode row (`EFS_FAULT_RENAME_HOLD_VICTIM_FILE`) | 0, in 1 ms, while held | **`ENOENT`, 5 of 5** (traced: 2 of 2, twice) | `a` = new content, `b` absent |
| after the destination was captured and checked (`..._CAPTURED_FILE`) | 0, in 1 ms, while held | 0, 5 of 5 | `a` absent, `b` = new content |
| after the destination was pinned (`..._PINNED_FILE`) | 0 after 5.6 to 6.4 s while held (4 runs); not back after 10 s, so the rename was released first (1 run) | 0, 5 of 5 | `b` = new content (4); `b` absent (1) |
| all parts prepared, before the commit (`EFS_FAULT_NAME_HOLD_PREPARED_FILE`) | 0 after 6.4 s while held | 0, 5 of 5 | `a` absent, `b` = new content |

The last three rows are valid outcomes (traced runs of the third row also had one release the rename first). Why `unlink()` takes about 6 s there was not looked at.

## Which request answered what

The three suite failures (traced `efsd`; one leader serves both requests, so one clock; mount A logs
`efs: rename_at P/a -> P/b rc=-3 after 1 tries` and `rename()` returns `ENOENT`; the unlink's request, from mount B, is
answered with status 0 in each):

| Suite series 3, run | Order in the leader's log (UTC, Dec 1) | Read that answered `EFS_ERR_NOT_FOUND` (-3) |
|---|---|---|
| 10 | 01:17:41.964 unlink of `b` begins; .965 rename begins and reads the destination's row (ino 10981): found; -3; unlink answered; `rename_done` -3 | the capture: `host_read_inode_lanes_reuse` in `host_ug_capture_own` (`raft_host.c` line 23772 at `d60ecf587`) |
| 63 | 01:29:07.889 unlink begins; rename begins and reads the row (ino 10166): found; -3; `rename_done` -3; unlink answered | the same |
| 99 | 01:36:57.888 unlink begins; rename begins; .889 reads the row (ino 8719): found; **capture succeeds**; -3; `rename_done` -3; unlink answered | the victim check that follows: `efs_meta_apply_getattr_rev` in `host_victim_check` (line 23718) |

"Unlink answered" is printed when its handler returns, so it can follow a rename that already saw its effect. The forced
runs of the first table row take the capture path (the unlink is answered while the rename is held; after the release the
capture answers -3 and no transaction is prepared). Where the unlink commits after both reads (the second row of the
forced table), the commit answers `EFS_ERR_STALE` (-14); the request is sent again, finds no destination and succeeds.

## Internals

`server_raft_host_rename_at` already turns "not found" into `EFS_ERR_STALE` (the client retries) for its **first** read
of the destination's row, with the comment naming this suite case: the Sep 29 fix recorded in the
[project history](../../archive/project-history.md). Two later reads of the same inode pass "not found" to the caller as
it is: the capture of a one-link regular destination, added to the rename by `7d2a7934b` (Nov 18, "compare replacement
content inside rename transaction"; `4d8165d5a`, Nov 23, K165's victim pin, moved it into `host_ug_capture_own`), and the
victim check of K126 (`host_victim_check`, Nov 12). Both are in `0ab43251a`. A destination directory (against
`rmdir()`), a symbolic link and a file with two links were not run.

## Without a hold

### The whole suite (the sighting's setting)

`suite.py`: a new three-member cluster for every run, leaders as elected, mount a on member 1, mount b on member 2, all
72 cases of `posix_2client.py --local`, the product `efsd` with `trace.py`'s lines (a log line per traced step; whether
that changes the rate is not known).

| Series | Runs | Result | `peer_rename_vs_unlink_dst`: runs where the leader served the unlink and a rename request at the same time |
|---|---|---|---|
| 1 | 30 | 30 pass all 72 | not recorded (first trace version) |
| 2 | 32 | 32 pass all 72 | 29 of 32 |
| 3 | 150 | 147 pass all 72; **3 fail this case only, `ENOENT` (runs 10, 63, 99)** | 130 of 150 |

Together 3 failures in 212 runs; 3 in the 159 runs recorded as overlapping. Series 2 ended after run 32 on a runner
error (its port range ran out, so no cluster started for run 33), corrected for series 3.

### The two calls alone

`race.py`: one cluster, mount A on member 1, mount B on member 2, product `efsd` without trace lines. No
`ENOENT` here.

| Metadata leaders (group 0, group 2) | Suite case alone | Paired, 60 s: both calls released by a barrier, `a` and `b` recreated each round |
|---|---|---|
| member 3, member 3 | 40 of 40 pass | 4,425 rounds: `rename` 0 failures, `unlink` 0 failures |
| member 1, member 2 | 40 of 40 pass | 4,226 rounds: 0, 0 |

After every successful paired rename `a` was gone and `b` was the new content or absent. How often the two calls
overlapped inside the server in this loop was not measured.

A second loop (A creates `a` and renames it, B calls `unlink("b")` freely, 60 s each) is **no test of this case**: its
successful unlinks equal its successful renames (9,108 and 9,402), so no rename found a `b` to replace.

## Rows and decisions

None found: searched `docs/status` (K rows, decisions, known errors, work queue, pages, at `042fdb605`) and the
[POSIX limits page](../../using/alpha-1.0-posix.md); the K212 page records the sighting without a row. The code on the failing path belongs to [K121](../k/K121.md) and
[K126](../k/K126.md) ([D53](../decisions.md)) and to [K165](../k/K165.md) ([D57](../decisions.md)); none of the three
says anything about this errno from `rename()` (the one `ENOENT` in K165 is a writer's).
Nearest otherwise: [K149](../k/K149.md) (the same read must follow its group's ReadIndex; its test uses the hold used
here) and [K193](../k/K193.md) (rename against a concurrent change of kind, wrong errno).

The POSIX page says races on rename and unlink between two clients "end with one winner and consistent state" and
lists all `peer_*` cases as passing; this case contradicts that in the window above.

## Setup

| Item | Value |
|---|---|
| Source | devel `d60ecf587`, base tarball `6ede10a1e` plus `git diff --binary`, 5,085 files blob-checked, 0 differ; `make -j20 all` (10 warnings). Built twice (before and after the whole-suite request); the binaries differ by build, not by source |
| First build, SHA-256 | `efsd` `1a97c43ad61b…`, `efs-fuse` `bd8e852e8b91…`, `efs-mgmt` `38e7aa51492a…`, `tests/faults/efsd` `b65ed34fe57b…`, traced `tests/faults/efsd` `3ef634c5e3a0…` |
| Second build, SHA-256 | `efs-fuse` `cd0d0a5ac6a3…`; traced `efsd`: `10de097cb66f…` (suite series 1), `3389a6abefd0…` (series 2 and 3); traced `tests/faults/efsd` `3fb39d6facd9…` |
| Host | fcstor010, 24 cores, kernel 5.14.0-687.39.1.el9_8, private copy of the shared libfuse; idle before the runs |
| Cluster | 3 members on loopback, TCP, stores on `/tmp` (XFS), two mounts. `race.py` and `force.py`: `--quota 16G`; `force.py`: member 3 leads both groups; `race.py` checked the transport line in every log; `suite.py`: default quota, leaders as elected |
| Daemons | `race.py`: the product `efsd`; `force.py`: the fault build; `suite.py`: the product `efsd` with trace lines |
| Scripts (SHA-256) | [race.py](../../../scripts/evidence/rename-unlink/race.py) `84bfbff412c2…` (the first series ran it before `EFS_RACE_LEADERS` took two members; same default), [force.py](../../../scripts/evidence/rename-unlink/force.py) `3d8f97a61e59…`, [trace.py](../../../scripts/evidence/rename-unlink/trace.py) `e9f50948efd2…` (the first traced forced runs used `aac6e6f58bbe…`, suite series 1 `0ab2b8e86764…`), [suite.py](../../../scripts/evidence/rename-unlink/suite.py) `140c34f32967…` (series 1 ran `41e2469f90bf…`, series 2 `a9195929bb8e…`, series 3 `4f54abd4a785…`; the overlap column is the committed version's count, recomputed from the kept logs: it also finds the failed runs and changes no passing one) |

## Reproduce

On a Linux host with FUSE, in a built tree (`make -j20 all tests/faults/efsd`):

```
export EFS_EVIDENCE_PORTS=19400-19499
python3 scripts/evidence/rename-unlink/force.py <tree> <out>/force 5
python3 scripts/evidence/rename-unlink/race.py <tree> <out>/run1
EFS_RACE_LEADERS=1,2 python3 scripts/evidence/rename-unlink/race.py <tree> <out>/run2
cp -a <tree> <copy> && python3 scripts/evidence/rename-unlink/trace.py <copy> && make -C <copy> -j20 efsd tests/faults/efsd
python3 scripts/evidence/rename-unlink/force.py <copy> <out>/force-traced 2
python3 scripts/evidence/rename-unlink/suite.py <copy> <out>/suite 150   # here: 3 failures in 150 runs
```

About 1 minute for each forced series, 4 for each `race.py` run (its free loop adds 60 s that test nothing; `free=0`
skips it) and 15 s for each suite run. `force.py` and `race.py` leave their stores in an `efs-force-*` or `efs-race-*`
directory under `TMPDIR`, named on their last line; delete it after use.

## Not run

The suite series on a daemon without trace lines, RDMA, members on separate hosts, six or more members (where the
destination's lanes can be on another member), a build of `0ab43251a` or `042fdb605` (`trace.py` patches the latter's
file; not compiled), the host and load of the sighting.

## Evidence

`~/efs-artifacts/rename-unlink-20261130/` on the Mac, hashes in `SHA256SUMS` there: `fcstor010-evidence.tar.gz` (sha256
`d1fd30d4b2b6…`: the forced, `race.py` and first traced forced series, their logs, build log, traced `raft_host.c`) and
`fcstor010-suite.tar.gz` (sha256 `fd0677d002b8…`: the three suite series with every run's member and mount logs and
`result.json` / `result-dst.json`, the second traced forced series, build logs, traced `raft_host.c`, scripts). Stores
were deleted.
