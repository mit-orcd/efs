# K465: a metadata read ends by time, not after 16 tries (design, Dec 22)

Approved by fable with option (a) for the queue. Source lines are a574ff1fb's.

## Defect

`rpc_send_recv_shard_once` gave up after 16 attempts when the caller had no thread deadline and no wait scope. In a
stubbed fake-clock unit that is 9.55 s of `BUSY`, also when the answer would have come at 20 s; `open()` and `stat()`
then return `EIO`. On a mount one try can take up to 400 ms in the server plus 50..800 ms of client pause, so the 16
tries took 16 to 18.5 s in the kept run.

## Change

`LOOKUP`, `LOOKUP_PATH`, `GETATTR`, `READLINK`, `XATTR` get and list, and `GETCHUNKS` enter a wait scope of their own
when the caller has no bound: the end is the start of the call plus `EFS_WAIT_B_MS` (30 s). No new constant.

**The end is fixed and never renewed, by design.** A metadata read has no intermediate state: `BUSY`, a lost reply and
`NOT_PRIMARY` are not progress, and the answer ends the call.

- The result code is what the 16 tries gave: `BUSY` answered, `NET` with nobody reached, `NOT_PRIMARY`.
- A caller with a thread deadline or an outer scope is unchanged. A `read()` whose `GETCHUNKS` runs inside its own
  budget keeps that end and gets no second 30 s.
- A wait scope does not bound a connection checkout or a reply wait: both read only the thread deadline.
- From the 16th try on a `NOT_PRIMARY` hint is paused on too, as `GETCHUNKS` does. Without it two members naming each
  other spin at network speed for 30 s (K421). Unit: 53 sends in 30.4 s.

## One bound for busy, silent and refused: the price, measured

Fable accepted one 30 s bound for the three states **on the condition that `unlink()` already waits about 30 s on
devel. The mounted run shows it does not**, so this choice is open again.

All three members stopped cleanly (`SIGTERM`, exit 0), node9900, two rounds with identical times:

| call | devel `2174d9052` | branch `2a4df1566` |
|---|---|---|
| `stat()`, `open()`, `unlink()` of a name the mount has looked up | `EIO` 19.10 s | `EIO` 60.71 s |
| `mkdir()` of a new name; `stat()` after the failed one | `EIO` 9.55 s | `EIO` 30.35 s |
| `kill -9` 5 s into a `stat()`: the process ends after | 4.55 s more | 25.35 s more |

Each syscall on a known name pays the bound twice. Traced (`efs-fuse -d` and a private print per RPC, `2174d9052` and
`33c00c5d8`): `stat()`, `open()` and `unlink()` are each two `LOOKUP` requests with a `FORGET` between, one `LOOKUP` RPC in
each, 9.55 s an RPC on devel and 30.36 s on the branch; `UNLINK` and `OPEN` are never sent. `mkdir()` and the second
`stat()` are one `LOOKUP`. With `entry_timeout=0` a failed revalidating `LOOKUP` invalidates the dentry and the kernel
looks the name up again.

Units, one per state (`tests/test_k465_read_cap.py`, one call, not one syscall): all busy ("BUSY for ever") ends at
30.35 s with `BUSY` (`getattr`: `NO_QUORUM`); all refused at 30.35 s and all silent (4 s a try) at 31.15 s with `NET`.
The program gets `EIO` for each. On the old source: busy and refused 9.55 s, silent 73.55 s.

## Calls that keep the cap

Open on the row. The cap applies only to a caller with no thread deadline and no wait scope. Fable's condition listed
six calls as `EIO` at about 17 s; three of them have a deadline of their own (`src/client/ops.c`), so they end
differently.

