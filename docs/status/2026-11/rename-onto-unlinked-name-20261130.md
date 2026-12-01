# `rename()` returns `ENOENT` when another mount `unlink()`s the destination during the call (Nov 30)

The two-mount suite's `peer_rename_vs_unlink_dst` was seen to fail once in 6 suite runs on devel `0ab43251a` (K212
session). This page repeats it on devel `d60ecf587`. No product change, no release gate; **no K row or decision covers
it**.

**Verdict: FAIL, reproduced with the rename held at one point; not hit on its own.** With the leader's rename held after
it has read the destination's inode row, and the destination unlinked from the other mount meanwhile, `rename("a","b")`
returns `ENOENT` in **7 of 7** forced runs (5 plain, 2 with trace lines). Without a hold: **0 `ENOENT`** in 80 runs of
the suite's case, 8,651 paired races and 18,510 free-running renames.

## In POSIX terms

Process A, on one mount, calls `rename("a","b")`; `a` and `b` exist. Process B, on another mount, calls `unlink("b")`
at the same time. POSIX: both succeed in either order. `rename()` replaces `b` if it is there and creates the name if it
is not; its `ENOENT` is for a source that does not exist (or a missing path prefix, or an empty string), and `a` exists
throughout.

Observed in the forced case: `unlink("b")` returns 0, then `rename("a","b")` returns -1, **`ENOENT`**. On disk
afterwards, seen from both mounts: **`a` is still there with its content, `b` does not exist**. The rename had no effect;
no other bytes changed. The mount does not retry: the application gets the error from one request.

## Forced

`force.py`: the leader holds the rename at one of four test holds of the fault build, mount B unlinks `b`, the hold is
released. 5 runs per hold.

| Where the rename is held | `unlink("b")` | `rename("a","b")` | Afterwards |
|---|---|---|---|
| after reading the destination's inode row (`EFS_FAULT_RENAME_HOLD_VICTIM_FILE`) | 0, in 1 ms, while held | **`ENOENT`, 5 of 5** | `a` = new content, `b` absent |
| after the destination was captured and checked (`..._CAPTURED_FILE`) | 0, in 1 ms, while held | 0, 5 of 5 | `a` absent, `b` = new content |
| after the destination was pinned (`..._PINNED_FILE`) | 0 after 5.6 to 6.4 s while held (4 runs); not back after 10 s, so the rename was released first (1 run) | 0, 5 of 5 | `b` = new content (4); `b` absent (1) |
| all parts prepared, before the commit (`EFS_FAULT_NAME_HOLD_PREPARED_FILE`) | 0 after 6.4 s while held | 0, 5 of 5 | `a` absent, `b` = new content |

The last three rows are valid outcomes. Why `unlink()` takes about 6 s there was not looked at.

## Which request answered what

