# K171: the close flush deadline (design, no product change)

Date: Nov 25 2026. Base: devel `6ede10a1e`. Status: design for the coordinator to read; nothing under `src/` changed. Line numbers are of that commit. Section 7 (added the same day) covers K172, the same class of failure in `write()`.

## Verdict

- **Cause.** The 8,000 ms is not the close's own budget. `efs_append_flush_report` gives close 30 s (`src/client/efs_fuse/append.c:128`), but `report_dirty_ino_complete` narrows the thread deadline to now + 8 s for the REPORT (`src/client/write.c:2858`, `:2864`) and then runs the held-unit data flush (`efs_dcache_flush_ino`, `:2887`) inside that narrowed deadline. The comment at `:2545` says "The data flush is not capped"; for this leg it is. A flush of an inode whose PUTs wait on a slow store therefore ends at 8 s with BUSY, and close turns BUSY into EIO.
- **A fixed deadline cannot tell "slow" from "stuck".** On a healthy cluster with acknowledgements still arriving, the deadline expires, jobs that start after it get BUSY without a PUT, in-flight stripes whose third fragment is still owed are recorded degraded (`why=budget`), and close fails.
- **Recommendation: option (a).** Data flushes (close, fsync, held-unit retry) wait on acknowledgement progress and fail only when no fragment of the inode was acknowledged for one attempt budget, naming the member waited for; the 8 s stays on the REPORT wire only. Never (b), never (c).
- **Bytes after the failed close are not lost** (section 2): chunks stay dirty or landed-unpublished in this client's cache; another mount sees them only after a later flush succeeds. An application that ignores close's result is not told.

## 1. The path

| Step | Where | What happens |
|---|---|---|
| FUSE FLUSH | `ll_flush_run`, `src/client/efs_fuse/ll_run.c:362` | calls `efs_fuse_flush_ino` |
| close handler | `efs_fuse_flush_ino`, `src/client/efs_fuse/write.c:736` | `efs_append_flush_report`, then `efs_file_sync_error`; any rc other than OK returns `-EIO` (QUOTA: `-ENOSPC`) at `:757`; logs `flush-meta stage=report` |
| 30 s deadline | `efs_append_flush_report`, `append.c:124-135` | sets D = min(inherited, now + 30 s) |
| the flush | `efs_append_flush_report_run`, `append.c:50`: `efs_wb_sync_ino`, append lock, `efs_dcache_flush_ino`, then `efs_client_report_dirty_ino(ino, 1)` | a clean inode returns at once (`efs_ino_has_unpublished`) |
| first data pass | `efs_dcache_flush_ino`, `write.c:7808` → `dcache_flush_ino_pass` `:7755` → steal each dirty chunk → `flush_pipe_add`/`flush_pipe_drain` `:7342` → `put_pool_run` `:9329` → `chunk_put_worker` → `dcache_put_now` → `efs_client_put_fragments_parallel` `:4461` | runs under the 30 s D; waits on the PUT window (`put_win_wait(ino, 8000u)` `:7824`, a second 8000 ms, of the same window kind) |
| REPORT, 8 s | `report_dirty_ino_complete`, `:2851`; `deadline = now + 8000`, `efs_client_rpc_set_deadline_ms(deadline)` `:2858-2864` | narrows D for everything below |
| held units | `report_dirty_ino_run` returns `EFS_ERR_AGAIN` when a publication unit is not whole (`report_units_shape` `:2409`, `unit_chunk_state`: a chunk dirty, stalled or with a PUT in flight, or a writer on the span) | the loop at `:2870-2900`: `unit_wait_idle` (`:8139`, 20 ms timed waits, ends at D), then `efs_dcache_flush_ino` again **under the 8 s D**, then the REPORT again |
| fragment wait | `put_fragments_parallel_once` `:3446`: per attempt `deadline_ms = now + EFS_IO_TIMEOUT_MS (30 s)`, capped by D (`:3469-3471`); poll slices of 2 s (`:3752`); stops at 2 of 3 acknowledgements, then waits up to 2 s for the third | at `left <= 0` the pending slots are marked `failed_out = 2` (budget) when D is past (`:3772`) |
| BUSY | `put_pool_run`: a job that starts after D gets `EFS_ERR_BUSY` without a PUT (`:9335-9340`, `:9366-9371`); `put_fragments_parallel_run` returns `EFS_ERR_BUSY` when D is past while a BUSY-answering member is retried (`:4232`); log `put ino= ci= rc=-13` at `:4453` (needs `EFS_PUT_TICKET_DBG`) | the chunk is re-dirtied by `dcache_flush_complete` → `dcache_flush_keep(put_ok=0)` `:7253`, `:7309` |
| BUSY to EIO | `efs_dcache_flush_ino` logs `dcache-flush-fail stage=put rc=-13` (`:7815`); `report_dirty_ino_complete` logs `report-sync-fail stage=held-unit-flush total_ms=8039` (`:2901`); `efs_fuse_flush_ino` logs `flush-meta` and returns EIO | the one place BUSY becomes EIO for close is `efs_fuse_flush_ino` `:757`, for fsync `efs_fuse_fsync_ino` `:724-727` |

