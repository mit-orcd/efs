# K204: a read whose retry budget ran out ends as EIO, not EBUSY (Dec 2)

Row: [K204](../k/K204.md). Follows [the forward-cut page](k204-forward-cut-20261202.md) (landed, wave 232). Release
gate: NOTRUN (live cluster gates deferred by the user).
**Verdict: PASS for the change's purpose. Three members, two stopped with `SIGSTOP` (no quorum), calls from the running
member's mount, 10 runs, two passes each: on devel `00d638a88` `ftruncate()`, `stat()` and `open()` return -1 `EBUSY` in 60 of
60 calls; on this change (code commit `5f61ebd16`) -1 `EIO` in 60 of 60, at the same times. `unlink()` and `rename()` also change, `EBUSY` to
`EIO`, see below. With ONE member stopped nothing reproduces on devel (0 `EBUSY` of 100 at +1 s and of 100 at +5 s).**

## In operator terms

POSIX has no `EBUSY` for `stat()`, `fstat()`, `open()` or `ftruncate()`. When the read could not be answered inside the
call's retry budget the call fails with `EIO` (the file is not changed; nothing was written). Before, the mount's retry loop
returned its "busy" code when the budget ran out (`retry-stop reason=deadline` or `attempt-cap`) and the FUSE layer showed
`EBUSY`, which tells a program that waiting and calling again works. Now the exhausted attribute read (GETATTR) and the
exhausted name lookup of the FUSE lookup op end as `NO_QUORUM`, which the FUSE layer shows as `EIO`. The condition is "the
budget ran out", not "no member answered": the loop retries every `BUSY` the server sends, so a `BUSY` that outlasts the budget
is also mapped for those reads (a name that a `rename()` keeps replacing, for 8 s, now gives `stat()`/`open()` `EIO`).

## What changed

`src/client/inode_rpc.c`: `getattr_exhausted(rc)` maps `EFS_ERR_BUSY` / `EFS_ERR_NOT_PRIMARY` from the retry loop to
`EFS_ERR_NO_QUORUM`; used on the transport-failure path of `efs_client_rpc_getattr` and `efs_client_rpc_getattr_permissions`.
`src/client/efs_fuse/lookup.c`: the same mapping on the result of `efs_client_rpc_lookup_parent` in the lookup op
(`efs_fuse_lookup_at`, which serves `stat()`, `open()` and the name walk before `mkdir()`). The lookups of `unlink()`,
`rmdir()` and `rename()` (`check_sticky_name`, `efs_client_victim_lookup`, `victim_observe`, the rename source) are not mapped:
they keep `EBUSY`, which POSIX lists for them and K126 ruled for "the victim kept moving". No timeout, bound or sleep changed.

## Every call that reaches a mapped read, errno before and after

Measured = forced run below. By reading = same code path, not forced.

| call | read | before | after | |
| --- | --- | --- | --- | --- |
| `ftruncate()` | GETATTR | `EBUSY` after 8.00 s | `EIO` after 8.00 s | measured |
| `stat()` of a path | FUSE lookup | `EBUSY` after 37.5 s, then 15.95 s | `EIO`, same times | measured |
| `open()` of a path | FUSE lookup | `EBUSY`, same times | `EIO`, same times | measured |
| `unlink()`, `rename()` | the kernel's lookup of the name (the FUSE lookup op) comes first | `EBUSY` after 37.5 s, then 15.95 s | `EIO`, same times | measured |
| `chmod()`, `chown()`, `utimes()` by path | permission GETATTR (`namespace.c:456,487`), after the kernel lookup | `EBUSY` | `EIO` | by reading |
| `link()`, `rename()` source refresh, `readdir` attribute reads | GETATTR through `stat_refresh` | `EBUSY` | `EIO` | by reading |
| `fstat()` of a cached inode | none (answers from the cached row) | unchanged | unchanged | by reading |
| `write()`, non-root caller, needs the privilege read | GETATTR; `efs_fuse/write.c:608-611` turned `EBUSY` into `EAGAIN` | `EAGAIN` | `EIO` | by reading; intended: a blocking write never has `EAGAIN` in POSIX, and `EIO` is the honest answer for a read that could not be served; a non-blocking descriptor loses a retriable `EAGAIN` for the same state |
| the K159 re-walk after `open()` (`lookup.c` retry on `-EBUSY`) | GETATTR in `efs_fuse_open_ino` | retried on `-EBUSY`, bounded | stops at once with the last good row: the exhausted read had used its whole budget, a retry had no reason to succeed | by reading |