One run of the first row, from the traced build (`trace.py` adds `rn-trace:` lines; one leader, so one clock; the lines
the unlink's own handler prints from the same capture function are left out):

| Time (UTC, Dec 1) | Where | What |
|---|---|---|
| 00:44:12.305 | leader, rename of `a` to `b` | read the destination's inode row (ino 11939): found; held |
| 00:44:12.325 | leader, unlink of `b` (mount B) | answered, status 0 |
| 00:44:12.326 | leader | hold released |
| 00:44:12.326 | leader, rename | `host_ug_capture_own` reads the same inode again through `host_read_inode_lanes_reuse`: **`EFS_ERR_NOT_FOUND` (-3)** |
| 00:44:12.326 | leader, rename | `rename_done`: -3; no transaction was prepared |
| 00:44:12.326 | mount A | `efs: rename_at 3747/a -> 3747/b rc=-3 after 1 tries`; `rename()` returns `ENOENT` |

In the second row's trace the same unlink makes the commit answer `EFS_ERR_STALE` (-14); the request is sent again,
finds no destination and succeeds.

## Internals

`server_raft_host_rename_at` already turns "not found" into `EFS_ERR_STALE` (the client retries) for its **first** read
of the destination's row, with the comment naming this suite case: the Sep 29 fix recorded in the
[project history](../../archive/project-history.md). The capture of a one-link regular destination, added to the rename
by `7d2a7934b` (Nov 18, "compare replacement content inside rename transaction"), reads the row again after that, and
its "not found" goes to the caller as it is. By reading only: the K126 victim check that follows reads the destination's attributes
once more and could answer the same if the unlink committed just before it; no hold exists there, so it was not forced.
A destination directory (against `rmdir()`), a symbolic link and a file with two links were not run.

## Without a hold

`race.py`: one cluster, mount A on member 1, mount B on member 2.

| Metadata leaders (group 0, group 2) | Suite case alone | Paired, 60 s: both calls released by a barrier, `a` and `b` recreated each round | Free, 60 s: A loops create `a` (+`fsync`) and rename; B loops `unlink("b")` |
|---|---|---|---|
| member 3, member 3 | 40 of 40 pass | 4,425 rounds: `rename` 0 failures, `unlink` 0 failures | 9,108 renames, 0 failures; `unlink` 9,108 x 0, 267,278 x `ENOENT` |
| member 1, member 2 | 40 of 40 pass | 4,226 rounds: 0, 0 | 9,402 renames, 0 failures; `unlink` 9,402 x 0, 277,462 x `ENOENT` |

After every successful paired rename `a` was gone and `b` was the new content or absent. The `unlink()` `ENOENT`s of the
free loop are calls made while `b` did not exist. How often the two calls overlapped inside the server was not measured.
The window is between two reads in one handler, so a rare natural hit (1 in 6 suite runs was seen) is consistent with
this; that the sighting was this path is **inferred** (same case, same errno, `7d2a7934b` is in `0ab43251a`). Its archive
(`~/efs-artifacts/k176-20261128/k212/fcstor004/k212-build-logs.tar.gz`, `green-logs/p2c-before.log`: 71 of 72, sha256
`9602ab69ca6a…`) holds the suite's output only, no mount or member log.

## Rows and decisions

None found: searched the K rows, `decisions.md`, `known-errors.md`, the work queue and the
[POSIX limits page](../../using/alpha-1.0-posix.md). Nearest: [K149](../k/K149.md) (the same read must follow its
group's ReadIndex; its test uses the hold used here), [K193](../k/K193.md) (rename against a concurrent change of kind,
wrong errno), [K126](../k/K126.md) and [K121](../k/K121.md) (a request the caller gave up on; not this). The POSIX page
says races on rename and unlink between two clients "end with one winner and consistent state" and lists all `peer_*`
cases as passing; this case contradicts that in the window above.

## Setup

| Item | Value |
|---|---|
| Source | devel `d60ecf587`, base tarball `6ede10a1e` plus `git diff --binary`, 5,085 files blob-checked, 0 differ; `make -j20 all` (10 warnings), `make tests/faults/efsd` |
| SHA-256 | `efsd` `1a97c43ad61b…`, `efs-fuse` `bd8e852e8b91…`, `efs-mgmt` `38e7aa51492a…`, `tests/faults/efsd` `b65ed34fe57b…`, traced `3ef634c5e3a0…` |
| Host | fcstor010, 24 cores, kernel 5.14.0-687.39.1.el9_8, private copy of the shared libfuse; idle before the runs |
| Cluster | 3 members on loopback, TCP, `--quota 16G`, stores on `/tmp` (XFS), two mounts; transport line checked in every log of the natural runs; forced runs: leader member 3 for both groups |
| Daemons | natural runs: the product `efsd`; forced: the fault build |
| Scripts (SHA-256) | [race.py](../../../scripts/evidence/rename-unlink/race.py) `84bfbff412c2…` (the first natural series ran it before `EFS_RACE_LEADERS` took two members; same default), [force.py](../../../scripts/evidence/rename-unlink/force.py) `3d8f97a61e59…`, [trace.py](../../../scripts/evidence/rename-unlink/trace.py) `aac6e6f58bbe…` |

## Reproduce

On a Linux host with FUSE, in a built tree (`make -j20 all tests/faults/efsd`):

```
export EFS_EVIDENCE_PORTS=19400-19499
python3 scripts/evidence/rename-unlink/force.py <tree> <out>/force 5
python3 scripts/evidence/rename-unlink/race.py <tree> <out>/run1
EFS_RACE_LEADERS=1,2 python3 scripts/evidence/rename-unlink/race.py <tree> <out>/run2
cp -a <tree> <copy> && python3 scripts/evidence/rename-unlink/trace.py <copy> && make -C <copy> -j20 tests/faults/efsd
python3 scripts/evidence/rename-unlink/force.py <copy> <out>/force-traced 2
```

About 1 minute for each forced series and 4 for each natural one. Each script leaves its stores in a `efs-force-*` or
`efs-race-*` directory under `TMPDIR`, named on its last line; delete it after use.

## Not run

The whole two-mount suite (the sighting's setting), RDMA, members on separate hosts, six or more members (where the
destination's lanes can be on another member), a build of `0ab43251a`.

## Evidence

`~/efs-artifacts/rename-unlink-20261130/` on the Mac, hash in `SHA256SUMS` there: results and member and mount logs of
all series, build logs, the traced `raft_host.c`. Stores were deleted.
