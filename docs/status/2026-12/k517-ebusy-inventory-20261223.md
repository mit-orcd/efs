# K517: where the client turns "no answer in time" into EBUSY

Row: [K517](../k/K517.md). Reading only, nothing run. `devel` `00c7742f3a`; all paths are under `src/client/`. "Linux" is the ERRORS
section of the man page (man7.org, man-pages 6.20), read by a fetch agent; mkdir(2), symlink(2), link(2) and fcntl(2) twice. K470 is branch `claude/k465-k470` (`13715abd4a`), K478 and K510 are
`claude/fix-k510` (`38c751ade9`); neither is on `devel`.

## The three mappers

| Where | BUSY | NOT_PRIMARY |
| --- | --- | --- |
| `fuse_stat_errno()`, `efs_fuse/support.c:1208` | EBUSY | EBUSY |
| `efs_rc_to_errno()`, `efs_fuse/namespace.c:537` | EBUSY | **EIO** (falls to `default`; the row says EBUSY) |
| `fuse_unlink_errno()`, `efs_fuse/namespace.c:24` (also AGAIN) | EBUSY | EBUSY |

`xattr_rc_to_errno()` and `utimens_rc_to_errno()` exist only on `claude/fix-k510` and give EIO for BUSY.

## Calls that can get EBUSY and for which Linux lists none

Mapper S is `fuse_stat_errno()` (EBUSY for BUSY and NOT_PRIMARY), R is `efs_rc_to_errno()` (EBUSY for BUSY only), direct is a literal.
"Wait" means the request used up its time without an answer. Whether each internal request can in fact answer BUSY was not traced
request by request (by code, not observed); readlink(), readdir() and the xattr reads are shown by `tests/test_k204_lookup_eio.py` (P22).

| System call | File and line | Mapper | When | Changed by |
| --- | --- | --- | --- | --- |
| open(), creat(), mknod(): the name exists and its lookup fails | `efs_fuse/namespace.c:236` | S | wait | no |
| open(), open(O_CREAT): steps after the lookup or create | `efs_fuse/open.c:1670`, `efs_fuse/namespace.c:268,279,285`, `efs_fuse/delegation.c:1682,1684` | S | wait | **K470** (EIO) |
| mkdir() | `efs_fuse/namespace.c:318` | S | wait | no |
| symlink() | `efs_fuse/namespace.c:679` | S | wait | no |
| link() | `efs_fuse/namespace.c:719` | R; NOT_PRIMARY is a literal at line 720 | wait; also NOT_PRIMARY (line 720) | no |
| readlink() | `efs_fuse/namespace.c:694` | R | wait | no |
| readdir() | `efs_fuse/getattr.c:354` | S | wait | no |
| chmod(), fchmod() | `efs_fuse/namespace.c:572` | R | wait | no |
| chown(), fchown(), lchown() | `efs_fuse/namespace.c:645` | R | wait | no |
| write() or truncate() by a non-owner of a set-ID file (bits cleared first) | `efs_fuse/namespace.c:601` | R | wait | no (write() turns it into EIO, below) |
| utimensat(), futimens() | `efs_fuse/namespace.c:784,791,796,801` | R | wait (a flush, or the request) | **K478** (EIO) |
| truncate(), ftruncate() | `efs_fuse/namespace.c:840` | R | wait | **K510** (EIO) |
| fallocate(), posix_fallocate() | `efs_fuse/ll_run.c:513,537` | R | wait | **K510** (EIO) |
| setxattr(), getxattr(), listxattr(), removexattr() | `efs_fuse/ll_run.c:897,920,947,974` | R | wait | **K478** (EIO) |
| fcntl(F_GETLK) | `efs_fuse/plock_init.c:251` | R | wait | no |
| fcntl(F_SETLK, F_UNLCK) | `efs_fuse/plock_init.c:450` | R | wait | no |
| open(), stat(), read() of `.stats` | `efs_fuse/support.c:185,188` | R | wait | no |
| lookup, stat(), open(), read() of `.find` results | `efs_fuse/find_res.c:96` | R | wait | no |
| the same `.find` calls | `efs_fuse/find_res.c:71` | direct | two searches already running in this mount | no |
| mkdir(), symlink(), link(), open(), mknod(), open(O_CREAT), setxattr(), removexattr() | `efs_fuse/main.c:268,299,327,342,422,433,449,459` | direct | the client is stopping | no |
| stat() or a lookup parked behind a recall (the reply made at resume) | `efs_fuse/delegation.c:1490` | S | a delegation request on resume ran out of time; that request's BUSY was not traced | no |

