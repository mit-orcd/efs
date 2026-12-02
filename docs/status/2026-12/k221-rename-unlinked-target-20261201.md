# K221: `rename()` over a name another mount unlinks during the call returns 0 (Dec 1)

**Verdict: PASS (fix and gate test); the plain suite loop is clean before and after (150 of 150 each), so it does not
discriminate.** Row: [K221](../k/K221.md); first sighting [Nov 30 page](../2026-11/rename-onto-unlinked-name-20261130.md).
Branch `claude/k221-rename-enoent`, not merged.

## In POSIX terms

| | Before | After |
|---|---|---|
| Call | mount A `rename("a","b")` (both exist, `a` is the source); mount B `unlink("b")` (or `rmdir("b")` for an empty directory) during A's call | same |
| Condition | the leader read the destination's dentry, then B's removal committed, then the rename read the destination's inode again | same |
| Result | `unlink` 0; `rename` -1 **`ENOENT`**, no retry | both 0 |
| POSIX | `ENOENT` only for a missing source or path prefix; a replaced name is replaced, a free name is created | same |
| On disk afterwards | `a` still there, `b` gone: the rename had no effect | `a` gone, `b` names the old `a` inode (same on both mounts); a two-link destination's other link keeps its data, `st_nlink` 1 |

## Cause and fix

`server_raft_host_rename_at` (`src/server/raft_host.c`) answered `EFS_ERR_NOT_FOUND` from three later reads of the
destination, not only the one the Sep 29 fix covered: the capture in `host_ug_capture_own` (file, one link), the lane
reads in `host_victim_check` (file, one link), and the readdir, lease and lane reads of an empty-directory destination.
Each is now mapped to `EFS_ERR_STALE` when a destination was found (`xist`). `STALE` is returned before any PREPARE: the
rename has no effect and no receipt; `efs_client_rename_at` looks at the destination again (a refusal costs no try, the
8 s deadline bounds it) and resends, now finding no destination, so it renames to a free name. A rename that returned an
error never applies later and none applies twice. The row said two reads; a directory destination showed the third.
A new test hold `EFS_FAULT_RENAME_HOLD_PRECHECK_FILE` (fault builds, [settings.md](../../how-it-works/settings.md)) sits
after the capture and before the victim check.

## Counts

Test `tests/test_k221_rename_unlinked_dest.py` (3 members, loopback TCP, both groups led by member 3, mounts on members 1
and 2). Two holds x four destination kinds, B removes the destination while A's rename is held, then release.

| Tree | Cases failing with `ENOENT` | Which |
|---|---|---|
| devel + the new hold, no fix | **4 of 8** | file and empty directory, at both holds |
| fix | **0 of 8**, 3 solo runs 4.06, 4.06, 4.04 s | symlink and two-link passed before too |

Also checked: a destination directory with an entry still gives `ENOTEMPTY` or `EEXIST` with no effect.

Whole two-mount suite (`scripts/evidence/rename-unlink/suite.py`, product `efsd` without trace lines, fresh cluster per
run, both series concurrent on one host): before 150 of 150 runs pass all 72 cases, after 150 of 150. At the Nov 30
rate (3 in 212) 0 of 150 is likely by chance (about 12%), so this loop shows no regression, not the fix.

Gates on the merged tree (devel at merge, fcstor012): `make test` PASS (523 s), TSan 102 run 0 failed, ASan 116 run 0
failed. Mac: `gen_settings`, `gen_diagnostics`, `test_env_inventory`, `test_make_test_recipe` (budgeted gate 1,608 s of
1,750 s), `test_k168_hint_writers`, `test_tmpdir_hygiene`, `make docs-check`; the sliced-source tests (k121_recapture,
k126_rename_split_absent, k149_rename_victim_order, k167, k161, k166, k165, k189) pass on the Mac.
The new test is `test-long` (Makefile and a new `tests/budgets.tsv` row, 10 s).

## Bound and residual (review of Dec 1)

When another mount keeps creating and unlinking the destination without pause, the mount retries until its 8 s deadline
and `rename()` returns -1 `EBUSY` (`efs_client_rename_at`, `src/client/ops.c`: the K126 design, a refusal costs no try;
see [K126](../k/K126.md)); that is the bound of the retry, not new. Residual: a dangling destination entry (the dentry is
there, its inode row is missing) now ends in `EBUSY` after 8 s where it gave `ENOENT` at once. The hold is named
`EFS_FAULT_RENAME_HOLD_PRECHECK_FILE` (not `..._CAPTURED_FILE`, the hold after the destination was captured and checked).

## Environment and reproduction

fcstor012 (24 cores, Python 3.9.25), fuse3 3.16.2 from `~/efs-deps/libfuse` (`EFS_FUSE_PREFIX`), 3 loopback members, TCP,
buffered I/O, default quota. Source: branch head (see hand-over note), built `make -j20 all tests/faults/efsd`. Baseline
tree: the same source with the three `NOT_FOUND`→`STALE` hunks removed.

```
export EFS_FUSE_PREFIX=<libfuse prefix> EFS_EVIDENCE_PORTS=19400-19499
make -j20 all tests/faults/efsd && python3 tests/test_k221_rename_unlinked_dest.py
python3 scripts/evidence/rename-unlink/suite.py <tree> <out> 150
```

Raw logs: `~/efs-artifacts/k221-20261201/` on fcstor012 (`SHA256SUMS` there; suite-base.tgz `ecfe52aa0210…`, suite-fix.tgz
`ffb38d965c98…`). Host cleaned: trees, stores, scripts removed.

## Not checked

Destination lanes on another member (six or more members), RDMA, a loaded host, the race without a hold at the Nov 30 rate
(would need roughly 500+ suite runs per side), non-empty-directory races, `rmdir` timing of a hashed-layout directory.

## Proposed K221 text

State: FIXED on branch `claude/k221-rename-enoent` (merge pending). Fix: `server_raft_host_rename_at` maps NOT_FOUND from
the destination capture, the victim check and an empty-directory destination's reads to STALE; the client looks again and
renames to a free name. Gate test `test_k221_rename_unlinked_dest.py`: 4 of 8 cases `ENOENT` before, 0 of 8 after.
Suite loop 150 of 150 before and after. See [this page](k221-rename-unlinked-target-20261201.md).
