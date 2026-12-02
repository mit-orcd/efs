# K226 piece 2: a record-lock release that no member answered is sent again

Date: Dec 1 2026. Row: [K226](../k/K226.md), second piece. Branch `claude/k226-piece2`, stacked on `claude/k228-setlkw-open`, which is stacked on `claude/k227-partial-unlock`
(see the hand-over note for the heads). First piece: [k226-record-lock-release-20261201.md](k226-record-lock-release-20261201.md).
Release gate: the mounted case below, PASS on the change, FAIL on devel (1 of 1).

**Verdict: PASS. `close()` (or the exit or kill of a process) with every member down still returns after the release's own
30 s, as before; but the release is now owed and the mount's retry worker sends it again every 100 ms until a member
answers. A process on the second mount gets `F_SETLK` on the range 0.2 to 1.4 s after the members are back (24 of 24
runs; devel: `EAGAIN` for as long as the file stays open on the second mount, 20 s of polling, 1 of 1).**

## What POSIX asks, and what devel did

POSIX: when a process closes any descriptor of a file, all record locks the process holds on that file are released; a
process that ends has closed all of its descriptors. The lock must not outlive the process.

| Call and condition | Devel `05aab9b0c` | The change |
|---|---|---|
| process on mount A holds `F_WRLCK` 0 to 99; every member is down; the process is `SIGKILL`ed (the kernel's `FLUSH` asks for the release) | `FLUSH` waits the release's 30 s, returns 0, logs `flush-lock ... may stay held`; the server keeps the record | same 30 s and 0; log says `are owed, sent again until answered` |
| members come back; a process on mount B (which keeps the file open) calls `F_SETLK` on 0 to 99 | `EAGAIN` for ever (until the file's last close anywhere, or until A opens and closes the file again, which an ended process never does) | `0` after 0.2 to 1.4 s (24 of 24) |
| the owner (a live process) takes a new lock before the owed release was answered | not applicable (release dropped the rows) | its request waits for the owed release first: it is not removed afterwards |

## Cause (read, then measured)

`efs_fuse_plock_flush` copied the rows and the mark, released the mutex, sent the whole-file release, and then dropped
the rows whatever the answer was. A release that no member received kept only the mark, to be sent at the owner's next
`FLUSH`; an ended process has none. A second cause, found while measuring: the retry after the process is gone cannot
use `efs_open_lock_call`: the mount holds no open row of the file after `RELEASE`, so that call answers `STALE` (the
code then took it as "nothing to release") without asking a member; the first attempt of the owed retry did exactly
that (`rc=-14`, the lock stayed) until the owed release was sent with `efs_client_rpc_flock_range` directly.

## The change

| Where | What |
|---|---|
| `plock_init.c` rows | Each row has a sequence number; a release removes only rows with a number up to the one it was made for (`plock_rows_drop_upto`), and keeps the mark if a later row exists. This closes the race of a grant applied by a member between the release and the row drop (a granted lock with no row). |
| `plock_init.c` `plock_release` | One function for `FLUSH` and the retry. When another thread of the owner has a request in flight each held range is released by itself; more ranges than `EFS_LOCK_CAP` is not all nameable, so that release is owed (before: the extra ones were forgotten and the rows dropped). |
| `plock_init.c` owed list | An unanswered release is kept (`PLOCK_OWED_MAX` 256 entries, one per owner and file) with its rows, its mark and the pin of the inode; `efs_fuse_plock_owed_pass` sends them again from the retry worker (`efs_open_set_retry_hook`, called in `efs_open_retry_pass`), without waiting for a window; the mount's own waiters are woken when it is answered. Without room the mark alone stays (as before). |
| `plock_init.c` `plock_owed_settle` | A new request of an owner with an owed release sends it first, and gets `EAGAIN` if it still cannot: a late release must not remove the lock taken after the close. |
| `open.c` | `efs_open_retry_pass` calls the hook after the create drain; the non-wait `FCNTL` branch unlocks the edge stripe before the RPC (K226 review item 4: with silent members a release held the stripe for 30 s). |

Review list of the coordinator: item 1 (busy/asked race) by the row numbers; 2 (rows kept when the release fails) and 3
(ordering against a later grant) by the owed list and `plock_owed_settle`; 4 (edge stripe) as above, K228 does not need
it; 5 (`held[EFS_LOCK_CAP]`) by the owed rule. K171's notes (`k226-piece2-review-notes.md`) were the starting list.

## Found in the K227 and K228 reviews (Dec 1), done here

- **A failed call must change nothing (K227 review a).** `plock_grant` made the member's grant and then checked the
  mount's rows for a conflict; on one, or when `calloc` failed, it undid the grant with `F_UNLCK` of the request's range,
  which with K227's cut also frees the bytes of the owner's older lock there (A holds write 0-99, asks write 10-19, the
  call fails: bytes 10-19 free for B). The row is now allocated before the member is asked (no `ENOMEM` after a grant),
  and the post-grant conflict check is gone: the member's record is the lock, and a row of another owner still in the
  table at that point belongs to an unlock the member has applied and this mount has not yet noted. Unit case
  (`before_grant` puts such a row in): red on the old code (the older lock lost its bytes), green now.
- **A failed `F_UNLCK` keeps the mount's rows (K227 review b).** `efs_fuse_setlk_ino` dropped the rows whatever the
  member answered; the release at `close()` then missed those bytes until the last close. Rows are dropped only on
  success; unit case (an unlock that fails, the lock still held at `close()`, released there).
- **An unknown cancel outcome (K228 review b).** `fcntl(F_SETLKW)` can return `EIO` while its ledger is still open at the
  member and later resolves to a grant the mount never recorded. The owner's mark was set when it asked, so the release at
  its next `close()` (and the owed release when that fails) removes the lock; until then the lock is held for a
  process that has been told `EIO`. Not shortened here.
- **Daemon death or lazy unmount (K228 review c).** No interrupt is sent; the member keeps the waiter, and a lock granted to
  it, until the session is fenced (`EFS_SESSION_CLEANUP_BUDGET_MS` is the cleanup budget, 20 s; how long a silent mount
  takes to be fenced is not measured here). The owed list is lost with the mount.

## Results

Host `fcstor006` (RHEL, libfuse from `$HOME/efs-deps`, TCP, three members, two mounts). Source: devel `05aab9b0c` plus the change.

| Check | Devel | Change |
|---|---|---|
| unit harness `tests/test_k226_record_lock_release.py` (stub gained ref-gone, owed pass, settle, grant-during-release, past-the-array cases) | the new cases fail | PASS; mutants 24 of 24 killed |
| `tests/test_k226_owed_release_mounted.py`, 1 run | FAIL: `EAGAIN` after 20 s | PASS, lock free 0.4 s after the members were back, 35 s |
| same, eight copies at once, three rounds | not run | 24 of 24 PASS, 34.0 to 36.1 s, lock free 0.2 to 1.4 s |
| `make test` | not run | rc 0 |
| TSan and ASan, `open_interface k170_open_flush k226_record_lock_release` | not run | 3 PASS each |
| sliced harnesses (stub of `g_owed_hook` added): `test_k21_retry_fairness`, `test_open_retry_fairness`, `test_stop_dirty_drain`, `test_fuse_lease_retention`, `test_u4_wait_close`, `test_open_lease`, `test_flock_description_release` | | PASS |

The mounted case: holder H (a process on mount A) locks bytes 0 to 99; mount B keeps the file open and sees `EAGAIN`;
all three members are killed; H is `SIGKILL`ed (it lingers in exit for the release's 30 s); the members are started; no
process of mount A touches the file again; mount B retries `F_SETLK` until it gets the lock (limit 20 s). `tests/budgets.tsv`:
50 s, 1 slot (`test-long`), 30 s of it the release's own deadline.

## Proposed text (the coordinator owns rows)

- K226 piece 2: "A record-lock release that no member answered is owed: kept with its rows, sent again by the retry
  worker every 100 ms, ahead of the owner's next request. Fixed on `claude/k226-piece2`; mounted case 24 of 24, devel FAIL 1 of 1."
- Found: `efs_open_lock_call` answers `STALE` for a file the mount no longer holds open and the unlock callers took that for
  "nothing to release"; that holds for a release made at `FLUSH`, not for one made later. The owed release does not use it.

## Not changed, not run

Still true: `close()` of a locked file with every member down returns after 30 s, once per locked file, one after another
at exit (the kernel waits for `FLUSH`). `F_OFD_SETLK` locks are not removed when their description is closed (K227 page).
Owed entries are lost if the mount itself goes away before the members answer (the server then drops them at the file's
last close). NOTRUN: two hosts, RDMA, `SIGSTOP`ped members (applied after resume, measured on the first piece), a leader
change during the retry, more than 256 owed files, `make test-all`, gate hosts.

## Reproduce

```bash
make -j16 efsd efs-mgmt efs-fuse tests/faults/efsd
python3 tests/test_k226_owed_release_mounted.py
python3 tests/test_k226_record_lock_release.py && python3 tests/test_k226_record_lock_release.py --mutants
```

Linux with `/dev/fuse`, `fusermount3` and libfuse 3. Raw output: `~/efs-artifacts/k227-20261201/` on `fcstor006` (`SHA256SUMS`).