In the observed trace `total_ms=8039` with `flush_ms=8017` means the first REPORT pass took about 20 ms, found a held unit, and the second flush spent the rest of the 8 s. The earlier `fsync-split` of 11,647 ms on that mount (the first flush leg, under the 30 s D) shows the store needs more than 8 s for the inode's dirty set; the second leg is the one that has only 8 s.

Why a unit was held on a close is not shown by the logs: the code holds a unit when a chunk of it is dirty, stalled, mid-PUT or has a writer (`unit_chunk_state`, `report_units_shape`). In ior hard write several tasks of one mount write one shared file, so a close by one task finds chunks of its neighbours in motion. This is a reading, not a measurement.

### Other callers of the same 8 s

All run `report_dirty_ino_complete`; the 8,000 at `:2559` and `:2576` is the REPORT send loop's own wall (`hit_budget`), the same 8 s again.

| Caller | Entry | Result when the 8 s expires |
|---|---|---|
| close, last or not (FLUSH) | `efs_fuse_flush_ino` | `-EIO` (`-ENOSPC` for QUOTA) |
| fsync, fdatasync | `efs_fuse_fsync_ino` `write.c:688`, same `efs_append_flush_report` | `-EIO`; the data commit (`efs_client_data_commit`) is skipped |
| `O_SYNC`/`O_DSYNC` write | `write.c:391-393` calls the fsync path | the write returns the fsync error |
| close of an append file | same `efs_append_flush_report` (the append stripe covers the report) | same as close |
| write needing a unit join (`fuse_unit_begin` `:218`) | up to 8 rounds of flush and REPORT | `fuse_stat_errno`: BUSY becomes `-EBUSY` at the write |
| pressure flush (`fuse_pressure_flush`, `efs_client_report_pressure_ino` `:2924`) | `sync=1, wait_held=0`: 8 s on the REPORT only; held units are left dirty, except in a `resolved_stale` round (`:2870-2887`), which re-flushes the inode | a writer running it sees the result: `write()` EAGAIN or EIO (section 7); the background pressure thread has no application to tell |
| fallocate, truncate, size-extend paths | `efs_append_flush_report` | `efs_rc_to_errno`: BUSY becomes `EBUSY` |
| unmount | `efs_control_drain`, `release.c:56`: loops `efs_dcache_drain_pending` and `efs_client_report_dirty(1)` until its own deadline | `stop-refused ... mount retained`; nothing dropped. Only `force` discards (`explicit-stop-force-discard`) |
| RELEASE | `efs_fuse_release_ino`, `release.c:8` | does not flush; returns the flock result only |

## 2. State after a failed close

