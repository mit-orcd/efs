# K465: answers to the four review points (Dec 23)

Source read at `4536fff89fca`; measured parts say so. No product code changed for this page.

## 1. errno per call

The line that turns `BUSY` into `EIO` is `lookup.c:379`: a `LOOKUP` that ends `BUSY` or `NOT_PRIMARY` is made
`NO_QUORUM`. It covers every call that resolves a name first, which is why the mounted tables show `EIO`. Nothing else
maps it. The other handlers use `fuse_stat_errno()` (`support.c`: `BUSY`, `NOT_PRIMARY` to `EBUSY`),
`efs_rc_to_errno()` (`namespace.c`: `BUSY` to `EBUSY`, `NOT_PRIMARY` and `NET` to `EIO`), or for `unlink()`/`rmdir()`
`fuse_unlink_errno()` (both to `EBUSY`).

By source, for the request's own exchange (after any path `LOOKUP`, which answers `EIO` for all three):

| Call | NET | BUSY | NOT_PRIMARY | Linux lists EBUSY |
|---|---|---|---|---|
| `stat()`, `lstat()` by path (`LOOKUP`) | EIO | EIO | EIO | no |
| `fstat()`, `stat(".")`, and a `stat()` parked behind another mount's rights | EIO | **EBUSY** | **EBUSY** | no |
| `open()` (its own reads and lease) | EIO | **EBUSY** | **EBUSY** | only `O_EXCL` on a block device |
| `access()` | EIO | **EBUSY** | **EBUSY** | no |
| `readdir()`/`opendir()` | EIO | **EBUSY** | **EBUSY** | no |
| `readlink()`, `getxattr()`, `listxattr()`, `setxattr()` | EIO | **EBUSY** | EIO | no |
| `statfs()` | never fails: local numbers | | | |
| `unlink()`, `rename()` | EIO | EBUSY | EBUSY, or EIO from `rename`'s last exchange | yes |
| `mkdir()`, `symlink()`, `link()` | EIO | **EBUSY** | **EBUSY** | no |

Bold: Linux lists no `EBUSY` there (D180). `K465` does not change any of these lines; which codes reach them is
decided by the exhausted exit of the RPC loop, which keeps the 16 attempts' codes.

## 2. What a member holds for a killed request

Only the handlers under `LL_REQUEST` have their RPCs cut by a kill: access, create, mknod, getattr, getxattr,
setxattr, listxattr, removexattr, link, lookup, mkdir, open, opendir, readdir, readlink, rename, rmdir, statfs,
symlink, unlink. `read`, `write`, `fsync`, `flush`, `release`, `flock` and `fcntl` locks are not among them.

Count first: the mounted cell had 175 to 183 of 200 kills between admission and reply (table on the gates page).

| Held by the member | Given back by |
|---|---|
| open lease (`open()`) | `open.c:840`: `efs_close_note()` keeps the row as close-pending; the retry thread sends the `CLOSE` |
| create's open step: lease and the rights it may grant | the same line, and `open.c:844` `efs_delegation_abandon()`, run by the callback thread |
| `CREATE_RETAINED` identity, reply unknown | `namespace.c:262`, or `:287` `efs_pending_create_settle()`, whose loop does not run for a killed caller and queues it for the retry thread |
| lease and rights taken, then a later step fails | `open.c:1763`, `namespace.c:284`: `efs_fuse_release_ino()`, whose unsent `CLOSE` stays close-pending |
| the attribute step's barrier | `delegation.c:2067`: a cancel that cannot be sent goes to `cleanup_add()`, the cleaner thread |
| directory operations (`mkdir`, `unlink`, `rmdir`, `rename`, `link`, `symlink`, xattr changes) | nothing for this request: the member finishes or aborts its own transaction, and keeps the receipt until a later op of the session acknowledges it |

## 3. The cut connections

The connection is this caller's alone (`conn_busy`). A killed request has at most one exchange in flight, so one kill
closes at most one connection per member it was talking to, and no more than the pool's slots can be out at once
(`pool_size()`, 64 by default, 256 at most). The slot is dialled again at the next checkout. A member at its own cap
may count the old socket until its thread reads end of file. `write()` and `fsync()` are not cut.

## 4. Why the interrupt function does not shut the socket down

Nothing speaks against it. The waiting thread would note (member, slot) in its wait record under `conn_lock` before
`poll()` and clear it after; the function would take `conn_lock`, check the note still names the slot, `shutdown()` and
mark `CONN_WAIT_CUT`, as `node_cut_slot_locked()` already does for another thread's verdict. The note cleared under the
same lock covers a slot given to another caller. No holder of `conn_lock` calls into libfuse, so the order (libfuse's
request lock, then `conn_lock`) has no reverse. An interrupt that arrives before the note is written is seen by the
cancelled check made after writing it. It removes the one second turn. Not changed; waiting for your reading.

## A listing longer than 30 s

`tests/test_k465_long_listing.py` runs `getattr.c`'s page loop over the real `efs_client_rpc_readdir_cur()` inside a
30 s request end: six pages of 10 s, all listed. It fails when the page RPC is made to honour the request's end.

## Member-fault cells

`2a8be3b525c0` beside `bcc9af9e74f7`, fstor007, the cells of the `K410` page, 3 rounds: no failed call in any arm on
either tree. Longest call head/base: leader frozen 5.6 / 20.0 s (one base round waited for the thaw), plain frozen
0.04 / 0.04, leader killed 1.4 / 1.6, plain killed 0.02 / 0.04, K106 7.0 / 5.6, K106 with metadata 5.6 / 5.6;
K109 20/20 on both.
