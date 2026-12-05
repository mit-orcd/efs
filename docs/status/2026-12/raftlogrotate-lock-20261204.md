# Raft log rotation holds the log lock across its last syncs and rename (Dec 4)

Performance work from the coordinator's serial-wait review (Dec 3, marked "not verified"); it blocks nothing in alpha
1.0. Piece 1 of the `raftlogrotate` task: confirm, red test, measurement, design. **No source change.**
**Verdict: DROPPED (coordinator's ruling, Dec 4, by the drop rule). No source change.** Reasons, checked against
`src/raft/raft_log.c` on `c79a587b9`: (1) 0 of 15 waits behind a final step were an append, and the design below
would give the follower's acknowledgement back only the first `fdatasync()`'s share; (2) the bytes copied and
synced under `d->mu` in the final step are bounded: the unlocked suffix loop (980-996) runs until the remainder is at
most `RAFT_ROTATE_TAIL_LOCKED` (256 KiB, line 574) or `RAFT_ROTATE_TAIL_PASSES` (16, line 575) passes are used.
So the hold time does not grow with the snapshot window, and the 1 MiB-window runs are representative for the hold
(production window, 512 MiB, not run; there rotations are far rarer). One limit of that bound: after 16 passes the
remainder is whatever arrived during the 16th pass, which can exceed 256 KiB under a heavy append rate; in these runs
the locked tail was at most 2,398 bytes.

No log append (`disk_append`) waited behind a rotation in two runs on xorinox (0 of 15 waits in a final step). What
did wait: in run 1 (300 s) 18 rotations held `d->mu` in their final step for a median of 6.1 to 11.4 ms by member
(longest 15.2 ms), and the member's host pump thread waited behind them 10 times, 8 of them over 1 ms (longest
15.2 ms), in its first store call of a receive (`disk_last`, `disk_get`). Run 2 (120 s) followed that thread: its
next append or sync after such a wait was, in both cases over 1 ms, the follower batch's `fdatasync`
(`raft_log_defer_end`) 0.1 ms later, with no append in between. So the rotation delays the pump's receive and the
follower's durability acknowledgement, not an append's write. A design is below in case the coordinator keeps the
piece; it frees reads and appends entirely, but a sync asked for during the rename window still waits for the second
`fdatasync`, the `rename` and the directory `fsync`. Measured, that window is most of the final step: the gain for
the pump's acknowledgement is only the first `fdatasync`'s share (median 1.4 to 6.7 ms of 6.1 to 11.4).

Tested source: devel `c79a587b9` (branch `claude/raftlog-rotate-b0a25a`, head named in the hand-over). Host xorinox
(16 threads, Rocky Linux, gcc 14.4.1, Python 3.12), stores on XFS (`/dev/mapper/rl-home`, `noatime`), log opened
`EFS_RAFT_DISK_SYNC`, TCP transport.

## What a program sees

A metadata call (`open(O_CREAT)`, `mkdir()`, `unlink()`, `rename()`) becomes a raft entry. Every member appends it to
its log file `raft.log` with `pwrite()` and makes it durable with `fdatasync()` before it is acknowledged. Once the
log file is 3 times its live bytes (and past `check_at`, at least 4 MiB), a rotation thread writes the live records
to `raft.log.new` and renames it over `raft.log`. Its last step holds the log's mutex `d->mu` across one
`fdatasync()` of the new file, the `rename()` and an `fsync()` of the directory. Every log append, read and sync of
that member takes `d->mu`, so each one that arrives in that window waits for those three calls: up to 15.2 ms measured on
xorinox. Nothing returns an error; the calls are late. On devel a crash at any point leaves either the old
`raft.log` (complete) or the new one (complete); the design must keep that.

## Reading on devel `c79a587b9` (`src/raft/raft_log.c`)

`rotate_run()` (811) is called with `d->mu` held. The rotation thread `rotator_main()` (1135) calls it with
`drop=1`; `efs_raft_disk_open()` starts that thread in SYNC mode (`raft_disk.c` 739), so production takes this
path. `drop=0` (inline, NOSYNC: tests and the simulator) keeps the lock for the whole rotation by design and is not
this item.

