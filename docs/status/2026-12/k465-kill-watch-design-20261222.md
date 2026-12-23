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

## Files and proof

`ll_run.c`, `delegation.c`, `inode_rpc.c` (reply turns), `fuse_internal.h`, `write.c` (`fuse_req_killed` only). The
request's end needs neither `main.c` nor `client_internal.h` (both K459's): `create` and `symlink` already have 30 s
and get no watch in this change. Red now: `tests/test_k410_setattr_busy.py`, "stat(): SIGKILL 5 s into the wait"
(30.35 s). Still to write: the same for `open()` and `unlink()`, the barrier case and the silent member.
