# K465: SIGKILL ends a metadata read's wait (design; red unit only)

## How a killing signal is told apart, today

`write.c`: libfuse calls the request's interrupt callback for **any** signal; `sigkill_pending()` reads
`/proc/<tid>/status` and only a pending `SIGKILL` cancels the wait record, asked again at every look because the kernel
sends one interrupt only. Linux marks `SIGKILL` pending too for an unhandled fatal signal (Ctrl-C, `SIGTERM`), but not
for the core-dumping ones (`SIGQUIT`, `SIGABRT`); from the kernel source, not measured here.

- `write()`, `fsync()`, `close()`: `fuse_interrupt_watch()`. Only a kill cancels; any signal is also *noted*, and the
  one wait others can prolong without end ends on it with `EINTR` (K208).
- `open()`: no watch when it runs in its handler. A **parked** open returns `EINTR` on any signal
  (`delegation.c` 1727).

## Sharing: no second mechanism

K410's commits already export `fuse_kill_watch()` (a kill only, nothing noted) and `fuse_interrupt_end()`, declared in
`fuse_internal.h`. This branch now has them by merge; `git merge-tree` against `claude/fix-k459` is clean. The handlers
need no further line in `write.c`.

Each handler takes, around its work, a `follow_only` wait scope (RPCs keep their own bounds), `fuse_kill_watch()`, and
on the way out `fuse_interrupt_end()`. The RPC loop needs no change for the retries: it already ends when its wait
record is cancelled. Tried on `ll_getattr` and reverted: `stat()` ends with `EINTR` at 5.55 s for a kill at 5 s.
This is the same line per handler as [the request's end](k465-request-end-design-20261222.md); one begin/end pair does
both.

## An ordinary signal reaches EINTR today

**Yes.** `efs_metadata_interrupted()` is `fuse_req_interrupted()`, true after any handled signal:

- `getattr.c` 299 and `lookup.c` 305: a `stat()` that was failing anyway reports `EINTR` instead of its error;
- the same function is `efs_client_session_stop`: a handled signal ends a session admission between tries (K329);
- a parked `lookup`/`getattr` replies `EINTR` to `SIGWINCH` or `SIGCHLD` (`delegation.c` 1437).

Proposed: one function next to `sigkill_pending()`, `fuse_req_killed(req)` (interrupted and `SIGKILL` pending; about
five lines in `write.c`, away from K459's hunks), used by `efs_metadata_interrupted()`, the parked attribute call and
the parked open. A blocking lock keeps `EINTR` on any signal, as Linux has it.

## Where "within 2 s" would not hold

- **A silent member.** The kill is seen between tries. A reply wait (`efs_conn_recv_msg`) is not woken and lasts up to
  the socket timeout, 30 s. Proposed: with a watch set, wait for the reply in turns of at most 1 s. RDMA receive and a
  `connect()` to a host that drops packets: not looked at yet. A stopped cluster refuses, so the mounted check there
  does not cover this.
- **A kill also cuts `efs_metadata_end()`** where it sits inside the handler's work: the barrier's `CANCEL` has to go to
  the cleanup queue. To be shown by a unit before the mount.

## unlink()

If the request was sent and no reply came, the caller dies and **the name may be gone or not**. The identity is not
reused: its sequence comes from a counter that only rises (`inode_rpc.c`, `opid_next++`); only the slot is freed. A
reply already received is returned as usual. The same holds today when the 30 s deadline passes.

## The two read waits with no deadline, and what they hold

- Background `REPORT`'s repair `getattr` (`write.c`, about 3800): holds the file's `REPORT` publication slot, so its
  `fsync()`/`close()` wait; unmount joins that thread.
- `dcache_retire_gone()`'s `getattr` after a refused `PUT` (flush and reclaim threads): no cache lock, but the chunk's
  `PUT` window stays open, which `fsync()`/`close()` of the file wait for.

Both now end after 30 s (before: about 10).

## Built and measured

`5cfd0449e`: the watch is in the handlers' scoped line; no `EINTR` conversion (the dying caller never sees it); inside a
request `efs_client_rpc_past_deadline()` is also true for a killed caller, else the retry loops above the RPC layer
would spin to the clock; `efs_metadata_interrupted()` asks for the kill there, so no line in `write.c`; a parked
lookup's step is watched too. A parked open still returns `EINTR` on any signal.

Mounted, node9900, all three members stopped with `SIGTERM`, two rounds, identical: `stat()`, `open()`, `unlink()` of a
known name `EIO` at 60.00 s, `mkdir()` 30.00 s; `kill -9` 5 s into `stat()`, `open()`, `unlink()` or `mkdir()`: the
process ends 0.55 s later; `stat()` with a handled `SIGUSR1` 5 s in: `EIO` at its own end, not `EINTR`. Not covered: a
silent member (a reply wait is not woken, up to 30 s), a `BUSY` answer on a mount (`NOTRUN`), a kill after a mutation
was sent (the members were stopped before the calls).

## Reply turns (built, then removed)

The wait for a reply ended on a pending `SIGKILL` and gave up that one connection (`4ded72c64` to `6c2f89c3d1cc`). It
added something only where the member answers `K106`'s exchange, that is, a healthy or busy member, and there it did
harm: each cut cost a new connection, a full member leaves dials unanswered, and writes were acknowledged with a copy
missing (3,691, 3,232 and 2,795 in the kill cell at a member at its cap, base 0). Removed (tech lead and fable, Dec
23). A killed caller now waits for its reply as on base. With a silent member `K106` ends every waiting connection,
the killed caller's too (about 6 s), and the request then asks nobody else (`01702a52f`, `13753cce1`, `5cfd0449e`).
Not covered: a member that answers the exchange but not this request holds a killed caller to the connection's
receive timeout, 30 s (`EFS_IO_TIMEOUT_MS`), as on base.

## Signals on a waiting call, measured (`78f1f53bc`, node9900, three members, one run each)

The signal is sent 5 s into the call; the time is until the process has ended.

| Call and signal | members stopped (`SIGTERM`) | members silent (`SIGSTOP`) |
|---|---|---|
| `stat()`, `kill -9` | 0.56 s | 0.00 s (not explained: faster than a reply turn) |
| `stat()`, `SIGINT`, no handler | 0.56 s | 0.46 s |
| `stat()`, `SIGQUIT` | 25.16 s (the call's own end) | 25.15 s |
| `open()`, `kill -9` | 0.56 s | 0.56 s |
| `unlink()`, `kill -9` | 0.56 s | 0.56 s |

The silent run logged 3 members marked down, the stopped run none.

## Gates (Dec 22)

- `make -i test` (node9900, `8804c8d43`): 0 ignored failures. Not run beside `devel`.
- `make tsan-check` (node9900, `1bf9d6221`): 141 run, 3 failed: `session_latch` and `tsan_tsd_destructor` as on the base,
  and `k171_progress`, a timing race in `delegation_attr_wake.py`'s `kill-stat` case (fixed in the test; that entry then
  passed 3 of 3 at `3272a1462`).
- `make asan-check` (fcstor006, `78f1f53bc`): 152 run, 21 failed for want of `EFS_STORE_ROOT`; those 21 rerun with it: 0
  failed. No single clean run.
- `NOTRUN`: the `BUSY` answer on a mount.
