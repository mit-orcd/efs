# K204: a read that no member serves ends as EIO, not EBUSY (Dec 2)

Row: [K204](../k/K204.md). Follows [the forward-cut page](k204-forward-cut-20261202.md) (landed, wave 232). Release
gate: NOTRUN (live cluster gates deferred by the user).
**Verdict: PASS for the change's purpose. Three members, two stopped with `SIGSTOP` (no quorum), calls from the
running member's mount, 10 runs, two passes each: before (devel `00d638a88`) `ftruncate()`, `stat()` and `open()` return -1
`EBUSY` in 60 of 60 calls; after, -1 `EIO` in 60 of 60 calls. Nothing is faster or slower. With ONE member stopped nothing
reproduces on devel any more (0 `EBUSY` of 100 at +1 s and of 100 at +5 s).**

## In operator terms

POSIX has no `EBUSY` for `stat()`, `fstat()`, `open()` or `ftruncate()`. When no member can serve the read the call
cannot be answered at all, which is `EIO` (the file is not changed; nothing was written). Before, the mount's retry loop
returned its "busy" code when its budget ran out (`reason=deadline`, or `reason=attempt-cap`), and the FUSE layer showed it
as `EBUSY`, which tells a program that waiting and calling again works. Now the exhausted read ends as `NO_QUORUM`, which the
FUSE layer already shows as `EIO`. A status the server really sent (`BUSY` in a reply) is untouched.

## What changed (`src/client/inode_rpc.c` only)

`getattr_exhausted(rc)`: `EFS_ERR_BUSY` or `EFS_ERR_NOT_PRIMARY` returned by the retry loop becomes `EFS_ERR_NO_QUORUM`.
Used on the transport-failure path of `efs_client_rpc_getattr`, `efs_client_rpc_getattr_permissions` and
`efs_client_rpc_lookup_parent` only. A reply the server sent (status field) is mapped as before. No timeout, bound or sleep
was changed.

## Every call that reaches the mapping, errno before and after

Measured = forced run below. By reading = same code path, not forced.

| call | path | before | after | |
| --- | --- | --- | --- | --- |
| `ftruncate()` | attribute read (GETATTR) | `EBUSY` after 8.00 s | `EIO` after 8.00 s | measured |
| `stat()` of a path | name lookup (LOOKUP) | `EBUSY` after 37.5 s, then 15.95 s | `EIO`, same times | measured |
| `open()` of a path | name lookup | `EBUSY` after 37.5 s, then 15.95 s | `EIO`, same times | measured |
| `fstat()`, `access()`, `chmod()`, `chown()`, `utimes()`, `link()`, `readdir` attribute reads | GETATTR, permission GETATTR, `stat_refresh` | `EBUSY` | `EIO` | by reading |
| `mkdir()`, `unlink()`, `rmdir()`, `rename()` | the name lookup before the operation | `EBUSY` | `EIO` | by reading, one unit assertion per caller |

Unchanged by design: a reply the server sent with `BUSY` (a busy directory for `rmdir()`/`unlink()`, rename's retry bound
under K126, the K121 truncate caller error); `EAGAIN` for a non-blocking descriptor; `ESTALE`; `ENOENT` is never used for an
unreachable member (I9).

## The 16 s and 38 s of `stat()` and `open()` without quorum (measured, not changed)

