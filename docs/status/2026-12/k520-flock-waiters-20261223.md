# K520: one mount lets 16 lock requests wait; the 17th flock() gets EAGAIN

[K520](../k/K520.md). Dec 23. Measurement only, no code change. Verdict: **FAIL** against Linux on a
local file system, where every waiter gets the lock. Devel `afbb48a296` and 1.0
`d6c2a095ec2a` behave the same.

## In POSIX terms

One mount, the lock held on another mount, processes in blocking calls, the lock
released after 3 s. Three rounds per tree; every round gave the same counts.

| Call on mount 1 | N = 15, 16 | 17 | 32 | 33 | 40 |
|---|---|---|---|---|---|
| `flock(LOCK_EX)`: granted / `EAGAIN` | all | 16 / 1 | 16 / 16 | 16 / 17 | 16 / 24 |
| `fcntl(F_SETLKW)`: granted | all | all | all | all | all |

- The refused `flock()` returns -1 `EAGAIN` at once (0.000 s), without
  `LOCK_NB`. Linux never returns `EAGAIN` to a blocking `flock()`.
- With 16 waiters on file X, `flock(Y, LOCK_EX)` of a **free** file Y: `EAGAIN`
  at once (4 of 4 per tree: three rounds and the diagnostic one).
- With 16 waiters on X, `fcntl(Y, F_SETLKW)` of a free file Y: **no return in
  30 s** (the driver then killed it; 4 of 4 per tree). The 16 were still waiting:
  X was released only after. Linux grants it at once.
- Other processes of the same mount while N wait (N up to 40): `stat()` at most
  4.7 ms, `open()` 2.1 ms, 4 KiB `write()`+`fsync()` 11.5 ms, both trees; idle
  0.2, 1.1 and 7.7 ms. No stall.

## Which line refused

From a throwaway copy of each tree that prints at every refusing statement
(`scripts/evidence/k520/diag.py`), one round each.

| Errno | devel | 1.0 |
|---|---|---|
| 16 wait nodes in use, so `BUSY` | `open.c:263` (`g_open_wait_nodes>=EFS_OPID_REPLY_CACHE`) | `open.c:262` |
| blocking `flock()` turns that `BUSY` into `EAGAIN` | `plock_init.c:767` (59 times: every failed call) | `plock_init.c:767` (59) |
| `fcntl()` gets the same `BUSY` and retries every 2 ms | `plock_init.c`, the loop of `efs_plock` `F_SETLKW` | same |

Never reached in these runs: `ENOLCK` for 32 waits on one file (`open.c`), a
refusal by `efs_client_wait_begin()` (`inode_rpc.c`), and the `fcntl()` `EIO`
at its deadline (`plock_init.c:335`). The `open.c` cap is reached first, so
`wait_inflight` is not what refuses here.

## K228's Owed line

- "33 waiters stall the mount (measured)": **not reproduced** up to 40 waiters on
  these trees. That measurement was on a mount of 32 workers; the mount now has
  up to 128 (`efs-fuse: workers max=128 idle=8` in the mount log), and a waiter past 16 still holds one
  while it polls. 128 or more waiters were not run.
- "past 16 waiters EIO by reading": not seen with a 3 s hold. `fcntl()` waiters
  past 16 polled (about 104,000 refusals in one diagnostic round, 2 ms apart)
  and were all granted. A long hold was not run.

## Method

- Host `fcstor003` (24 CPUs, Linux 5.14.0-687.39.1.el9_8), shared, stores on
  `/data1/07/k520`, mounts under `/tmp/efs/mounts/k520`, TCP on loopback.
- Plain build (`make all tests/faults/efsd EFS_GIT_ID=<commit>`), private libfuse 3.18.3, three members on one host, mount
  `w` on member 1 (waiters), mount `h` on member 2 (holder). Each waiter is its
  own process with its own descriptor and keeps the lock 10 ms.
- From a built tree: `EFS_STORE_ROOT=... TMPDIR=... EFS_MOUNT_ROOT=...
  python3 -u scripts/evidence/k520/waiters.py --rounds 3`. For 1.0, copy the
  script into its tree. For the lines, run `scripts/evidence/k520/diag.py` in a
  throwaway copy, rebuild, run `--rounds 1`, then `grep K520` in the `w.log`.
- Left on `fcstor003`: stores and logs under `/data1/07/k520`, trees under
  `~/orcd/scratch/efs/afbb48a296-k520` and `d6c2a095ec2a-k520`.
