# K520: 16 places for blocking lock requests on a mount, and what happens when they run out

[K520](../k/K520.md). Dec 23. Measurement only, no code change. Verdict: **FAIL**
against Linux on a local file system. Devel `afbb48a296` and 1.0 `d6c2a095ec2a`
behave the same in every case below.

Two mounts, `w` (where the processes wait) and `h`, three members, one host.
Three rounds per tree; every round agreed.

## What an application sees, worst first

1. **A holder on the same mount cannot release its `flock()`.** 16 processes of
   `w` wait in `flock(LOCK_EX)`, the holder is also on `w`. Its
   `flock(LOCK_UN)` returns -1 `EAGAIN` (3 tries, 2 s apart), `close()` returns
   0, the process exits, and 20 s later none of the 16 has the lock. With 15
   waiting, or the holder on `h`, the unlock succeeds. Linux: `LOCK_UN` succeeds.
   The mount keeps retrying the release and is refused by the same 16 places the
   waiters occupy. With 140 waiting, `LOCK_UN` of an **unrelated** lock on `w`
   also returns `EAGAIN` (holder of `x` on either mount).
2. **One waiter is enough to use the places up.** One process of `w` waits for a
   held file. Another takes and releases a **free** file in a loop: 15 succeed,
   then `flock()` returns -1 `EAGAIN` and `fcntl(F_SETLKW)` does not return
   (10 s). With nobody waiting, 40 of 40 succeed. This lasts as long as the one
   wait does.
3. **The 17th waiter.** See the counts below: `flock()` returns `EAGAIN` at once,
   also for a free file.
4. **At 128 `fcntl(F_SETLKW)` waiters the whole mount stops.** See "Which calls
   hang".

## Counts: N processes of `w` wait for one file, `h` holds it for 3 s

| Call on `w` | N = 15, 16 | 17 | 32 | 33 | 40 |
|---|---|---|---|---|---|
| `flock(LOCK_EX)`: granted / `EAGAIN` | all | 16 / 1 | 16 / 16 | 16 / 17 | 16 / 24 |
| `fcntl(F_SETLKW)`: granted | all | all | all | all | all |

- All 174 refusals per tree took under 1 ms, without `LOCK_NB`.
- With 16 waiters on X: `flock(Y)` of a free file gets `EAGAIN`;
  `fcntl(Y, F_SETLKW)` does not return in 30 s (X was released only after that,
  and all 16 then got it). Linux grants Y at once.

## Which calls hang

Probe processes on `w` opened their files first, then made one call each while
N waited. "Hung" is no return in 10 s. 33 waiters do **not** stall the mount.

| `F_SETLKW` waiters | holder | `stat` `open` `read` `write` `fsync` `close`, unlock of another lock | SIGKILL of one waiter | holder's unlock of x |
|---|---|---|---|---|
| 33, 127 | either mount | all return, at most 14 ms | exits | returns |
| 128, 140 | `h` | **all hung** | stays in state `D`; calls stay hung | returns; the calls then return (20 s after they were made) |
| 128, 140 | `w` | **all hung** | stays in state `D`; calls stay hung | **hung**; nothing returns, 0 granted after 60 s more |

- The mount has at most 128 FUSE workers (`workers max=128 idle=8`), and each
  waiting request holds one. At 128 none is left to read the next request: not
  the unlock, not the interrupt of a killed process.
- **One waiter leaving by being killed frees nothing.** One leaving by getting
  the lock frees its worker: at 128 the queued calls then run; at 140 the worker
  takes a queued waiter, and the process that got the lock cannot unlock it
  (hung, 10 s).
- With the holder on `w` nothing gets through, so nothing ends it by itself. The
  cell ended each such case by killing its own `efs-fuse`.
- `flock()` cannot fill the pool: at most 16 wait. With 140, 124 are refused and
  the six other calls return in under 10 ms.

## Which line refused

From a copy of each tree that prints at every refusing statement
(`scripts/evidence/k520/diag.py`).

