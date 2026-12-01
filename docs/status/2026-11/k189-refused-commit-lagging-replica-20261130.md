# K189: a refused name commit answered `EIO` from a member that lagged (Nov 30 2026)

Verdict: **PASS for `rename()` over a file on one host (TCP, three members): where the executing member's `COMMIT` is
refused and its copy of the metadata is behind, devel returns `EIO` in 10 of 10 runs and the fixed tree in 0 of 20
(0 returned 20 of 20); with the held [K148](../k/K148.md) change on top, 0 returned 20 of 20 after a stall under 2 s.
[Merged with wave 195](#on-the-merged-tree-devel-3b80fe4ba-wave-195): 0 in 60 of 60, and K211's three shapes with no
failed call in 30 of 30.
NOTRUN: mounted runs of `link`, `unlink`, `mkdir`, `rmdir`, `create`, `symlink` and `utimens()` (unit and source checks
only), a failed ReadIndex in a mounted run (unit only), full gate, RDMA, separate hosts, six members.** [K189](../k/K189.md)

## What an application saw

Mount A calls `rename("D/s", "D/F")` over a file F. D and F belong to different metadata groups, led by different
members. The member that executes the call stalls between preparing it and committing it, long enough for recovery to
abort it.

* devel: `rename()` returned **-1 `EIO`** with nothing applied: `D/s` still there, `D/F` still the old file. The same
  call again returned 0.
* POSIX: the rename must apply entirely or not at all (it did not apply), and `EIO` reports a failed physical I/O. None
  failed.
* Fixed: the member answers busy, the mount sends the call again, and `rename()` returns 0 with only `D/F`, holding the
  source's bytes. A later `rename("D/s", "D/G")` from a third mount returns `ENOENT`: the call applied once.
* Fixed, with a second `rename("D/s", "D/G")` from another mount started as the stalled member ran again, in the 40 runs
  with a refused commit: exactly one of the two succeeded in each. It was the second one every time (it ran while the
  first call was between tries); the first returned `ENOENT` 39 times and, once, `EBUSY` at its 8 s deadline. Neither
  ever applied twice, and neither returned `EIO`.

The abort comes from the 5 s recovery scan (devel and the fix) or, with the K148 change, from the early recovery that a
size report of F starts after 1 to 2 s. On devel the scan aborts at 6.7 to 8.0 s of age, inside the mount's 8 s rename
deadline, so the case needs a member that is slow rather than silent: a silent one is given up by the mount after about
5.5 s.

## Cause and change

`COMMIT` answered `EFS_ERR_PROTO` because `ABORT` was already recorded. `host_aborted_busy` turned that into busy only
if the member's own copy showed the `ABORT`. The commit had been forwarded to the leader of the coordinator's group, and
the executing member had not applied the record yet.

`host_commit_aborted` does a ReadIndex of the coordinator's group and then reads the record. On a follower that read is
not one 400 ms bound but the request to the group's leader and then this member's own 400 ms apply wait, typically about
0.8 to 1.2 s. That figure is an estimate from review, not measured and not a bound: the request to the leader has its own
transport limit, which was not looked up.
The append path (K219) used the same two steps inline and now calls it. After a `PROTO` commit:

| record behind the ReadIndex | name calls | append, truncate plans | `utimens()` |
|---|---|---|---|
| `ABORT`, or reclaimed | busy (resent) | run again under a new id | intents dropped, run again |
| the ReadIndex fails | busy (resent) | that error, retried (as before) | busy, nothing resolved here (the sweeper, the 5 s scan, does) |
| `COMMIT`, none, or unreadable | `PROTO` (`EIO`) | `PROTO` | `PROTO` |

A recorded `COMMIT` answers a second `COMMIT` with success, so a `PROTO` answer to the `DECIDE` itself never hides an
applied transaction. `host_txn_commit_ex` can also return the verdict of the `RESOLVE` that follows a successful
`DECIDE`; whether that step can answer `PROTO` for a name call was not established. The `COMMIT` record then reads as
`PROTO` as before; only if the ReadIndex also failed would such a caller be told busy and send the call again.

Name calls and the code they share: `rename`, `link`, `unlink`, `rmdir` and `mkdir` each commit in their own function;
`create`, `mknod` and `symlink` are one create call and commit in `host_hashed_create_txn`. All six call
`host_aborted_busy` right after the commit. A create in a directory that is not spread over the groups is one log entry
and has no commit to refuse.

### A reclaimed record, and the publication path

A reclaimed record reads as "verdict unknown" (`dec_lookup`, `txn.c`). A `DECIDE COMMIT` answers `PROTO` only over
another recorded verdict, so the name calls, appends and `utimens()` need the reclaimed row above only if the `PROTO`
came from the `RESOLVE` after a successful `DECIDE`. Then it is safe because no `COMMIT` is reclaimed within one call:
`RETIRE` follows only after every participant's `RESOLVE` answered success, and reclaim needs the 60 s retention
(`EFS_TXN_DECISION_RETAIN_NS`) after that `RETIRE`, longer than any call deadline. A shorter retention, a `RETIRE`
before all `RESOLVE`s, or member clocks apart by about the retention (the `RETIRE` entry carries its proposer's clock)
would break this.

A publication (`fsync()`, `close()`) must not rest on that: answering "aborted" makes the mount publish the bytes again
under a new id ([K211](../k/K211.md)). `host_pub_unit_commit` now answers it for a `PROTO` commit only when the read
behind one ReadIndex succeeds **and** shows a recorded `ABORT`. A failed ReadIndex or a reclaimed record takes the older
path (`STALE`: the set is published unit by unit). The read runs only for the first set of a whole REPORT, after the
REPORT's log hold is released, with no host lock held. Before this change the merged tree answered "aborted" in both
unknown cases.

## Errno

No name call has a new errno. Where a refused commit persists to the call's deadline, the call now ends `EBUSY` where it
ended `EIO` ([P13](../../using/alpha-1.0-posix.md) covers `EBUSY` at a deadline).

## Evidence

Tree: `9cea66acf` (devel plus waves 191 to 193) and the fix commit's `src/`; the K148 tree adds `src/` and `tests/` of
`97a764cc1..32d5be84d`. `fcstor011`, 24 cores, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25; three members and
their mounts on loopback TCP in a private network and mount namespace, ports 19200 to 19299, stores under `/tmp`
(1 GiB quota each), daemon defaults. Fault-build binaries (SHA-256, first 16 hex digits):

| tree | `tests/faults/efsd` | `efs-fuse` | `raft_host.c` |
|---|---|---|---|
| devel | `b563e66a6521c5c6` | `af254bcd36b3b979` | `cf2e9b2cb4a4b941` |
| fix | `241eab2fb6f8c73a` | `bc6eec10a6e9e031` | `bb37cc6defae66ac` |
| fix + K148 | `2d5e5d3f52eddb50` | `6226028963391d80` | `0f430743ee806220` |

Driver `scripts/evidence/k189/split.py` (its header gives the schedule). `brief`: the executing member is stopped
(`SIGSTOP`) while a second mount's `fsync()` of F is refused, and resumed once that report applied or was refused four
more times. `lag`: no signal; the member's apply of the coordinator's group is held (`EFS_FAULT_GROUP_APPLY_FILE`), the
leader's 5 s scan aborts the held rename, the rename is released, and the apply is let go once the member logged the
refused commit.

| tree, case | runs | refused commit | A's `rename()` | time in the call | member stalled |
|---|---|---|---|---|---|
| devel `lag` | 10 | 10 | **`EIO` 10** (again: 0) | 6.7 to 8.0 s | not stopped |
| fix `lag` | 20 | 20 | **0, 20** | 6.9 to 8.4 s | not stopped |
| fix + K148 `brief` | 20 | 20 | **0, 20** | 1.0 to 2.0 s | 0.55 to 1.53 s |
| fix + K148 `lag` | 20 | 20 | 0, 20 | 6.3 to 7.9 s | not stopped |
| devel `brief` | 10 | 0 | 0, 10 | 3.0 to 3.2 s | 2.40 to 2.74 s |
| fix `brief` | 20 | 0 | 0, 20 | 2.8 to 3.2 s | 2.35 to 2.74 s |
| fix `lag-race` | 20 | 20 | `ENOENT` 19, `EBUSY` 1 (second call 0, 20) | 6.3 to 8.0 s | not stopped |
| fix + K148 `brief-race` | 20 | 20 | `ENOENT` 20 (second call 0, 20) | 1.1 to 2.0 s | 0.65 to 1.53 s |
| fix `brief-race` | 20 | 0 | 0, 20 (second `ENOENT`) | 2.8 to 3.2 s | 2.35 to 2.74 s |

`brief` without the K148 change aborts nothing, so it does not exercise the fix; `lag` is the forced case for devel and
the fix. Before this fix the K148 tree returned `EIO` in 20 of 20 `brief` runs (measured on `32d5be84d`, devel
`97a764cc1`). The mount's second-mount `fsync()` returned 0 in every run above. In the runs without a competing call a
third mount's later `rename("D/s", "D/G")` returned `ENOENT` every time.

Unit, red first: `tests/test_k189_still_local.py` gives the conversion a copy that shows the record only after a
ReadIndex; on the old source 8 of its 12 cases fail. Its 6 mutants of the new code fail it; K219's `unit_mutants.py`
(5 mutants, 7 mutant and harness pairs) and K205's `mutants_utimens.py` (whole list) are all killed on the build host.

Host checks on the fix tree: `make -k -j16 test` exit 0 (493 s); `test_txn_stack_frames.py` PASS; sanitizer entry
`append_cohort` ASan 1 of 1 (it has no TSan entry). A first `make test` failed on a gcc `-Werror` warning in the new
unit harness, fixed before the second. NOTRUN: the other sanitizer entries, the full gate.

## `utimens()`: the rerun applies a call at most once

`host_mtime_decide` runs a refused `utimens()` again inside the server (`host_regular_mtime`, once; a second refusal is
busy). Two overlapping calls on one file, call 1 refused by recovery's `ABORT`, then call 2 setting other times:

| call 1 before its rerun | the rerun | times left on the file |
|---|---|---|
| never applied | applies it once, after call 2 (neither had returned) | call 1's |
| applied by another copy of the same request, before call 2 | prepares nothing, answers 0 from the receipt | call 2's |

Both hold with the verdict still recorded and with the record reclaimed. A third run prepares nothing. A late copy of a
PREPARE of the refused attempt is refused `STALE` by the verdict for the keys of the coordinator's group while their rows
are unchanged, and after the rerun every one of its PREPAREs is refused and leaves no intent. A late copy of a lane
PREPARE of the other group, before the row moves, is accepted by design ([K205](../k/K205.md)) and was not replayed here.

Case: `refused_then_rerun` in `tests/test_mtime_barrier.c` (real capture, identified executor, once PREPAREs, verdict and
reclaim on the memory store). Its decide step does what `host_mtime_decide` does; that function is covered by
`test_mtime_prepare_batch.py`. The rules it pins are not new, so it is not red before the fix. Each of these edits
fails it: receipt not asked (all four rows), either once check removed (all four), a reclaimed record accepted (the two
reclaimed rows). `fcstor011`, gcc 11.5.0: test PASS in 0.03 s, no warning in the file; the whole
`scripts/evidence/k205/mutants_utimens.py` list, with the new `receipt-unprobed` entry, killed.

Unit, publication (`tests/test_k32_entry_count.py`, on the merged tree with devel wave 195): recorded `ABORT`:
"aborted", one ReadIndex; failed ReadIndex and reclaimed record: not "aborted"; a REPORT with a record outside the sets:
no ReadIndex. Red on the merged tree without the change (`raft_host.c` of `2d19c0a92`): the failed ReadIndex case fails,
and, run alone, the reclaimed case fails; both pass with it. `scripts/evidence/k189/report_mutants.py`, four
edits, all killed (the fourth, which makes the helper read the record after a failed ReadIndex, was added with the
[K148 hand-over](k148-report-apply-wait-20261130.md#merged-with-the-refused-commit-fix-dec-1) and is killed by the
failed-ReadIndex case): taking a reclaimed record fails the reclaimed case; never asking for a new id fails K211's
recorded-`ABORT` case; asking for one unless the record is reclaimed fails the existing no-record case. `utimens()` through the real `host_regular_mtime` and `host_mtime_decide`
(`test_mtime_prepare_batch.py`): call 1 meets a recorded or reclaimed `ABORT`, call 2 commits other times, the rerun
applies call 1 after call 2.

## On the merged tree (devel `3b80fe4ba`, wave 195)

Source of `7ea34d9b8` (the publication change included); the K148 tree adds `src/` and `tests/` of
`97a764cc1..32d5be84d`. Same host and setup. Fault-build binaries (SHA-256, first 16 hex digits):

| tree | `tests/faults/efsd` | `efs-fuse` | `raft_host.c` |
|---|---|---|---|
| fix | `b066a6f9038f44be` | `6692ee9cb82a6cd6` | `edfe021357276c77` |
| fix + K148 | `39c07881338de36b` | `53c9fa1ca79aa955` | `b6f4a784a2b1cbef` |

| tree, case | runs | refused commit | A's `rename()` | time in the call |
|---|---|---|---|---|
| fix `lag` | 20 | 20 | **0, 20** | 6.8 to 8.0 s |
| fix + K148 `brief` | 20 | 20 | **0, 20** | 1.0 to 2.0 s |
| fix `brief` | 20 | 0 | 0, 20 | 2.8 to 3.2 s |

In all 60 the second mount's `fsync()` returned 0, `D` held only `F` with the source's byte, and a third mount's later
`rename("D/s", "D/G")` returned `ENOENT`. Not repeated here: devel, `lag` with K148, the competing-rename cases.

Host checks on the fix tree with the unit file of `865c258b3`: `make -k -j16 test` exit 0 (489 s),
`test_txn_stack_frames.py` PASS, `append_cohort` ASan 1 of 1 (no TSan entry), and the K219, K205 and publication mutant
scripts all killed. Two earlier `make test` runs on this source stopped in `test_k32_entry_count.py`: the harness did
not include the new helper (`2d19c0a92`), then the new cases used chunk numbers past the mock's table; both were test
faults. NOTRUN: the other sanitizer entries, the full gate.

Logs: `fcstor011` `~/efs-artifacts/k189-refused-commit-20261201/`, `SHA256SUMS`
(`3a357db8c8bb362496fc46a4270ebd995f3b893380169e060ece14e68fb20dd2`). The run directory is deleted.

### K211 shapes ([K211](../k/K211.md))

`scripts/evidence/k190/append_beside.py 60 SHAPE` on the fix tree (`efsd` `0a60ee6d86c0719d`), 5 runs a shape. With the
default leader placement no call returned an errno and none was slow, 15 of 15 runs:

| Shape | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|
| `below` | 784, 856, 840, 672, 872 | 2330, 1693, 1840, 2146, 1711 | 366 (8), 226 (6), 265 (7), 298 (8), 240 (6) |
| `past` | 200, 232, 192, 248, 296 | 4108, 4003, 4721, 3925, 3754 | 217 (24), 273 (19), 212 (23), 246 (15), 282 (21) |
| `beside` | 360, 392, 440, 400, 224 | 4153, 4603, 4639, 4607, 4183 | 447 (22), 385 (18), 421 (19), 421 (19), 333 (25) |

With the two metadata groups led by members 1 and 3 (`K204_LEADERS=1,3`), again no failed or slow call, 15 of 15:

| Shape | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|
| `below` | 856, 840, 848, 784, 824 | 1859, 1766, 1719, 1927, 1789 | 250 (7), 255 (10), 230 (6), 280 (9), 260 (7) |
| `past` | 168, 160, 160, 208, 232 | 3922, 3897, 3943, 3774, 3857 | 222 (25), 193 (22), 213 (26), 223 (18), 230 (21) |
| `beside` | 304, 352, 336, 336, 336 | 3999, 4148, 4149, 4027, 4005 | 439 (32), 426 (19), 455 (22), 406 (21), 420 (16) |

`below` and `past` compared the content of every finished file. The counts are not comparable with
[K211's runs](k211-append-beside-pwrite-20261130.md#on-the-merged-head-513e82b3d) (another host).

## Reproduce

`scripts/evidence/k189/split.sh` runs the driver's cases, `scripts/evidence/k189/checks.sh` the host checks, and
`scripts/evidence/k219/build.sh` builds the trees.

```bash
# on a build host, RUNDIR/in holding split.py, split.sh, checks.sh, build.sh (from scripts/evidence/k219) and, for each
# tree, TREE.patch.gz = git diff --binary 6ede10a1e <commit> -- . ':!graphify-out' | gzip -9
sh $RUNDIR/in/build.sh $RUNDIR "devel fix fixk148"
sh $RUNDIR/in/split.sh $RUNDIR devel 10 lag brief
sh $RUNDIR/in/split.sh $RUNDIR fix 20 lag brief lag-race brief-race
sh $RUNDIR/in/split.sh $RUNDIR fixk148 20 brief brief-race lag
sh $RUNDIR/in/checks.sh $RUNDIR fix
# in a built tree: the utimens case and its mutants
make tests/test_mtime_barrier && ./tests/test_mtime_barrier
make libefs.a && python3 scripts/evidence/k205/mutants_utimens.py .
python3 scripts/evidence/k189/report_mutants.py .
# in the built fix tree, inside a private network and mount namespace as split.sh makes one; the second line with the
# metadata groups led by members 1 and 3
EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 timeout -k 5 285 python3 scripts/evidence/k190/append_beside.py 60 past
K204_LEADERS=1,3 EFS_EVIDENCE_PORTS=19200-19299 EFS_EVIDENCE_REUSE=1 timeout -k 5 285 python3 scripts/evidence/k190/append_beside.py 60 past
```

Each run builds and removes its own cluster under `TMPDIR`; delete `RUNDIR` afterwards. Logs of these runs are on
`fcstor011` in `~/efs-artifacts/k189-refused-commit-20261130/`, with `SHA256SUMS`
(`5f26007170687e1c871438f9070adb39781b96a27d350a4db3cf9e4e496da908`). The `first-series-*` logs there are from an
earlier driver that always ran the competing call.