`stat()` and `open()` of a path took 37.51 s (first call) and 15.95 s (second call) in all 10 runs, before and after. Log:
`retry-stop type=43 attempts=16 reason=attempt-cap elapsed_ms=15952` (second call) and `21555` (first call, which also
waits for the stopped member's 5 s exchange bound). Cause, read from `src/client/inode_rpc.c:1232`: the loop is
`deadline_bounded || attempt < 16`, and the name lookup is not run inside the bounded scope
(`efs_client_rpc_bounded()` is 0 for it), so it ends at the attempt cap of 16, about 1 s per attempt, not at the common
progress wait of D64. `ftruncate()` is bounded and ends at 8.00 s. This is longer than the 30 s budget of D64 for the first
call. It is not built here; proposed for K204's Owed: "the name lookup does not use the common progress wait", to be fixed
there by using that wait, never by a new or longer timeout.

## Measured (fcstor011, TCP, three members)

Cell `tcp:3:N2` with `EFS_HALT_ALSO=3` (members 2 and 3 stopped 1 s after the setup, no quorum), 10 runs, calls on member
1's mount: `ftruncate` of 4 MiB to 1 MiB + 100 B, `stat`, `open`, two passes (the second 20 s after the stop).

| tree | errno | `ftruncate` s (pass 1 / 2) | `stat` and `open` s (pass 1 / 2) | calls |
| --- | --- | --- | --- | --- |
| devel `00d638a88` | `EBUSY` | 8.00 / 8.00 | 37.51 / 15.95 | 60 of 60 |
| fix (see below) | `EIO` | 8.00 / 8.00 | 37.51 / 15.95 | 60 of 60 |

Trees: devel `00d638a88` efsd `e86e1685ae5491afba4d11f1b57c50b9f3b2a720be942d3fbf1ea1eedce523d4`, efs-fuse
`44f507dc5851c68e9465100e78720e47a16f38446306e244cc34924f629706f2` (run 59, with the harness file of the fix branch copied
in, since devel's `halted_calls.py` has no `EFS_HALT_ALSO`; a first devel run without it stopped one member and every call
returned 0). Fix, run 58 on `321a55301` (this change merged with the dropped leader-cut, efsd
`960405700fd149b55b7abf9588101e62fe2bba4b5bbb0236b621f64846f26ecb`, efs-fuse
`55a4f9dec34f440a9355eb705e88913da42f19e9fe6f5d97d76197febce9fbfa`): `EIO` 60 of 60. Fix on the branch head
(run 60): RUN60.

One member stopped, six members, `tcp:6:I2` (the stopped member leads the file's group), `ftruncate()` 4 MiB to 1 MiB +
100 B, 100 runs per tree: first call 1 s after the stop: devel `dbe85425c` 0 `EBUSY`, longest 6.06 s; first call 5 s after
the stop (after the target's first missed probe, +4 s): devel `dbe85425c` 0 of 100, forward cut `75b979399` 0 of 100, the
leader-cut head 0 of 100, all longest 6.06 s. This replaces the 3 of 100 of the O2 cell on the forward-cut page for the
leader-stopped case: that case does not fail on devel, so the leader-stopped cut (`claude/k204-leader-cut`, head
`321a55301`, not merged, deleted) lands on its unit cases only and was dropped.

## Unit cases

`tests/test_k204_getattr_eio.py`: the GETATTR and permission GETATTR functions and `efs_client_rpc_lookup_parent`
return `NO_QUORUM` for an exhausted `BUSY` or `NOT_PRIMARY`, `NET` stays `NET`, a served `BUSY` stays `BUSY`; a mutant that
removes the mapping fails (red before: on devel's source the test stops at "missing getattr_exhausted").
`tests/test_k204_lookup_eio.py`: the FUSE status mapping gives `EIO` for `NO_QUORUM` and `EBUSY` for `BUSY`, and each caller
of the name lookup (lookup, i.e. `stat`/`open`/`mkdir`; unlink and rmdir through `check_sticky_name`; rename) passes the
status on without a `BUSY` remap. `tests/test_lookup_parent_wire.py` now expects `NO_QUORUM` for an exhausted lookup. Two
budget rows (`tests/budgets.tsv`, 30 s ceiling each, fast suite; both tests run in about 1 s together).

## Method

`EFS_HALT_ALSO=3 EFS_PUT_TICKET_DBG=1 EFS_K205_ALL_FORWARD=1 EFS_EVIDENCE_PORTS=19250-19299 sh
scripts/evidence/halted-member/run_halted.sh TREE OUT 10 "tcp:3:N2" ftruncate stat open`, then the errno and seconds per
call from each run's `result.json`. One-member cells: `... run_halted.sh TREE OUT 100 "tcp:6:I2" ftruncate`, with
`EFS_HALT_FIRST_AT=5` for the +5 s series, and `scripts/evidence/halted-member/ftruncate_dist.py`. Trees from the base
tarball `efs-base-6ede10a1e` plus `git diff --binary 6ede10a1e <commit>`, with the trace patches of the earlier pages.
Raw logs outside Git: fcstor011 `~/efs-artifacts/k204-eio-20261202/` (`SHA256SUMS`); run trees deleted.
Gates: GATES

## Limits

TCP, one host, `SIGSTOP`, 10 runs of the no-quorum cell (60 calls per tree). The call table's "by reading" rows were not
forced. A loaded but alive member that misses one 2 s heartbeat probe has its pending forwarded reads cut once by the
(merged) forward cut; if every host of the group is that slow, `stat()`, `open()` or `ftruncate()` can return `EIO`, not 0,
after the mount's 8 s where the old wait might have returned 0 (accepted by design, as for the forward cut). RDMA not run.

## Proposed line for the limits page

"With no quorum (a majority of members unreachable) `stat()`, `fstat()`, `open()`, `ftruncate()` and the name lookups under
`unlink()`, `rmdir()`, `rename()` and `mkdir()` return -1 `EIO`, after 8 s (`ftruncate()`) or 16 to 38 s (`stat()`,
`open()` of a path); never `EBUSY` and never `ENOENT`."