| call | why it keeps the cap | a program sees |
|---|---|---|
| `XATTR` set and remove | mutation with an operation identity; its resolve path is separate | `EIO` at about 17 s (the handlers set no deadline) |
| `FLOCK` from `F_GETLK`, `F_SETLK`, `F_SETLKW`, `F_UNLCK` and `flock()` | writes or reads lock state; a lock wait has its own rules | the handlers set no deadline: the send gives up after 16 tries (about 17 s when answered `BUSY`); `flock(LOCK_NB)` also asks again for up to 30 s when the identity window is full |
| `FLOCK` from the release at `close()` | | not the cap: 30 s deadline (`plock_release`) |
| `HOLD` | | `efs_client_rpc_hold()` has no caller |
| `UNLINK`, `LINK` | mutation | not the cap: the client sets `EFS_IO_TIMEOUT_MS` (30 s) when there is none |
| `RENAME_AT` | mutation | not the cap: 8 s deadline and 8 tries of its own |
| `CREATE`, `MKDIR`, `RMDIR` | mutation | not the cap: 30 s deadline |
| `APPEND_HOLDERS` | a read, but its one caller sets a 1 s deadline (`EFS_APPEND_HOLDER_MS`) | not the cap |
| writer view, lane writer view, lane bootstrap, delegation query | own loops of 8 tries | not traced |
| dual send (`CREATE` without a parent route, `REPORT_CHUNKS`) | own loop of 16 | not the cap: under a deadline or scope |

The list of unbounded read callers in FUSE was found by grep, not traced call by call. Internal reads with no
deadline (not a program's call) now also wait up to 30 s.

## Internal reads that now wait up to 30 s (from source)

Every caller of the changed reads outside `inode_rpc.c` was listed, and checked for a deadline or scope and for what
it holds. No session or lease thread calls one. Read workers run under their read's deadline; rename, unlink and link
under their own; a synchronous REPORT under its 8 s. Two paths have no deadline and are waited for:

| path | held or blocked | who waits |
|---|---|---|
| background REPORT (`write.c`, `!sync`), the repair `getattr` for a chunk record with no staged row | the file's REPORT publication slot; the snapshot locks are already dropped | `fsync()` and `close()` of that file, each within its own bound; unmount, which joins the thread |
| dcache reclaim thread, `dcache_retire_gone()` after a PUT failed `NOT_FOUND`, `STALE` or `QUOTA` | no cache lock; the one reclaim thread is busy | work that needs reclaimed buffers |

Both waited up to about 17 s before; the bound is longer, the shape is the same. Both need a group that does not
answer at the same moment. Not reproduced.

## Behind one directory

With a 30 s end each, N calls waiting one behind another can take N x 30 s, worse than the 88 s seen for five opens.
Accepted (option a). Why they queued: kernel directory lock: not verified.

## SIGKILL (lands with K410's second commit, after K459)

The lookup and getattr handlers take `fuse_kill_watch()` in a `follow_only` scope. The loop's own scope is not
`follow_only` and shares the record, so `efs_wait_over()` ends on the kill. No signal check in `inode_rpc.c`.

## Why `BUSY` for 16 s: not established

The rerun did not reproduce the failure. fstor007, cap 128, 12 mounts with 8 writers, TCP, three members on one
host, private builds with prints at each server `BUSY` exit and at the client, `EFS_READ_PROF=1`, five alternating
rounds of `e7def35f3` (the allowance branch's base), `87343b548` (`claude/fix-k395-allowance`) and devel `2174d9052`:
no `open()` failed in 15 cells, no lookup was answered `BUSY`, no `attempt-cap` line. The only `BUSY` prints were 15
of `read_proof.c:196` (the coalesced waiter's timeout), none for a lookup. `fsync()` `EIO` was seen in all three trees
(cells with any: 4 of 5, 2 of 5, 3 of 5). So the run says nothing about whether
[K395](../k/K395.md)'s change removes the 16 s, and they stay unexplained. The earlier reading stands as source only:
no read proof within 400 ms.

## Unit

`tests/test_k465_read_cap.py`: the real send loops and `progress.c`, stubbed wire, fake clock. On the old source 14
cases fail; bounded callers pass on both. It does not show `read()`'s own budget at `GETCHUNKS` with a real reader,
nor anything on a mount.
