# K488: a `stat()` that outlasts the member verdict, and what it waits behind (Dec 23)

A test build of nothing: `afccb6613` as built, node9900, three members and one mount over TCP,
`tests/test_k106_halt_fsync_live.py` with `K106_META=1`, `K106_QUOTA=16G`, member 3 frozen (`SIGSTOP`) at +5 s.

## Result (measured)

| Freeze | Series | `stat()` over 10 s | started | returned 0 |
|---|---|---|---|---|
| 20 s | run 3 of 3 | 14.53 s (two threads) | stop+5.57 s | stop+20.10 s, at the resume |
| 60 s (`K106_HOLD=60`) | run 15 of 15 | 24.45 s (one thread) | stop+5.56 s | **stop+30.01 s, 30 s before the resume** |

So the wait is bounded by about 30 s, not by the freeze. It is still past the 5.5 s every other call took.

Run 15, the only mount line at that instant: `reply-eio call=ll_release ms=30005` at stop+30.00 s, a `RELEASE` that
began at stop+0.0 s. The stalled thread had closed `f{n}` at stop-0.003 s and `stat()`ed the same `f{n}` after its
`mkdir()`. The load threads' kernel wait point was `request_wait_answer` throughout: they waited for the mount, not
on the kernel's directory lock. The mount's own threads were not sampled in this run (the sampler's pattern missed
`efs-fuse`; fixed for the next series).

## Reading (by timing and source, not observed)

The `stat()` waits for this mount's own release of the file (`own_release()` in `delegation.c`, `K301`: parked,
retried every 20 ms, prints nothing). The release has an exchange with the frozen member in flight that the `K106`
silence check did not cut at stop+5.5 s (it cut 10 connections then), so it waited its own 30 s. Which exchange that
is is **not identified**: no line names it. `reconcile()` reaches it through `observe()`.

A second effect: that `RELEASE` ended `EIO`. `close()` had already returned 0 and the kernel drops a release's
error. Whether the delegation is left behind afterwards was not checked.

## Reproduce

On a host with FUSE, from a built tree:

```
EFS_STORE_ROOT=<store> TMPDIR=<run dir> K106_HOLD=60 K106_META=1 K106_QUOTA=16G K106_KEEP=1 \
  python3 tests/test_k106_halt_fsync_live.py
```

Repeat until a `stat` in `ops.jsonl` exceeds 10 s (1 in 3 at 20 s, 1 in 15 at 60 s here). Kept: node9900
`/data1/efs/runs/k488/tmp60/15`, `logs60/15.wchan`.

## Missing

The exchange inside the release: a mount line when a release step waits over 5 s, or the mount's thread stacks
(node9900 has `ptrace_scope=2`; fcstor006 has 0).

## Observed, and fixed (`4eb8c2c5b5d3`)

A private diagnostic build of `afccb6613` (never merged) printed each `DELEGATE` step over 2 s. To hit the window on
purpose a second private build pauses 2 s between the release's delegation read and its `SURRENDER`; member 3, leader
of both metadata groups, is frozen in the pause (`SIGSTOP` right after `close()` does not hit it: the read goes first,
is cut at 5.5 s, and the surrender goes elsewhere). fcstor006, five runs a build:

| Build | the `SURRENDER` | release |
|---|---|---|
| before | `nid=3 attempt=0 lost=1 ms=28015..28028`, step `rc=-6` | `reply-eio ll_release ms=30029..30081`, 5 of 5 |
| with the fix | cut, asked of another member, step `rc=0 ms=3987..4092` | no `EIO`, 5 of 5 |

The missing piece named above is so: `session_revoke_submit()` sent `DELEGATE` with a raw send and receive, so the
`K106` silence check never saw it; the socket's 30 s and the release's 30 s ended together and no other member was
asked. `DELEGATE` now goes through `rpc_mkfs_exchange()`; `BEGIN` and the rest of the ladder are unchanged.

**A second mount while the member was still frozen** (before the fix, after the `EIO`): `stat()`, `open()`, `read()`,
`write()`, `fsync()`, `close()` all succeeded; the bytes, size and mtime were the first mount's; the slowest call was
5.0 s, one `K106` cut. The rights came back when the second mount asked; whether unasked is not measured. So no
failed call and no old bytes: blocks alpha stays no by this.