## Calls for which Linux lists EBUSY (they stay by the row's invariant)

Linux's condition is another one in each: the name is in use by the system (a mount point, a current directory). EFS uses the same
errno for "wait used up" or "stopping".

| System call | File and line | When |
| --- | --- | --- |
| unlink(), rmdir() | `efs_fuse/namespace.c:24` (from 337, 362), `efs_fuse/support.c:1081` (sticky directory lookup) | wait (K126: the victim kept moving) |
| rename() | `efs_fuse/release.c:143,159`, `efs_fuse/support.c:1081` | wait |
| unlink(), rmdir(), rename() | `efs_fuse/main.c:278,288,316` | the client is stopping |

open(2) also lists EBUSY, only for O_EXCL on a block device in use; no EFS file is one.

## Already not EBUSY

| System call | What it gets | Where |
| --- | --- | --- |
| stat(), fstat(), lookup, access(), opendir() (the parked reply above excepted), and every parent or own row read before an operation | EIO | `inode_rpc.c:1799` (used at 2249, 2275), `efs_fuse/lookup.c` (after each parent lookup) |
| open(O_CREAT), mknod(): the create's own wait (D144) | EIO | `efs_fuse/namespace.c:58` (converts BUSY only; a request with a deadline ends as BUSY, not NOT_PRIMARY, `inode_rpc.c:1568`) |
| a delegation or metadata barrier that runs out of time | EIO | `efs_fuse/delegation.c` (BUSY becomes NO_QUORUM) |
| write(), including the `-EBUSY` after 8 publish rounds (`write.c:343`) | EAGAIN with O_NONBLOCK, else EIO | `efs_fuse/write.c:564,656` |
| read(), lseek() admission | EIO | `efs_fuse/delegation.c:1083` (from `ll_run.c:398`, `release.c:264`); the data path of read() (`open.c:1838`) was not traced |
| statfs() | no error from this | `efs_fuse/namespace.c:466` |
| flock() | EAGAIN, also without LOCK_NB | `efs_fuse/plock_init.c:763` |
| fsync(), close() | EIO or ENOSPC | `efs_fuse/write.c:1075,1141` |
| fcntl(F_SETLK/F_SETLKW) granting | EAGAIN or waits; EIO at the deadline | `efs_fuse/plock_init.c:325-341` |
| RELEASE | no program sees the reply | `efs_fuse/release.c:55` |

So the `fuse_stat_errno()` calls on the result of `efs_client_stat_refresh()`, `efs_client_stat_ino()`, the two getattr requests or
`efs_metadata_begin()` cannot produce EBUSY: both getattr requests convert at `inode_rpc.c:1799`, and a BUSY status is retried
inside the request (only SETATTR's own probe gets it back, `inode_rpc.c:4084`). K510's change at `namespace.c:821` is on such a result
and is therefore not counted.

## One mapping at the reply boundary

`ll_run.c` already passes every reply through one wrapper, `ll_reply_err()` (line 21); `main.c` (the stopping-client replies) and
`delegation.c:1490` call `fuse_reply_err()` directly. One rule at those reply sends (EBUSY becomes EIO with a log line) would cover the **41 places** of the first table (8 of them stopping-client
replies, one the `.find` limit, the rest failed waits; about 20 system calls), and it would replace the per-call conversions that K470 (open),
K478 (utimensat(), four xattr calls) and K510 (truncate(), fallocate()) each add. It would not replace the conversions that give
another errno or happen before an errno exists: write()'s EAGAIN, flock()'s EAGAIN, and the BUSY-to-NO_QUORUM steps in
`inode_rpc.c` and `delegation.c`. Its exceptions would be **three calls: unlink(), rmdir(), rename()**, the only ones here for which
Linux lists EBUSY. Whether "wait used up" should be EBUSY even there is a ruling, not a reading: the errno is Linux's, the condition
is not. The `.find` limit is the one case that is not a failed wait; EIO would hide that a retry helps.