| Refusal | devel | 1.0 |
|---|---|---|
| 16 wait nodes in use: the 17th waiter, and `LOCK_UN` and the release `close()` leaves | `open.c:263` | `open.c:262` |
| window of 16 sequence numbers used up (one long waiter) | `inode_rpc.c:3123`, seen as `wait_begin` BUSY at `open.c:268` | not traced |
| `flock()` turns BUSY into `EAGAIN` | `plock_init.c:767` | same |
| `fcntl()` retries the BUSY every 2 ms (`plock_grant()`) | `plock_init.c:326-337` | same |

The one-waiter trace was taken on devel only. `ENOLCK` for 32 waits on one file
and the `fcntl()` `EIO` deadline (`plock_init.c:335`) were never reached.

## Is the 16 tied to what a server remembers? (by source, devel)

Yes, for the window of numbers. No code was changed or tried.

- A server keeps, per inode shard and per mount (uuid, epoch), the answers of
  that mount's blocking waits: at most 16 (`include/efs/opid.h:20`,
  `src/sim/opid.c:87`, written in `src/meta/lock.c`). It forgets one only when
  the mount acknowledges it.
- The mount acknowledges only below its oldest unanswered wait
  (`inode_rpc.c:3127`), so it must not number a wait 16 or more past that one
  (`inode_rpc.c:3122-3123`). A 17th kept answer would not be recorded, and the
  request is answered BUSY (`src/sim/opid.c`, `efs_opid_fold`).
- So `efs_client_wait_begin()` could wait for a place instead of refusing, but a
  place comes back only when the **oldest** wait ends, which is when someone
  releases that lock. The waiting thread would hold a FUSE worker, and locks of
  free files would wait behind an unrelated one. Waiting there is not a fix by
  itself.
- `open.c:263` is a second, client-only limit of the same size (16 request
  nodes per mount). It also counts against the unlock, which must never need a
  place that only waiters can give back.

## What this means for part 1 (by reading, not tried)

- Letting a 17th blocking `flock()` wait for a place, as `fcntl()` does, leaves
  item 1 as it is: the unlock is still refused while 16 wait.
- Waiters that wait instead of failing each hold a worker, so `flock()` would
  then reach the mount-wide stop at 128 that it cannot reach today.

## K228's Owed line

- "33 waiters stall the mount (measured)": not so on these trees. It was
  measured with a pool of 32 workers ([K228 page](k228-setlkw-open-20261201.md),
  limit 1); the default became 128 on Dec 1 (`cb2a8c2293`). The threshold is now
  128.
- "past 16 waiters EIO by reading": not seen. `fcntl()` waiters past 16 poll and
  were granted. The longest wait run was about 31 s.

## Method

- Host `fcstor003` (24 CPUs, Linux 5.14.0-687.39.1.el9_8), shared, stores on
  `/data1/07/k520`, mounts under `/tmp/efs/mounts/k520`, TCP on loopback. The two
  trees ran at the same time for the stall cell; no timing here is a performance
  figure.
- `make all tests/faults/efsd EFS_GIT_ID=<commit>`, private libfuse 3.18.3.
- From a built tree, with `EFS_STORE_ROOT`, `TMPDIR` and `EFS_MOUNT_ROOT` set:
  `python3 -u scripts/evidence/k520/waiters.py --rounds 3` (counts) and
  `python3 -u scripts/evidence/k520/stall.py --rounds 3` (unlock, stall and
  one-waiter cases; `--unlock-only`, `--span-only`). For 1.0, copy the scripts
  into its tree. For the lines, run `diag.py` in a throwaway copy, rebuild, run,
  then `grep K520` in the mount logs.
- Left on `fcstor003`, no process or mount: `/data1/07/k520` (stores, logs,
  `screen/`), empty directories under `/tmp/efs/mounts/k520`, and
  `~/orcd/scratch/efs/afbb48a296-k520` and `d6c2a095ec2a-k520` (trees, `up/`
  parts, scripts, results).
