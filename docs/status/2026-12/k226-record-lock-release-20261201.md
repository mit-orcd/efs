# K226: `close()`, exit and kill remove a process's record locks (first piece)

Date: Dec 1 2026. Row: [K226](../k/K226.md), blocks alpha. Branch `claude/k226-lock-release` from
devel `e7c7a374f`, devel `73b759e8a` merged. Product code measured: `814e48ab0`, and again at `7e01e9eb2`
(devel's later server changes merged).

**Verdict: PASS while the members answer: a waiter in `F_SETLKW` gets the lock (400 of 400 rounds on the two builds;
the slowest took 32 ms; every other cell of the two runs was at most 4 ms). OPEN where the release gets no answer: `close()` returns 0 after 30 s
and the lock may stay (second piece).**

## What POSIX asks, and what devel does

POSIX (`fcntl()`, record locks): all of a process's record locks on a file are removed when the process closes any
descriptor of that file, and when it terminates; a process waiting in `F_SETLKW` then gets the lock.

On devel (`e7c7a374f`), `close()`, exit and `SIGKILL` remove nothing while anyone still has the file open, the waiter
included. Only the last close of the file anywhere in the cluster drops its locks.

| Reproduction on devel (two mounts and one mount) | Result |
|---|---|
| B in `fcntl(F_SETLKW)`; A `close()`s its only descriptor, a second `open()`'s, a `dup()`; A exits; A gets `SIGKILL` | B blocked in 30 of 30 rounds (5 s each) |
| A gets `SIGKILL`, watched longer | B blocked 150.1 s on both mounts (watch ended) |
| then A's `efs-fuse` is ended (unmount did not finish, process killed) | B on the second mount still blocked 65 s later (watch ended) |

Nothing was seen to end B's wait while B keeps the file open.

## The change

| Where | What |
|---|---|
| `ll_flush_run` (`ll_run.c`) | After the data flush, whatever its result, and before the reply: `efs_fuse_plock_flush` |
| `plock_init.c` | A mark per (inode, lock owner) that asked for a record lock since its last whole release. `FLUSH` of a marked owner sends one release of the whole file in the record-lock domain, then drops the mount's rows and wakes its waiters |

- **Why a mark and not the mount's lock rows.** The server removes a record only for its exact range or for the whole
  file. After `F_SETLK` of bytes 0 to 99 and `F_UNLCK` of bytes 0 to 49 the mount has no row and the server still holds a
  record. `close()` removes it now.
- **Cost of `close()`.** A mount that never asked for a record lock: one atomic load. A mount that has: a walk of the
  marks under the lock table's mutex, and no RPC unless this owner asked on this file. A marked owner: one RPC per
  `close()` of that file until a release succeeds, which clears the mark. A successful whole-file `F_UNLCK` clears it
  too. The no-RPC case is pinned by the unit test, not timed.
- **`flock()`** is not touched: its locks go with the last `close()` of the open file description, as before. A `FLUSH`
  on a file holding both kinds removes the record lock only.
- **A thread of the same process waiting in `F_SETLKW` on the file** while another closes a descriptor: the whole file
  cannot be released then, so each held range is released by itself; the wait goes on.
- **B's added wait.** The release wakes the queued waiter on the server; the waiter's own recheck every 50 ms is the
  fallback, so 50 ms is the most the release adds when that wake-up is missed. Measured: below, slowest 32 ms.

## What arrives at the mount (the lock owner)

The kernel sends `FLUSH` for every `close()` of a descriptor, with the closing process's lock owner. Read from an
instrumented copy of `efs-fuse` (a `fprintf` in `efs_fuse_setlk_ino` and `efs_fuse_plock_flush`), process P:

| Call | `FLUSH` owner | Effect, as POSIX asks |
|---|---|---|
| `close()` of a second `open()` of the file | P's, the one that locked | all of P's record locks on the file go |
| a `fork()`ed child's `close()` | the child's own (another value) | no mark for it: no request, the parent's locks stay |
| `close()` of a `dup()` | P's | all of P's record locks on the file go |
| exit | P's | the same |

## A release that gets no answer (the remaining limit)

Every member was stopped before A's `close()` and brought back after it; the second mount then asked for the lock.

| Case | devel `close()` | with the change `close()` | Lock after the members are back (second mount keeps the file open) |
|---|---|---|---|
| Members killed, then restarted (the request reaches nobody) | 0 at once; stays (3 of 3) | 0 after 30.00 s, log `flush-lock ... rc=-13` | **stays** (5 s and 45 s), until A opens and closes the file again (3 of 3) |
| Members `SIGSTOP`ped, then continued (the request waits at a member) | 0 at once; stays (1 of 1) | the same 30 s and log line | gone 5 s after (4 of 4): the waiting request was applied |

- So the lock stays when no member received the release: nothing sends it again. It goes at the same process's next
  `close()` of the file that gets an answer, at the last close of the file anywhere (members killed, the second mount
  without the file open: gone 5 s after they were back, 3 of 3 with the change, 1 of 1 devel), or, by reading, when the
  file is removed. A process that has ended makes no further `close()`.
- **Cost on a cluster that does not answer:** `close()` of a file the process locked returns 0 after 30 s (devel: at
  once). The 30 s starts after the data flush has ended by its own bound, and by reading it is paid once per locked file,
  one after another, when the process exits or is killed with `SIGKILL`. Several files, a kill during it, and whether a
  signal shortens the wait were not run.
- A killed `efs-fuse` (mount death) is [D59](../decisions.md), the operator's fence: B's `F_SETLKW` stays blocked
  until then (devel row above; not run with the change).

## Results

Host fcstor005 (Red Hat Enterprise Linux 9.8, kernel 5.14.0-687.39.1.el9_8, gcc 11.5, 24 CPUs, libfuse from `$HOME/efs-deps`, TCP,
three members and two mounts on loopback, ports 18300 to 18399, buffered I/O, 1 GiB store quota per member). Binaries
(sha256 prefix): change `efs-fuse` 2e6d05492a1e043b, `efsd` 82f4b99eb685f722, `tests/faults/efsd` bd701197e4d64fdf;
devel 2649dc0760422ff3, 44ba9478f21deadf,
15c0278e674992d5. A row is `814e48ab0`'s unless it names another head.

| Check | Result |
|---|---|
| Unit harness (`tests/test_k226_record_lock_release.py`), red first on devel's code | "close() left the record locks held"; with the change PASS |
| `--mutants` | 20 of 20 killed |
| Mounted, 20 rounds per cell: close, second `open()`, `dup()`, exit, `SIGKILL`, on the second mount and the same mount | 200 of 200 granted; least 0, middle 1, most 2 ms |
| Mounted extras, both mounts: forked child, `flock()` beside `fcntl()`, partial `F_UNLCK`, `close()` beside a blocked thread (0 ms) | PASS |
| `tests/posix` `flock_*`, `peer_flock_*`, `fcntl_*`, `peer_fcntl_*` | 5/5, 1/1, 3/3, 2/2 on devel and with the change |
| Mounted test, one round, eight copies at once, three rounds | 24 of 24 PASS (240 cells granted), 3.2 to 5.2 s; alone 4 to 5 s |
| Unit test, the same | 24 of 24, at most 0.27 s |
| ThreadSanitizer and AddressSanitizer+UBSan, unit harness (fcstor005 and Mac) | PASS, no report |
| Merged head `7e01e9eb2` (`efs-fuse` c83d0d104ba22cf7, `efsd` aff081541e5e1a0d, `tests/faults/efsd` ff73c16d5d306cfb): unit; 20 rounds per cell; one round | PASS; 200 of 200, middle 1 to 2 ms, most 32 ms (second mount, `SIGKILL`), every other cell at most 4 ms; PASS in 4 s |
| Merged head: the posix lock cases; `test_k21_flock_admission.py` three times; `test_flock_description_release.py`; `test_k207_otrunc_writer.py` | same counts; PASS |

`tests/budgets.tsv`: mounted 10 s, 1 slot (`test-long`); unit 5 s (fast suite). `test_make_test_recipe.py`: budgeted
gate 1677 s of 1750 s. Sanitizer catalogue 115 ASan, 101 TSan.

`make test` (host intel2, Rocky Linux 10.2, kernel 6.12, gcc 14.3.1, 8 CPUs, system libfuse; source `a2c2adac0`):
stops at `test_txn_stack_frames.py` (`save_desired` 8256 bytes, devel's known gcc 14 failure); the recipe lines after it,
run separately, ended with no error. Both K226 tests passed there too (mounted 4.3 s).

## Not changed, found on the way (devel and this branch)

1. `F_UNLCK` of part of a locked range returns 0 and changes nothing on the server (no range splitting): after A locks
   bytes 0 to 99 and unlocks 0 to 49, another mount is still refused (`EAGAIN`) both halves, on devel and on the merged
   head (`probe.py <tree> partial`, one run each). It stays so until a whole-file unlock or, now, a `close()`.
2. While a thread on a mount waits in `F_SETLKW` on a file, another `open()` of that file **on that mount** fails with
   `EBUSY` after 30 s (`probe.py <tree> open`: devel and change, 30.00 s; the second mount opens at once). POSIX has no
   such error for it.
3. By reading, not run: open file description locks (`F_OFD_SETLK`) carry their own owner and are not removed at the last
   `close()` of the description, before and after.

## Limits

- No retention of a failed release (second piece, `open.c`).
- With `claude/k171-step3` merged on top: a `SIGKILL`ed process's exit `FLUSH` releases its locks, then is answered, then
  flushes. A waiter can so take the lock before the killed holder's unsynced bytes are published and, on another mount,
  read older bytes; accepted (Dec 1): the holder was killed and its unsynced bytes carry no promise. On a silent cluster
  the killed holder waits for the release's own 30 s ([section 51](../2026-11/k171-close-flush-deadline-20261125.md#51-step-3-on-wave-213-the-early-reply-releases-record-locks-the-replay-trace-dec-1)).
- NOTRUN: `make test` on the merged head, `make test-all`, a cluster across hosts, RDMA, a mount run by root, a signal during the release, a change of
  leader during the release.

## Reproduce

Linux with `/dev/fuse`, `fusermount3` and libfuse 3; from the tree:

```bash
make -j16 efsd efs-mgmt efs-fuse libefs.a tests/faults/efsd
```

```bash
python3 tests/test_k226_record_lock_release.py --mutants
```

```bash
EFS_K226_ROUNDS=20 python3 tests/test_k226_lock_release_mounted.py
```

On devel, copy the mounted test and `scripts/evidence/k226/probe.py` into the built tree:

```bash
EFS_K226_REPORT=1 EFS_K226_ROUNDS=3 EFS_K226_WAIT_S=5 python3 tests/test_k226_lock_release_mounted.py
```

[`scripts/evidence/k226/probe.py`](../../../scripts/evidence/k226/probe.py) `<tree> posix | watch 150 | silent [alone] |
down [alone] | open | partial | owners` gives the other figures (`owners` needs the instrumented build its text names).
`EFS_TEST_TSAN=1` or `EFS_TEST_SANITIZE=1` before the unit test runs the sanitizers. The tests use private temporary
directories under `TMPDIR` and remove them; nothing to clean up. Text logs, outside Git, on the coordinator's Mac:
`/Users/mike/efs-artifacts/k226-20261201/` (`SHA256SUMS`, itself sha256
`0aaabb3b8fcd5585d3c735ef68dffdd1e40420091a946491c66ab27e7524c9b8`).
