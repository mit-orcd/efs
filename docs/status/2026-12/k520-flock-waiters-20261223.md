# K520: 16 places for blocking lock requests on a mount; an unlock refused while they are all taken

[K520](../k/K520.md). Dec 23. Verdict: **FAIL**
against Linux on a local file system. Devel `afbb48a296` and 1.0 `d6c2a095ec2a`
behave the same in every case below. The change for the unlock is on
`claude/fix-k520`; the lock is not held for good, it clears after about 4 minutes.

Two mounts, `w` (where the processes wait) and `h`, three members, one host.
Three rounds per tree; every round agreed.

## What an application sees, worst first

1. **A holder on the same mount cannot release its `flock()`.** 16 processes of
   `w` wait in `flock(LOCK_EX)`, the holder is also on `w`. Its
   `flock(LOCK_UN)` returns -1 `EAGAIN` (3 tries, 2 s apart), `close()` returns
   0, the process exits, and 20 s later none of the 16 has the lock (how it clears
   later: below). With 15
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

## How the stuck lock clears today

One round per tree and way, 16 waiters, holder on the same mount, `h` asking
`flock(LOCK_EX|LOCK_NB)` every 5 s (`scripts/evidence/k520/stuck.py`).

| What is done after the refused unlock | Result (devel and 1.0) |
|---|---|
| nothing | waiters give up with `EAGAIN` after about 3 to 4 minutes (L50); the release then goes through and one waiter gets the lock (first seen at 156 to 186 s) |
| `SIGKILL` the 16 waiters at 20 s | they stay in state `D` until their wait ends; `h` gets the lock at 186 to 216 s |
| kill the mount's `efs-fuse` at 20 s | waiters get `ENOTCONN` at once; `open()` of the file from `h` returns `EIO` for the 330 s watched |
| control: kill the `efs-fuse` of a mount that only holds the lock, no waiters (devel) | the same `EIO` for 330 s |

So the lock is not held for ever while the mount lives: it lasts until the
waiters give up. With new waiters still arriving the places can be taken again
(by reading). Killing `efs-fuse` is worse than waiting; the control shows that
`EIO` is not this defect (no session expires by itself, L30, by reading; the
operator fence was not tried). Unmount and member restart were not tried.
A holder on another mount cannot release it: only the owner's mount can (by
reading).

Timed again on devel `788643c54`'s base, polling every 1 s: the first waiter has
the lock **215 s** after the refused unlock, 3 of 3. A member's restart is not
expected to drop it (the lock is a stored record) and was not tried; nor was the
operator's session fence. `fusermount3 -u` refuses while the waiters have the
file open.

## Size of the change

One condition in one function. No message and no stored record changes.

An unlock takes its operation number from the mount's ordinary window of 16,
not from the wait window that waiting requests fill:
`efs_client_wait_begin()` (`inode_rpc.c`) sends a request without
`EFS_FLOCK_WAIT` to `opid_try_begin()`, which never waits, and the server keeps
the two sets of answers apart (`efs_kv_key_opid`, `efs_kv_key_wait_window`). So
keeping a place in `open_wait_start()` is enough; no way past the wait window is
needed. If the ordinary window is full, `LOCK_UN` retries for up to 30 s and a
release owed by `close()` is retried later (by reading).

## Which receipt a 17th request pushes out

None. A mount has two sets of 16 kept answers on each shard, under two keys
(`lock_complete()`, `src/meta/lock.c`). A waiting request is kept under
`efs_kv_key_wait_window`; an unlock arrives in `efs_lock_release()`, which
calls `lock_complete(..., wait=0)` and so keeps its answer under
`efs_kv_key_opid`, among ordinary operations. The oldest waiter's receipt is
not in that set, and a repeat of the waiter's request is answered as before.
A full set does not drop an old answer either: `cache_put()` (`src/sim/opid.c`)
refuses the new one and the caller gets `BUSY`; an answer leaves only when the
mount's acknowledgement passes it.

## What bounds the request count now

By source. `g_open_wait_nodes` grows only in `open_wait_start()`, and an unlock
reaches it from one place, the barrier re-sending a release on a node that
already exists and holds a lock (`open.c`, `release_after && held`). So an
unlock adds no node; it marks a held one pending again. The count is at most the
16 waiting or new requests plus the mount's held `flock()` records that are
being released, and an unlock that is in flight also needs one of the 16
ordinary numbers (without one it is counted out again and retried). The FUSE
workers do not bound it: a release owed by `close()` stays after the call. Only
the count itself depends on it; no array is sized by it.