- **Failed PUTs.** `dcache_flush_keep(put_ok=0)` sets the entry dirty again (`write.c:7259-7266`), body retained. A chunk is dropped only in `dcache_retire_gone` (`:7290`): the inode confirmed removed on the server (NOT_FOUND or STALE plus a getattr NOT_FOUND). BUSY never takes that path.
- **PUTs that landed.** Stripes acknowledged by 2 or 3 members are recorded in the chunk table and marked dirty for REPORT (`dcache_put_now_budgeted`); a failed REPORT re-marks the snapshot (`dirty_snap_remark_locked`, `:2842`). Not published, not lost.
- **Nothing published for the failed part.** The inode size and the chunk map on the metadata group move only at REPORT. A held unit is never published partly.
- **Who finishes it.** Not RELEASE (it does not flush). A later fsync or close on this mount re-runs the flush and finds the chunks dirty. The reclaim thread (`dcache_reclaim_main` `:8974`) flushes full-overwrite chunks, and partial chunks only over the dirty cap ("sparse appends stay for close/fsync"). The unmount drain retries until its deadline or refuses to stop. So an ior-style process that never calls fsync again has its tail finished by reclaim (complete chunks only) or by the unmount drain.
- **No error is remembered.** `efs_file_sync_error` (`support.c:475`) only reports the writeback error list, which `dcache_retire_gone` and a stalled write-back fill. A BUSY at close records nothing, so a second close or fsync does not report the first failure; it just flushes again and may succeed.
- **Read back, same mount.** Reads are served from the dirty cache slots: the application sees all its bytes. Not measured here.
- **Read back, another mount.** It sees the old size and chunk map until a flush plus REPORT succeeds on the writing mount. Short or empty is possible and no error was returned to anyone. Not measured. If the writing client dies first the dirty bytes are lost (P10 in `docs/using/alpha-1.0-posix.md`: writes not yet closed or synced are lost if the client dies; here the close returned an error, which is the only notice).
- **PUT debris.** The fragments of PUTs that ran past the deadline were stored on members under a ticket the client then released; the next attempt uses a new ticket and object, so the old fragments are orphans for the collector (`put-lifecycle.md` section 5).
- **Read back after a failed close: none exists** (P1's answer, Nov 25). The harness stops the cluster after a failed phase and skips `hard_read`, so no mount ever read the file; whether its data was complete is unknown.

## 3. The degraded-acknowledgement rule

2+1 means any two of three fragments reconstruct a chunk. A PUT completes when 2 are acknowledged (`put_fragments_parallel_once` `:3640-3660`) and the third is then waited for up to 2 s and the attempt's budget. If the third is still missing, `put_fragments_parallel_run` (`:4160-4260`) tries, in order: resend on a fresh connection (hard failure), a re-probe (down mark), retry while the member answers BUSY (within D), placing the stripe on a fourth member, and last `degraded_record` (`:4101`): the stripe is acknowledged on two fragments, marked for rebuild (`dgobj_note`), and logged `degraded acknowledgement, fragment f for node N not acknowledged ... (why=...)`. Write availability with one member lost is the point (D40, D42).

`why=` comes from the missing slot's `failed` code (`degraded_why`, `:4081`): `no-spare` (-1), `none` (0), `hard` (1: connect, send or reply failure), `budget` (2: the attempt's budget or D ran out, or a terminal ticket refusal), `busy` (3). **`why=budget` here means "the deadline came before the member answered", not "the member failed".** With D at 8 s and a slow but healthy store, five stripes became degraded for a member that was only late. That creates rebuild debt (W154) and a window with two fragments, on a healthy cluster, caused by the clock alone. A flush that waits on progress removes this as a side effect; if D is still hit, the stripe should return BUSY and be retried rather than degraded. That second change is in `put_fragments_parallel_run`. K170 (`claude/k170-write-enomem`) is changing `src/client/write.c` and lands first; K106 is VERIFY and its sessions are closed.