| step | lines | `d->mu` |
|---|---|---|
| capture X (`d->bytes`), wait out `d->applying` | 850-892 | held |
| open `raft.log.new` (`O_CREAT\|O_TRUNC`), write the image (entry metadata under the lock 8,192 at a time, frames unlocked) | 895-967 | dropped |
| `fdatasync(new)` of the image | 975 | dropped |
| copy the suffix `[X, end)` raw, `fdatasync(new)` per pass, until under 256 KiB left (at most 16 passes) | 980-996 | dropped |
| relock at 982, wait for `!d->syncing` | 1003-1007 | held |
| copy the last tail (`rot_copy`, may call `sync_file_range` with WAIT) | 1013 | **held** |
| `fdatasync(new)` | 1014 | **held** |
| `rename("raft.log.new", "raft.log")` | 1016 | **held** |
| `open(dir)`, `fsync(dir)`; failure sets `d->io_failed` | 1022-1029 | **held** |
| swap: `d->fd`, `d->bytes`, `d->synced_bytes = d->bytes`, `d->base`, `d->gen` | 1031-1048 | held |
| `close(old_fd)` (frees the old inode's blocks) | 1052 | dropped |

There is no separate removal of the old file: `rename()` replaces the name and `close()` frees the inode.
Who else takes `d->mu` (`src/raft/raft_disk.c`): `disk_append` (363), `disk_save_hard` (318), `disk_truncate_from`
(401), `disk_save_snap` (497), `disk_save_cfg` (547), reads `disk_get` (434), `disk_last` (478), `disk_load_*`,
`disk_log_floor`, `disk_log_new_bytes`, the watermark getters (800, 815); syncs in `raft_log.c`:
`log_sync_prefix_locked` (drops it around its own `fdatasync`, 207-213), `raft_log_defer_end` (334, `batch_end`),
`efs_raft_disk_sync_release_wait` (1236) and the hold functions (1181-1236).

**What merge `457d35b51` (durable-close) requires of the order.** It made every sync target logical:
`log_sync_prefix_locked(d, hold, target)` returns once `d->base + d->synced_bytes >= target`, and
`efs_raft_disk_sync_release_wait` passes the boundary it captured, not the moving tail. So the rotation's swap may
set `base + synced_bytes` only to a logical offset whose bytes are durable **under the live name**: in the new file,
synced, after the rename's directory `fsync()`. Devel's `synced_bytes = bytes` at 1035 is true only because the
tail copy, its `fdatasync` and the directory `fsync` all ran with no append and no sync in between. Any design that
lets appends run in that window must set the watermark to the last byte the new file holds durably, never `bytes`,
and must not touch `sync_done` (a waiter's round number would pass without its bytes being covered).

## Test that fails on devel

`scripts/evidence/raftlogrotate/rotate_lock_red.py` (evidence for this page, not a gate test: the piece is dropped, so
no fix follows it). Real
`raft_disk.c` and `raft_log.c` in SYNC mode, linked with `--wrap` of `fdatasync`, `rename`, `fsync` and
`pthread_mutex_lock`. A thread calls `efs_raft_disk_rotate()` (`drop=1`). While that thread is inside each of its
`fdatasync`/`rename`/`fsync` calls, a second thread appends one entry under `batch_begin` (a follower batch: the
write, with the sync after the rotation, in `batch_end`). The hook does not let the syscall go on until the append
has returned or the `pthread_mutex_lock` wrapper has seen it find `d->mu` busy (trylock `EBUSY`). A count, no clock.
Afterwards every entry is read back after reopen. Atomics for every shared flag.

| | devel `c79a587b9` | after a fix |
|---|---|---|
| appends blocked on `d->mu` while the rotation is inside `fdatasync` / `rename` / `fsync` | 1 / 1 / 1 (total 3) | 0 |

Exit 1 on devel, the same count under `EFS_TEST_TSAN=1` (`-fsanitize=thread`, no report). The gate asserts it saw
at least two `fdatasync`, one `rename` and one `fsync` of the rotation thread, so it cannot pass vacuously.
`tests/test_raft_sync_rotation.py` passes on devel (it pins the current exclusion and watermarks).

## Measurement (xorinox, devel plus an uncommitted counting patch)

`scripts/evidence/raftlogrotate/count_patch.py` patches a host copy: every `pthread_mutex_lock` of `d->mu` in
`raft_disk.c` and `raft_log.c` tries first; a wait that began while the rotation thread held `d->mu` is logged with
its duration, its phase (final step or the earlier scans) and its return addresses. One line per rotation gives
the time of each call in the final step. `scripts/evidence/raftlogrotate/rotate_load.py` runs three loopback
members (fault build `tests/faults/efsd`, node 1 leads both groups), one mount on node 1, and 8 threads looping
`open(O_CREAT|O_EXCL|O_WRONLY)`, `close()`, `unlink()` with 200-byte names for 300 s.
`EFS_FAULT_SNAP_BYTES=1048576`: a member snapshots after 1 MiB of new commands and keeps that window, so the log
reaches the trigger in about 50 s. A rotation then captured X = 9.88e6 bytes of log (median of 18). With the production window (`EFS_RAFT_SNAP_BYTES`, 512 MiB) the live
bytes stay near 512 MiB and a rotation comes once the file passes about 1.5 GiB, so far less often; the cost of
each final step does not depend on the file size (the tail under the lock is at most 256 KiB).

`uptime` before: load 1.97, 2.95, 1.59 (no other efs process); after: 5.83, 4.87, 2.82 (the run's own load).
Load: 54,744 create+unlink pairs (182/s).

| per rotation (18, 6 per member, none failed) | median | p90 | max |
|---|---|---|---|
| tail copied under the lock (bytes) | 0 | 2,398 | 2,398 |
| `fdatasync(new)` under the lock (us) | 1,394 to 6,687 by member | | 11,695 |
| `rename()` (us) | 26 to 30 | | 81 |
| `fsync(dir)` (us) | 4,010 to 4,765 | | 8,616 |
| final step, `d->mu` held (us) | 6,107 to 11,390 | | 15,171 |
| longest other hold of the rotation (us) | 133 to 176 | | 255 |

Waits on `d->mu` that began during a final step: 11 (9 over 1 ms, longest 15,175 us); during the earlier scans: 24,
all under 1 ms (longest 260 us). By caller (resolved from the return addresses; the run's own resolver printed `??`
because efsd is not PIE, fixed after the run, the chains below by the same arithmetic by hand):

| thread and call | waits | over 1 ms | longest (us) |
|---|---|---|---|
| host pump, follower receive: `drain_inbox` > `efs_raft_recv_batch` > `last_log` (`recv_can_batch`, `follower_busy` in `on_ae_req`) > `disk_last` | 4 | 4 | 15,175 |
| host pump, leader: `efs_raft_recv_batch` > `on_ae_rep` > `broadcast_ae` > `last_log`, and `efs_raft_flush` > `send_ae` > `last_log` | 2 | 2 | 6,965 |
| host pump, apply: `apply_committed` > `disk_get` (from `on_ae_rep`, `on_ae_req`, `recv_batch_finish`, `efs_raft_durable`) | 4 | 2 | 7,584 |
| connection thread: `host_read_control` > `log_term` > `disk_get` | 1 | 1 | 5,633 |
| `disk_append`, `disk_truncate_from`, `disk_save_*` | 0 | 0 | |

The pump waits at most once per rotation, in its first store call of a receive or a flush; while it waits, the
member's other pump work (sends, applies) waits with it. Whether an append follows in the same call was counted in
run 2: it did not (below).
Waits of a thread woken from `pthread_cond_wait(&d->cv)` are not counted (they reacquire inside the wait).

**Run 2** (120 s, same setup, the patch also logging a waiting thread's next `disk_append`, `raft_log_defer_end` or
`efs_raft_disk_sync_release_wait`; `uptime` before 0.25, 0.61, 1.37, after 5.37, 2.42, 1.95; 22,338 pairs): 6
rotations, 4 waits in a final step (3 over 1 ms, longest 11,131 us, a connection thread's `log_term`). The pump's
two waits in `disk_last` (5,222 and 2,230 us) were followed by `raft_log_defer_end` after 132 and 83 us with no append
between; the one `disk_append` that followed a wait came 174 us after a 71 us wait.

Raw output: `xorinox:~/efs-artifacts/raftlogrotate-20261204/` (`run1.out`, `run2.out`, the member and mount logs of
each run, `count-patch.diff` and `count-patch-run2.diff`, `pre-run*.txt`, `SOURCE`), `SHA256SUMS` sha256
`32ceb6cf225ea5c1896b236a46e19b69808790b1ec763ab0288d21cec12149ee`. Resolve a `bt=` line with
`addr2line -f -e TREE/tests/faults/efsd 0x<offset + 0x400000>` per address.

## Design (for the coordinator's go; nothing written yet)

**Moves out from under `d->mu`:** both `fdatasync(new)` calls of the final step, the `rename()` and the directory
`fsync()`. **Stays under it:** short copies of the old file's last bytes (`pread`/`pwrite`, page cache) and the swap.
The rotation borrows the existing flag `d->syncing` for its window, so no field, no signature and no other
function changes: `log_sync_prefix_locked` already waits on `d->cv` while `d->syncing` is set and rechecks its
logical target afterwards; `raft_log_maybe_rotate_locked` and `raft_log_rotate_locked` already back off on it.

1. Locked: wait `!d->syncing`; copy `[copied, e1)`; unlock. Unlocked: `fdatasync(new)` (the large one). Appends,
   reads and syncs on the old fd go on; the old file is still `raft.log`.
2. Locked: wait `!d->syncing`; copy `[e1, e2)` (what arrived during step 1); set `d->syncing = 1`; unlock.
   Unlocked: `fdatasync(new)`, `rename()`, `fsync(dir)`. Appends and reads go on (they write the old fd, which is
   not yet swapped); a sync waits for the flag, as it waits today for another sync.
3. Locked: copy `[e2, e3)` (appended during step 2, not yet acknowledged); swap `d->fd`, `d->base`, `d->bytes`;
   `d->synced_bytes` = the new file's position of `e2` (durable and named), not `d->bytes`; `d->syncing = 0`;
   broadcast. Waiters recheck `base + synced_bytes >= target`; one whose bytes lie past `e2` runs a normal
   `fdatasync` on the new fd. `sync_done` is not touched.

State an append sees: its `pwrite` goes to the old fd until step 3 and to the new fd after; it never waits for a
syscall of the rotation. A sync asked for during step 2 waits for the second `fdatasync`, the rename and the
directory sync (about 5 ms measured), as long as on devel but with `d->mu` free: the pump's reads and appends do not
wait, only its durability waits. The after-measurement must therefore also time sync callers that wait while the
rotation holds the flag (the counting patch here sees only lock waits, and the red test defers its sync until after
the rotation), or a fix could show 3 to 0 with the pump's acknowledgement still stalled.

| crash after | files on disk | what recovery reads |
|---|---|---|
| image or suffix written, step 1 sync | `raft.log` (old, every acknowledged entry: syncs still ran on it), partial `raft.log.new` | `raft.log`; `efs_raft_disk_open` (`raft_disk.c` 690-741) opens only `raft.log` and leaves `raft.log.new`; the next rotation truncates it (`O_TRUNC`, 897) |
| step 2 copy, flag set | same; acknowledged entries are at or before `e2` (no sync completed past it: the step waits `!syncing` first and no sync starts after) | `raft.log` |
| step 2 `fdatasync(new)` | same; `raft.log.new` durable to `e2` | `raft.log` |
| `rename()`, not yet `fsync(dir)` | either name may survive: old `raft.log` holds everything acknowledged; or the new file, durable to `e2`, which also holds everything acknowledged | whichever `raft.log` exists, both complete |
| `fsync(dir)` | new `raft.log`, durable to `e2` | new `raft.log` |
| step 3 swap | new `raft.log`; `[e2, e3)` and later appends not acknowledged until the next sync of the new fd | new `raft.log` |

**Failure, fail closed.** `fdatasync(new)` fails in step 1 or 2, or `rename()` fails: clear the flag, broadcast,
unlink `raft.log.new`, return `EFS_ERR_IO`; the old file stays authoritative and `d->synced_bytes` is unchanged (as
devel). `fsync(dir)` fails: set `d->io_failed` before the swap, as devel; every later append and sync returns
`EFS_ERR_IO`, and the swap still happens so reads use the file that has the name. `rot_stop` during step 2: finish
the three calls, then swap or unwind as above; never leave the flag set.

**Mutants the tests must kill:**
1. `synced_bytes = bytes` at the swap: an entry appended during step 2 is reported covered (`efs_raft_disk_covered_index`) with no sync of it.
2. The flag not set in step 2: a sync started in the rename window completes on the old fd after `rename()` (the harness counts an old-fd `fdatasync` returning between `rename` and `fsync(dir)`).
3. The second `fdatasync(new)` dropped: the harness counts `fdatasync(new)` between the last copy and `rename` (must be 1).
4. The lock held across `rename` again: `rotate_lock_red.py` counts 1 or more.
5. `fsync(dir)` failure without `io_failed`: wrapped `fsync` fails; the next `batch_end` must return `EFS_ERR_IO`.
6. `sync_done` advanced at the swap: a `release_wait` with a later round returns without its bytes covered.

**Functions of `raft_log.c` whose signature or locking would change:** only `rotate_run()` (its final step). No
signature changes. `log_sync_prefix_locked`, `raft_log_defer_end`, `efs_raft_disk_sync_release_wait`,
`raft_log_append` keep their code; what changes for their callers (the `raft-pump-sync` session's
`raft.c` and `drain_inbox`) is only when a sync waits: on the rotation's flag in its rename window, through the wait
they already have for another sync. `rotator_main` does not change.

## Background items (read only; no test, no fix)

**(a) `host_gc_trunc_pass()`** (`src/server/raft_host.c` 12998, devel `c79a587b9`). Real. For each pending truncate
inode it calls `host_gc_propose()` per item: `RETIRE` (13058), one `TRUNC_SWEEP` per active lane (13086),
`SWEEP_DONE` per lane (13100), then `RETIRE` (13111). `host_gc_propose` (10831) calls `host_bg_propose` (10784), which on
the leader proposes (`host_propose_hinted`, 10802) and then waits for that entry's verdict (`host_wait_verdict`,
10810): one log append, its `fdatasync`, a quorum round trip and the apply per item, one after another, up to
`TRUNC_PASS_PROPOSALS` (128) per pass and `TRUNC_PASS_INODES` (32) inodes, within `GC_FRAG_BUDGET_US`. Other GC
passes already have batched forms (`REAP_MULTI`, `LANE_SWEEP_MULTI`); this one has none. Effect: after many
`ftruncate()` calls the space is reclaimed at one commit round per item . **A foreground call can wait on it, in one
case.** A shrinking `ftruncate()` appends `(epoch, size)` to the inode's fence history after dropping every entry
with a size at least the new one (`efs_fence_history_append_pruned`, `include/efs/fence_view.h` 80-97, applied in
`src/meta/meta_apply/append.c` 431). Only this pass retires entries (`RETIRE`, after every lane's `SWEEP_DONE`), and
not before an entry is `TRUNC_SWEEP_MIN_AGE_NS` (2 s) old. If 32 entries survive the pruning, the apply answers BUSY
and writes nothing. The handler `host_truncate_lazy` retries up to `HOST_TRUNC_LAZY_TRIES` (16) with backoff
(`raft_host.c` 26131, 26173), then answers BUSY, which the client retries with the same identity. So the 33rd
`ftruncate()` in a burst of shrinks of one file to sizes that each stay above the earlier surviving ones (for example
truncate to 1, extend, truncate to 2, ... within 2 s) blocks until the pass has retired one entry; what it returns
if its budget runs out first was not read. Ordinary truncates (to 0, or to a size below every earlier one) prune the
history to one entry and never wait. No `ENOSPC` path waits on this pass (space is
reclaimed by the fragment GC, not here). Not read: `src/meta/meta_apply/lanes.c` 144 and 297 also append to a
fence history and pass its BUSY up; whether a `write()`'s publication can meet a full history there is open. So item
(a) is background except for that burst case, and possibly that lane path. How to
count: a counting patch around `host_bg_propose` inside the pass (proposals and verdict waits per pass), with N files
with data on several lanes each truncated to 0, then the pass's count per inode (devel: 2 x lanes + 1 or 2) against one
batch.

**(b) `host_fin_thread()`** (11499). Real. One thread takes items from the ring under `fin_mu`. Retire-only items at
the head are batched (`host_fin_take`, up to `EFS_MD_TXN_BATCH_MAX`); any other item goes alone to `host_fin_one()`
(11312), which can poll the decision every `HOST_FIN_POLL_US` (5 ms) with a quorum read until `HOST_FIN_MAX_NS`
(10 s), propose `DECIDE ABORT` and wait (11337, 11380), then send one `RESOLVE` per participant shard serially
(`host_resolve_send`, retried on BUSY). So a transaction whose decision is not yet readable (a leader change
truncated its COMMIT) holds every item queued behind it, including ready ones, for up to 10 s; their intents stay
and later calls on those names answer BUSY until then. How to count: stamp each item at `host_fin_add` and at take;
hold one transaction's decision with a fault (leader change after PREPARE), and count queued items whose wait in the
ring exceeds the held item's processing time (devel: every item queued behind it).

The reclaim journal's sync under its lock is left out: measured and dropped on Dec 4
([commit-roots-20261204.md](commit-roots-20261204.md)).

## Piece 2: the transaction finisher's queue (measured, no source change)

**First line: in an ordinary run no item an application can notice ever waited in the finisher's ring; only
retire-only items did (median 26 ms, invisible to programs). The stall is fault-time only.** With leader changes,
ready items waited behind slower ones for at most 0.5 s on xorinox; the 1 s and 10 s waits the code allows were
reached only in the harness.

**What a program sees.** A transaction (a `link()`, an `unlink()` of a file with two links, a `rename()` across
groups, a hashed `open(O_CREAT)`) whose coordinator could not finish it is put on the member's finisher ring
(`host_fin_add`, `raft_host.c` 11151) with one of three kinds: retire-only (every RESOLVE seen; only the decision
record's RETIRE is left, nothing a program can see), full finish (DECIDE answered BUSY or a RESOLVE wait failed),
or ABORT hand-off (the coordinator's DECIDE failed across a leader change). In the last two the program's call has
already returned, and the transaction's PREPAREs still hold its names (inode row, directory entry, lanes) until
the finisher RESOLVEs them. A later call on one of those names (`rename()`, `unlink()`, `open(O_CREAT)`, `link()`) is
answered BUSY by the server and retried by the client, so that call blocks; past the client's budget (8 s in the
W64 text, `docs/backlog/work-items.md` 2690-2697) it fails with `EBUSY`. It succeeds again once the finisher has
resolved the transaction, or, if the finisher dropped it, once the recovery scan aborts it (`HOST_REC_AGE_NS`, 5 s,
`raft_host.c` 11556). One thread serves the ring (`host_fin_thread`, 11499): it takes the retire-only items at the
head in one batch, and any other item alone (`host_fin_take`, 11481). So a slow item holds every item behind it.

**Red case on devel** (`scripts/evidence/raftlogrotate/fin_queue_red.py`, the real `host_fin_thread`,
`host_fin_take`, `host_fin_one`, `host_resolve_send`, `host_txn_retire_many` and `pack_retire` cut from devel
`057029962`, a scripted cluster, a simulated clock: `usleep()` advances it). One slow item, then 8 ready items
(4 ABORT hand-offs, 4 retire-only), all enqueued at t = 0. Exit 1 on devel.

| slow item | ready items that waited behind it | their wait in the ring | dropped unresolved |
|---|---|---|---|
| decision lost: a BUSY COMMIT truncated by a leader change, ~1 s election (`HOST_FIN_DECIDE_NS`, then DECIDE ABORT) | 8 of 8 | 2,005 ms each | 0 |
| one RESOLVE answers BUSY until `HOST_FIN_MAX_NS` (10 s) | 8 of 8 | 10,005 ms | 4 of 4 ABORT hand-offs: taken past their own 10 s deadline, `host_fin_one` drops them to recovery at once |

In the second row the names of the 4 dropped transactions stay held until the recovery scan: a later call on them
blocks for over 10 s and, past the client's 8 s budget, fails with `EBUSY`. By reading; not seen on a mount.

**Measured on xorinox** (`fin_count_patch.py` logs each item's wait from enqueue to take and each `host_fin_one`;
`fin_load.py`: three loopback members, one mount on node 1, 8 threads looping create, `link()`, `rename()`,
`unlink()` of the two-link file, `unlink()`, 90 s; devel `057029962`):

| run | `uptime` before / after | items (kind: n, ring wait median / max) | `host_fin_one` | calls |
|---|---|---|---|---|
| ordinary, no leader change | 1.14 / 3.77 | retire-only 6,780, 26 / 217 ms; full 0; ABORT 0 | none | 8,465, no error, none over 1 s |
| 11 leader changes: the group-0 leader stopped (`SIGSTOP`) for 2 s every 6 s | 6.01 / 6.35 (the readdir session was building) | retire-only 3,798, 9.9 / 2,111 ms (the paused member's own finisher was stopped too); full 26, 149 / 495 ms; ABORT 11, 160 / 252 ms | full: median 47 ms, max 469 ms; ABORT: median 22 ms, max 44 ms; 0 dropped | 4,770, no error, 83 over 1 s (max 2.5 s, the pauses themselves) |

Two runs with `efs-mgmt raft-step-down` every 3 s made no leader change: 72 transfers asked, 1 accepted; the rest
answered BUSY ("target not caught up") under the load. No item in any live run waited 1 s behind another item that
an application could notice; no `host_fin_one` reached `HOST_FIN_DECIDE_NS`. Raw: the run directories `rlf-*` and
`fin*.out` beside the piece 1 files (same `SHA256SUMS` below).

**Prior art.** [K148](../k/K148.md) (VERIFY, blocks alpha): its invariant is that after a leader change a dead
coordinator's intents do not stall live clients beyond the A11 bound of 3 s per leader change; it covers the
recovery hand-off, not items queued behind a slow one. W64 and [K015](../k/K015.md) introduced the ABORT
hand-off (`tests/test_fin_abort_handoff.py`, which already pins that a RESOLVE that stays BUSY "holds the finisher
to the item's end, nothing behind it is sent"). [K124](../k/K124.md) is a counter race in the same thread. No row,
decision or limit page names a ready item waiting behind a slow one.

## Scripts and reproduction

- [`scripts/evidence/raftlogrotate/rotate_lock_red.py`](../../../scripts/evidence/raftlogrotate/rotate_lock_red.py): the red test (Linux, `cc`; `EFS_TEST_TSAN=1` for tsan).
- [`scripts/evidence/raftlogrotate/count_patch.py`](../../../scripts/evidence/raftlogrotate/count_patch.py)` TREE`: the counting patch (evidence only, never committed into `src/`).
- [`scripts/evidence/raftlogrotate/fin_queue_red.py`](../../../scripts/evidence/raftlogrotate/fin_queue_red.py): piece 2's red case (any host with `cc`).
- [`scripts/evidence/raftlogrotate/fin_count_patch.py`](../../../scripts/evidence/raftlogrotate/fin_count_patch.py)` TREE`: the finisher counting patch (evidence only).
- [`scripts/evidence/raftlogrotate/fin_load.py`](../../../scripts/evidence/raftlogrotate/fin_load.py)` TREE`: the transaction load (`SECS`, `THREADS`, `STEP`, `PAUSE`); `STEP=6 PAUSE=2` for the leader changes.
- [`scripts/evidence/raftlogrotate/rotate_load.py`](../../../scripts/evidence/raftlogrotate/rotate_load.py)` TREE`: the load and the summary (`SECS`, `THREADS`, `NAME`, `SNAP`).

```
COPYFILE_DISABLE=1 git archive c79a587b9 | gzip | ssh xorinox 'mkdir -p $HOME/efs-raftlogrotate/count && tar -xz -C $HOME/efs-raftlogrotate/count'
# on xorinox, from a checkout of this branch's scripts:
python3 scripts/evidence/raftlogrotate/count_patch.py $HOME/efs-raftlogrotate/count
(cd $HOME/efs-raftlogrotate/count && make -j16 efs-fuse efs-mgmt tests/faults/efsd)
TMPDIR=$HOME/efs-raftlogrotate/tmp SECS=300 python3 scripts/evidence/raftlogrotate/rotate_load.py $HOME/efs-raftlogrotate/count
```

Expected: 5 or more rotations per member, `final_us` lines, the pump's waits behind the final step. Cleanup: the
script prints its work directory under `TMPDIR`; remove it with `edelete --force --delete`.

## Not verified

- Two runs, one host, one file system (XFS on one device). A slower device makes the final step longer.
- The production snapshot window (512 MiB) was not run; rotations were made frequent with `EFS_FAULT_SNAP_BYTES`.
- Waits of threads woken from `pthread_cond_wait` (sync waiters) behind the rotation are not counted.
- No Python 3.9 interpreter was used (Mac and xorinox have 3.12 or later); the files avoid 3.10+ syntax by reading.
- The design is read, not built: no mutant run yet, and the crash table is by reading.
- How much a metadata call's latency moves: not measured (the stall is one per rotation per member, every ~50 s here).
