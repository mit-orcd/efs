# K465: one end per FUSE request

Fable's ruling (relayed by the tech lead, 2026-12-22): one 30 s end per FUSE request for busy, silent and refused. It
replaces the end per RPC of [the first design](k465-read-cap-design-20261222.md). Designed from source.

## Where the end is set

A value of its own, per thread, set at handler entry and cleared at exit. **Not the thread deadline**: a thread
deadline at entry becomes the absolute end of every D64 scope below it (`write.c` 718 and 1004, `append.c` 323 and
362), turns `wb_lock_budget()` from a lock into a timed try, and makes `efs_client_wait_resume()` fail past it.

`rpc_send_recv_shard_once` and the `GETCHUNKS` loop read it where they compute their own end today: a caller with no
deadline and no scope ends at the request's end, for every message type, mutating ones included. Without a request
(background thread) the present rule stays: reads get their own 30 s, the rest keep the 16 tries.

There is no single dispatch point: the ops table names each handler. It is one line in each, 20 handlers, all but
`create` and `symlink` in `ll_run.c`: lookup, getattr, readlink, opendir, readdir, access, statfs, getxattr,
listxattr, setxattr, removexattr, unlink, rmdir, mkdir, mknod, symlink, link, rename, open, create.

Not set, so their rules stay (the list for the row): `write`, `write_buf`, `flush`, `fsync`, `release` (D64 waits, and
K387's put wait inside them), `setattr` (K410's wait), `fallocate` (8 s), `read` (its own deadline), `getlk`, `setlk`,
`flock` (a blocking lock waits without bound; not in fable's list, please confirm). One more wait that must not be cut:
a parked `lookup`/`getattr` (recall of a file's attributes) is replayed through `ll_lookup`/`ll_getattr` with the
recall's deadline on the thread (`delegation.c` 1457, 1478), so its RPCs do not read the request's end.

## Handlers that already have an end

- `mkdir`, `rmdir` (`ll_run.c`), `create`, `symlink` (`main.c`): 30 s from entry, the same instant. No change needed.
- `unlink`, `link` (`ops.c`): 30 s only when no deadline, taken after the handler's first steps. They take the
  request's end instead.
- `rename`: **keeps 8 s and 8 tries.** It is shorter than the request's end, so it breaks no promise, and it was set to
  stop a permanent refusal from stalling for more than 80 s. The price: a rename during a restart gets `EIO` after 8 s
  where other calls wait 30. Changing that is a separate question.
- `open`'s lease acquire and `create`'s retry loops set 30 s from where they stand; they stay. `open(O_TRUNC)` truncates
  through the `setattr` path and keeps that path's rules.

## Files

`src/client/inode_rpc.c` (the value, its two readers), `efs_fuse/fuse_internal.h`, `efs_fuse/ll_run.c`, `ops.c`
(unlink, link). Not `write.c`, `append.c`, `release.c`, `main.c` or `client_internal.h`: `create` and `symlink` already
have the 30 s from entry.

## What it does not change

- The two-`LOOKUP` cases stay at about 60 s: each `LOOKUP` is a request. It changes requests that send more than one
  metadata RPC.
- A silent member can still outlast the end: the end stops the retries, while a reply wait reads only the thread
  deadline (socket timeout 30 s). Proposed: inside the RPC's own loop, set the thread deadline to the end and restore
  it on return, which bounds the wait without reaching any scope. Please rule.

## Proof

Red first: one request with two lookups answered `BUSY` ends at 30 s, not 60 (`tests/test_k465_read_cap.py`), and one
scope caller that outlasts 30 s. Mounted: the table on a stopped cluster again. Under `BUSY` nothing mounted has been
measured (`NOTRUN`); proposed: stop two of three members and see what the third answers.

## Built

`13753cce1`, as above, with the value in `progress.c` and the loop's bound taken off by a cleanup. The trace is on the
[first design's page](k465-read-cap-design-20261222.md). Under `BUSY` nothing mounted has been measured (`NOTRUN`).

## Data calls, as they are (read from the source, not measured)

Apart from the 30 s of one request's metadata calls:

| Call | Bound today |
|---|---|
| `read()`, `lseek()` (`SEEK_DATA`, `SEEK_HOLE`) | `LL_DATA_DEADLINE_MS`, 16 s for the whole request, `EIO` past it (`ll_run.c`) |
| `write()`, `fsync()`, `close()` | not that constant: the no-progress waits (30 s without progress); some `REPORT` and retry steps in `write.c` set their own 8 s |
| `fallocate()` | not that constant; no end of its own in the handler |

`K465` does not change any of them.