## 4. Options

Existing bounds the options lean on (no new constant): the per-attempt 30 s (`EFS_IO_TIMEOUT_MS`), the K106 node waiter (1 s probe, 5 s declaration; a halted member is marked down about 6 s after the halt, `put-lifecycle.md` section 4), the 2 s third-reply wait.

### (a) Wait on acknowledgement progress (recommended)

- **Rule.** The data flush legs (first pass, window wait, held-unit re-flush) get no wall deadline of their own. Each job already has the per-attempt 30 s and the down-mark verdict. The flush fails only if for one attempt budget no PUT of the inode finished or acknowledged a fragment; the failure names the member it still waited for. The REPORT keeps its 8 s: it is a wire exchange with a leader, not a data wait.
- **Mechanism.** A per-flush progress stamp (an atomic: last time any fragment of this inode's jobs was acknowledged or a job finished), advanced in `put_recv_reply` success and at job completion. The deadline check in the flush legs (`efs_client_rpc_past_deadline` is read 46 times in `write.c` and 61 in `inode_rpc.c`) must not become a rolling clock everywhere: only the three flush legs and `put_pool_run`'s wait read the stamp; the REPORT and RPC code keep D. Smaller first step, correct by itself: in `report_dirty_ino_complete` set the 8 s D only around `report_dirty_ino_run`, and run the held-unit flush under the outer 30 s D that close already owns. That alone moves the failure from 8 s to 30 s; the progress rule removes the fixed number.
- **Application sees.** A slow store: close succeeds late (11 s, 20 s, as long as acknowledgements arrive). A halted member: its fragments stop; the K106 verdict marks it down in about 6 s, stripes go to two fragments with `why=hard` or are placed on a fourth member, close succeeds with a degraded mark. Two members dead: NO_QUORUM, close EIO as today, with the member named.
- **Hang forever?** No. Every wait ends on an event (an ack, a refusal, the down mark) or on the existing per-attempt 30 s with no ack. A member that accepts but never answers costs at most one attempt budget per stall, then is dropped from the stripe. The cost: a close under a genuinely slow store can take longer than 30 s in total; a close is blocking, and POSIX allows that.
- **New bound?** One: the stall window. Reuse the existing 30 s attempt budget as its value (not a raise: it is the bound each fragment wait has today), not a new constant.
- **Cost.** Moderate: the progress stamp plus the flush legs and `put_pool_run` wait; tests below. Touches `src/client/write.c` only, after K170 lands. K170 adds `efs_dcache_puts_done` in `dcache_flush_complete`; do not use it as this stamp: `flush_pipe_drain` calls that only after the whole batch of up to 32 jobs has returned from `put_pool_run`, so it can stand still for a whole batch while acknowledgements arrive. One mount-wide and per-flush stamp advanced in `put_recv_reply` serves this and section 7.

### (b) Close returns after handing the rest to the background, error only at fsync

- **Allowed by POSIX?** Yes in the letter: close may succeed with data still buffered; errors are reported "at least at fsync". But EFS's own claim is stronger: close is "durable+visible" for the last close (comment at `efs_fuse_flush_ino`, W2) and `alpha-1.0-posix.md` lists closed-file persistence across remount; the next `O_APPEND` open reads `i_size` from the published state (the W2 history: kick-only close left size unpublished and a following append wiped the prefix). So (b) breaks a stated behaviour.
- **Application sees.** Close always OK; a failure appears nowhere unless it fsyncs. Another mount reads stale data for the whole delay.
- **Dead member.** Retried in the background with no caller waiting: no hang, but no signal either; the unmount drain is then the only enforcer.
- **New bound?** Yes: a background owner of the retry and an error latch for the description (there is none for BUSY today).
- **Cost.** Highest; reopens W2. Not recommended.

### (c) Keep the deadline, return EAGAIN or EINTR

- **Application sees.** EAGAIN from close is not defined by POSIX for a regular file; EINTR from close leaves the descriptor state unspecified (Linux closes it; the retry gets EBADF). ior and most tools treat any close error as fatal, so this is the same failure with another number.
- **Dead member / hang.** Same as today; no new bound, nothing fixed. Not recommended.

## 5. The test that fails on devel without a slow disk

Existing hook: `EFS_FAULT_DEST_FILE` (`src/server/dest_fault.h`; `docs/how-it-works/settings.md` row; `EFS_FAULTS` build `tests/faults/efsd`; driver pattern `tests/test_b6_unavailable.py`, mode `slow`). A first line `slow:<ms> put` sleeps `<ms>` before serving each fragment PUT on that member and then serves it, so acknowledgements keep arriving, each late. A member that stops acknowledging altogether: `slow:120000 put` on one member (or SIGSTOP as `tests/test_k106_halt_fsync_live.py` does).

1. **Progress case (new `tests/test_k171_close_progress.py`).** 3 members, `slow:1500 put` on all three. One mount. Write enough chunks that the sum of PUT time exceeds 8 s while no single ack is later than 1.5 s (for example 64 chunks of 128 KiB through the 32-wide pipeline, on top of each other: about 2 x 1.5 s per wave, scaled by the pool width; pick the chunk count so the flush needs about 12 s on a fast local disk). To reach the held-unit leg, keep a second descriptor writing into the same unit's span while the first closes (`unit_chunk_state` writers != 0): the first close then goes through `report_dirty_ino_complete` stage `held-unit-flush`. **Not yet verified that this reaches that leg**; the first thing to do is run it once with `dcache` tracing and look for `report-sync-fail stage=held-unit-flush` on devel. Expected on devel: close returns EIO at about 8 s with `report-sync-fail stage=held-unit-flush` and `put_fragments ... why=budget`. Expected after the fix: close OK, every stripe three-fragment (no `why=budget`), file complete on a second mount. Mutant: put the 8 s back on the held-unit flush; the test must fail.
2. **Stall case.** Same shape, `slow:120000 put` on one member, SIGSTOP variant for the second driver. Expected after the fix: close OK within about 6 s + the per-chunk cost, stripes degraded with `why=hard` naming that member, not `why=budget`; a second mount reads the file exact; the member returns and W154 rebuilds. Two members stalled: close fails with the stall line naming a member, never hangs (bounded by the attempt budget).
3. **Unit test.** `report_dirty_ino_complete` has no seam for a clock; a source-slicing test like the existing ones can pin that `efs_dcache_flush_ino` inside the held-unit loop no longer runs under the REPORT's `deadline` (the line at `:2858`). Mutation: move the `set_deadline_ms(deadline)` back before the loop.

New rows in `tests/budgets.tsv` for each (rule: a new test gets a row).

## 6. The log line

Today at the default level: `dcache-flush-fail ino= stage= rc=`, `report-sync-fail ino= stage= total_ms= flush_ms=`, `flush-meta`, `put_fragments ... why=budget`. The `put ino= ci= rc=` line needs `EFS_PUT_TICKET_DBG`. None names the mount, the age of the last acknowledgement or the member waited for. One line, written when a data flush fails (and, at most once a second, when a flush has run longer than 8 s without failing), at the default level:

`close-flush-stall mount=<mountpoint> ino=N op=close|fsync stage=put|held-unit-flush|put-window elapsed_ms=T chunks_pending=K acked_ms_ago=A waiting=node<ID> addr=<ip:port> rc=-13`

- `mount`: the mountpoint the client was started with (the client logs one line per mount; ior mounts differ only by it).
- `acked_ms_ago`: age of the last acknowledgement for this inode; `-` if none. Distinguishes "slow, still moving" from "nothing arrived".
- `waiting`: the member of the oldest pending fragment (`put_fragments_parallel_once` knows `nodes[i]` for its pending slots).
- `why=budget` should read `why=deadline` with the elapsed time, so it is not mistaken for a member failure.

## Corrected K171 lines (each under 200 characters)

- **Cause:** Close runs the held-unit data flush under the REPORT's 8 s deadline (write.c:2858); fragment acks still arrive late on a slow store, so jobs get BUSY, stripes go degraded (why=budget), close EIO.
- **Owners:** `src/client/write.c` (`report_dirty_ino_complete`, `efs_dcache_flush_ino`, `put_pool_run`, `put_fragments_parallel_run`); `src/client/efs_fuse/write.c` (`efs_fuse_flush_ino`). Not put_ticket_owner.c.
- **Reproducer:** ior hard write, 16 tasks over 4 mounts, 6 loopback members, fstor007 (slow disk); test: `EFS_FAULT_DEST_FILE=slow:1500 put` with a second writer on the span (design 5, to be written).
- **Owed:** Confirm the held-unit leg on the failed run; read-back after a failed close (same and other mount); progress-based flush wait; stall log line; no degraded ack from the clock; tests 1 to 3.

## Not verified

No code ran. The reading of the held-unit leg as the cause rests on `stage=held-unit-flush` and `flush_ms=8017` in the K171 trace; the reason a unit was held is a reading. Read-back after the failed close is unknown. P1's attempt table for K171 has not been received.

## 7. K172: `write()` returns EAGAIN, EIO or a short count (design only)

Read: devel `6ede10a1e`, branch `claude/k170-write-enomem` at `b795e5930`, and by `grep` on P1's client logs under `~/efs-artifacts/p1-ior-20261124/fstor007-6ede10a1e/k171-{rdma,tcp}/`. Line numbers are devel's.

### Verdict

- The deadline is the **write's own 30 s**, not the 8 s. The writer drains other inodes inside it; when it runs out during a drain, the drain's error becomes the writer's, and that return path prints nothing.
- Option (a) does **not** apply as it stands. Admission needs its own progress rule: mount-wide progress, drains that do not inherit the writer's deadline, and a decision on ordering among waiters.
- **K170 lands first.**

### What the logs show

Six attempts have a failure, nine `write-admission-fail entry=write_buf stage=buffer` lines, none with `write-pressure-exhausted`:

| Lines | `now_ms - deadline_ms` | Beside the line | ior |
|---|---|---|---|
| 8 with `rc=-11` | 83 ms to 2,537 ms (the K172 row's lower figure, 0.35 s, is not the minimum) | 5 have `put ino= .. rc=-13` lines in the same millisecond or the one before, for the writer's inode or another one (the drain picks any inode); 3 do not | `write() failed Resource temporarily unavailable` or `partial write()` |
| 1 with `rc=-5` (`k171-tcp-a5`, mount 3; its 2 MiB `write()` was short: the first 1 MiB request succeeded, this second one failed) | 1 ms | the pressure REPORT of ino 5413 started with 506 ms left: `report-loop ms=506 rc=-13`, `report-resolve .. ms=0 -> EIO, outcome unknown`, `report-sync-fail stage=report rc=-1`, then ino 9509's write fails | `partial write()` |

A short count is a 2 MiB `write()` whose second 1 MiB request failed after the first succeeded (offsets match in `k171-tcp-a5`).

The six logs, under the directory above: `k171-rdma/k171-rdma-a{2,5}-n6-r1/efs-fuse-mnt3.log`, `k171-rdma/k171-rdma-a6-n6-r1/efs-fuse-mnt1.log`, `k171-tcp/k171-tcp-a{3,4}-n6-r1/efs-fuse-mnt2.log`, `k171-tcp/k171-tcp-a5-n6-r1/efs-fuse-mnt3.log`. The smallest overrun is `k171-rdma-a5`, 21:51:03.797. Method, per log (hashes not recorded here; the logs are P1's):

```bash
grep -B40 write-admission-fail LOG | grep -E 'write-admission-fail| put ino=.*rc=-13|report-'
```

```bash
grep -c write-pressure-exhausted LOG
```

### Which deadline, and where it is set

By reading (the logs carry no entry time; the caller `ll_write_buf_run` sets no deadline): `efs_fuse_write_buf` (`src/client/efs_fuse/write.c:673-684`; `efs_fuse_write` `:401-413` is the same) sets D = min(inherited, now + 30 s) for the whole request. Under it run: report admission (`efs_client_report_admit`, `write.c:1079`), buffer admission (`fuse_write_admit_run`, `efs_fuse/write.c:41`; its `wait_deadline` is D, `:95-98`), every drain the writer runs, and the store.

### Why `write-pressure-exhausted` is absent

Only `goto pressure_exhausted` prints it. The paths that return without it:

| Path in `efs_fuse/write.c` | Returns |
|---|---|
| entry check, `:48-49` | `-EAGAIN` |
| **drain result**, `:147-150`: `rc != EFS_OK` returns at once | BUSY becomes `-EAGAIN`, other errors `-EIO` (QUOTA `-ENOSPC`, NOMEM `-ENOMEM`) |
| fenced session, `:106`; pressure wait error, `:178` | `-EIO` |
| late acceptance, `fuse_write_admit` `:202-205`: room granted after D is given back | `-EAGAIN` |

**All 8 EAGAIN lines came through the drain result, by elimination.** The other `-EAGAIN` returns are the entry check and the late acceptance (the exhausted path prints). The entry check follows `efs_client_report_admit`, which refuses a passed D as `stage=report`; a late acceptance needs D to pass within a trim and a reserve of one of the loop's own deadline checks, which does not explain overruns of 83 ms and more (it assumes those two are quick; not measured). The path in detail: `fuse_pressure_flush` (`efs_fuse/append.c:146`) runs under D, a PUT that starts or ends past D returns BUSY, and `:148` hands that to the writer. It prints nothing at the default level: `dcache-flush-fail` belongs to `efs_dcache_flush_ino`, which the pressure pass does not call. BUSY gets there without a `put .. rc=-13` line too: a pool job refused after D (`put_pool_run`) and the between-chunks check of `dcache_flush_ino_pass` print none; that covers the 3 lines without one (`k171-rdma-a2` also has a PUT BUSY 260 ms after that writer's deadline). No `report-sync-fail` is in those logs, so it was not the REPORT.

Why the line comes up to 2.5 s after D: a drain already launched runs to completion, and not every wait inside it is capped by the writer's D. `put_pool_run` waits for its jobs, and `admit_batched` waits untimed for another thread's ticket batch (`put_ticket_owner.c:255`), which runs under that thread's deadline. In `k171-tcp-a4` a ticket batch returns in the millisecond the writer's PUTs report `rc=-13`. Which wait overran in each case is not measured.

### Is the pressure flush cut by the narrowed 8 s?

- **PUT leg: no.** `efs_dcache_flush_pressure_ino` runs one pass of at most 32 chunks under the writer's D, with no window wait and no held-unit flush.
- **REPORT leg: yes, but it is the smaller of 8 s and what is left of D** (`write.c:2855-2864`). The receipt resolution is capped by D too, so a REPORT started late has no time to learn its outcome and the writer gets EIO (the `rc=-5` line).
- **Exception, by reading:** a `resolved_stale` round runs `efs_dcache_flush_ino` even with `wait_held=0` when the REPORT answered AGAIN (`:2870-2887`). Not seen in these logs.
- `fuse_unit_begin` in the write path does reach the 8 s held-unit flush of section 1, but returns EBUSY after admission, not `stage=buffer`.

### Does option (a) apply?

Not as it stands. A close waits for its own inode's PUTs, a fixed set. An admission waits for capacity, which any thread's PUT or REPORT can free and any other waiter can take. Proposed rule:

1. **Give up only on a stall:** no PUT succeeded and no REPORT committed anywhere on the mount for one attempt budget (the existing 30 s as the stall window; no larger constant). Events, not a poll: the acknowledgement stamp of section 4 (not K170's `efs_dcache_puts_done` alone, which ticks only when a whole batch returns), REPORT commits and the pressure progress events.
2. **A drain does not inherit the writer's deadline.** It is cohort work, often on another file. Give it the budget the background pressure thread gives it (a fresh `fuse_pressure_flush` budget). Its BUSY means "chunks stay dirty, go on waiting", never the writer's error. This also ends the REPORT started with 506 ms left.
3. **Restart D after admission** (or apply the same rule to the store), and drop the late-acceptance refusal at `:202`. Without this, an admission that succeeds at 40 s fails in the store at once. The comment "Releasing old work never authorizes a late acceptance" states an intent that this replaces: the review should accept that explicitly.
4. **Order among waiters (open choice).** Mount-wide progress alone lets one writer lose every race and wait without end while others advance. Admission wakes every fitting waiter and the first to reserve wins. Recommended: grant in registration order (the waiter list already exists). Without it, (1) has no per-writer bound.
5. **Errno and line.** A stall on a blocking descriptor returns EIO, not EAGAIN (EAGAIN belongs to `O_NONBLOCK`). Every non-zero return of the admission prints one line: `write-admission-stall mount= ino= waited_ms= drained_ino= progress_ms_ago= waiting=node<ID> reason= rc=`.

Hang: with no member taking data, progress stops and the writer fails after one stall window. A halted single member is covered by the K106 verdict as in section 4. Not checked: whether a writer blocked this long answers a FUSE interrupt.

### What must land first

1. **K170** (`claude/k170-write-enomem`), also before K171's fix: same file. It changes the same loop, adds the waiter fields and `efs_dcache_puts_done`, makes `pressure_flush_locked` REPORT after a NOMEM cut (a second user of the short-deadline REPORT) and changes `flush_pipe_drain`'s error precedence. Its page keeps "a cohort cut by BUSY .. returns EAGAIN at once: unchanged", so it does not fix K172. At `b795e5930` it records a `make test` FAIL that was not yet read; that has to be settled before it merges.
2. Then K171's progress signal, shared with this rule.
3. Then rules 2 to 5. Rule 2 alone is not a fix: the loop would reach D and print `write-pressure-exhausted` instead.

### Test

Unit, in the harness of K170's `tests/test_k170_drain_scratch.py`: the drain stub advances the clock past D, returns BUSY and counts a successful PUT. devel and K170: `-EAGAIN` with no exhausted line. Fixed: the writer goes on and is admitted. Second mode, no PUT counted: EIO after one stall window, with the stall line. Mutants: drain inherits D; BUSY returned to the writer; stall clock never advanced. Live: section 5's `slow:<ms> put` with a client cache smaller than the load (not yet tried). Existing tests that name `fuse_write_admit_run` and must be rerun: `test_client_memory`, `test_pressure_admission`, `test_pressure_contention`, `test_pressure_notifications`, `test_pressure_signals`, `test_pressure_wait_budget`.

### K172 lines (each under 200 characters)

- **Cause:** The write's 30 s deadline (efs_fuse/write.c:676) expires in a pressure drain; the drain's BUSY or an unresolved REPORT returns to write() as EAGAIN or EIO (:147), with no exhausted line.
- **Owners:** `src/client/efs_fuse/write.c` (`fuse_write_admit_run`, `fuse_write_admit`), `efs_fuse/append.c` (`fuse_pressure_flush`), `src/client/write.c` (`report_dirty_ino_complete`).
- **Reproducer:** ior easy write, 16 tasks, 4 mounts, 6 members, fstor007, devel `6ede10a1e`, tracing on: 6 failing attempts, 8 EAGAIN and 1 EIO admission lines. Unit test: section 7 (to write).
- **Owed:** Land K170; trace-off, old-build and node9900 controls; waiter ordering decision; progress rule, stall line, test.
