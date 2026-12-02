# K226 piece 2: a record-lock release that no member answered is sent again

Date: Dec 1 2026. Row: [K226](../k/K226.md), second piece. Branch `claude/k226-piece2`, stacked on `claude/k228-setlkw-open`, which is stacked on `claude/k227-partial-unlock`
(see the hand-over note for the heads). First piece: [k226-record-lock-release-20261201.md](k226-record-lock-release-20261201.md).
Release gate: the mounted case below, PASS on the change, FAIL on devel (1 of 1).

**Verdict: PASS on the reworked head (first review: DO NOT MERGE; see "Review rework" below). `close()` (or the exit or kill of a
process) with every member down still returns after the release's own 30 s, as before; but the release is now owed and
the mount's retry worker sends it again (once per pass per owed entry) until a member answers. A process on the second mount gets `F_SETLK` on the range 0.2 to 1.4 s after the members are back (24 of 24
runs; devel: `EAGAIN` for as long as the file stays open on the second mount, 20 s of polling, 1 of 1).**

## What POSIX asks, and what devel did

POSIX: when a process closes any descriptor of a file, all record locks the process holds on that file are released; a
process that ends has closed all of its descriptors. The lock must not outlive the process.

| Call and condition | Devel `05aab9b0c` | The change |
|---|---|---|
| process on mount A holds `F_WRLCK` 0 to 99; every member is down; the process is `SIGKILL`ed (the kernel's `FLUSH` asks for the release) | `FLUSH` waits the release's 30 s, returns 0, logs `flush-lock ... may stay held`; the server keeps the record | same 30 s and 0; log says `are owed, sent again until answered` |
| members come back; a process on mount B (which keeps the file open) calls `F_SETLK` on 0 to 99 | `EAGAIN` for ever (until the file's last close anywhere, or until A opens and closes the file again, which an ended process never does) | `0` after 0.2 to 1.4 s (24 of 24) |
| the owner (a live process) takes a new lock before the owed release was answered | not applicable (release dropped the rows) | the request goes at once; it has a later number, so the late release does not remove it (review B1: the member no longer merges records of two numbers) |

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
| `plock_init.c` owed list | An unanswered release is kept (a chained list, oldest first, no cap; one entry per owner and file) with its rows, its mark and the pin of the inode; `efs_fuse_plock_owed_pass` sends the oldest 16 again from the retry worker (`efs_open_set_retry_hook`, called in `efs_open_retry_pass`), without waiting for a window; one that is not answered goes behind the others; the mount's own waiters are woken when it is answered. |
| `plock_init.c` (review round 2) | `plock_owed_wait` and `plock_owed_settle` are gone: with B1 a later request needs no wait and no `ENOLCK`. |
| `open.c` | `efs_open_retry_pass` calls the hook after the create drain; the non-wait `FCNTL` branch unlocks the edge stripe before the RPC (K226 review item 4: with silent members a release held the stripe for 30 s). |

Review list of the coordinator: item 1 (busy/asked race) by the row numbers; 2 (rows kept when the release fails) and 3
(ordering against a later grant) by the owed list and `plock_owed_settle`; 4 (edge stripe) as above, K228 does not need
it; 5 (`held[EFS_LOCK_CAP]`) by the owed rule. K171's notes (`k226-piece2-review-notes.md`) were the starting list.

## Review rework (Dec 1): a release names what it may remove

Review of the first head: **DO NOT MERGE**, two paths where a whole-file release of a process (owed, or older than a
request that was waiting when it was made) removed a lock granted later: (1) T1 waits in `F_SETLKW`, T2 closes another
descriptor, the release is owed, T1 is granted, the owed release removes T1's lock; (2) a release made before a grant that
a member applied before it, sent again after it. Both break POSIX the same way: a lock the process holds is gone while the
process lives.

Design (agreed with the coordinator): **every lock request gets a number from a per-mount counter, the member stores it
with the record, and a release says which records it covers.**

| Piece | What |
|---|---|
| Request number | `g_plock_ord`, one per `fcntl`/`flock` request of the mount (not the row completion number `g_plock_seq`). Sent in an order block of 144 bytes after the range of every non-`GETLK` request: `seq` (the request's own number), `nexc` and up to 16 `exc` numbers. |
| Member record | The lock record value is 9 bytes: type and the request number (big endian). A grant stores its own request's number; `lock_cut` keeps the number of the part that stays. |
| Release | `F_UNLCK` over the whole file with `seq = upto` removes only the owner's records with a number up to `upto` **except** those named in `exc` (the numbers of the owner's `F_SETLKW` that were still waiting when the release was made, interrupted ones left out). `seq` 0 covers all (a lone `close()` of a mount with no order). The session partition is the owner's uuid and epoch, as before. |
| Waiting at the member | A queued waiter is granted with its own number: a release older than it, owed or late, names it in `exc` when it was waiting at creation and otherwise cannot reach it (its number is above `upto`). |
| Owed release | The same order block is kept in the owed entry and sent again unchanged (an older copy can no longer remove a later grant); a later `close()` replaces the entry's numbers. |
| Request while owed | Not held back: its number is above the owed release's, and the member cuts, never merges, records of another number. |
| No cap | Owed entries are a chained list and a counter. A release that cannot be owed (no memory) fails `close()` with `EIO` and one log line. The in-flight waiter ledger holds 16 `F_SETLKW` per owner and file: the 17th gets `ENOLCK` (it cannot be named in `exc`). |
| Controlled stop | A refused stop names `record-lock-releases-owed=N`. |
| Versions | `EFS_PROTOCOL_VERSION` 11 to 13 (devel is on 11; K106 keeps 12, this branch takes 13) and the member store `IDENT_VERSION` 5 (devel has 4 since K218 piece B; lock record values are 9 bytes; a version 3 or 4 store is refused with "another version", no migration). |
| Edge stripe (review item 6) | Covered by the member-side order: a late release of an older number cannot remove a later grant whichever stripe it travels on. Unit case in `tests/test_lock.c` (`test_release_order`). |

Wire: the order block is 144 bytes; the Raft ident command is 81 + 144 = 225 bytes (`HOST_LOCK_ORDER_AT`).

### Cost of an owed release while the members are down

| Case | Rate | How known |
|---|---|---|
| nothing owed | 0 RPCs (the retry worker tests one counter) | code, unit case "nothing owed: the worker sends nothing" |
| one owed release, members dead (killed) | **0.75 calls/s** (15 calls in 20 s, each call 4 send attempts, 3 attempts/s in all, none reaches a member) | measured: `test_k226_owed_release_mounted.py` with a 20 s window added, mount log |
| one owed release, members silent (`SIGSTOP`) | at most 1 call per pass: the worker caps the call at the pass deadline (about 1 s), not at the release's 30 s; with silent members entries 2 to 16 of a pass are rotated to the end when their turn finds the deadline past (not sent) | code (`efs_open_retry_pass`, `plock_owed_pass`); mounted case `test_k226_waiter_owed_mounted.py` |
| 256 owed releases, members dead | the pass is sequential: **still about 0.75 calls/s** (at most 16 tried per pass, 10 passes/s allowed, one call per entry per pass); each entry is tried again after the 255 others, so about every 5.7 min; when the members return a call takes milliseconds and all 256 are answered in 16 passes (about 1.6 s) | derived from the measured per-call time and the pass structure; unit case: 300 owed, all answered, none starved (40 owed, all tried within 3 passes). Not measured with 256 files mounted: every `close()` with every member down waits 30 s, 256 of them is 2 hours |

Nothing is added to the load beyond one RPC per pass per owed entry; FIFO, a failed entry goes behind the others.
`efs_open_retry_worker` (the shared 100 ms loop) is not touched: while a call of the owed pass waits (silent members) the
pass waits with it; that belongs to the separate design piece for waiters and the retry loop.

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
| `make test` (first head) | not run | rc 0 |
| TSan and ASan, `open_interface k170_open_flush k226_record_lock_release` (ASan also `lock`) | not run | TSan 3 PASS, ASan 4 PASS (rework head) |
| sliced harnesses (stub of `g_owed_hook` added): `test_k21_retry_fairness`, `test_open_retry_fairness`, `test_stop_dirty_drain`, `test_fuse_lease_retention`, `test_u4_wait_close`, `test_open_lease`, `test_flock_description_release` | | PASS |

Merged with devel `dbe85425c` (protocol 12): the same checks again on the merge `a3f327793`: `make -k test` rc 0, mounted cases (lock_release 4 s, owed 35 s, waiter 46 s, K227, K228) PASS, TSan 3 and ASan 4 PASS; the first-head figures below are from `e38f02b22`.

Rework head (Dec 2, `fcstor006`, source commit `e38f02b22` (this page and the regenerated diagnostics table are the only later edits), tree built from it, `efsd efs-fuse efs-mgmt tests/faults/efsd` rc 0):

| Check | Result |
|---|---|
| every command of `make -n test`, one after another (769 commands; `make test` stops at the first failure) | 768 PASS, 1 FAIL: `test_fuse_worker_options.py` picked the system libfuse headers inside the screen run; the same command with `PKG_CONFIG_PATH` and `LD_LIBRARY_PATH` of `$HOME/efs-deps/libfuse` PASS (rc 0) |
| `tests/test_k226_record_lock_release.py` and `--mutants` | PASS; mutants 32 of 32 killed (old: 24) |
| `tests/test_lock.c` `test_release_order` (a release of number N removes only records up to N except `exc`; a later grant and a waiter named in `exc` survive; seq 0 covers all; a late release over the edge-stripe order) | PASS |
| `tests/test_k226_lock_release_mounted.py` | PASS, 4 s |
| `tests/test_k226_owed_release_mounted.py` (SIGKILL case: holder killed, members down then back, process on mount B gets the lock) | PASS, 35 s, lock free 0.5 s after the members were back |
| `tests/test_k226_waiter_owed_mounted.py` (Dec 2: one cluster for both mounted cases, 10.7 to 12.0 s, the unanswered release comes from the hook `EFS_FAULT_PLOCK_RELEASE_NET_FILE` (`tests/faults/flock-client`); the SIGKILL case of `test_k226_owed_release_mounted.py`, removed, is its last step; first version, members stopped: P holds bytes 200 to 299 and has T1 in `F_SETLKW` on 0 to 99, held by H; members `SIGSTOP`ped, T2 closes another descriptor, the release is owed; members `SIGCONT`, H unlocks, T1 returns 0; bytes 200 to 299 are freed by the owed release; a process on mount B is refused on 0 to 99 for 8 s, also after the owed release was answered; P killed: mount B gets the lock) | PASS, 46 s. With the waiter left out of the release (mutant), the same case FAILS: mount B got the lock T1 was granted |
| `tests/test_k227_partial_unlock_mounted.py`, `tests/test_k228_setlkw_open.py` | PASS, 3 s each |
| TSan `open_interface k170_open_flush k226_record_lock_release`; ASan the same and `lock` | PASS (3 run; 4 run) |
| Mac: `rebuild-code-graph.sh` and `tests/test_code_graph.py`, `make docs-check`, `gen_settings --check`, `test_sanitizer_run` | PASS |

A first run of the mounted waiter case with the members killed (not stopped) failed on its own: T1's `F_SETLKW` returns
`EIO` when its RPC has found no member for 30 s (the K228 limit, unchanged), before the release's own 30 s are over;
silent members (`SIGSTOP`) are the case that keeps T1's wait open while the release goes unanswered.

The mounted case: holder H (a process on mount A) locks bytes 0 to 99; mount B keeps the file open and sees `EAGAIN`;
all three members are killed; H is `SIGKILL`ed (it lingers in exit for the release's 30 s); the members are started; no
process of mount A touches the file again; mount B retries `F_SETLK` until it gets the lock (limit 20 s). `tests/budgets.tsv`:
50 s, 1 slot (`test-long`), 30 s of it the release's own deadline.

## Proposed text (the coordinator owns rows)

- K226 piece 2: "A record-lock release that no member answered is owed: kept with its rows, sent again by the retry
  worker every 100 ms, ahead of the owner's next request. Fixed on `claude/k226-piece2`; mounted case 24 of 24, devel FAIL 1 of 1."
- Rework: "A lock request carries a mount-wide number; the member stores it with the record; a release removes only the
  owner's records up to its own number except the F_SETLKW still waiting when it was made. Protocol 12, member store 4.
  Mounted waiter case PASS 1 of 1 (mutant FAIL)."
- Found: `efs_open_lock_call` answers `STALE` for a file the mount no longer holds open and the unlock callers took that for
  "nothing to release"; that holds for a release made at `FLUSH`, not for one made later. The owed release does not use it.

## Limits of the rework

- 16 `F_SETLKW` of one owner on one file can wait at the same time; the 17th gets `ENOLCK`.
- A `F_SETLKW` that was waiting when a release was made is spared by it; if that wait is then interrupted and the
  member still grants it (the K228 unknown cancel outcome), the lock belongs to a process that was told `EIO` and is
  removed by its next `close()` release, not before.
- Protocol 12 and `IDENT_VERSION` 5 are the next free numbers on devel `00d638a88`; records written by older builds
  are refused (no migration, fresh format).
- Not measured: 256 owed files mounted (see the cost table, derived), leader change during the retry.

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
python3 tests/test_k226_waiter_owed_mounted.py
python3 tests/test_k226_record_lock_release.py && python3 tests/test_k226_record_lock_release.py --mutants
```

Linux with `/dev/fuse`, `fusermount3` and libfuse 3. Raw output: `~/efs-artifacts/k227-20261201/` on `fcstor006` (`SHA256SUMS`).

## Review round 2 (independent review of `690ad525f`: MERGE WITH FOLLOW-UPS)

| Item | Cause (POSIX terms) | Change | Test |
|---|---|---|---|
| B1 | P holds `F_WRLCK` [0,100). T1 waits in `F_SETLKW` for [50,150); T2 closes another descriptor. `close()` must release all of P's locks on the file; only T1's grant may survive. The member merged the owner's overlapping same-type record into the grant and stamped the whole with T1's number, so the release skipped [0,50): another mount's `F_SETLK` on [0,50) gave `EAGAIN` until P closed again | `src/meta/lock.c`: own records merge only with the same number; others are cut like a different-type record, the parts outside the request keep their number | `test_lock.c`: GRANT(0,100,3), GRANT(50,150,5), RELEASE(7, exc 5): [0,50) free, [50,150) held |
| B2 | A fenced session's records are gone at the members, and the mount answers every call `FENCED`; the release stayed owed for ever (waits, `ENOLCK`, stop refused) | `plock_gone()`: `EFS_ERR_FENCED` is done, as `STALE` and `NOT_FOUND` | unit: release answered `FENCED` at `close()` and in the owed pass; a mutant |
| B3 | `efs_open_retry_pass` sent owed releases only when the create drain returned `EFS_OK`: one pending create to a group without a leader kept every owed release | the hook always runs, the two codes combine (BUSY if either) | `test_open_retry_fairness.py` |
| B4 | `test_membership.c` text said "this build reads 4" | text and a version-4 refusal case (on the branch since `3645b54fe`) | `test_membership` |
| simplification | The wait of `F_SETLKW` for an owed release and the `ENOLCK` of `F_SETLK` existed only because of the merge in B1: a later request has a higher number, the late release does not cover it | removed (`plock_owed_wait`, `plock_owed_settle`, the cases and 3 mutants); the 17th waiter keeps `ENOLCK` (the release names at most 16 in `exc`) | unit: request while owed is granted at once, kept by the late release |
| F2 | blocking `F_SETLK`/`F_SETLKW` for 30 s before the interrupt was armed | gone with the wait: no resend runs in the request any more | |
| F4 | stale protocol 11 comments, `IDENT_VERSION 4u` in `k218/mutants.py` | fixed | |

Known limit (F1, not changed): thread A's `F_SETLK` sent before a `close()` is applied at the member before the release and
removed by it; its answer arrives after the close took its snapshot, so the mount keeps A's row and another process of the
same mount gets `EAGAIN` on bytes nobody holds until P closes again. The same for an interrupted waiter whose grant beat its
cancel. The fix needs the member to say which order it applied (a reply field) and the mount to drop rows by it.

D53 (as on devel, not new): `F_UNLCK` or `F_SETLK` returning `EIO` after the deadline and still applied later. POSIX: a
call that fails with `EIO` leaves the lock state undefined to the caller; on-disk the late unlock removes the record. No row
names the late `F_UNLCK`; the lead decides.

Late older request (lead's ruling): T1's `F_SETLK` [50,150) numbered 3 is slow; a close releases up to 4; `F_SETLK` [0,100)
numbered 5 applies first; then request 3 applies and would cut record 5 and write [50,150) with 3, which release 4 then
frees although a request made after the close holds [50,100). The record a grant writes now takes the highest number among
the request and the owner's overlapping records of any type, so [50,150) keeps 5. We chose to hold a few bytes too long
([100,150), which release 4 should have freed, stays until the process's next close or exit) rather than lose a lock a
later request holds. A different-type overlap (older downgrade or upgrade over a later record) takes the same rule: the
later number stays, the type is the one applied last. Unit cases in `test_lock.c`; mutants in `scripts/evidence/k226/mutants.py`
(the written record takes the request's number; the grant merges records of another number): both killed.

Answers: the counter restart after a remount is safe because the stored key carries the mount's random uuid; the 17th
waiter is refused with `ENOLCK` before a number is drawn.