**While the release was still hanging** (same cell, the second mount asks 5 s or 12 s after the freeze, three runs
each). Before the fix its `stat()` waited for the first mount's 30 s to run out: 25.0 s asked at 5 s, 18.0 to 18.1 s
asked at 12 s, ending 30 s after the freeze, in 6 of 6; then everything succeeded with the right bytes. That is the
longer wait another machine sees, for fable's rating. With the fix every call was done within 5.0 s of its asking, 6
of 6. The 5 s waits that remain are `K106`'s cut on the second mount (`node-waiter-cut: node=3 conns=.. silent for
the whole exchange bound`, or `node-dial-silent: node=3 marked down` for a new connection).

**Asked again.** The member keeps no receipt for a `DELEGATE`: the guard is the revision the command names
(`efs_delegation_apply_attrs()`: `expected != old.revision` is `STALE`; before the mirror it is `BUSY`). So a
`SURRENDER` applied and then asked again answers `STALE`, not `OK`: the mount reads the state, sees it is not the
owner and ends the release with success. One side effect: `answer()` takes back its `own_loss` mark on `STALE`, so
the file counts one lost grant and asks for rights later next time; no data is dropped and nothing is reported.
`test_session` has the repeats (`SURRENDER`, `GRANT_ACK`, `FLUSH_FAILED`, quota attributes) and a late `SURRENDER`
after a new grant, refused. The cut connection is destroyed, not pooled (`efs_client_conn_drop()`), so a late reply is
read by nobody. A member that is only slow is not cut: that is the `K106` rule, unchanged.

Unit: `tests/test_k488_surrender_cut.py`, red before (`rc=-13` after 30,010 ms, one send), green after (5,510 ms,
two sends). `test_k114_read_sites.py` now pins that only `DELEGATE` may be cut.

## `K466` is not this

Its kept mount logs (node9900 `k466wr-12221721`, 80 ms per sync, 23 failed releases): `answer-flush rc=0`, then
`reconcile-exit call=wait rc=-8 ms=30000` for 22 and `call=transition` for one. What fits: the release's 30 s and the
`EIO`, the drain done. What does not: it ran out in the loop's wait between steps, not inside an exchange, and no
member was silent (no `node-waiter-cut`; 5 lost receives in all seven mounts). The line fixed here does not explain
[K466](../k/K466.md).

## Member-fault cells of the gate (44936348edbd against 406d747d0d09, fcstor004, TCP, 3 rounds)

| Cell | head | base |
|---|---|---|
| K106 frozen member, `K106_QUOTA=16G` (`test_k106_halt_fsync_live.py`) | 0 errors in 3 of 3; longest 5.2 to 6.5 s | 0 errors in 3 of 3; longest 5.6 s |
| the same with `K106_META=1` | 0 errors in 3 of 3; longest 5.7 s | 0 errors in 3 of 3; longest 5.7 to 7.1 s |
| K109 stalled member (`k109_stalled_member_unmount.py --runs 20`) | 60 of 60 | 60 of 60 |
| one member killed, plain / leader | 0 failed calls or writes in 6 of 6; longest 0.09 / 2.36 s | 0 failed in 6 of 6; longest 0.05 / 1.56 s |
| one member frozen, plain / leader (chmod, chown, utime beside writes) | 0 failed in 6 of 6; longest 0.05 / 5.59 s | 0 failed in 6 of 6; longest 0.04 / 20.02 s |

Arm 3 of the `flock` cell (`test_k106_flock_guards.py 3`, expected to fail), logs
`~/orcd/scratch/efs/k488a/keep-flockg3/`: on both `406d747d0d09` and `44936348edbd` the waiting `flock(LOCK_EX)` (line 88)
raised `BlockingIOError: [Errno 11] Resource temporarily unavailable`, and the harness then printed `UNMOUNT FAILED` for
its `holder` and `waiter` mounts (still used by the test itself). Nothing else in the logs is needed.

`tests/test_make_test_recipe.py` on fcstor004 with its Python 3.9.25, `6eb99e46f455`: pass.

## Not run

- `posix_identity`: needs root.
- K286, K287, K288: the rows name no test.
- A shortcut in `delegation.c`: when the SURRENDER asked a second time answers STALE and the mount's rights show no owner,
  the mount takes it that its first SURRENDER applied, and counts no loss. A fence or a reclaim by the server also removes
  the owner, so a loss of that kind is not counted here. The session is lost in that case anyway.

## The group's final head

`git diff --stat 406d747d0d09 b761dd85ab60`: `tests/test_k236_cross_mount.py` only (7 insertions, 3 deletions).