The kernel's own lookup of the name comes before `unlink()`, `rmdir()` and `rename()`: it is the FUSE lookup op, so with no
quorum those calls usually end at that lookup, with `EIO`, not at their own victim lookup. In the forced run (members 2 and 3 stopped, member 1 answers `BUSY`) `unlink()` and `rename()` end at that
kernel lookup, so they return `EIO` here, not the `EBUSY` that K126 kept for their own victim lookups. Their own victim lookups
(`efs_client_victim_lookup`, `check_sticky_name`) still keep `EBUSY`; they are reached only when the kernel lookup was served.
Telling "a member answered `BUSY` to the end" from "nobody served" is not possible in the lookup op: both end the retry loop
the same way (`last_status=5` in both runs). Open question for the lead: accept `EIO` from the kernel's lookup for
`unlink()`/`rmdir()`/`rename()` without quorum, or have the lookup op keep `EBUSY` and give `stat()`/`open()` the `EIO` by
another route (it would need the caller's identity in the lookup op).

Unchanged by design: a status the server sent (it cannot be `BUSY` for GETATTR or LOOKUP at the end of the loop: every served
`BUSY` is retried); `EAGAIN` and `ESTALE` where they were meant; `ENOENT` is never used for an unreachable member (I9).

## The 16 s and 38 s of `stat()` and `open()` without quorum (measured, not changed)

`stat()` and `open()` of a path took 37.51 s (first call) and 15.95 s (second call) in all runs, before and after. Log:
`retry-stop type=43 attempts=16 reason=attempt-cap elapsed_ms=15952` (second call) and `21555` (first call, which also waits
for the stopped member's 5 s exchange bound). Cause, read from `src/client/inode_rpc.c` (`for (; deadline_bounded || attempt <
16; ...)`): the lookup does not run inside the bounded scope (`efs_client_rpc_bounded()` is 0), so it ends at the attempt cap of
16, about 1 s per attempt, not at the common progress wait of D64. `ftruncate()` is bounded and ends at 8.00 s. The first call
is longer than the 30 s budget of D64. Not built here; for K204's Owed: "the name lookup does not use the common progress wait",
to be fixed by using that wait, never by a new or longer timeout.

## Measured (fcstor011, TCP, three members)

Cell `tcp:3:N2` with `EFS_HALT_ALSO=3` (members 2 and 3 stopped 1 s after the setup, no quorum), 10 runs, calls on member 1's
mount: `ftruncate` of 4 MiB to 1 MiB + 100 B, `stat`, `open`, `unlink`, `rename`, two passes (the second 20 s after the stop).

| tree | errno | `ftruncate` s (pass 1 / 2) | `stat`, `open`, `unlink`, `rename` s (pass 1 / 2) | calls |
| --- | --- | --- | --- | --- |
| devel `00d638a88` | `EBUSY` | 8.00 / 8.00 | 37.51 / 15.95 | 50 of 50 |
| code commit `5f61ebd16` | `EIO` | 8.00 / 8.00 | 37.51 / 15.95 | 50 of 50 |

Before tree: devel `00d638a88` (efsd `e86e1685ae5491afba4d11f1b57c50b9f3b2a720be942d3fbf1ea1eedce523d4`, efs-fuse
`44f507dc5851c68e9465100e78720e47a16f38446306e244cc34924f629706f2`, run 59 for `ftruncate`, `stat`, `open`; run 61 for all
five), after tree: the code commit `5f61ebd16` (run 61, binaries below). Earlier after-runs, kept for the record: run 58 on `321a55301`
(this change before the lookup mapping moved to the lookup op, plus the dropped leader cut), run 60 on `e35d7b7af`: both `EIO`
60 of 60 for `ftruncate`, `stat`, `open`, the same seconds. Devel's `halted_calls.py` has no `EFS_HALT_ALSO`; the fix branch's
copy was used on the devel tree (a first devel run without it stopped one member and every call returned 0).
Run 61 binaries: devel efsd `fd9320a7b6960d8506c7fd7221ee8b38be5a11356ee3c3436c0e8a39036bdba1`, efs-fuse
`e3d4a3ac83b3947cd2ddd384389ab21c466ca6c88bf779d837822dbb61a6a7f8`; head efsd
`c3f91f305fcc73e1fd249a242031b26c6b529c47a8f9fa4e6db9d15579f3d272`, efs-fuse
`900d63435c8edaa4604a7991b2582864925bb8479014eceb47e3321cb4955455`.

One member stopped, six members, `tcp:6:I2` (the stopped member leads the file's group), `ftruncate()` 4 MiB to 1 MiB + 100 B,
100 runs per tree: first call 1 s after the stop: devel `dbe85425c` 0 `EBUSY`, longest 6.06 s; first call 5 s after the stop
(after the target's first missed probe, +4 s): devel `dbe85425c` 0 of 100, forward cut `75b979399` 0 of 100, the leader-cut head
`321a55301` 0 of 100, all longest 6.06 s. So the leader-stopped cut (`claude/k204-leader-cut`, head `321a55301`, dropped; in the
lead's bundle `~/efs-artifacts/k204-leader-cut-20261202/k204-parked.bundle`) has no failing case on devel and lands on its
unit cases only; it was not merged. The 3 of 100 of the forward-cut page was the O2 cell, fixed by the landed forward cut.

## Unit cases

`tests/test_k204_getattr_eio.py`: `efs_client_rpc_getattr` and `efs_client_rpc_getattr_permissions` return `NO_QUORUM` for an
exhausted `BUSY` or `NOT_PRIMARY`, a transport error keeps its status; the in-test mutant (mapping removed) fails: this is the
red-before (on devel's source the test stops at "missing getattr_exhausted"). `tests/test_k204_lookup_eio.py`: the lookup op
maps the exhausted lookup (fails on devel), and `efs_client_rpc_lookup_parent`, `efs_client_rpc_lookup` and
`efs_client_victim_lookup` (the lookup under `unlink()`, its sticky-bit check, `rmdir()` and `rename()`'s `victim_observe`)
keep `BUSY` and `NOT_PRIMARY`: that second half passes on devel too, a guard that those callers are not changed, not a
red-before. `tests/test_lookup_errno.py` now expects `EIO` for `BUSY` and `NOT_PRIMARY` from the lookup; `tests/
test_permission_metadata_question.py` slices `getattr_exhausted` too. Two budget rows (`tests/budgets.tsv`, 30 s ceiling each,
fast suite; the two new tests take about 1 s together). Every `tests/*.py` that slices a touched function was run on the Mac;
the changed ones also compile with the Python 3.9 of the gate hosts.

## Method

`EFS_HALT_ALSO=3 EFS_PUT_TICKET_DBG=1 EFS_K205_ALL_FORWARD=1 EFS_EVIDENCE_PORTS=19250-19299 sh
scripts/evidence/halted-member/run_halted.sh TREE OUT 10 "tcp:3:N2" ftruncate stat open unlink rename`, then errno and seconds
per call from each run's `result.json`. One-member cells: `run_halted.sh TREE OUT 100 "tcp:6:I2" ftruncate`, with
`EFS_HALT_FIRST_AT=5` for the +5 s series, and `ftruncate_dist.py`. Trees from the base tarball `efs-base-6ede10a1e` plus `git
diff --binary 6ede10a1e <commit>`, with the trace patches of the earlier pages. Raw logs outside Git: fcstor011
`~/efs-artifacts/k204-eio-20261202/` (`SHA256SUMS` sha256 `3b69e86bc1e847c4535253cbf1bce7eb79982873a8b10c33b9ef6a3ff10e70b4`;
runs 57 to 60), run 61 in `~/efs-artifacts/k204-eio-20261202b/` (`SHA256SUMS` sha256 `3d3f509069d8955dbf0567f950f6a724c854fae03b6fbf65b2a6b9e435d2b690`); run trees deleted. Gates on intel1 (8 cores, Python 3.12, tree = `git archive` of `5f61ebd16`, TMPDIR outside the tree): `make test` rc 0 (878 `PASS` lines),
TSan `VERDICT: PASS (105 run, 0 failed, 873s)`, ASan `VERDICT: PASS (120 run, 0 failed, 682s)` (EXPECTED on devel `3c7979011`: tsan
105, asan 120). The wave gate on node9900 and fstor007 is the lead's.

## Limits

TCP, one host, `SIGSTOP`, 10 runs of the no-quorum cell. The "by reading" rows were not forced. A loaded but alive member that
misses one 2 s heartbeat probe has its pending forwarded reads cut once by the merged forward cut; if every host of the group is
that slow, `stat()`, `open()` or `ftruncate()` can return `EIO` after the mount's 8 s where the old wait might have returned 0
(accepted by design, as for the forward cut). A `BUSY` outlasting the budget (a name a `rename()` keeps replacing) now gives
`stat()` and `open()` `EIO`, as stated above. RDMA not run.

## Proposed line for the limits page

"When the retry budget of an attribute read or name lookup runs out (no quorum, or no member answering), `stat()`, `open()` and
`ftruncate()` return -1 `EIO`, after 8 s (`ftruncate()`) or 16 to 38 s (`stat()`, `open()` of a path); never `EBUSY` and never
`ENOENT`. `unlink()`, `rmdir()` and `rename()` keep `EBUSY` for a victim that kept moving."