`LOCK_UN` with no record on the client never gets there:
`open_flock_unlock_locked()` finds nothing and answers 0 without a request;
`F_UNLCK` returns before the count in `open_lock_call_locked()`. The change does
not touch either; `test_u4_wait_close` now asserts the first with 16 waiting.

## The whole chain after the unlock (`scripts/evidence/k520/chain.py`, `cd8068d44`)

16 processes of `w` wait in `flock(LOCK_EX)` for `x`, five others on `w` hold
five other files. The five unlock at once, then the holders of `x`. Each waiter
holds the lock 50 ms and unlocks; every process stays alive. Then `h` takes
every file with `LOCK_NB`. Three forms: one `LOCK_EX` holder of `x`; four
`LOCK_SH` holders unlocking at once; and one holder, with the three members
killed and started again in turn while everybody waits.

With the change, three rounds of each form, 9 of 9: every unlock returns 0,
all 16 waiters are granted and unlock, each with return 0, none before the
holders began to unlock and no two holding `x` at once; the last is done about
1.6 s after the holders unlock; `h` takes all six files. With the members
killed and restarted, no waiter returned before the unlocks. The connections did
drop: the mount logs of the three rounds hold 32, 32 and 16 lines
`retry type=85 ... why=recv`, the other two forms none. The network was not cut
in any other way.

Devel `b9af23d8f`, one round of the first two forms: the five unrelated unlocks
return `EAGAIN` as well, and so do the holders of `x`. The waiters give up or
are granted over the following minutes (10 and 6 of 16 granted, the last after
186 s and 123 s; 2 and 1 had not returned when the cell stopped waiting). `h`
could take all six files at the end, while every process was still alive: a
process told `EAGAIN` by `LOCK_UN` no longer holds its lock later. That is
devel's behaviour, not the change's.

No process held a lock that it had not been told of, in either tree.

## The change (`claude/fix-k520`)

`open_wait_start()` (`open.c`) no longer counts the 16 places against
`EFS_FLOCK_UN`. One condition; no new waiting, the 17th waiter keeps `EAGAIN`.

- Why the promise in the comment above it did not hold: the held lock's ledger
  node is reused, but the cap was checked for a reused node too. `close()` and
  exit send nothing: the release is refused locally on every retry (264 lines
  in one diagnostic run).
- `fcntl(F_UNLCK)` does not share this path (it returns before any ledger).
- `tests/test_u4_wait_close.py` with 16 places taken: fails on devel's `open.c`,
  passes with the change, also under tsan (`EFS_TEST_TSAN=1`).
- Mounted, `stall.py --unlock-only` at `788643c54`, 3 rounds, devel's `open.c`
  against the change (table below). No mounted tsan run.

| Holder on the same mount, waiting | call: devel / change | one waiter has the lock: devel / change |
|---|---|---|
| 16, `LOCK_UN` | `EAGAIN` / 0 | not within 10 s / 21 to 33 ms |
| 16, `close()` or exit, no `LOCK_UN` | returns / returns | not within 10 s / 18 to 45 ms |
| 17 or 20 callers, each of the three | as with 16 | not within 10 s / 3 to 51 ms |
| 1, after 15 locks of a free file (wait numbers used up) | 0 / 0 | at most 47 ms / 49 ms |

Both calls return in 5 ms or less. The 1 or 4 callers past 16 get `EAGAIN` as
before. The last row is green on devel too: it guards the unlock against the
wait window and is not a red case.

- Sanitizers on the change: `open_interface`, `k170_open_flush` and
  `k171_append_handoff` under `sanitizer_check.sh tsan` and `asan`, and
  `test_u4_wait_close` under both: all pass.
- `make -i -j1 test` on `fcstor003`: no ignored error with the change. With
  devel's `open.c` and the new unit, one: that unit (`Makefile:567`). Again at
  `cd8068d44` beside devel `b9af23d8f` itself (without the new unit): no ignored
  or aborted line in either.
- Again at `cd8068d44` under `sanitizer_check.sh tsan` and `asan`:
  `open_interface`, `k170_open_flush`, `k171_append_handoff`,
  `k226_record_lock_release`, and `test_u4_wait_close` run directly with
  `EFS_TEST_TSAN=1` and `EFS_TEST_SANITIZE=1`. All pass. `test_k150_collector`
  and `test_open_lease` also slice `open.c`; they read neither switch, so they
  passed as plain builds only. No sanitizer list entry changes.
- The two `make -i test` logs hold the same 1393 `PASS`/`OK` lines (devel's is
  longer by rebuild lines). Devel has since moved on; up to `da6b823481`
  (`src/client/write.c` and `Makefile`, not `open.c`); not run again.
- With devel `55839f949` merged in (`e303941fbc`), `fcstor003`:
  `make -i -j1 EFS_GIT_ID=e303941fbc test` rc 0 with one ignored error,
  `Makefile:964`, `test_own_run_lanes` ("both lanes must become ready" within
  2 s). The cell and the sanitizer builds ran on the host at the same time; alone
  it passed 3 of 3, so load is the likely cause, not shown. The change does not
  touch it; devel was not run beside this time. `chain.py --rounds 1`: all three
  forms clean. `sanitizer_check.sh tsan` and `asan` of the four entries above:
  pass. `test_u4_wait_close` run directly with each switch: pass.
  `test_k150_collector`, `test_open_lease`, `test_k470_open_real` and
  `test_k518_lock_window` also slice `open.c`, are on neither list and read
  neither switch: they pass as plain builds only.
- Again on the same tree, one part after another: `make -i -j1 test` rc 0 with
  no ignored or aborted line, so the red above did not repeat without the other
  runs beside it. `tests/test_make_test_recipe.py`: pass. `stall.py --rounds 1
  --unlock-only`: with 16, 17 and 20 waiting, `LOCK_UN`, `close()` and exit each
  get one waiter the lock within 25 ms. Further entries whose harnesses read
  the whole `efs_fuse` module or link `open.c`: seven under tsan and twelve
  under asan (those each list holds), all pass.
- Not run: any network cut other than members killed and restarted (no `tc` or
  `netem`).
- Commits were rebased after the runs, so the shas above are those the runs
  used. The code commit is now `71153d201a`, the same patch (`git patch-id`) as
  `f1a7fc920`.
- Also run green on the fixed tree: `test_flock_description_release`,
  `test_k120_flock_resend`, `test_k146_flock_release_retry`,
  `test_k146_unlock_refused_window`, `test_k228_setlkw_open`,
  `test_open_interface`, `test_k106_flock_guards` arms 1 and 2. Arm 3 of that
  test fails on devel and on the fixed tree alike: its `flock()` at line 88 gets
  `EAGAIN` where the test wants `EINTR`, and the `SIGINT` handler then runs
  inside the `except` clause. That is the known case on
  [K106](../k/K106.md) (a blocked `flock()` cannot be interrupted and gives up
  after about 4 minutes, L50); the arm is run by hand and is in no gate.

## Part 1 as first ruled, withdrawn (by reading, not tried)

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
- The second round of runs took source with `git archive 788643c54` from the
  shared repository; its stores are under `/data1/07/k520/u`, its trees under
  `~/orcd/scratch/efs/788643c540-k520`.
- The chain, sanitizer and second `make -i test` runs left
  `/data1/07/k520/cd8068d44` and `~/orcd/scratch/efs/cd8068d44-k520`.
- The run on the merged tree left `/data1/07/k520/e303941fbc` and
  `~/orcd/scratch/efs/e303941fbc-k520`.
- Left on `fcstor003`, no process or mount: `/data1/07/k520` (stores, logs,
  `screen/`), empty directories under `/tmp/efs/mounts/k520`, and
  `~/orcd/scratch/efs/afbb48a296-k520` and `d6c2a095ec2a-k520` (trees, `up/`
  parts, scripts, results, the `fix/` tree).

## Recheck on the merge with K485

Tree `4403076ade` (devel `bd6d72a395`, which has K485, merged in), `fcstor003`
shared with another run, stores `/data1/07/k520/4403076ade`, one part at a time.

- The `src` difference from devel is the one line in `open_wait_start()`, with the
  same patch-id as `71153d201a`. K485's change in `open.c` is two replaced lines in
  `efs_open_acquire_fileid_run()`, not in `open_wait_start()` or its callers
  `open_wait_barrier()` and `open_lock_call_locked()`.
- `make -i -j1 test`, run alone: exit 0, no ignored or aborted line.
- `test_make_test_recipe.py` and `make docs-check`: pass.
- `chain.py --rounds 1` (16 waiters; `ex`, `sh`, `cut`): 16 returned, granted and
  released in each, nothing bad. `stall.py --rounds 1 --unlock-only`: exit 0.
- `wb_interface`, `open_interface`, `k170_open_flush`,
  `k226_record_lock_release`, `k171_append_handoff` under `tsan` and `asan`: pass.
  `test_u4_wait_close`, `test_k150_collector`, `test_open_lease`,
  `test_k470_open_real`, `test_k518_lock_window` run directly with each sanitizer
  switch: pass.
- Left on `fcstor003`, no mount or screen: `/data1/07/k520/4403076ade` and
  `~/orcd/scratch/efs/4403076ade-k520`.
