# K171: the close flush deadline

Date: Nov 25 2026, revised Nov 26 after the design review of `5f1ba80c5` (PROCEED WITH CHANGES). Base: devel `6ede10a1e`; line numbers are of that commit. Section 7 covers K172, the same class of failure in `write()`; section 8 is step 1 as built; section 9 is the reopened K106 (design only); section 10 reads P1's RDMA runs of Nov 26; sections 11 and 12 are the criterion and results of the step 1 window on fstor007 (Nov 27); section 13 is the step 2 and K172 design under D64; section 14 revises it after review (design only); sections 15 to 17 are change 1's first two commits as built; section 18 is devel merged into that branch; section 19 is the review of that head; section 20 is commit 3 as built; section 21 is devel `b3efcf2b8` merged into it; section 22 is the runs after the COMMIT wait was changed back.

## Verdict

- **Step 1 on fstor007, Nov 27 (section 12): PASS** by section 11's wording; five closes failed in the attempt K172 broke, four of them at the append-stripe lock, and step 1 is not excluded as a contributor. Their content was not checked.
- **Cause.** The 8,000 ms is not the close's own budget. `efs_append_flush_report` gives close 30 s (`src/client/efs_fuse/append.c:128`), but `report_dirty_ino_complete` narrows the thread deadline to now + 8 s for the REPORT (`src/client/write.c:2858`, `:2864`) and then runs the held-unit data flush (`efs_dcache_flush_ino`, `:2887`) inside that narrowed deadline. The comment at `:2545` says "The data flush is not capped"; for this leg it is. A flush of an inode whose PUTs wait on a slow store therefore ends at 8 s with BUSY, and close turns BUSY into EIO.
- **A fixed deadline cannot tell "slow" from "stuck".** On a healthy cluster with acknowledgements still arriving, the deadline expires, jobs that start after it get BUSY without a PUT, in-flight stripes whose third fragment is still owed are recorded degraded (`why=budget`), and close fails.
- **Recommendation: option (a), in two steps.** Step 1 (built, section 8): the held-unit data leg runs under the caller's deadline and each new REPORT gets its own 8 s. Step 2 (design only; the user ruled "wait on progress", D64, Nov 27): data flushes wait on progress instead of a total deadline. It removes close's 30 s total, which `4121128f0` (Oct 8) set on purpose. Never (b), never (c).
- **What step 1 does not buy.** The first data leg and the held-unit leg must still fit close's 30 s. The observed first leg was 11.6 s (section 1), so the ior shape on fstor007 may still fail at 30 s; no host run says either way.
- **The one-mount stress stalls a metadata group on devel too (section 20): FAIL, a server defect that this branch does not fix** (two transactions under one node-issued id; [K196](../k/K196.md), blocking, owned by another session).
- **Change 1, commit 3, with devel `b3efcf2b8` merged and the COMMIT wait as on devel (sections 20 to 22): PASS on `xorinox`** (unit parts, mutants, sanitizer entries, mount tests over loopback TCP); NOTRUN on the gate, gcc 11, across hosts and RDMA. K171/K172 stay open until commit 5.
- **Commit 3 did not land: a K122 run on fstor007 ran 15 minutes instead of 45 s (section 23).** A background REPORT without an answer kept the file from its writers, and the test's own wait stopped finishing. Both fixed; PASS on `xorinox`; NOTRUN on the gate, gcc 11, fstor007, across hosts and RDMA. In the order that triggered it the first `close()` still fails with `EIO`.
- **Commit 4 and K191's client half (sections 26 to 28, Nov 28): PASS on `xorinox`** (build, unit parts, mutants, sanitizer entries, mount tests over loopback TCP, [runs](#runs-of-sections-27-and-28-xorinox-gcc-1431-python-31215-16-cpus-three-members-on-one-host-tcp-on-loopback-buffered)); NOTRUN on the gate, gcc 11, across hosts, RDMA, and with the K191 server branch. At that head the K172 item was not built (built since, [section 32](#32-commit-4-write-errno-at-the-unit-gate-on-a-full-store-k172-nov-28)) and three questions were open (ruled Nov 28, [section 35](#35-commit-4-the-rulings-of-nov-28-and-the-receipt-lookup)).
- **Devel `93be1366f` (wave 152, K170) merged (section 29, Nov 28): PASS on `xorinox` at `d0e25a021`** (build, unit parts, mutants, sanitizer entries, mount tests over loopback TCP); NOTRUN on the gate, gcc 11, across hosts and RDMA. The merged head failed one ASan unit test, a K191 ordering defect of this branch, fixed there. Not merged into devel.
- **Commit 4, the clock of the member connection and view waits (section 30, Nov 28): PASS on `xorinox` at `29bafeaaf`**, same parts and the same NOTRUN list; two earlier heads of the change failed (a build error, then a test harness). Two rows are not built: session start (by reading not reachable in a mount; proposed to drop) and the shared identity predicate.
- **Identity sleepers in arrival order, one-mount stress (section 20): FAIL by the criterion stated before the run** on one of four figures (most calls over 2 s in a run, 15 against the previous head's 8), measured before the merge; accepted by the coordinator for commit 3, the cause owed to commit 4.
- **Devel `fea6134da` (wave 154, K176) merged and K172's `write()` errno at the unit gate (sections 31 and 32, Nov 28): PASS at `d915c8b32`** on `xorinox` (unit, mounted over loopback TCP) and on `fcstor005` with gcc 11 (unit parts, mutants, loaded rounds, no TCP). The admission mapping is not built. NOTRUN: `make test-all`, a cluster across hosts, RDMA, any mount on gcc 11.
- **Commit 4's last head, with devel `510e9a496` merged (sections 33 to 36, Nov 28 and 29): PASS for what ran, product code of `b35c5b6c7`, on `xorinox` (units, mutants, TSan, ASan, 47 mounted steps over loopback TCP, the window probe) and on `fcstor005` with gcc 11 (units, mutants, loaded rounds, no TCP). One test was fixed after those runs and its parts rerun at `28b6e6723`. NOTRUN: `make test-all`, `node9900`, `fstor007`, RDMA, a cluster across hosts, any mount on gcc 11, a mount with a halted member.**
- **The review of commit 4 (section 37, Nov 29), `db5750838`: the blocking finding (a halted leader keeps an owed abandon unanswered) is not confirmed on TCP, RDMA live NOTRUN; an `O_APPEND` `write()` that returned about 9 s past its 30 s is fixed. PASS on `xorinox` for the runs listed; the worker's sleep backoff is unchanged, a question open. NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts.**
- **The whole-file gate for K201's cut (section 38, Nov 29): PASS on macOS and `xorinox` (units, mutants, TSan, ASan/UBSan, mounted runs that never raise it). Nothing on this branch calls it. NOTRUN: gcc 11, `make test-all`, a mount in which it goes up.**
- **The owed abandon's pace and the halted leader over RDMA ([section 39](#39-s3-the-owed-abandons-pace-and-the-halted-leader-over-rdma-nov-29)), `a9bd9dfb1`: the worker's sleep backoff is replaced by a paced wait that events end, PASS on `xorinox` for the runs listed. Over RDMA on `fcstor005` an owed abandon was answered 15.0 s after the quorum returned, and `open()` and `mkdir()` begun then succeeded only after 30.1 s, with the change and without it: the test's 20 s bound FAILS there. NOTRUN: `make test`, `make test-all`, a cluster across hosts.**
- **The idle writer's REPORT ([section 40](#40-the-idle-writer-a-files-report-is-asked-for-when-its-last-upload-ends-nov-29)), `d623f15cb`: PENDING-VERIFY, the trigger provisional. On `xorinox` mutants, TSan and ASan/UBSan entries and 19 mounted tests PASS; 260 of 264 parallel test commands PASS, the other 4 alone (cap or load). The new mounted test FAILs about 1 run in 10 in its setup: devel's reclaim threads can lose a whole chunk's upload. Small files send about 24 % more REPORTs when uploads are quick, no more Raft entries; a measured condition that is not in this head cuts that to about 5 % (its counts overlap the old range). NOTRUN: gcc 11, `make test-all`, RDMA, a cluster across hosts.**
- **Sections 41 and 42 (Nov 29), `bdd897d43`:** of the review's five should-fix points, 1 (a flush thread erased or wrapped the count of waiting chunks, which made section 40's mounted test fail about 1 run in 10), 2 and 5 are fixed; 3 (a failed background REPORT) and 4 are stated limits. **PASS on `xorinox`** for the runs of section 42 (units, mounted over loopback TCP, idle test 30 of 30; TSan, ASan/UBSan and the capture on `0d2191025`; mutants on `67e12b506`). NOTRUN: gcc 11, `make test-all`, `node9900`, `fstor007`, RDMA, a cluster across hosts; the missed-REPORT-slot ask mounted at 64 slots. Not merged into devel.
- **K208, `fsync()` beside another mount's shrinks ([section 43](#43-k208-fsync-beside-another-mounts-shrinks-nov-29)), `1c9c186ce` on `xorinox`: FAIL (not green).** On that head alone, the new test and the facts burst cell pass; 6 of 18 runs 6 at a time exceed the latency bound without an errno. A committed publication that a shard goes on refusing for as long as watched (about 2 minutes) was hit once on devel `3c8386d72` too (a build with logging hooks; no hit on an unhooked devel build): server code, open. **Rerun on devel `442c86344` (Nov 30, [results](#rerun-on-devel-442c86344-results-and-recommendation)), merged tree `328b3aee6`: PASS against the rerun's criterion, merge recommended. The test still FAILs 10 of 18 runs 6 at a time (no errno), so it stays out of the gate.** The change is merged (wave 169).
- **Piece C, step 1 ([section 45](#45-piece-c-step-1-the-waits-only-the-calls-30-s-ended-nov-30)), source of `517085596`: PASS on `xorinox` for units (two stale test stubs fixed and rerun), TSan, ASan/UBSan entries, 48 selected test commands and the mounted slow-member run. The calls keep their 30 s, so K171/K172 stay open. Change 2 (quota end), built after those runs (`daf5ece7c`): units 985 of 985, four mounted full-store tests and the `PUT` harness under ASan/UBSan PASS; no mounted case reaches the new end. NOTRUN: new mounted cases, `make test-all`, gcc 11, RDMA, across hosts.**
- **Commit 5, pieces B and A, with the review fixes and the second drain of a failed file ([results](#results-of-the-second-drain-aedf50cf9)), `aedf50cf9` on devel `d6f4aee8e`: PASS on `xorinox` for units, TSan, ASan/UBSan, mounted and lost-write runs; one lost reply no longer costs a waiting `write()` 30 s and `EIO`. The full-store test time: no stable difference from devel, devel itself 104 s once against the 100 s row. NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts.**
- **Commit 5, pieces B and A before that review ([section 44](#pieces-b-and-a-on-devel-003062e13-the-final-head)), `0e1473122` on devel `003062e13`, and again at `b62dc2229` with devel `21bcc61cf` ([wave 170](#with-devel-21bcc61cf-wave-170-tooling-merged)): PASS on `xorinox` for every row of its criterion (units, mutants, TSan, ASan/UBSan, mounted over loopback TCP). The 30 s cap of a call is not lifted (piece C, not built). NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts.**
- **Piece C, step 3 ([section 48](#48-piece-c-step-3-as-built-dec-1)), `e79404e9d` on `xorinox`: PASS for what ran: with every `PUT` answered after 8 or 20 s, `write()`, `fsync()` and `close()` that need more than 30 s succeed (devel fails them at 30 s). On a silent cluster a `close()` that waits behind another thread's drain now takes 56.5 s (devel 30 s), open for a ruling. NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts. One unit test fails on this host on devel too (`test_txn_stack_frames.py`).**
- **Piece C, step 3 after the rulings and the review ([section 49](#49-piece-c-step-3-after-the-rulings-and-the-review-dec-1)), `b43c11b26` on `xorinox`: PASS for what ran. On a silent cluster `write()`, `fsync()` and `close()`, also behind other work, fail after about 30 s; a killed `write()` blocked on the set-ID attribute read ends after 4 s (devel 28 s). Not built: a killed process still waits in its exit's `close()`. Longer than devel: a non-root `write()` whose mode change gets no answer (by reading), and an `O_APPEND` `write()` that keeps publishing. NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts.**
- **Step 3 after wave 204 and the Dec 1 rulings ([section 50](#50-step-3-slow-report-cases-chmod-resends-first-uploads-a-killed-process-dec-1)), `cc2ed0598` on `xorinox` and `intel2`: PASS for what ran, with three exceptions: a killed process's record locks are not released before its early reply (NOT MET, [K226](../k/K226.md)); after a silence longer than 30 s the bytes it had written do not reach the store by themselves (FAIL, devel too); and the head then leaves 11 of 40 files in that state against devel's 2. NOTRUN: `make test-all` on the final head, gate hosts, gcc 11, RDMA, across hosts, a root mount.**
- **Step 3 on waves 213 and 214 ([section 51](#51-step-3-on-wave-213-the-early-reply-releases-record-locks-the-replay-trace-dec-1)), `d818f305d` on `xorinox` and `intel2`: PASS for what ran: record locks are released before a killed process's early reply (K226 first piece); `make test-all` on `intel2` 999 commands, 0 FAIL, 11 NOTRUN. Still open from section 50: after a silence longer than 30 s its bytes wait for a later call (FAIL, devel too), 11 of 40 files against devel's 2. NOTRUN: gate hosts, gcc 11, RDMA, across hosts, a root mount.**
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
| BUSY to EIO | `efs_dcache_flush_ino` logs `dcache-flush-fail stage=put rc=-13` (`:7815`); `report_dirty_ino_complete` logs `report-sync-fail stage=held-unit-flush total_ms=8039` (`:2901`); `efs_fuse_flush_ino` logs `flush-meta` and returns EIO | close: `efs_fuse/write.c:757`. fsync: `efs_fuse/write.c:707-713` (the second pair of returns at `:724-732` is dead code after `rc = EFS_OK` at `:715`; a small cleanup, not done here) |

In the observed trace `total_ms=8039` with `flush_ms=8017` means the first REPORT pass took about 20 ms, found a held unit, and the second flush spent the rest of the 8 s. The earlier `fsync-split` of 11,647 ms on that mount (the first flush leg, under the 30 s D) shows the store needs more than 8 s for the inode's dirty set; the second leg is the one that has only 8 s.

Why a unit was held on a close is not shown by the logs: the code holds a unit when a chunk of it is dirty, stalled, mid-PUT or has a writer (`unit_chunk_state`, `report_units_shape`). In ior hard write several tasks of one mount write one shared file, so a close by one task finds chunks of its neighbours in motion. This is a reading, not a measurement.

### Other callers of the same 8 s (as on devel)

All run `report_dirty_ino_complete`; the 8,000 at `:2559` and `:2576` is the REPORT send loop's own wall (`hit_budget`), the same 8 s again.

| Caller | Entry | Result when the 8 s expires |
|---|---|---|
| close, last or not (FLUSH) | `efs_fuse_flush_ino` | `-EIO` (`-ENOSPC` for QUOTA) |
| fsync, fdatasync | `efs_fuse_fsync_ino` `write.c:688`, same `efs_append_flush_report` | `-EIO`; the data commit (`efs_client_data_commit`) is skipped |
| `O_SYNC`/`O_DSYNC` write | `write.c:391-393` calls the fsync path | the write returns the fsync error |
| close of an append file | same `efs_append_flush_report` (the append stripe covers the report) | same as close |
| write needing a unit join (`fuse_unit_begin` `:218`) | up to 8 rounds of flush and REPORT | `fuse_stat_errno`: BUSY becomes `-EBUSY` at the write |
| pressure flush (`fuse_pressure_flush`, `efs_client_report_pressure_ino` `:2924`) | `sync=1, wait_held=0`: 8 s on the REPORT only; held units are left dirty | a writer running it sees the result: `write()` EAGAIN or EIO (section 7); the background pressure thread has no application to tell |
| fallocate, truncate, size-extend paths | `efs_append_flush_report` | `efs_rc_to_errno`: BUSY becomes `EBUSY` |
| unmount drain | `efs_control_drain`, `release.c:56`: loops `efs_dcache_drain_pending` and `efs_client_report_dirty(1)` until its own deadline | `stop-refused ... mount retained`; nothing dropped. Only `force` discards (`explicit-stop-force-discard`) |
| unmount, last REPORT | `efs_client_stop_meta_flush`, `write.c:3078`: `sync=1`, from `efs_client_shutdown` (`node_cache.c:1193`) | no deadline of its own, so one 8 s; the result is ignored, the records stay dirty |
| chmod, chown, utimens, size | `setattr_rpc_dual_apply`, `ops.c:1560` (mtime, atime, size only) | result ignored, the SETATTR goes on |
| truncate | `efs_client_truncate`, `ops.c:1686`, under `efs_fuse_truncate_ino`'s 8 s (`namespace.c`) | the error is returned |
| append burst | `append_publish_burst`, `append.c:608` | the error goes to the `O_APPEND` write that triggered it |
| utimens pre-flush | `efs_utimens_flush_dirty`, `append.c:285` | the error is returned to the caller |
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

2+1 means any two of three fragments reconstruct a chunk. A PUT attempt stops collecting at 2 acknowledgements (`put_fragments_parallel_once`) and then drains the third reply for **at most 2 s**, less if the deadline is nearer (`:3834`). A slot still pending after the drain loses its connection and is marked `failed=2` if the deadline has passed, else `failed=1` (`:3902-3914`). `put_fragments_parallel_run` then, in order: resends once on a fresh connection (`failed=1`; with its own drain), re-probes once (down mark), retries while the member answers BUSY, hands the stripe back to be placed on a fourth member, and last `degraded_record` (`:4101`): acknowledged on two fragments, marked for rebuild (`dgobj_note`), logged `degraded acknowledgement ... (why=...)`. Write availability with one member lost is the point (D40, D42).

`why=` is the missing slot's code (`degraded_why`, `:4081`): `no-spare` (-1), `none` (0), `hard` (1), `budget` (2: the deadline came before the answer, or a terminal ticket refusal), `busy` (3). **A healthy member that is more than a couple of seconds late is degraded today whatever the flush deadline is** (by reading: `why=no-spare` or placement elsewhere after the resend; `why=budget` once the deadline is past). The five `why=budget` stripes of the K171 trace were cut by the 8 s. Neither step promises three-fragment stripes under a slow member; changing the drain rule is a separate decision.

## 4. Options

### (a) Wait on progress (recommended; step 2, ruled by D64 on Nov 27)

**Replaced in part by [section 13](#13-step-2-with-k172-k176-and-k106s-rest-wait-on-progress-d64-design-only).**

**Rule.** A close or fsync has no total wall deadline for its data. It ends when its cohort is durable and published, or when an existing event or bound below says it cannot be.

**Cohort.** Only the chunks snapshotted when the close or fsync starts count. Later writes, by this or a neighbouring descriptor, belong to a later flush; without this, neighbours writing the same unit keep progress alive and the close flushes their future writes for ever. The 16-round cap (`:2873`) stays, and `unit_wait_idle` (`:8139`) is bounded to the writers that were in the span at the snapshot.

**Progress is existing events, no new stamp:** a job's completion (`put_pool_run`'s `bp.cv`), a PUT window closing (`put_win_cv`, `put_window.c:60-78`), K170's `efs_dcache_puts_done`, and each PUT attempt's own 30 s from its start (`EFS_IO_TIMEOUT_MS`). No per-flush atomic stamp and no rolling deadline: the workers copy a fixed deadline at enqueue (`put_pool_run`, `:9356`), which a stamp cannot reach. A job therefore gets its deadline when it is enqueued, and the flush itself holds none. `efs_dcache_puts_done` advances in `dcache_flush_complete`, after the whole batch of up to 32 jobs, so it is a coarser signal than a job's completion.

**Every loop whose only exit in time is the deadline, and what ends it instead:**

| Loop or wait | Today's other exit | Replacement |
|---|---|---|
| PUT attempts, `put_fragments_parallel_run` (`:4168`), with 50 ms BUSY and quota pauses (`:4219`, `:4233-4236`, `:4254`) | 128 attempts; 4 hard failures | each attempt's 30 s and the 128 count. A member that always answers BUSY or QUOTA gets 128 attempts (about 6.4 s of pauses, much more if replies are slow). The pause is a timer: no event says the member has room again. If 128 is judged too long, that needs a ruling, not a new constant |
| `put_win_wait(ino, 8000)` (`:7824`) | its own 8 s | wait on `put_win_cv` until the cohort's windows close; each owner's jobs are bounded by their own attempts. The 8 s argument goes |
| `unit_wait_idle` (`:8139`) | none | the cohort's writers leave through `g_unit_cv`; each writer is bounded by its own request deadline (30 s, `efs_fuse_write_buf`) |
| held-unit rounds (`:2873`) | 16 | the 16, with each round limited to the cohort |
| put admission (`put_ticket_owner.c:305-334`) | 50 tries of 20 ms | the 50 count (stream or ledger full); `admit_batched`'s untimed wait ends with the sender's ticket RPC, which has its own reply bound |

**Timer polls on this path** (each should wait on an event where one exists): 20 ms put admission; 50 ms `report_retry_pause` (`:2056` and its callers); 50 ms re-check in `put_win_wait`; 50 ms shard-full wait in `put_pool_run` (near `:9361`); 20 ms `unit_wait_idle`; `usleep(10000)` between unmount drain passes (`release.c:98`); `usleep(200000)` between passes of the unmount loop in `efs_fuse/main.c`.

**Application sees.** A slow store: close succeeds late. Two members dead: NO_QUORUM, close EIO as today. One halted member: section 3's drain, one resend, whose dial of a stopped process waits the 5 s dial bound and sets the per-operation silent mark (`efs_client_op_silent`), then placement elsewhere or a degraded stripe. **K106's "about 6 s" is not established for this path:** its node-waiter verdict covers the ticket exchange with a halted lane leader, not a fragment reply (`put-lifecycle.md` section 4), and `put_attempt_futile` ends an attempt early only when two replies already received are not acknowledgements, not for one silent member beside two acknowledgements. With two silent members the attempt runs to its 30 s.

**Hang for ever?** Not if every row above holds: each wait ends on an event or on an attempt or count bound that exists. The total is then the sum of those bounds and no longer 30 s; the worst case is large (128 attempts of up to 30 s for one stripe). That is the ruling asked for.

**Cost.** `src/client/write.c`, `put_window.c`, `efs_fuse/append.c` (who sets the 30 s), after K170 lands.

### (b) Close returns after handing the rest to the background, error only at fsync

- **Allowed by POSIX?** Yes in the letter: close may succeed with data still buffered; errors are reported "at least at fsync". But EFS's own claim is stronger: the last close is "durable+visible" (comment at `efs_fuse_flush_ino`, W2) and `alpha-1.0-posix.md` lists closed-file persistence across remount; the next `O_APPEND` open reads `i_size` from the published state (the W2 history: kick-only close left size unpublished and a following append wiped the prefix). So (b) breaks a stated behaviour.
- **Application sees.** Close always OK; a failure appears nowhere unless it fsyncs. Another mount reads stale data for the whole delay.
- **Dead member.** Retried in the background with no caller waiting: no hang, but no signal either; the unmount drain is then the only enforcer.
- **New bound?** Yes: a background owner of the retry and an error latch for the description (there is none for BUSY today).
- **Cost.** Highest; reopens W2. Not recommended.

### (c) Keep the deadline, return EAGAIN or EINTR

- **Application sees.** EAGAIN from close is not defined by POSIX for a regular file; EINTR from close leaves the descriptor state unspecified (Linux closes it; the retry gets EBADF). ior and most tools treat any close error as fatal, so this is the same failure with another number.
- **Dead member / hang.** Same as today; no new bound, nothing fixed. Not recommended.

## 5. Tests

Existing hook: `EFS_FAULT_DEST_FILE` (`settings.md:170`; served from `put_upload.c:117`). `slow:<ms> put` sleeps **before** serving each fragment PUT, so PUTs on one connection serialize.

1. **Reproducer, `tests/test_k171_close_slow_put.py`** (live, Linux with FUSE). 3 members, all `slow:10000 put`. Descriptor A writes 96 KiB across two chunks (partial, so reclaim leaves them to close; a write inside one chunk registers no unit); A is closed; once node 1 logs a PUT at the slow hook, descriptor B rewrites the same range, so close's REPORT holds the unit. One 180 s bound covers the run. From source, the two chunks' PUTs run side by side (a pool worker and a pooled connection per job, a server thread per connection), so each flush is one 10 s delay: past the 8 s, and two fit 30 s. Run with `devel` on the old build: EIO and `report-sync-fail stage=held-unit-flush rc=-13`. Run without an argument on the fix: close OK, `CLOSE-PROF report_ms` at least 0.8 delay (else the leg was not reached: a setup failure), and a second mount reads B's bytes. **Not run yet**; whether B's write returns while A's PUT is in flight is what the first run decides.
2. **Guard, not a reproducer** (`... guard`): node 3 `slow:120000 put`. Two acknowledgements and the 2 s drain: close should succeed degraded on devel too.
3. **Unit, `tests/test_k171_held_unit_deadline.py`** (`make test`, runs on the Mac): section 8.

Step 2 will need its own: a close whose total passes 30 s while jobs keep completing, a neighbour that writes the same unit without end (the cohort rule), and two silent members (it must end).

## 6. The log line

Today at the default level: `dcache-flush-fail ino= stage= rc=`, `report-sync-fail ino= stage= total_ms= flush_ms=`, `flush-meta`, `put_fragments ... why=budget`. The `put ino= ci= rc=` line needs `EFS_PUT_TICKET_DBG`. None names the mount, how long since the last completion or the member waited for. One line, **only when a flush fails, or when one that took longer than 8 s completes** (no timer):

`close-flush mount=<mountpoint> ino=N op=close|fsync stage=put|held-unit-flush|put-window elapsed_ms=T chunks_left=K last_done_ms_ago=A waited_node=<ID> addr=<ip:port> rc=`

- `mount`: the mountpoint the client was started with.
- `last_done_ms_ago`: age of the last job completion for this flush; `-` if none.
- `waited_node`: the member of the last fragment still unanswered when an attempt ended.
- `why=budget` should read `why=deadline`, so it is not taken for a member failure.

Part of step 2; not built.

## Corrected K171 lines (each under 200 characters)

- **Cause:** Close flushed a held unit under the REPORT's 8 s (write.c:2858): EIO on a slow store. Step 1: close/fsync `unit_wait_idle` can now wait on neighbours up to the caller's 30 s (was 8 s).
- **Owners:** `src/client/write.c` (`report_dirty_ino_complete`; step 2: `efs_dcache_flush_ino`, `put_pool_run`, `put_fragments_parallel_run`); `src/client/efs_fuse/write.c`. Not put_ticket_owner.c.
- **Reproducer:** `tests/test_k171_close_slow_put.py` (live, not yet run); ior hard write, 16 tasks over 4 mounts, 6 members on fstor007.
- **Owed:** Host run of the live test on devel and the step 1 head; ruling on step 2 (close's 30 s total); progress rule, log line; register the live test and its budget.

## Not verified

No cluster ran. Why a unit was held in the failed ior run is a reading. No read-back of a failed close exists (section 2). P1's attempt table for K171 has not been received.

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
- No held-unit flush runs on this path: `wait_held=0`, and a `resolved_stale` round carries STALE, not AGAIN, so it re-sends without flushing. (The first version of this page said otherwise; that was wrong.) Step 1 changes nothing here.
- `fuse_unit_begin` in the write path does reach the 8 s held-unit flush of section 1, but returns EBUSY after admission, not `stage=buffer`.

### Same class as K171, and who owns the fix

The writer's own inline drain ran past its deadline and its BUSY became `write()`'s EAGAIN: a deadline set for one operation ending work that was still moving, as in K171. The pressure REPORT likewise takes the smaller of 8 s and what is left (`append.c:147-172`, `write.c:2924`). The fix sits in code K170 edits (the admit loop in `efs_fuse/write.c`, `pressure_flush_locked` and `fuse_pressure_flush` in `append.c`). **Recommended owner: a K172 session started after K170 is merged and step 2 is ruled on**; not the K171 branch, and not K170, whose page keeps the BUSY answer unchanged on purpose.

### Does option (a) apply?

**Rules and test replaced by [section 13](#13-step-2-with-k172-k176-and-k106s-rest-wait-on-progress-d64-design-only), except rule 4.**

Not as it stands. A close waits for its own inode's PUTs, a fixed set. An admission waits for capacity, which any thread's PUT or REPORT can free and any other waiter can take. Proposed rule:

1. **Give up only on a stall:** no job completed and no REPORT committed anywhere on the mount for one attempt budget (the existing 30 s as the stall window; no larger constant). The events are those of section 4 plus the pressure progress events; no new stamp.
2. **A drain does not inherit the writer's deadline.** It is cohort work, often on another file. Give it the budget the background pressure thread gives it (a fresh `fuse_pressure_flush` budget). Its BUSY means "chunks stay dirty, go on waiting", never the writer's error. This also ends the REPORT started with 506 ms left.
3. **Restart D after admission** (or apply the same rule to the store), and drop the late-acceptance refusal at `:202`. Without this, an admission that succeeds at 40 s fails in the store at once. The comment "Releasing old work never authorizes a late acceptance" states an intent that this replaces: the review should accept that explicitly.
4. **Order among waiters (open choice).** Mount-wide progress alone lets one writer lose every race and wait without end while others advance. Admission wakes every fitting waiter and the first to reserve wins. Recommended: grant in registration order (the waiter list already exists). Without it, (1) has no per-writer bound.
5. **Errno and line.** A stall on a blocking descriptor returns EIO, not EAGAIN (EAGAIN belongs to `O_NONBLOCK`). Every non-zero return of the admission prints one line, on the return only: `write-admission-stall mount= ino= waited_ms= drained_ino= progress_ms_ago= waiting=node<ID> reason= rc=`.

Hang: with no member taking data, progress stops and the writer fails after one stall window. A halted single member costs what section 4 says, which is not K106's 6 s. Not checked: whether a writer blocked this long answers a FUSE interrupt.

### What must land first

1. **K170** (`claude/k170-write-enomem`), also before K171's fix: same file. It changes the same loop, adds the waiter fields and `efs_dcache_puts_done`, makes `pressure_flush_locked` REPORT after a NOMEM cut (a second user of the short-deadline REPORT) and changes `flush_pipe_drain`'s error precedence. Its page keeps "a cohort cut by BUSY .. returns EAGAIN at once: unchanged", so it does not fix K172. At `b795e5930` it records a `make test` FAIL that was not yet read; that has to be settled before it merges.
2. Then K171 step 2, whose events this rule shares.
3. Then rules 2 to 5. Rule 2 alone is not a fix: the loop would reach D and print `write-pressure-exhausted` instead.

### Test

Unit, in the harness of K170's `tests/test_k170_drain_scratch.py`: the drain stub advances the clock past D, returns BUSY and counts a successful PUT. devel and K170: `-EAGAIN` with no exhausted line. Fixed: the writer goes on and is admitted. Second mode, no PUT counted: EIO after one stall window, with the stall line. Mutants: drain inherits D; BUSY returned to the writer; stall clock never advanced. Live: section 5's `slow:<ms> put` with a client cache smaller than the load (not yet tried). Existing tests that name `fuse_write_admit_run` and must be rerun: `test_client_memory`, `test_pressure_admission`, `test_pressure_contention`, `test_pressure_notifications`, `test_pressure_signals`, `test_pressure_wait_budget`.

### K172 lines (each under 200 characters)

- **Cause:** The write's 30 s deadline (efs_fuse/write.c:676) expires in a pressure drain; the drain's BUSY or an unresolved REPORT returns to write() as EAGAIN or EIO (:147), with no exhausted line.
- **Owners:** `src/client/efs_fuse/write.c` (`fuse_write_admit_run`, `fuse_write_admit`), `efs_fuse/append.c` (`fuse_pressure_flush`), `src/client/write.c` (`report_dirty_ino_complete`).
- **Reproducer:** ior easy write, 16 tasks, 4 mounts, 6 members, fstor007, devel `6ede10a1e`, tracing on: 6 failing attempts, 8 EAGAIN and 1 EIO admission lines. Unit test: section 7 (to write).
- **Owed:** Land K170; node9900 control (trace-off ran Nov 26: section 10); waiter ordering decision; progress rule, stall line, test.

## 8. Step 1 as built

Change: `report_dirty_ino_complete` only (`src/client/write.c`). In the held-unit loop:

- A held round (the last REPORT applied and left a unit back) runs `unit_wait_idle` and the flush under the **caller's** deadline.
- The REPORT after that flush is a new publication: new 8 s, new resolve allowance, both clipped to the caller's deadline. This replaces the old behaviour in which it inherited the first `completion_deadline`, already past after a long flush.
- K38/K45 is unchanged: a `resolved_stale` round, the recovery of the same publication, runs under the existing `completion_deadline` and renews nothing. A new allowance is only ever minted after a REPORT that returned OK with units held, never after a PARTIAL.
- A caller with no deadline keeps one 8 s for the whole call, as before: nothing else would end `unit_wait_idle`. At least `efs_client_stop_meta_flush` and the unmount loop in `efs_fuse/main.c` (both leave the data dirty on failure); whether the chmod and utimens paths always set one was not checked.
- Every caller whose held leg changes (all pass `wait_held=1`; the leg ran under min(caller, now + 8 s) and now runs under the caller's deadline):

| Caller | Held leg now ends at |
|---|---|
| close, fsync, `O_SYNC` write, fallocate and size extend, utimens pre-flush (`efs_append_flush_report`) | min(inherited, now + 30 s) |
| `fuse_unit_begin` and the append burst, inside a write (`efs_fuse_write`, `efs_fuse_write_buf`) | the write's 30 s |
| unmount drain (`efs_control_drain`, `efs_client_report_dirty(1)`: the leg is the whole-table `efs_dcache_flush_all`) | the stop deadline |
| truncate (`efs_client_truncate`) | its own 8 s, so no change in practice |
| `setattr_rpc_dual_apply` | whatever its caller set (not checked) |
| `efs_client_stop_meta_flush`, the retry loop in `efs_fuse/main.c` | no deadline: one 8 s, as before |

- Bound: close and fsync keep their 30 s deadline and the 16 rounds; a truncate keeps its own 8 s.
- Side effect to know: `unit_wait_idle` on a close can now wait up to the 30 s for neighbours writing the unit, where it waited 8 s.

Not touched (K170): `pressure_flush_locked`, the admit loop, `dcache_flush_complete`, `flush_pipe_drain`, `bufpool.c`. Not fixed by step 1: the 8000 ms of `put_win_wait` (a held round that meets another flusher's window still ends at 8 s), and a data leg longer than what is left of the 30 s.

Test (Mac, `python3 tests/test_k171_held_unit_deadline.py`; the production function against a fake clock): PASS on this branch. On `6ede10a1e`'s `write.c` (`K171_WRITE_SOURCE=`) it fails with `report-sync-fail ino=7 stage=held-unit-flush total_ms=8000 ... rc=-13`. `python3 scripts/evidence/k171/held_unit_mutants.py`: 7 of 7 mutants killed. `test_report_resolved_retry`, `test_report_pressure`, `test_pressure_cohort` (they slice the function) pass.

## 9. K106 reopened: the two halt-fsync signatures (design only)

### Verdict

- Both signatures are a local 8 s wait (`put_win_wait`, the slot wait) on a holder that does not end in time.
- **Put-window** (3 runs). In one, the logs show the holder: a second silent dial of node 3 that the verdict at +6.0 s did not end. In two, the holder is **not established**: no verdict of K106's silence check appears and the chunk was not in a dial up to +13 s; by reading it waited for node 3's fragment reply, with nothing marking node 3.
- **Report slot** (2 runs): a REPORT begun at the stop returns only when node 3 resumes (+20 s) and holds the inode's publication slot (the holder is an inference, below). The verdict came at +6.0 s and does not cut a REPORT.
- **Step 1 changes neither signature** (by reading; no run). It can change another outcome of the same test.
- **Fix:** produce the verdict when only data waits sit on the member, and end those waits on the mark. By reading, rules 1 and 2 below cover put-window; report-slot is covered only by rule 3, and stays open until its late-copy scenario passes. `put_win_wait` and the slot wait do not know a member; ending them on the mark would only fail them sooner. No bound is raised.

### Evidence

`~/efs-artifacts/s6-20261124/k106-work` on the shared home (SHA-256 of its `SHA256SUMS`: `0102df005d52cf2a1c5224013c8b99048e46b78e5c39bb6e7bb92c5e525d3feb`), read Nov 26 with `grep`, `head`, `tail` through `orcd`: `c/mnt.log`, parts of `c/n1.log` and `c/n2.log`, `ops.jsonl`; `n3.log` and the Raft logs not read. The binaries say `dade73e1d`; `src`, `include`, `Makefile` and the test are identical to `6ede10a1e` (`git diff`). `t` is seconds after the stop, taken as the first operation + 5.00 s (`K106_BASE`). The runs had `EFS_PUT_TICKET_DBG` off: no per-PUT or per-fragment line exists. The failed-declaration warning is printed for the first five per process; `2htulyzn` and `e9ropk1_` reach five, so after that silence proves nothing.

### Put-window runs

In each, the failing `fsync` entered at t = 0.00, `put_win_wait` expired at t = 8.00 (`dcache-flush-fail stage=put-window`) and the application got `EIO`.

| Run (`efs-k106-`) | Inodes | Logged | Holder |
|---|---|---|---|
| `_bimlazn` | 2652999, 2669155 | +5.46 two silent dials end, chunk 1 of 2652999 published degraded; +6.01 `node-waiter-cut conns=3`; +6.06 both chunks of 2669155 degraded; +10.46 a third warning and, 1 ms later, chunk 0 of 2652999 degraded | **a silent dial**, begun about +5.46 (by its 5 s bound), which ran on after the mark at +6.0. 2669155 failed although its PUTs had ended: windows are closed only after the whole batch (`flush_pipe_drain`, `write.c:7342`), probably shared with that chunk |
| `2htulyzn` | 2864995, 2875577 | +0.40 `put-early-exit` on chunk 1 (two refusals); +5.46 two warnings, both chunk 1 degraded, `3:A`; +13.01 third and fourth warnings, each 1 to 3 ms before a `report-resolve` outcome with `ms≈5005`; first `3:DA` there; +14.47 both chunk 0 degraded; +15.11 fifth warning. No `node-waiter-cut` | **not established.** No silent dial ends between +5.5 and the release but the resolve's two. Released 1.5 s after the mark, inside the poll's 2 s slice: fits a fragment reply awaited from node 3 |
| `e9ropk1_` | 2876508 | +8.00 `fsync` and, at +16.00, `close` fail on the same window; +13.01 three warnings, each 1 ms before a resolve outcome; +15.11 fourth; +18.02 fifth, first `3:DA`; +18.47 chunk 0 degraded. No `node-waiter-cut` | **not established.** No silent dial ends before +13. The release follows the first `3:DA` line by 0.45 s: fits the same reply wait. Why the fourth warning marked nothing is not shown |

**Slice phase.** The fragment poll sleeps in slices of 2000 ms, restarted by a reply (`write.c`, `wait_ms`), and reads the down mark on waking. The two unexplained releases are in the same phase to 1 ms (14.47 = 0.47 + 7 × 2 in `2htulyzn`, 18.47 = 0.47 + 9 × 2 in `e9ropk1_`), each the first such point after its run's mark: what a poll quiet since just after the stop would do. This points at the poll loop of `put_fragments_parallel_once` in both runs; it is still not established, since no line names the wait.

**What the member held.** `_bimlazn`: a declaration dial; ticket admissions that waited on node 3 were cut at +6.0 and went to another voter (three `put-ticket: lost exchange op=0`). In the other two, a ticket or session exchange cannot have waited 6 s on a node-3 connection: these go through `efs_client_conn_await_reply`, which would have logged a cut (by source). Nor does a live member hold a fragment reply on a stopped lane leader: its ticket STATUS forward is bounded at 400 ms (`host_remote_cmd`). No line excludes another wait on a live member that happened to end at the release. A run with the `task-gg` trace patch settles it.

**Third fragment or one of the first two?** Not a 2 s drain alone: the drain ends within 2 s of the second acknowledgement and these chunks stayed open 10 to 18 s. In `_bimlazn` the dial is a checkout (before any fragment is sent) or the K35 resend (after the other two acknowledged); which is not logged. In the other two, by the reading above, the wait had fewer than two acknowledgements: node 3 owed and one live member not acknowledging. By slot, node 3 held fragment index 1 or 2 of the chunks that held the window, so placement order does not matter.

### Report-slot runs

| Run | Observed | Reading |
|---|---|---|
| `s5lwtvqa`, ino 2795361 | `fsync` entered at 0.00; +6.01 `node-waiter-cut conns=2`; +8.00 `report-slot-timeout wait_ms=8001`, `report-sync-fail stage=report`, `EIO`; `close` the same at +16.0; +20.06 `slow-ok type=67 attempts=3 us=20062227` | the slot was held by a REPORT begun at the stop that returned when node 3 resumed |
| `_t1yj7h6`, ino 2713919 | `fsync` entered at 0.00; +6.01 `node-waiter-cut conns=2`; flush leg about 7 s; +15.01 slot timeout after 8.0 s, `EIO`; +20.09 `slow-ok type=67 attempts=2 us=20080200` | the same |

The `slow-ok` line has no inode: that it is the holder is an inference from its start (t = 0.00), its end (after both timeouts) and its being the only REPORT that long. A REPORT that outlives 8 s is one without the sync deadline, such as the background one (`meta_flush_main`, `write.c:3015`, `sync=0`, receive bound 30 s plus, `inode_rpc.c:4498`); the caller is not logged. Other REPORTs to node 3 in the same runs had the 8 s deadline, timed out at +8, resolved through another voter within milliseconds and their `fsync` succeeded.

**What the member held:** a REPORT reply, and through it this client's publication slot for the inode (the wait: `write.c:2282-2312`).

### Why K106's mechanism did not end the wait before 8 s

1. The silence check runs only inside `efs_client_conn_await_reply` (`node_cache.c:1075`), called by RPC waiters that may be cut. A fragment PUT's poll loop and a REPORT receive never run it. With only those waiting on the member, no verdict exists until four dials have been counted: a silent dial counts one of four (`node_cache.c:924`), on purpose (below). The REPORT resolve's lookups, begun at +8 s, made the third and fourth warnings in `2htulyzn` and the first three in `e9ropk1_`.
2. When the verdict exists (+6.0 s), it shuts down only registered waits. A fragment PUT reads the mark at its next poll slice, up to 2 s later (`write.c:3739`, `:3779`), which already spends the whole margin (6 + 2 = 8). A dial in progress does not end. A REPORT is excluded (`inode_rpc.c:1075`, `:4051`: also skipped because its receive sets a bound).
3. Neither 8 s wait sees any of this, and need not.

### Does step 1 change them?

Not the two observed signatures, by reading. All three put-window runs expire on the first data leg (`write.c:7824`), where step 1 leaves the 8000 ms cap; both report-slot runs expire in the first REPORT run (`stage=report ... flush_ms=0`) under the first 8 s. No failing log reaches `stage=held-unit-flush`. But the test's 256 KiB writes span two chunks, so its REPORTs can meet a held unit: on devel that data leg is under the 8 s and ends `EIO`; with step 1 it runs under the caller's deadline and ends in success, or past the test's 26 s bound for one operation (hold 20 + verdict 6), which also fails the run.

So the 30 + 30 run is done as alternating pairs, and every failing run is classed by signature (`put-window`, `report-slot`, `held-unit-flush`, long operation, other) with its longest operation. Thirty pairs cannot resolve a small difference: at the observed rate (1 in 6) a count of 0 would be telling (probability 0.4%), 3 against 7 would not.

### Fix (event, no new clock, no raised bound)

1. **A verdict when only data waits exist.** A fragment PUT or REPORT wait that has heard nothing for `EFS_NODE_PROBE_MS` starts the existing check (`node_exchange`) on a probe thread, one per member, so the PUT keeps harvesting the other replies. (`node_probe_run` today only re-marks a member already marked.) `_bimlazn` and the two slot runs already have the mark at +6.0. In `2htulyzn` and `e9ropk1_`, with the data wait silent from about +0.5, it would land near +6.5 (1 s before the probe, 5 s of declaration): about 1.5 s under the 8 s.
2. **The mark ends the PUT's waits.** Register fragment PUT connections and dialling descriptors where RPC waits are registered today; marking shuts them down. The poll wakes at once and the dial returns. Rule 1 does not suffice without this: a mark that misses the slice at 6.47 waits for the one at 8.47, past the window.
3. **REPORT, last and with its own proof.** Only this rule cuts a REPORT (registering its connections as in rule 2). The K114 review removed REPORT from the cut because a late first copy could publish an older object. K122 is FIXED (the `late_image` guard; verification on the candidate owed), and a repeat rests on the PUT ticket and that guard, not on an op-id receipt. The [in-flight page](k106-inflight-halt-z2-20261122.md) asks for a scenario first: REPORT cut and repeated, the chunk rewritten, the first copy released late, the older object must lose. By reading, today's 8 s expiry with `resends=1` under the same publication id (these logs) already allows such a late copy; a reviewer decides.
4. The slot wait and `put_win_wait` stay: the holder's end already broadcasts `pub_cv` and `put_win_cv`.

**Not proposed: marking the member down on one silent dial.** [Round 5](k106-halt-fsync-20261112.md) built that behind a guard (another member answered since the dial began); round 7 removed it. A silent dial marks the member for the current operation only (`efs_client_op_silent_mark`; `tests/test_node_waiter_cut.py` `dial_silent`, `dial_thread`), and redoing it needs the false-cut gate. Rules 1 and 2 cover the put-window runs without it, with a verdict about 1 s later.

Limits: the verdict still takes up to 6 s from the first silent second, so a healthy wait already more than 2 s old at the stop can expire (the slow-store case of step 2). The probe looks at no other member, so a stalled client or network can mark a healthy one; RPC waiters accept that today, and rule 1 lets data waits, which are silent for 1 s far more often, start it too. It needs the false-cut gate (`tests/test_k114_false_cut.py` under load) and healthy pairs. A live member answers the declaration while its disk is slow, so a slow PUT alone marks nothing. Durability rules do not change: two stored fragments and a degraded record.

### Tests (to write)

Rules 1 and 2, unit, with a stubbed member that never answers: a PUT with one acknowledgement and one refusal gets a verdict with no RPC waiter and ends at the mark, not at a slice; a dial in progress ends at the mark; a slow member that answers the declaration is not marked. `dial_silent` and `tests/test_node_probe_exchange.py` stay as they are. Live: the false-cut gate and `tests/test_k106_halt_fsync_live.py`, 30 runs with no `put-window` failure.

Rule 3: the late-copy scenario first; then a unit test that a REPORT receive is cut and resolved under the same publication id, and 30 live runs with no failure at all.

### Proposed K106 lines (each under 200 characters)

- **Cause:** On a halted member: a PUT's dial outlives the verdict (1 run), a reply wait likely gets none (2 runs, not established), a REPORT is not cut (2 runs, holder inferred).
- **Owners:** `src/client/node_cache.c` (`efs_client_conn_await_reply`, `efs_client_conn_get`), `write.c` (`put_fragments_parallel_once`), `inode_rpc.c` (`rpc_reply_wait_cut`).
- **Reproducer:** `tests/test_k106_halt_fsync_live.py`, `K106_QUOTA=16G`: 5 of 30 fail on `6ede10a1e` (3 put-window, 2 report-slot).
- **Owed:** 30 alternating pairs with the K171 step 1 head; a traced run (`task-gg` patch); the event fix with unit tests, false-cut gate and the REPORT late-copy scenario.

## 10. P1 on RDMA, Nov 26: two close failures, one `write()` EIO, the trace switches

Evidence: `~/efs-artifacts/p1-ior-20261124/fstor007-k172-20261126/` on the shared home (SHA-256 of `SHA256SUMS`: `27143bad1f2601620405d2d34b2d63e31d769fe5b61d4a3d5ad652639869a681`). Devel `6ede10a1e`, fstor007, RDMA, 6 members, 4 mounts, 16 tasks, ior; stores, work and run directories under `/tmp`, one disk (`/dev/md0`; `ctl.sh`, `ctlt.sh`, `*.start`). Read Nov 26 with `grep`, `awk` and a JSON read through `orcd`; no run of mine. `sha256sum -c` passed for the 64 files used: the mount logs and `result.json` of the six `devel` attempts in `ctl/` and the six in `ctlt/`, plus the two control scripts and their outputs. The daemon logs were only searched (line counts and the lines named below), not hash-checked. The `old` arm's logs were not read. Times are the logs' UTC. **Log** marks what a line says; **code** marks reading of `6ede10a1e`.

### The two close failures: step 1's diagnosis

| | `devel-trace-a2`, mount 3, ino 4487 | `devel-trace-a6`, mount 1, ino 6535 |
|---|---|---|
| Log: failure | 14:19:57.773 | 14:48:24.081 |
| Log: lines | `dcache-flush-fail stage=put rc=-13`, then `report-sync-fail stage=held-unit-flush total_ms=8022 wait_ms=0 flush_ms=8017 resolved_stale=0 rc=-13`, then `flush-meta` | the same, `total_ms=8024 wait_ms=0 flush_ms=7882` |
| From the log's arithmetic: first REPORT run | 5 ms | 142 ms |
| Log: another `fsync` of the same file on the same mount | began about 49.58, returned `rc=0` at 14:20:01.020 (`flush_ms=11441`) | began about 16.12, returned `rc=0` at 14:48:28.329 (`flush_ms=12211`) |

- **Match: yes, line for line (code).** `report_dirty_ino_complete` sets the thread deadline to now + 8 s (`write.c:2858-2863`). The first run found a held unit, `unit_wait_idle` returned at once, and `efs_dcache_flush_ino` ran under what was left of the same 8 s. Its PUT pass returned BUSY (`stage=put`, not the window wait). The deadline that cut was the REPORT's 8 s, not close's 30 s. `flush-meta` is `efs_fuse_flush_ino` (`efs_fuse/write.c:736`), which goes through `efs_append_flush_report`: now + 30 s (`efs_fuse/append.c:128`), so step 1 has a caller's deadline to use here.
- **Would step 1 have let them pass? Likely; not proven.** Step 1 runs that leg under close's deadline. The report began at about 49.75 and 16.06; if each close followed the `fsync` that returned just before (49.529, 15.966), about 22 s of its 30 s were left (close's start is not logged). The other `fsync` of the same file finished 3.2 s and 4.2 s after the cut. Not in the logs: how much of the failed pass was left, and how long the following REPORT would take. Two limits stay: the new REPORT's 8 s, against successful REPORTs of up to 7.0 s in these attempts (`slow-ok type=67`), and `put_win_wait(8000)` inside the flush.
- **A logged instance of that second limit.** In `a1`, with all six members up to the end (`result.json`: `members_alive_at_end`, `efsd_rc` all 0), the `flush` of ino 16742 failed at 14:11:48.852 with `dcache-flush-fail stage=put-window`. Step 1 does not change that wait. It followed the failed write below, which had already failed the attempt.
- **The run that would prove the answer:** the step 1 head as a second arm of the trace-on run (`k172_controls.sh` takes `NAME=TREE` pairs).

### The `write()` EIO: not the 8 s narrowing; K172's case again

`devel-trace-a1`, mount 3, ino 16742, 14:11:39.490.

- **Log:** `inode-rpc: retry type=67 .. wait_ms=1084 cut=deadline`, `retry-stop .. deadline_ms=782884035`; `report-resolve .. same-identity lookup for 8000 ms`, then `outcome=unknown .. queries=0 resends=0 .. ms=0 -> EIO`; `report-sync-fail stage=report total_ms=1086 rc=-1`; `write-admission-fail entry=write_buf stage=buffer .. rc=-5 now_ms=782884066 deadline_ms=782884035`. The two deadlines are the same number.
- **Code, by elimination from `stage=buffer`:** `fuse_write_admit_run` → `fuse_pressure_flush` → `pressure_flush_locked` → `efs_client_report_pressure_ino` → `report_dirty_ino_complete(ino, 1, 0)`. The write's own 30 s had 1.1 s left, so `if (!outer || deadline < outer)` did not narrow anything: the deadline in force was the write's (`efs_fuse_write_buf`).
- **Code:** `efs_client_rpc_report_resolve` (`inode_rpc.c:4240`) takes now + 8 s clipped to the deadline in force, which had passed: its loop never runs, no host is asked, and a cut that returned BUSY becomes EIO. The message prints the unclipped 8000 ms.
- **No new row needed.** This is the `rc=-5` line of section 7 (`k171-tcp-a5`, 506 ms left), now on RDMA; the proposed K172 Cause line covers it. Step 1 changes nothing here (`wait_held=0`). Section 7's rule 2 (a drain gets its own budget) gives the lookup time. It does not say what a writer sees when a drain's outcome stays unknown after that: K172 has to decide it, and until then rule 2 should not be read as ending this EIO.
- The 8 EAGAIN admission lines of `a1`, `a3` and `a5` overran the write deadline by 0.15 to 7.2 s (section 7 had at most 2.5 s).

### Trace off 0 of 12, trace on 5 of 6

**Cause not established, and the switches are not necessary for the close failure:** the [K171 row](../k/K171.md) records 2 of 11 attempts on `ee69fc295` over RDMA on Nov 25, from a command that sets no trace switch ([baseline page](ior-scaling-baseline-20261124.md), F4), with the same four log lines.

| Six `devel` attempts per arm | trace off | trace on |
|---|---|---|
| Failed attempts | 0 | 5 |
| Successful `fsync`s over 8 s, per attempt | 7, 10, 12, 12, 8, 8 | 2, 7, 1, 9, 5, 9 (failed attempts end early) |
| Client log lines per attempt (4 mounts) | 8,191 to 15,417 | 32,133 to 51,425, of them 24,834 to 40,398 `put-ticket` lines |
| Easy write, MiB/s | 89 to 96 | 88 to 93 (the three that finished it) |
| Host time | 06:23 to 08:02 | 09:06 to 09:49 |

Line counts in this table are **client logs only** (the four `efs-fuse-mnt*.log`). P1's figures (`put-ticket` lines 11 to 24 percent of all lines, total size about the same, 26 to 30 MB against 15 to 32 MB; [baseline page](ior-scaling-baseline-20261124.md) section 10, branch `claude/p1-ior-scaling-b4adec` at `59e7b756e`) are **client plus the six member logs**, and the percentages are of Nov 25's three valid attempts (`k171-rdma` a1, a3, a4: 34,715 to 39,488 lines, 10.8 to 24.2 percent; 15 to 32 MB; recounted Nov 26). On that basis Nov 26 gives 7.5 to 11.5 percent of all lines with the trace on, and 26 to 33 MB on against 24 to 30 MB off. Both statements hold: the total moves little because the member logs are most of it, while the client logs grow about three times in lines (medians 13.3 and 43.8 thousand), and the hypothesis below rests on the client logs.

- **The slow `fsync`s are not the same event as the failures (code).** An `fsync`'s data leg runs under its 30 s (`efs_append_flush_report`). The close failures need a slow leg under a shorter bound (the held-unit flush, 8 s); the write failures need a drain that outlasts what is left of a write's deadline. Such a leg prints nothing when it succeeds, so the logs cannot say how close the trace-off attempts came.
- **What the switches add (log):** on the clients nearly all of it is `EFS_PUT_TICKET_DBG` (`EFS_OPID_TRACE` added 12 lines per attempt). The daemons write 220 to 330 thousand lines per attempt in both arms; the switch adds `put-orphan delete` lines (3 to 2,175) and, in `a3`, `a5` and `a6` only, 825, 1,366 and 8,945 `put-upload refused .. rc=-13`, each with a `put-upload status` line: members refusing fragments because the ticket status read was BUSY. With the switch off a refusal prints nothing, so whether trace-off attempts had them is unknown.
- **Hypothesis (code, not measured):** the admission sender writes its `put-ticket admit batch` line after the RPC and **before** it releases its lane group and wakes the waiters (`put_ticket_owner.c:271-286`, `g_admit.sending[g]` still set). The line goes by `writev` to a regular file, under the `stderr` lock that every log line shares (`log_ts.c`, `scripts/client.sh`; the run used a patched harness that I did not read), on the disk the six stores are filling. A write that stalls there stalls every PUT waiting on that group's admission. No line gives the duration of a log write. The stamp is taken under the same lock, so a long write delays later stamps: `a2`'s failing window (14:19:49 to 14:20:01) has `put-ticket` lines in every second but one, so no single write stalled there much beyond 2 s, and the hypothesis needs many short stalls. Log volume alone is an unlikely cause, given the daemons' lines in both arms; the position of this write is what is special. The finished phases show no bulk slowdown, and a tail effect need not show one.
- **Not excluded:** the arms ran one after the other, not interleaved. 5 of 6 against 0 of 6 (`devel` only) is unlikely to be chance if the attempts were alike (about 0.8%; 0.07% counting the `old` arm's 6 too), but time and host state go with the switch. A carried-over load does not explain the first trace-on failure: it started from an idle host (load 1.22).
- **To decide it:** alternate in one window (1) off, (2) `EFS_OPID_TRACE` alone, (3) both switches, (4) both with the client logs on `/dev/shm` (`EFS_FUSE_LOG`; the harness must collect them from there). If (3) fails and (4) does not, it is the log write. Whatever it is, the failing paths are the product's: a delay of this kind should not fail `close()` or `write()`.

Commands, each in one attempt's directory (failure lines; `fsync`s over 8 s; client lines; ticket lines; daemon lines; refusals; orphan lines; easy write):

```bash
grep -hE "dcache-flush-fail|report-sync-fail|write-admission-fail|report-resolve|fsync-split" efs-fuse-mnt[0-9].log
```

```bash
grep -h fsync-split efs-fuse-mnt[0-9].log | sed -E 's/.*flush_ms=([0-9]+).*/\1/' | awk '$1>8000' | wc -l
```

```bash
cat efs-fuse-mnt[0-9].log | wc -l; grep -h put-ticket efs-fuse-mnt[0-9].log | wc -l; cat efsd-n*.log | wc -l
```

```bash
grep -h "put-upload refused" efsd-n*.log | wc -l; grep -h "put-orphan delete" efsd-n*.log | wc -l
```

```bash
python3 -c 'import json; print(json.load(open("result.json"))["MBs"].get("easy_write"))'
```

## 11. Trace-on arm with step 1: criterion, stated before the run

Written Nov 26 before any run on the host. Coordinator's order: step 1 as a trace-on arm of P1's control, fstor007, RDMA, six attempts, compared with P1's `devel` trace-on arm of Nov 26 (14:06 to 14:49Z). The step 1 arm did not start that day (the Mac was offline); it runs Nov 27 UTC.

### What the arm can and cannot show

- **Base: `6ede10a1e` plus step 1, nothing else** (coordinator, Nov 26), the commit of P1's arm. `devel` moved to `ced200c52` on Nov 26 with changes to write acceptance on the path the arm exercises, so building on it would change more than one thing. The live test and the byte check run on the same tree. Step 1 on the newer `devel` is covered at merge time: the rehearsal below, then the wave gate.
- **One difference in the trees' runs besides step 1:** the arms run on different days, more than 13 hours apart, on a host that other work used in between.
- **No switch added.** P1's `k172_controls.sh` and `ior_scaling.py` from `59e7b756e` (harness `sha256 6f0f9fa859a7...`, the one P1's `result.json` records), the same two `--set-env` switches, 6 members, 4 mounts, 16 tasks, `--easy-b 2g --hard-s 4000`. `EFS_RPC_PROF` stays off: it adds client log lines, the variable under suspicion. So a held-unit flush that succeeds prints nothing, and **the arm cannot show that step 1's leg ran**. That proof is the live test (`tests/test_k171_close_slow_put.py`), both forms, on builds of one devel base with and without step 1.
- **Exposure.** `devel`'s two close failures came in `hard_write`, and an attempt whose `easy_write` fails never runs it: `devel` reached `hard_write` in a2, a4 and a6 only, and `close()` failed in 2 of those 3. Three exposures and a rate estimated from them make a zero weak evidence.

### Buckets (one per failed report, first match)

From the client logs. `report-sync-fail` is printed for `close()`, `fsync` and the write path's pressure drain, so a failed `close()` is a `flush-meta stage=report ino=N` line with that inode's `report-sync-fail`, and a failed `fsync` its `efs-fuse fsync:` line with it. The two are listed apart; a `report-sync-fail` with neither is a drain's.

| Bucket | Lines | Meaning |
|---|---|---|
| B, window | `dcache-flush-fail stage=put-window` for the inode, then its `report-sync-fail` | the 8 s slot wait, unchanged by step 1 |
| A, step 1 shape | `report-sync-fail stage=held-unit-wait` or `held-unit-flush` with `total_ms` 7,900 to 8,200 | the cut `devel` shows: the REPORT's 8 s ends the held leg. A step 1 build runs that leg under close's 30 s, so this bucket can fill only by coincidence |
| C, held, other time | the same two stages, any other `total_ms` | the held leg was cut by something else, normally the caller's own deadline (close's start is not logged) |
| D, second REPORT | `stage=report-retry` with `wait_ms` + `flush_ms` above 0 | step 1's stated limit: the close still failed after its held round |
| E, other | `stage=report`, `report-retry` with no held round, a failed close with none of these lines | K172's lines and anything new |

`ior`'s `close() failed` and `fsync` warnings are matched to these by mount and time; one with no match is E.

### Verdict

The coordinator's criterion is "no close failure of the step 1 shape in six". It covers **a close or `fsync` that fails in or after its held round: buckets A, C and D**, the path step 1 changes (this wording ruled to stand by the coordinator, Nov 26, before the run). A alone cannot fail on this build, so a verdict on A would pass whatever happened.

- **FAIL:** any failed close or `fsync` in A, C or D.
- **INCONCLUSIVE:** none, and `hard_write` ran in fewer than 3 of the 6 attempts. No further attempts without the coordinator's line.
- **PASS:** none, and `hard_write` ran in 3 or more.
- The verdict line always carries the number of exposures, the failed closes in A, C and D over them (`devel`: 2 over 3, both A), and **every failed close by bucket**. B, E, K172's `EAGAIN`, short writes and the `write()` EIO are listed and not held against step 1.
- Beside P1's `devel` ranges: successful `fsync`s over 8 s per attempt and `easy_write` MiB/s.

### Content after a failed close

[`content_check.py`](../../../scripts/evidence/k171/content_check.py) wraps the harness's `readback()` without changing P1's file; it acts only after a `close()` failure and can add up to 900 s to that attempt. When a job's `ior` log says `close() failed`, it reads that phase's files through the harness's fresh mount, before the members stop. `ior`'s argv is P1's: with the default pattern every transfer of rank r holds the words (r << 32) | (signature + i), the signature being the job's start time; the checker recovers it from the data and requires it to lie within 2 s before and 600 s after the log's `Began` time.

| Bytes | Rule |
|---|---|
| every rank of a job that ended cleanly; the rank that aborted its job when `close()` failed, if the job's log has no other `ERROR` and no `WARNING` (so its writes and its `-e` fsync returned success) | every byte equal, else **FAIL** (loss) |
| any byte of any file that is neither the expected one nor zero; a read that returns an error; a file longer than the phase writes | **FAIL** |
| other ranks of the aborted job (killed mid-write) | zero or missing bytes are counted, with the blocks missing before a later correct one; no verdict |

Limits: every transfer of one rank is identical, so a block served from another offset of the same rank in the same job passes; the failed attempt's clients are still mounted and may flush during the read. Before the arm the checker runs on files the real `ior` wrote to local disk: it must pass them and fail after one flipped byte.

### Rehearsal on the Mac, Nov 26

- Step 1's code, test and script changes (`git diff 6ede10a1e f8e92e119` without `docs` and `graphify-out`) applied with `--3way` to local `devel` `ced200c52`: clean. This is the merge case, not the tree of the arm.
- `devel`'s client changes there (K170 completion, write acceptance, acknowledged prefix) do not touch `report_dirty_ino_complete` or a report deadline. Its `pressure_flush_locked` now runs the pressure REPORT after a budget-cut PUT cohort too; that REPORT has `wait_held=0`, so step 1's new lines are not reached from it.
- On that tree: of the 50 `tests/test_*.py` naming `write.c` (the graph test aside), 47 pass; `test_meta_flush_batch.py` and 12 of 14 `test_node_waiter_cut.py` modes do not compile on macOS, the same on unpatched `devel`; `test_u1_flush_direct_mounted.py` needs a mount. The held-unit test passes, its 7 mutants are killed, `test_make_test_recipe.py` passes.
- `content_check.py selftest` passes under Python 3.9. Nothing here has run on Linux.

### Commands

On the Mac, with `DEVEL=6ede10a1e` (so `devel.patch.gz` is empty and the control tree is the base archive) and `STEP` the head of this branch, into `~/efs-artifacts/k171-20261125/win/` on the shared home, together with [`window.sh`](../../../scripts/evidence/k171/window.sh):

```bash
git diff --binary 6ede10a1e $DEVEL -- . ':(exclude)graphify-out' | gzip -9n > devel.patch.gz
```

```bash
git diff --binary 6ede10a1e $STEP -- . ':(exclude)graphify-out' | gzip -9n > step.patch.gz
```

```bash
git show 59e7b756e:scripts/evidence/ior/k172_controls.sh > k172_controls.sh
```

```bash
git show 59e7b756e:scripts/evidence/ior/ior_scaling.py > ior_scaling_p1.py
```

On fstor007, one phase per call, in order, under `screen` (`SCREENDIR=$HOME/.screen`), with `STEP`, `DEVEL` and `FUSE=$HOME/orcd/scratch/efs/orcd-test/deps/libfuse` (libfuse 3.16.2, present Nov 26) exported. Nothing runs beside the arm: the harness marks any other `efsd` as foreign. A failed live form is recorded and does not hold the arm back.

```bash
screen -dmS k171win bash -c 'cd ~/efs-artifacts/k171-20261125/win; { bash window.sh prep && bash window.sh build && bash window.sh validate && bash window.sh unit; } >chain.log 2>&1; echo "checks rc=$?" >>chain.log; bash window.sh live >>chain.log 2>&1; echo "live rc=$?" >>chain.log; : >chain.done'
```

```bash
screen -dmS k171arm bash -c 'cd ~/efs-artifacts/k171-20261125/win; bash window.sh arm >arm.log 2>&1'
```

Then `collect` (copies the attempt logs to the shared home with `SHA256SUMS`) and `clean` (deletes the run's `/tmp/efs-k171-*` trees); the arm is over when `/tmp/efs-k171-run/arm.done` exists. Not in this window, by the coordinator's line: the K106 runs, `make test`, the sanitizers.

## 12. Window on fstor007, Nov 27: results

K171, step 1. **PASS** by section 11: `hard_write` ran in 5 attempts (a2 to a6) and no `close()` or `fsync` failed in bucket A, C or D (`devel`: 2 over 3, both A). All failed closes by bucket: **A 0, B 0, C 0, D 0, E 5**, the five in a1. The pass does not clear step 1 of the new signature below.

### What ran

- Source: `6ede10a1e` plus `git diff` to `c213eece5` (`step.patch.gz` `sha256 3a7e28f75996fa67...`; `src/client/write.c` `5b689ef9...`). Control: plain `6ede10a1e` (`write.c` `75a11288...`).
- Binaries `sha256`, step: `efsd 6247c836...`, `efs-fuse ee866008...`, `efs-mgmt aa6b37e6...`, `tests/faults/efsd 109df8d7...`; control: `2cfd2f85...`, `43fcc13b...`, `37cba4b7...`, `dfdcd16a...`. `ior` 4.0.0 `4c2a1196...`. Four compiler warnings per build.
- Host: fstor007, kernel `5.14.0-687.66.1.el9_8`, 96 CPUs, stores and mounts under `/tmp` (`md0`), RDMA `mlx5_0`, 2+1, 6 members, 4 mounts, 16 tasks, `--easy-b 2g --hard-s 4000`, buffered client I/O, `EFS_PUT_TICKET_DBG=1` and `EFS_OPID_TRACE=1`. No other `efsd` or `ior` at the start (load 1.79).
- Times (UTC): checks 04:14 onward, live tests next, arm 04:16:04 to 04:59:15 (rc 0), host cleaned 05:00. Commands: section 11.

### Checks before the arm

| Check | Result |
|---|---|
| `content_check.py` on files the real `ior` wrote to local disk | both phases PASS; one flipped byte FAIL |
| `test_k171_held_unit_deadline.py`, `held_unit_mutants.py` | PASS; 7 of 7 mutants killed |
| `test_k171_close_slow_put.py`, step build | `close()` 0 after 20.8 s, `report_ms=10005`: PASS |
| same, `guard` | `close()` 0 after 4.0 s: PASS |
| same, control build (`devel` mode) | `close()` EIO after 18.0 s, `held-unit-flush total_ms=8002 rc=-13`: the failure reproduced |

### The arm

Every attempt: members alive, `efsd` exit 0, unmounted. "fsync > 8 s" counts successful ones.

| Attempt | `easy_write` MiB/s | `hard_write` MiB/s | fsync > 8 s (max ms) | client log lines / ticket lines |
|---|---|---|---|---|
| a1 | invalid: `easy_write` failed (K172) | not run | 0 (4,331) | 21,433 / 17,731 |
| a2 | 88.6 | 28.8 | 9 (14,159) | 47,621 / 35,028 |
| a3 | 100.4 | 33.2 | 6 (12,117) | 47,772 / 34,643 |
| a4 | 104.0 | 30.9 | 11 (15,268) | 49,519 / 35,086 |
| a5 | 105.5 | 36.0 | 5 (13,261) | 46,416 / 35,300 |
| a6 | 102.8 | 32.6 | 8 (12,921) | 50,369 / 36,785 |
| `devel`, Nov 26, a1 to a6 | 88 to 93 (the three that finished it) | not compared | 2, 7, 1, 9, 5, 9 | 32,133 to 51,425 lines |

a2 to a6 logged no failed close or `fsync`, no `report-sync-fail`, no put-window, held-unit, report-retry or write-admission failure.

### K172, attempt a1 (listed, not held against step 1)

- Client logs: 7 `write-admission-fail rc=-11` and 1 `rc=-5` (ino 20401, 04:17:32.845, after a pressure drain's REPORT ended in `report-resolve ... queries=0 ms=0 -> EIO`). `devel`'s trace-on arm: 8 and 1.
- `ior`: 3 `Resource temporarily unavailable` warnings and 5 partial-write lines (3 of -1, 2 of 1 MiB). The jobs on mounts 0 and 2 died on `aiori-POSIX.c:769: Assertion 'rc >= 0'`; the harness's readback then hit early end of file.
- No `close()` or `fsync` message in any `ior` log.

### The five failed closes (bucket E)

Each is a `flush-meta stage=report ino=N report_rc=-13` line with no `report-sync-fail` of its own (the one at 32.844 for 16305 is its drain's), so each counts under row E's "a failed close with none of these lines".

| Mount, ino, stripe | Failure | Flush started to failed | What held the stripe |
|---|---|---|---|
| 2, 4663 (two) | `stage=append-lock` after 30,000 ms | 04:17:05.996 to 35.998 | **not identified** |
| 2, 16951 | same | 04:17:06.003 to 36.003 | consistent with another flush of 16951, which ended in the data PUT stage at 39.702; its start is not logged |
| 2, 16951 | `dcache-flush-fail stage=put rc=-13` | ended 04:17:39.702 | (it is that flush) |
| 0, 16305 | `stage=append-lock` after 30,000 ms | 04:17:20.219 to 50.219 | 16305's pressure drain until 32.844, by the code; **after that, not identified** |

- **Timing, read as flushes of exiting processes (inference).** Each job's first failed `write()` came before these flushes began (mount 0: 04:16:54.767; mount 2: 04:17:05.334, about 0.66 s before three of them), and no rank reported a `close()`.
- **New signature.** `stage=append-lock` appears 0 times in the client logs of P1's 18 attempts of Nov 26 (`devel` trace-on, `devel`, old build), including `devel`'s trace-on a1 and a3, where jobs were also terminated.
- **Step 1 is not excluded.** A flush with held units now keeps the append stripe through a held-unit leg (wait and data flush) that runs to its caller's deadline, then a REPORT of up to 8 s; before, the held leg ended with the first REPORT's 8 s. A second flush on the stripe with a nearly equal 30 s deadline can then get no time under it. A successful long REPORT prints nothing with `EFS_RPC_PROF` off, and the traces do not log who takes the stripe. The pressure drain does not wait for held units (`wait_held=0`) and logged `resolved_stale=0`, so it did not enter step 1's leg. Step 1 changes nothing in the PUT stage.
- **For step 2.** The append-stripe wait is a fixed 30 s wait inside a data flush, so D64 applies to it.

### Content

**Not checked.** The window's order was a byte check after any failed close. Five closes failed in the client logs and no comparison ran: `content_check.py` acts only on an `ior` `close()` error (the method of section 11), none was printed, and the work tree is deleted. Follow-up: also trigger on the client's `flush-meta stage=report` line.

### Evidence and cleanup

- `~/efs-artifacts/k171-20261125/win/arm-c213eece5/` on the shared ORCD home (140 MB: attempt logs, harness, window logs); `SHA256SUMS` has 178 lines, `sha256 96c9951f59e502d8a5d209ca09165adb4d868ca5aebdb0c89deda4e622526233`, verified with `sha256sum -c`.
- `window.sh clean` rc 0: no `/tmp/efs-k171*`, no mount, `efsd`, `efs-fuse` or K171 screen left. Other owners' trees untouched.

### Limits

No A, C or D line in five exposures does not show step 1's leg ran in the arm; the live test does. The arms are a day apart. The a1 reading rests on one attempt.

## 13. Step 2 with K172, K176 and K106's rest: wait on progress (D64; design only)

**Revised by [section 14](#14-revision-after-review-change-1-and-change-2-design-only); read its replacement table first.**

Written Nov 27. **For review; nothing is built.** Line numbers are of `0c646baa7` (this branch with devel `868b5be2f` merged; `src/client/write.c` includes step 1). By reading; no run.

It **replaces** these parts above: section 4(a)'s "no new stamp", its counts as the end of a wait and "Hang for ever?"; section 5's last paragraph; section 7's rules 1, 2, 3 and 5 and its test. Section 7's rule 4 (grant admission in registration order) stays. Section 7's `EIO` for a stall is replaced by the errno table.

### Summary

- A data wait has no total time limit. It ends on its event, or after **B** = `EFS_IO_TIMEOUT_MS` (30 s, one attempt budget, no new constant) with none of the progress it waits for, or at once on members down, never fits, fence or a full verdict.
- Each wait names what counts as progress for it. A refusal never counts.
- A full store has its own signals from the refusing member: reclaim work pending, and space reclaimed. They must land in the same change: a quota retry kept alive by other files' acknowledgements would not end.
- A step with its own bound that decides an outcome is never cut by a data wait.

### Where the progress state lives

Not in the thread deadline. Pool, writeback and commit jobs copy it at enqueue, `put_fragments_parallel_once` computes its own once (`write.c:3483`), and read, open and namespace code (outside D64) read it too.

- New `src/client/progress.c`: for each event kind a counter and the time of its last change. Kinds: new fragment acknowledgement, per member (an acknowledgement carried over a retry is not counted again); chunk PUT completed; REPORT records applied; ticket settled; COMMIT answered; member's reclaimed space (full-store, below).
- A waiter holds `{ since, absolute }`. It has expired when `now >= absolute`, or `now - max(since, last change of its kinds) >= B`. It sleeps on its existing condition variable until the earlier of the two, and computes it again on each wake. An event that does not signal that variable costs one wake per B, not a poll.
- `absolute` is only a caller's real end: the unmount drain (`main.c:72`, 60 s) or an inherited bound. `efs_fuse_write`, `efs_fuse_write_buf` (`efs_fuse/write.c:417`, `:714`), `efs_append_flush_report` and `fuse_pressure_flush` (`append.c:128`, `:158`) stop setting now + 30 s and install a **wait scope** instead (below). Jobs carry the scope's `since` and `absolute`, never a deadline derived from progress.
- The thread deadline on these paths holds `absolute` only. A PUT attempt keeps its own 30 s; another RPC attempt keeps what a caller with no deadline has today (socket receive timeout `EFS_IO_TIMEOUT_MS`, member verdict). TCP client connections also set that send timeout (`node_cache.c:276`, `:636`, `:873`, `:1286`); RDMA waits are to be checked at build. Reads, open and namespace operations are unchanged.

### A data wait is not a caller with no deadline

Today deadline 0 means "no caller bound", and code branches on it. Removing the 30 s with no other marker would turn a writer into that caller, with count and time limits that fail a healthy slow write:

| Branch on deadline 0 | What the writer would get |
|---|---|
| `inode_rpc.c:1135`/`:1155`, `:4006` | 16 RPC attempts |
| `:2286`, `:2882`, `:2985` (session command, put ticket, degraded mark) | 8 attempts |
| `:436-439` (receipt slot) | 1,000 ms |
| `efs_fuse/append.c:366` | no wait for a full receipt window |
| `efs_fuse/write.c:95` | 800 ms of admission |
| `efs_fuse/open.c:614`, `efs_fuse/writeback.c:225` | an untimed lock or condition wait that never expires |
| `efs_client_report_admit` | its no-deadline form (`outer = UINT64_MAX`) |
| `write.c:2560`, `:4359`, `:9370`, `writeback.c:482` | a new 8 s or 30 s deadline (removed by the table) |

- `progress.c` holds a thread-local current wait scope `{ since, absolute, kinds }`. Only the data entry points install one, and their jobs carry it.
- A new `efs_client_rpc_bounded()` (a deadline or a scope) replaces `deadline != 0` in the branches above. A retry loop or a sleep ends on `past_deadline() || efs_wait_expired()`.
- `past_deadline()` stays about the thread deadline. A reply that arrived is not thrown away because progress had stopped (`inode_rpc.c:1253`, `:3138`).
- With no scope, behaviour is today's: those callers are outside D64. A step with its own bound suspends the scope while it runs.
- Step 1's `outer` tests, and its unit mutant "caller without a deadline", move to the same predicate.
- Count caps that apply with or without a deadline stay: writer view, publication, lane view and bootstrap (8 attempts each), chunk map (16). Each returns BUSY, the lane view after about 4 s of pauses. Every data-wait caller must retry that BUSY under its wait's expiry; the callers are not traced here, and the build lists and tests each.

### One rule for nested clips

The receipt lookup (`inode_rpc.c`, `min(now + 8 s, caller)`: the K172 `write()` `EIO`), the member probe (`node_cache.c:631`: a verdict needs its whole bound, so a member that halts more than about 3 s into an 8 s REPORT gets none) and step 1's held leg are one mechanism. (The lookup's clip is `inode_rpc.c:4270-4274`.) **A step that decides an outcome runs under its own bound and is cut only by `absolute`.** With no 30 s or 8 s total on data operations, the three clips have nothing to cut with.

### Every fixed limit on the path

| Limit today | Where | Becomes: progress that renews B | Ends when |
|---|---|---|---|
| PUT retries: 128 attempts, 50 ms pause on BUSY or a missing third slot | `put_fragments_parallel_run`, `write.c:4182` on | an acknowledgement from the member waited for (any object) | B without one. The 4 hard failures and "fewer than 2 live" stay |
| Quota with no spare: the same 128 attempts, or the deadline | `:4231-4235`, `:4269-4272` | the refusing member's reclaimed space reaching a new high | no work pending there (decision 7), or B without: `EFS_ERR_QUOTA` |
| One PUT attempt, 30 s | `:3483` | kept: the attempt bound | itself, or the down-mark |
| PUT call and pool defaults, 30 s | `:4359`, `:9370` | removed; jobs carry `absolute` | the two rows above |
| Put admission, 50 tries of 20 ms | `put_ticket_owner.c:308-334` | a ticket settled, a ledger slot freed, a new acknowledgement | B without. The 20 ms pause stays only for "stream full", which has no event |
| Write acceptance slot, 30 s | `write.c:971` | chunk completed, records applied, new acknowledgement ("data events") | B without |
| Buffer admission, the writer's 30 s | `efs_fuse/write.c:95`, `efs_buf_pressure_wait` | data events | B without, or a full verdict. A drain's BUSY or unknown outcome keeps the writer waiting. The 800 ms bound stays for a caller with no scope |
| Writeback queue 8 s, job 30 s | `writeback.c:435`, `:482` | data events | B without |
| Pool shard full, to the deadline | `put_pool_run` | data events | B without |
| Append stripe, the caller's 30 s, 1 ms trylock poll (section 12) | `open.c:611` | data events; a timed mutex lock to the computed expiry replaces the poll | B without |
| PUT window, 8 s | `write.c:7856`, `put_window.c:95` | data events | B without |
| Report admission, 8 s | `write.c:1035` | records applied | B without |
| Report slot, the REPORT's 8 s | `write.c:2294` | records applied | B without; the holder ends by the next row |
| REPORT 8 s, again after a held leg | `write.c:2859`, `:2898` | removed. Held leg: data events | the rows above |
| Report loop, 8 s sync budget (also K017's STALE loop) | `write.c:2560`, `:2577` | **records of this publication applied** only | the existing `report-no-progress` signature, or B with none of its records applied, or the existing attempt cut for errors. A healthy BUSY answer does not use up the cut |
| Receipt lookup, 8 s clipped | `inode_rpc.c:138` | its own bound | a receipt, or B with no outcome |
| `fsync`'s COMMIT proof, 60 s | `data_commit.c:438` | a COMMIT answered | B without |

**Why this ends.** The wide "data events" are safe because buffers and records are bounded: if nothing completes, no new fragment can be sent and the events stop. A waiter waits on holders, and each holder is a PUT, ticket, COMMIT or REPORT loop with a narrow rule of its own (one member, or one publication). Not covered: a member that keeps acknowledging other objects and answers BUSY to one for ever. That wait does not end; it logs once each B (decision 8).

**Kept, with the reason.** `fuse_unit_begin`'s 8 rounds (`-EBUSY`) and the 16 held-unit rounds count completed publications, not time. The 10 s full mark (`write.c:3945`) chooses placement and fails nothing. Hard-failure counts count errors.

**Out of scope.** The wait for another client's `O_APPEND` reservation (`append.c:443`, about 20 s): its progress is not this client's. Open and lease budgets (`open.c:809`, `:889`) and the idle publication (`append.c:639`). The unmount drain's 60 s.

### Errors an application sees

A short count always comes first where earlier pieces of the call were accepted (`ced200c52`'s accounting, unchanged; an `O_APPEND` write keeps today's behaviour).

| State | `write()`, nothing accepted | `fsync` | `close` |
|---|---|---|---|
| slow, progress | blocks | blocks | blocks |
| no progress for B | `EAGAIN` (decision 1) | `EIO` | `EIO` |
| full, nothing reclaimed | `ENOSPC` | `ENOSPC` | `ENOSPC` |
| more members down than the promise covers | `EIO` | `EIO` | `EIO` |
| never fits (records or bytes above the limit; `efs_client_report_admit` returns BUSY today) | `EIO` at once, one line | none | none |
| a drain's REPORT outcome unknown | not the writer's error: records stay dirty, it waits (rows 1 and 2) | `EIO` if still unknown after B | the same |
| session fenced | `EIO` | `EIO` | `EIO` |

An `O_APPEND` write keeps today's errors (next section). Every non-zero admission return prints one line, on the return only: `write-admission-stall mount= ino= waited_ms= progress_ms_ago= waiting=node<ID> reason= rc=`.

### The Nov 26 code (`fd00ab623`, `7aed33063`; merged by `ced200c52`)

`fd00ab623`: `write_accept_begin` returns `-EAGAIN` when the writer's deadline passes with no slot, the three store wrappers hand it up, and both FUSE stores stop there without a replay and return the exact accepted prefix. `7aed33063`: only non-append writes do that; `O_APPEND` keeps the older fallback and `-EIO` until its reservation-tail bug is fixed (`scripts/evidence/k170-append-tail-open.py`, FAIL/OPEN). `ced200c52` adds docs and graph only.

- **Stays:** the prefix accounting, no replay, the append isolation, `-EAGAIN` as the gate's refusal code.
- **Changes:** only when the gate refuses. Its deadline (`write.c:971`: the writer's, or now + 30 s) becomes the wait scope's expiry on data events. A refusal, with its prefix, then means B without progress, or the caller's `absolute` end.
- The other late checks in `efs_fuse/write.c` (`entry-deadline` at `:417` and `:714`; `fuse_write_admit` giving back a reservation obtained after the deadline; the `past_deadline()` exits of `fuse_write_admit_run` after a drain) stay on `past_deadline()`. They then fire only at a real end. They do not test progress expiry: a reservation just obtained is progress.
- `tests/test_write_gate_refusal.py`: modes 1, 5, 7, 10 (nothing accepted) and 2, 6, 8 (short count 16) make the refusal by setting the clock to the deadline. They become "B with no event" cases with the same expected results. New modes: events go on past 30 s and the full count is accepted. Modes 0, 3, 4, 9, 11, 12 and the lossy-wrapper negative control are unchanged.

### Full store (K176)

- **Slow or full** is told by the reply: `EFS_PUT_CHUNK_QUOTA_EXCEEDED` is an answered refusal; slow is no answer yet, or BUSY.
- **Space being freed:** the PUT reply carries the member's `reclaimed` figure: bytes released by deletion and packing minus bytes the packer wrote, per incarnation (new reply field; fresh cluster). Progress is a **new high**, so compaction that writes what it frees does not count. Net use is not the signal: other writers can take freed space at once. Every debit and pack charge in `store.c`, `reclaim.c`, `segment_store.c` and the packer must be listed at build time.
- **Verdict (recommended, decision 7).** The refusal also says whether the member has reclaim work pending (queued deletions, packer backlog). None: final at once. Some: wait for a new high; the clock belongs to the member, not to the operation, and after B with no new high its next refusal is final at once, until a new high or an accepted PUT. A retry after a short count is then refused without another B. Limit: a deletion the metadata side has not yet sent to the member is not pending there, so a write just after an `rm` can get `ENOSPC`. Today it has at least 6.4 s of retries in which the deletion can arrive; here it has none. Whether the member can count its pending work cheaply is not checked.
- **Carried to waiters.** A final QUOTA sets a client-wide full state and wakes pressure waiters, also when the background pressure thread ran the PUT. An admission that finds no room in that state returns `-ENOSPC`. A success or a new high clears it. A write that fits the cache is still accepted; its `fsync` or `close` reports `ENOSPC`.
- **Mixed batch.** A final QUOTA beats BUSY and the drain-budget cut in `flush_pipe_drain` (`write.c:7379`: today the first error wins, except over the cut).
- **K147.** A member full while its packer catches up raises `reclaimed`, so writers wait. A packer that frees nothing for B gives `ENOSPC`.
- **K176's path today is by reading, not traced:** a writer gets `-ENOSPC` only from a drain it runs itself. A refused PUT retries 128 times or to the deadline; if the writer's deadline passes first, or the background pressure thread ran the PUT, admission ends `-EAGAIN`. P1's log has not been read for which.

### K106's rest

- The two 8 s waits are in the table.
- **Fragment reply of a stopped member** (poll loop of `put_fragments_parallel_once`): the pending fragment connections join the member verdict's waiters, so the down-mark shuts them down.
- **Only dials or fragment waits on the member:** the PUT starts the existing verdict after `EFS_NODE_PROBE_MS` of silence. Both need an entry point in `node_cache.c` that does not block the PUT's other replies.
- The late-halt case follows from the clip rule.
- RDMA has no verdict. A wait on a halted RDMA member that fails at 8 s today can then take B or longer.

### Ends other than progress

| End | State |
|---|---|
| fence | the admission loop checks it (`efs_fuse/write.c:106`); the other waits must get the check in the expiry function and be woken. Owed |
| unmount, stop | the drain's 60 s is an `absolute` bound; whether it reaches operations already in flight is not checked |
| killed process | **not handled**: the client does not look at FUSE interrupts, so a killed writer waits as long as the operation. Owed (decision 4) |

### Step 1, files and order

- **Step 1 should merge only with step 2** (recommendation). Step 2 removes the 8 s that step 1 works around, and section 12's append-lock signature is open under step 1 alone.
- **One change:** the table, the errors and the full store. K106's rest can follow.
- **K106's changes A and B land first** (`claude/k106-halt-waits-719f44`; not in this tree).
- This session's files: `write.c`, `efs_fuse/write.c`, `append.c`, `bufpool.c`. **Also needed, to be cleared by the coordinator:** `progress.c` (new), `put_window.c`, `put_ticket_owner.c`, `efs_fuse/writeback.c`, `efs_fuse/open.c`, `data_commit.c`, `inode_rpc.c` (lookup, retry loops, `efs_client_rpc_bounded`), `node_cache.c` (probe, verdict entry); `include/efs/protocol.h` and the server files for the two new reply fields (pending, reclaimed).

### Tests

Each unit case runs on the Mac, fails on devel and uses a stepped clock. All NOTRUN: not written.

| Limit | Case: progress continues past it, expect success |
|---|---|
| acceptance gate (`test_write_gate_refusal.py`, new modes; refusal modes stay as the no-progress cases) | events past 30 s |
| buffer admission | a drain ends past D with a chunk completed |
| report admission, slot, PUT window, writeback queue, pool shard, append stripe | holder releases at 10 s or 40 s with events |
| held leg (`test_k171_held_unit_deadline.py`, rewritten) | a 40 s leg |
| report loop | signatures change for 10 s, then applied; **never applied: ends at B** |
| put admission | a slot frees after 2 s |
| PUT BUSY | the member acknowledges others, this one after 10 s; **silent for B: ends** |
| COMMIT | one answer each 10 s over 70 s |
| receipt lookup | REPORT lost with 1 s of any caller bound left: members are asked |
| full store | nothing pending: `ENOSPC` at once; pending and static: `ENOSPC` at B, also from the background PUT, then at once; rising: waits, then succeeds; rewrite churn: `ENOSPC`; QUOTA with BUSY in a batch: QUOTA (`test_put_pool_budget.py`) |
| no progress at all | every row ends at B with the table's error |
| wait scope | under a scope with no deadline, each branch of the deadline-0 table passes its old count or time limit while events go on, and ends at B without; with no scope it behaves as today |

Mutants: a refusal counted as progress; a carried acknowledgement counted again; the quota wait renewed by acknowledgements; gross debits as `reclaimed`; a nested step clipped; a branch left on `deadline != 0`.

Existing tests whose expectations change (by reading): `test_write_budget.py:32` (asserts now + 30 s); `test_pressure_wait_budget.py` (a drain's BUSY returns `EAGAIN` at once; under a scope it waits); `test_put_retry_budget.py:155` (at most 128 calls on quota); `test_put_pool_budget.py:42` (every job has a deadline). Their cases with a real caller deadline stay, as `absolute`. Every harness that stubs the deadline calls also needs the scope stubs, the gate test's unchanged modes included.

Rerun on the Mac, because they slice the changed functions: every `tests/*.py` that names a changed file; at least `test_put_retry_budget`, the `test_pressure_*` set, `test_client_memory`, `test_write_acceptance_gate`, `test_k170_drain_scratch`, `test_put_window_callers`. Host, NOTRUN: `slow:<ms> put` with a `close` past 30 s, and with a `write()` held in admission past 30 s on a small buffer budget (devel fails both); K176's reproducer (`ENOSPC`, never `EAGAIN`); `test_k90_unmount_enospc.py`; K106's live test, 30 runs; fence, kill and unmount during a long wait.

### Decisions asked

1. `write()` with no progress for B: `EAGAIN` as today (written here, following "replace only the refusal where progress exists"), or `EIO`? A blocking descriptor should not get `EAGAIN`, and `ior` aborts on it.
2. B = 30 s also replaces the 8 s waits. Where no member verdict exists (RDMA), a stuck wait lasts longer than today.
3. The reader's 8 s window wait (`put_window.c:138`) waits on this client's own PUTs. D64 names writes. Include it? Recommended: yes.
4. Handle FUSE interrupts in the same change? Recommended: yes, as one more end in the expiry function.
5. Contention (K017) gets B with nothing of its publication applied, instead of 8 s.
6. Step 1 held until step 2.
7. When is a full refusal final? **(a)** after B with no reclaimed space (a PUT gives up after 6.4 s or more today). By arithmetic from `tests/budgets.tsv`, not run: one such wait adds about 24 s, so `test_k90_unmount_enospc` (30 s row, 19.9 s measured), `test_k102_removed_inode_flush` (25 s, 16.7 s) and `test_b6_room_claimant` (35 s, 28 s) go over their rows, which may not be raised; the full phases of B6 and of the B geometry test are not computed. **(b)** at once when the member has no reclaim work pending, B only while work is pending and not advancing. Recommended: (b), if the build shows the member can count that work; otherwise this comes back for a ruling. (b)'s cost: a write just after an `rm` loses today's 6.4 s or more of grace. `test_b6_room_claimant.py` (first write after the unlink) and the B6 `room` scenario wait for the member's ledger to show the room, so they do not rest on it; the full phases were not read for it. A shorter figure than B would be a second constant; no wait at all would undo K147.
8. A member that keeps acknowledging other objects and answers BUSY to one holds a wait for ever, and until FUSE interrupts are handled the writing process cannot be killed. Accept it, require decision 4 (FUSE interrupts) before this lands, or add an end? Recommended: require decision 4.

## 14. Revision after review: change 1 and change 2 (design only)

Written Nov 27; reviewed the same day. The answers to its asks are written in below; commit 1 of change 1 is [section 15](#15-change-1-commit-1-progress-waits). Line numbers are of `373a73065` (same `src/` as `0c646baa7`). By reading; no run.

The review of section 13 said: proceed with changes. "Why this ends" failed because any file's I/O could renew a wait, and because waits were missing.

### What this replaces in section 13

| Section 13 part | Now |
|---|---|
| Event kinds, "data events", "that member, any object" | progress of the operation waited for, or of one's own queue position |
| "Every fixed limit on the path" and "Why this ends" | the two tables and the argument below |
| `write()` with no progress: `EAGAIN` | `EIO`; `EAGAIN` only with `O_NONBLOCK` |
| One change, with the full store | change 1 and change 2 |
| Quota retry renewed by reclaimed space; test row `test_put_retry_budget.py:155` changes | change 1 keeps the 128 attempts for quota; that test line stays |
| The deadline-0 table and the Nov 26 subsection | stand, except as stated here |

### Rulings applied

`EIO` for a blocking write (1). B = 30 s (2). Reader window wait included (3; reversed by the review in section 19: a reader stays at 8 s). Interrupts handled, nothing depends on them (4). Contention gets B (5): **the STALE backoff needs no cap.** `slp = 2000 * (attempt + 1)`, at most 20,000, goes to `usleep` (`write.c:2065`, `:2621-2623`): 2 to 20 ms, not seconds. The other retry pause is 50 to 400 ms (`:2737`). No pause reaches B (confirmed: no change). Step 1 lands with change 1 (6). Full verdict in change 2 (7; one conflict below). No member-wide progress (8).

- **Change 1** (K171, K172; no wire change): `progress.c`, wait scope, deadline-0 branches through `efs_client_rpc_bounded` (defined in `progress.c`), the waits below, append lock, errno, interrupts, step 1.
- **Change 2** (K176): the two reply fields and the full-store verdict.
- **In neither:** K106's rest (section 13: the fragment reply of a stopped member, and a verdict when only dials or fragment waits sit on it).

Change 1 cannot close K171 or K172 without commits 4 and 5. `inode_rpc.c` and `node_cache.c` were cleared on Nov 27 (devel `5360d98ee`, wave 130, with K106's changes A and B).

### Progress, and why every wait ends

Each operation (PUT, publication, COMMIT group, ticket batch, session start) owns a record: the time of its last **event**. A wait ends B after the later of its start and the last event it waits for, or at `absolute`. Only these are events:

- a PUT: a new acknowledgement of its **own** fragments (at most three per placement, placements bounded by the member count; a carried one does not count);
- a publication: its **own** records applied;
- a waiter behind a holder: the holder's record;
- a waiter in a queue: its position, or at the head the quantity it needs reaching a new best.

A waiter behind a holder that is inside a step with its own bound (a REPORT reply) also waits to that step's end, once per event, and the give-up line states the bound (decided, ask 5). (Revised by the second and third reviews of commit 1, section 15: the wait lasts until every open step began after the counted one, at most B past the counted end; a longer step begun before that end and before a close without progress counts once more; and progress wakes the waiters.) A waiter **inherits the holder's last event time** into its own record; a renewal never stamps "now". A queue position or a release renews only the queued wait itself, never a record. So an event passes up a chain of holders with the time it happened, and waiters in a cycle cannot renew each other. Each source of events is a finite set fixed when the wait begins, or closed to newcomers (below). So every chain, cyclic or not, ends B after its last real event, with no outside event needed and whatever other files do. (A cycle would still be a defect: it ends in `EIO`.)

### Waits with one holder or a fixed set of holders

| Wait | Today | Holder and progress |
|---|---|---|
| Append lock, 64 stripes (`open.c:622`, `:627`) | caller's deadline, 1 ms poll; untimed with none | new FIFO lock with a holder record; the holder's record |
| Writeback inode lock (`writeback.c:314`) | the job's deadline | the worker holding it; its job's PUTs |
| Held-unit writers, `unit_wait_idle` (`write.c:8194`) | 20 ms poll to the deadline; `ino=0`: every writer on the mount | only the writers of the units the REPORT held back, new ones gated; one ends or advances. `g_unit_cv` replaces the poll |
| Publication slot of an inode (`write.c:1006`, `:2308`) | 30 s; the REPORT's 8 s | the REPORT holding it: its records. Writers sharing it: one leaves; **none joins while a REPORT queues** |
| PUT windows of an inode, writer and reader (reader: section 19) (`put_window.c:117`; `write.c:7856`, `put_window.c:138`) | 8 s | the windows open at entry; one closes or its PUT advances |
| Window overflow, over 512 (`put_window.c:82`) | one counter: **every** inode waits | removed: the list grows, and windows stay per inode |
| Writeback jobs of an inode (`writeback.c:226`, `:239`) | caller's deadline; new jobs can keep it pending | the jobs queued at entry; one completes or its PUT advances |
| Append publication handoff (`append.c:325`) | caller's deadline | the publisher's record |
| Ticket batch (`put_ticket_owner.c:255`, `:262`) | the leader's deadline | the leader; its batch answered |
| Session start (`inode_rpc.c:2486-2497`) | 30 s, 1 ms poll | the starting thread; each session command answered; a condition wait |
| COMMIT group and proof reserve (`data_commit.c:438`, `:512-520`) | 60 s; proof starts at deadline − min(¼ left, 5 s) | a COMMIT answered; the proof starts when all answered, or B after the last answer (this early start was built and then withdrawn, [section 20](#the-commit-wait)). Each COMMIT keeps its 60 s attempt |

The open-edge locks (`open.c:456` to `:952`) are held across RPCs by open, lock and drain paths, which install no data scope: unchanged; a data thread that reached one would end at B. `g_wb.mu` is the partner of a condition variable and every wait under it releases it: its two `wb_lock_budget` calls (`writeback.c:506`, `:568`) become plain locks.

### Waits on a pool

Proposed here, not in the rulings: each becomes FIFO (the last two sit in commit 4's files). A waiter's position only falls; the head's quantity moves one way to a finite target. No later request overtakes.

| Pool | Holders | Head advances when |
|---|---|---|
| Buffer admission (`efs_fuse/write.c:95`, `bufpool.c:254`; 30 s, 800 ms) | owners of credits and bodies | free capacity for its request reaches a new high. No later admission or prefetch takes capacity (`buf_alloc` never waits; a refused prefetch is already tolerated). Non-speculative reads and drains allocate as today and are never refused for a queued writer; reads share the room under the hard bound, so a stream of them can hold off the new high, and the head then ends at B (not designed further) |
| 64 publication slots, all used | 64 REPORTs or writer groups | one is released |
| Report record budget (`write.c:1160`, 8 s) | unapplied records | pending records reach a new low |
| Writeback queue (`writeback.c:467`, 8 s; job 30 s) | queued jobs | a job leaves |
| PUT pool shard (`write.c:9406`) | queued jobs | a job leaves |
| Put-ticket ledger and stream (`put_ticket_owner.c:313`, `:334`; 50 × 20 ms) | unsettled tickets | one settles (settle signals; the 20 ms sleep goes) |
| Receipt window (`inode_rpc.c:472`, `append.c:368`) | identities in flight | one ends |
| Connections to a member (`node_cache.c:831`, 5 s) | connections in use | one is released |

### Totals removed or kept

| Limit | Change 1 |
|---|---|
| PUT retry loop, 128 attempts (`write.c:4182` on) | split: BUSY and a missing slot lose the count and end B after the PUT's own last acknowledgement; **quota keeps 128**; hard failures stay |
| PUT attempt 30 s (`:3483`) | kept |
| PUT call and pool defaults (`:4359`, `:9370`) | removed |
| Third-fragment drain, 2 s (`write.c:3848`) | **kept** (decided, ask 4): not a failure wait. At 2 s with two acknowledgements the reply is dropped and the slot counts as failed (`:3912-3927`): placed again on a spare, or recorded degraded. A third member that is only slow gets the same. `why=budget` comes from the other exit, the caller's deadline, which change 1 removes |
| REPORT 8 s (`write.c:2859`, `:2898`); report loop 8 s (`:2560`, `:2577`) | removed; the publication's records applied. On a halted member the reply wait ends at the down mark or goes on (to its attempt bound, next row); it no longer fails at 8 s. Today (devel `5360d98ee`) a member that halts more than about 3 s into a synchronous REPORT gets no verdict: the probe runs from 1 s of silence and calls silence a verdict only with a whole 5 s inside the caller's deadline (`node_exchange`, `node_cache.c`; [K106 late halts](k106-halt-waits-20261127.md#late-halts)). While `absolute` stays 30 s (until commit 5), a halt in about its last 6 s still gets none. TCP only |
| REPORT reply (`inode_rpc.c:4498`, 30 s + 0.5 ms per record) | kept: the attempt bound; its only event is the reply. Waiters wait to its end (ask 5) |
| Receipt lookup (`inode_rpc.c:138`, `:4270-4274`) and its 2 s receive per member (`:4215`) | runs to a receipt or B with no answer. After 2 s it asks the next member **and keeps listening** to the first |
| Member probe clip (`node_cache.c:631`) | own bound |

**Readers (ruling 3, reversed in section 19: the reader's wait keeps 8 s and gets no scope).** As first designed: a reader installs no scope. `put_win_wait` itself opens one for this wait: `since` now, `absolute` the reader's thread deadline if it has one (not changed), events from the windows' holders.

**The write path's reads.** `write.c:6386` fetches a base chunk through `read.c`, which has its own deadline-0 branches (`read.c:1132`, a 30 s limit; `:1625`, an untimed wait) and counted retries (`:603`, `:926`). `write.c` runs the fetch as a step with its own bound (now + B, cut by `absolute`), so none of them sees a writer with no deadline. `read.c` is not edited and its other waits are not classified.

**Completeness.** A grep for `usleep`, `nanosleep`, `cond_wait`, `cond_timedwait`, `poll`, `trylock`, `pthread_join` and semaphores in the eleven client files of this path (`write.c`, `efs_fuse/write.c`, `append.c`, `bufpool.c`, `put_window.c`, `put_ticket_owner.c`, `writeback.c`, `open.c`, `data_commit.c`, `inode_rpc.c`, `node_cache.c`) gives 71 sites: **23** are waits in the tables above, **17** are kept (inside one bounded step, waiting for the thread's own jobs, or a try with no wait), **31** are off the path (idle background threads, mount and stop, open and namespace, the fault build). The grep does not see blocking socket calls (named above where they matter; others have the socket timeouts) or plain mutex locks.

### The append lock and the lock cycle

**The cycle as named does not close** (by reading). `report_dirty_ino_run` releases its publication slot on every return, `EFS_ERR_AGAIN` included, so a closer in `unit_wait_idle` holds none. A writer runs admission, where the pressure drain is, **before** it marks its unit (`efs_fuse/write.c:383`, `:698`; mark at `:295`, `:478`). `write.c` takes no append lock. The slot a marked writer waits for is held by writers of that inode or by a REPORT that needs no append lock (the background one, `write.c:3029`, or a whole-set one).

Two defects are next to it: new writers can keep a held unit busy, and new writers can keep joining a slot a REPORT waits for. Only deadlines end both today. The tables close both sets.

**As built (section 20): the closer keeps the lock. The release described in the next paragraph, all of "Where the release happens" and the "Longest hold" below were not built; section 20 has the gate and the longest hold as built.**

**Change.** The closer releases the lock while it waits for held units: each round is lock, flush, REPORT, unlock, wait for the **non-append** writers, lock. Each flush and its REPORT stay under one hold, which is what the concurrent-append defect needs (to be checked by that test). The gate stops new non-append writers of the held units and lifts when the next REPORT takes its snapshot. Append writers must not be gated: one holding the lock and waiting at the gate, with the closer waiting for the lock, would be a real cycle. They need no gate: a stream of them ends at the closer's place in the FIFO, each marks its unit only under the lock, so once the closer has the lock the units are idle, and its flush takes their bytes. A gated writer holds admission credits; the closer's flush uses drain headroom.

**Where the release happens** (not built). `unit_wait_idle` stays inside `report_dirty_ino_complete` (`write.c`), which gets a hook around it: release before, take the lock after, then flush. Only the closer passes the hook (`append.c:108`). The unit-cap publication of an append writer (`efs_fuse/write.c:240`) passes none; setattr and truncate (`ops.c:1560`, `:1686`) take no append lock and pass none. When the 16 rounds run out the closer returns what it returns today (the REPORT's `EAGAIN`, a failed `close`).

**Longest hold after the change** (not built): one flush and one REPORT. No wall-clock total (D64): as long as they advance, then at most B plus the step in flight (PUT attempt 30 s; REPORT reply 30 s + 0.5 ms per record). Other inodes on the stripe wait on that holder's progress. One longer holder remains: an append writer at the unit cap publishes under its reservation (`efs_fuse/write.c:240`) and cannot release.

**Log and order.** Every wait passing 1 s prints once, from one timed wake: `append-wait ino= waited_ms= holder_ino= holder_op= held_ms= progress_ms_ago= step_bound_ms=`, and giving up prints `append-wait-timeout` with the same fields. FIFO lock on a mutex and a condition variable (macOS has no `pthread_mutex_timedlock`). `efs_buf_pressure_unlock` and `_watch` take the new type; the pressure drain's try fails while the lock is held or queued.

### Errors

- Mapping site: the end of `efs_fuse_write` and `efs_fuse_write_buf`, where `fi` is. Any final `-EAGAIN` with nothing accepted, whether the wait ended for no progress or at `absolute`, becomes `EIO` unless `fi->flags` has `O_NONBLOCK`. Nothing reads that flag today. A prefix stays a short count, and the next call waits anew. A non-blocking write still waits.
- `fsync` and `close` have no flag to read: `EIO`. `O_APPEND` already returns `EIO`.
- Tests that flip: `test_write_budget.py:34-35`. The gate test's modes, `test_pressure_*` and `test_client_memory.py:147` call below the mapping site and keep `-EAGAIN`.
- **Full store after change 1.** A writer's own drain: `ENOSPC` after 128 refusals. A writer waiting while another drain (the background one) is refused gets no queue progress and ends `EIO` at B; today `EAGAIN`. K176 stays open until change 2.

### Interrupts

The scope keeps the request (`t_req`, `fuse_internal.h:70`, already set by `ll_run.c`); `fuse_req_interrupt_func` registers a callback that wakes the current wait; the result is the short count, else `EINTR`. `FUSE_FLUSH` is forced and not killable; the pressure and writeback threads have no requester; queued jobs go on and the data stays dirty. The kernel also sends an interrupt for a handled signal, so acting on every one would give `EINTR` to writes that finish today. Decided (ask 1): act only when `SIGKILL` is pending for the requesting thread (`SigPnd` in `/proc/<pid>/status`; unreadable: ignore); an ordinary signal never turns a write into an error. Not tried on a kernel.

### Files and commit order

| Commit | Content | Files |
|---|---|---|
| 1 | records, scope, predicate, FIFO lock, unit tests; no caller changed | `progress.c` |
| 2 | admission and report rows | `efs_fuse/write.c`, `write.c`, `bufpool.c`, `put_window.c`, `put_ticket_owner.c`, `writeback.c` |
| 3 | flush, append lock, unit rows | `append.c`, `write.c`, `open.c`, `data_commit.c`, `bufpool.c` |
| 4 | RPC rows and deadline-0 branches. K106's A and B are on devel `5360d98ee`; cleared Nov 27 | `inode_rpc.c`, `node_cache.c` |
| 5 | remove the entry totals (30 s, `fsync` 60 s), errno, interrupts, step 1's `outer` tests. **Only after 4** | the entry files |

Each commit also needs its declarations in the client headers and its `Makefile` and `tests/budgets.tsv` rows.

In commits 2 to 4 the scope's `absolute` is today's 30 s, so a row loses its own total only with its replacement, and no wait can outlive today's bound. (As built, the entry scopes came with commit 2, section 17.) Removing it before commit 4 would drop a writer into the 16 and 8 attempt caps. A code review follows each commit.

### Tests

`progress.c` reads its clock and does its timed wait through two functions a test replaces, so a stepped clock drives the FIFO lock (the replacement wait advances time and reports a timeout). Tests with real threads use the real clock and a smaller B set at compile time in the test only. Each case fails before; none is written. Because `absolute` stays 30 s until commit 5, the cases of commits 2 to 4 install their own scope.

| Case | Expect |
|---|---|
| each table row | own or holder progress past the old total: success; only other files' progress: ends at B; none: ends at B |
| the cycle: closer waiting on units, marked writer behind a slot-holding REPORT, admission writer trying to drain | all finish after the REPORT; mutant (drain blocks on the lock and the writer waits for it) is caught by the test timeout |
| non-append writers keep overlapping a held unit | `close` finishes; an append writer takes the lock during the wait and finishes; mutant (gate it) deadlocks. As built the lock is kept, so this lock case does not exist (section 20) |
| writers keep joining a slot | the REPORT gets it |
| pool order | a later, smaller request does not overtake |
| more than 512 windows on other inodes | inode A does not wait |
| COMMIT group; errno mapping | proof B after the last answer (withdrawn, section 20); `EIO`, `EAGAIN`, short count |

Section 13's tests stand with these changes: PUT BUSY now ends at B when the member acknowledges only other PUTs; the full-store row moves to change 2. Existing tests that change: `test_write_budget.py:32`, `:34-35`; `test_pressure_wait_budget.py` (BUSY drain); `test_put_pool_budget.py:42`; the held-unit test. Section 13's host cases stay.

**Untested after change 1:** RDMA; the full store (change 2); interrupts and forced flush except on a Linux host; commit 4's rows until it lands.

### Change 2 (K176)

Reply fields for runnable reclaim work and reclaimed bytes; (b) for physical refusals, (a) for quota. `reclaimed` arrives only in PUT replies, so the client-wide full state needs a sender: before an admission returns `ENOSPC`, it sends one retained PUT (one at a time) and the reply clears or keeps the state. The three tests named in section 13 set `EFS_FAULT_PACK_MIN_AGE_MS=600000` (`:27`, `:33`, `:33`), so no pack work is runnable in them. **But** they fill node 3 through its configured `quota=`. If that is the "logical quota" of ruling 7, they get (a) and, by section 13's arithmetic, exceed their rows. Also, `store.c:3417-3466` and `segment_store.c:386` return one `EFS_ERR_QUOTA` for the configured quota and for `server_phys_admit_locked`, so the reply must tell them apart; no producer of `EFS_INODE_RPC_QUOTA` was found (ask 2).

Decided: ruling 7 belongs to change 2. A member's configured `quota=` is the logical quota; keeping the three tests inside their rows is part of change 2's design, and the rows do not move. Change 1 keeps the 128-attempt cap, so a full store still ends.

### Owed

- RDMA: no verdict for a halted member; its wait ends B after the last acknowledgement plus the attempt (accepted).
- A waiter counts one bounded step per event: a holder that goes through a second long step with no event between ends it after B.
- Fence: waits other than admission must be woken and check it. Unmount: whether the 60 s bound reaches operations in flight.

### Asks

Answered Nov 27, each written in above: (1) interrupts act only on a pending `SIGKILL`; (2) `quota=` is the logical quota, decided with change 2; (3) no change to the STALE backoff; (4) the third-fragment drain stays 2 s; (5) waiters wait out a holder's bounded step, once, and the give-up line states the bound.

## 15. Change 1, commit 1: progress waits

**Verdict: PASS for the unit tests on macOS and Linux and for a Linux build, at `f470b8442` (after the fourth review, of `cc1de7b23`; the Linux run is in [section 16](#16-change-1-commit-2-part-1-the-two-job-queues)); NOTRUN for the gate, gcc 11 (the gate host) and every cluster case.** K171/K172 stay open: no caller is changed, so the product behaves as before.

`src/client/progress.c` and [`progress.h`](../../../src/client/progress.h) (the contract) hold the operation records, the wait scope, the waits, `efs_client_rpc_bounded` and the append lock's FIFO type.

**Fourth review (Nov 27, of `cc1de7b23`): item A accepted; ruling B's wording withdrawn for the departure below.**

| Item | Now | Case |
|---|---|---|
| 1. a sleeper's temporary watch of its own record let another sleeper's wait pass the watch check | the watch is marked `passing` and counts for nobody else (`c72f362d8`) | aborts `wait_passing`, `merge_passing` |
| 2. a look later than the expiry can count a step begun after seen + B | **argued, not built.** The review's form (count only a step begun before the expiry) gives up beside live work: a record shows only its latest-ending open step, so a younger, longer one hides an older one that began in time and is still open. The bound carries the term instead | `step_masked`; mutant "a late look drops the step that hides an older one" |
| 3. every change signalled every sleeper: [cost of a wake](#cost-of-a-wake) | ruled a defect; a change signals only the sleepers that must act (`d7f11f63d`, rules in the header) | `filtered_wakes`, `counted_at_close` |
| cancellation | `efs_wait_cond`, `efs_line_wait` and `efs_qlock_lock` (beyond the ruling: same stack entries, and its report writes) disable cancellation and restore the caller's state (`fab135d41`) | `thread_cancel` |

The Linux TSan run also found a race in the test itself (an unlocked read of `closed.seq`; fixed in `700f28c8c`).

**Third review (Nov 27, of `7da8e4416`): proceed with changes before commit 3.**

| Item | Now | Stepped case; abort case |
|---|---|---|
| A. an unwatched hop ended a two-hop chain wrongly | every wrong use aborts. `efs_wait_cond` takes as source only NULL, the waiter's own record, a record watched with that condition, or a set made for it. `efs_progress_merge` takes the condition and requires the member watched with it. A set is made by `efs_progress_set` (the append lock's source is one even with no holder). `efs_wait_until` outside the wait takes only NULL or the own record. A record is handed to a slot by `efs_progress_hand_over`, refused inside a step | `wait_unwatched`, `wait_other_cv`, `wait_other_set`, `merge_unwatched`, `merge_no_set`, `merge_other_set`, `set_foreign`, `look_foreign`, `hand_over_in_step` |
| B. a close followed at once by a reopen looked like an overrun: about 3 B with no answer | a record keeps when its last close without progress was, and the begin of its oldest open step. The further end needs a step begun before the counted end **and** before that close. A counted step is held only while a step as old as it is open | `refused_retries`, `held_beside_a_refusal`, `chain_close`, `step_inner_longer`, `merge`, `step_wakes`, `overlapping_jobs` |
| low: coalesce wakes or justify the cost | measured and left as it is: [cost of a wake](#cost-of-a-wake) | `progress_wake_bench.py` |
| low: a freed hand-over slot is not checked | the lifetime rule is in the header | none |

**Ruling B** was written as "stop holding the waiter once the counted step began before that close"; the fourth review withdrew those words for what is built. They would also release a counted step that is still open beside another job's refusal, undoing the second review's item 3. So the close decides only who may get the further end; the hold ends when every open step of the source began after the counted one (`held_beside_a_refusal`). Order is a counter, so two steps in one millisecond are told apart.

**Total bound** (in the header; section 19, F5: a held sleeper pays d twice, so read 2 d below). "Seen" is the source's last event, or the wait's start if later; L its longest step bound; d the time the first look at or after seen + B takes to run. A first counted step is open at a look no later than that one, so it ends by seen + B + d + L; the further one began before that end, so it ends by seen + B + d + 2 L. A source whose steps keep their bounds is given up on by **seen + B + d + 2 L**; one that overran holds B more: **seen + 2 B + d + 2 L**. No step: seen + B + d. `absolute` and the thread deadline clip all of these. A step begun in those d may be counted (fourth review, item 2).

**Second review (Nov 27).**

| Item | Now | Stepped case |
|---|---|---|
| 1. progress did not pass up a chain: H and W expired together and the look order decided | a record wakes the conditions **watched** on it when its event rises or the end of its latest open step changes. Whatever names a record for others to wait on holds an `efs_watch` of it (the append lock does for its holder; its own record needs none) | `chain_holder_first`, `chain_waiter_first`, `chain_woken`, `chain_merged`, `own_wakes`, `watch_wakes`, `slot_wakes`, `missed_wake`; threads: two operations waiting for each other |
| 2. an answer at a step's end, stamped after it, lost to the waiter's timer | a step counted (it ends at or after the waiter's expiry) keeps the waiter until the step is seen ended with no progress, at the latest B after its end | `answer_after_end`, `close_wakes`, `step_extends` |
| 3. a second job's longer step, begun before the first's end, got nothing | one further end per event, for a step begun before the counted end (and, since the third review, before a close without progress) | `overlapping_jobs`, `step_once` |
| low: `efs_wait_sleep` took any condition | it is declared and linkable only in a test build; no caller can pass a condition | none |
| low: assert no scope before each pool job | **owed with the first join, in commit 2:** no client code joins a scope yet | none |

**How item 1 is delivered** differs from reusing the cancel wake, which takes the waiter's mutex: an event is stamped under whatever the stamper holds, and a waiter's own look stamps under its own mutex, so that wake deadlocks. `struct efs_cv` is now a list of per-sleep conditions under one leaf lock in `progress.c`; `efs_cv_broadcast` replaces the pthread broadcast, and a canceller no longer takes the waiter's mutex. A wait whose caller copied its sources (the append lock, a fixed set) does not sleep after a wake it has not returned from, so the copy is read again. Waking on a step's **opening** as well as its end goes beyond the ruling: without it a step does not pass up a chain.

**First review (Nov 27, of `65f61e536`)**, still in force: a waiter sees the open step that ends last (`step_nested`, `step_inner_longer`); `efs_wait_end` and a lock release hand the last event on (`handoff`, `old_release`); pool jobs join the submitter's record (`joined_job`); contract breaks abort with `progress-contract` (the abort cases); a refusal is no progress (`refusal`); `efs_wait_moved`, `efs_progress_merge` and `efs_wait_cancel` (`moved`, `merge`, `cancel*`).

**Test.** [`tests/test_k171_progress.py`](../../../tests/test_k171_progress.py) builds the real file twice: with a stepped clock (63 cases, the 26 abort cases and the exact log lines; the other operations are real threads, which sleep until woken) and with real threads at B = 200 ms (queue order with a waiter that gives up mid-queue, a sleep that sleeps, a silent holder, 200 cross-thread cancels, lock stress, joined jobs observed while they run, two operations waiting for each other while their jobs stamp under the waiters' mutexes). [`progress_mutants.py`](../../../scripts/evidence/k171/progress_mutants.py) runs 131 mutants (one Linux only), each under a 60 s limit in its own process group; an assertion, a contract abort or a hang kills it, a build error counts as survived. [`progress_before.py`](../../../scripts/evidence/k171/progress_before.py) (its harness is the test as of `ee22de498`) runs the cases of item B against the `progress.c` of `05e554726`, the new calls shimmed over the old: `refused_retries`, `chain_close`, `step_inner_longer` and `merge` fail, and `held_beside_a_refusal` and `overlapping_jobs` pass, as unchanged behaviour should. Item A's failing-before evidence is the mutants that remove each abort. The second review's comparison with `28e1153b9` (21 cases: 18 fail or hang; `step_ended_silently`, `cancel` and `cancel_sleeping` pass) is that script as of `7da8e4416`, on that checkout. [`progress_wake_bench.py`](../../../scripts/evidence/k171/progress_wake_bench.py) measures the wake cost.

```bash
python3 tests/test_k171_progress.py
python3 scripts/evidence/k171/progress_mutants.py
python3 scripts/evidence/k171/progress_before.py <work directory>
python3 scripts/evidence/k171/progress_wake_bench.py [seconds per row]
EFS_TEST_TSAN=1 python3 tests/test_k171_progress.py
EFS_TEST_SANITIZE=1 python3 tests/test_k171_progress.py
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> core   # Linux, from the source root
```

**Linux** (Nov 27): `xorinox`, Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, valgrind 3.26.0, 16 cores; no cluster, network or storage. Source: `git archive` of `cc1de7b23`. `progress_linux.sh` ran `make -j16 all` (no warning names `progress`), the test plain, under TSan with the deadlock detector off (0 warnings), ASan/UBSan with leak detection and memcheck (the abort cases run without it), the mutants (90 of 90 killed), 400 runs 32 at a time and 40 TSan runs in a row: no failure. Source SHA-256 (first 8 hex): `progress.c` `f6e7560f`, `progress.h` `fe618ca8`, test `621e8fd6`, mutants `1ede142f`, wake bench `46ca24e8` (committed after the run; run beside nothing else on the extracted tree). Logs and the before-run: `/Users/mike/efs-artifacts/k171-change1-20261127/review3/` (`review3-SHA256SUMS`, itself `06ae03badc63f46fcf816e9b07b271d1ee568cc433d5c8a77c915aea798c1988`); the host tree was deleted.

**Mac** (macOS 27.2, Apple clang 21.0.0, Nov 27, the sources of `cc1de7b23`): plain, TSan with its deadlock detector (0 warnings), ASan/UBSan and 1200 loaded runs (16 parallel) pass; 89 of 89 mutants killed, the Linux-only one `NOTRUN`.

#### Cost of a wake

Measured on `xorinox` with `progress_wake_bench.py`, 5 s per row, N threads queued on one lock whose holder reports. "event": one `efs_wait_event` per ms. "step": a step begun and ended with progress in alternate half milliseconds, ending within a second. "long": the same with a 60 s step bound, which outlasts the waiters' expiry. Before: `progress.c` of `3bab6a2a1` (`634787e7`), every change signalling every sleeper. After: `f470b8442` (`f7f749d3`). Bench `a4dc76cc`; one run each.

| Mode | Queued | Cores, before → after | Switches/s, before → after | Holder's call p50 µs, before → after | p99 µs, before → after |
|---|---|---|---|---|---|
| event | 0 | 0.002 → 0.006 | 999 → 999 | 1.7 → 1.5 | 2.0 → 1.6 |
| event | 8 | 0.101 → 0.002 | 18,788 → 999 | 9.6 → 0.2 | 16.6 → 4.2 |
| event | 32 | 0.440 → 0.011 | 94,684 → 999 | 37.0 → 11.9 | 42.6 → 13.3 |
| event | 48 | 0.641 → 0.019 | 142,847 → 999 | 52.8 → 17.2 | 58.4 → 18.0 |
| event | 128 | 1.125 → 0.037 | 286,744 → 999 | 124.9 → 35.4 | 141.6 → 46.4 |
| step | 32 | 0.830 → 0.023 | 192,318 → 1,657 | 37.5 → 9.9 | 104.3 → 13.4 |
| step | 48 | 1.093 → 0.008 | 287,432 → 1,944 | 49.5 → 1.1 | 160.1 → 19.2 |
| step | 128 | 1.647 → 0.060 | 455,436 → 1,586 | 75.9 → 33.5 | 531.9 → 52.6 |
| long | 32 | 0.831 → 0.025 | 192,376 → 1,407 | 37.4 → 11.9 | 104.9 → 13.4 |
| long | 48 | 1.092 → 0.027 | 287,671 → 1,809 | 49.1 → 2.3 | 162.7 → 20.0 |
| long | 128 | 1.702 → 0.066 | 468,594 → 1,525 | 75.3 → 33.8 | 494.4 → 51.7 |

48 queued is about the default ceiling (32 FUSE workers, 16 writeback workers and the pressure thread). The holder's call still grows with the queue, because it walks the sleepers under the one process-wide lock to decide whom to signal. A relay (a waiter whose own record is watched or joined) and a sleeper held past its plain expiry are still signalled on every change; these rows have neither.

Earlier results (heads `65f61e536` to `d21b286c7`, including the run of the unit tests that read client sources after the merge of devel `5360d98ee`: `xorinox` 162 of 162; Mac 137 of 162 with the same 25 failing on plain devel) are in this section's Git history; [`sliced_run.py`](../../../scripts/evidence/k171/sliced_run.py) (log directory, jobs, seconds per command; after `make all`) repeats that run. Their logs: `/Users/mike/efs-artifacts/k171-change1-20261127/` (the run after the merge: `merge-d21b286c7/`, `merge-SHA256SUMS`, itself `f82cfe2d7827b74c2c31684a277a099f086b340f6e15f8d0fa37ea5ea76ad322`).

**What later commits must respect.**

- A wait sleeps only on a `struct efs_cv` made by `efs_cv_init`, woken by `efs_cv_broadcast`; one wait sleeps on one condition, and its first call returns without sleeping. The static conditions on the path need a runtime init, the 64 append stripes too (`efs_qlock_init`).
- **An object that names a record for others to wait on watches it** with the condition they sleep on, from before they can read it until before it can go; each member of a fixed set likewise. A wait or a merge without that watch aborts, and so does a record left while watched. A hand-over slot lives inside its object: drop its watches before freeing the object; nothing checks that.
- Every `efs_step_begin` is followed by exactly one of `efs_step_progress` or `efs_step_end`; every begun wait by `efs_wait_end` with its source, or with the slot the source handed its record to.
- A watched object has its own `efs_cv`: one shared condition would wake all of its waiters on each event.
- A pool job joins the submitter's record; the submitter leaves its scope only after every job has left. The commit that adds the first join also asserts `efs_wait_current() == NULL` before each job in `put_pool_thread` (not on the inline path of `put_pool_run`).
- Only a holder inside a scope has events. Every holder of the append lock needs one, or its scoped waiters end B after their start or the last release.
- A cancel ends only the owner thread's waits; its caller keeps the record alive.
- A step that overruns its bound holds its waiters for B past its end.
- A waiter does not know which open step it counted: while a step as old is open it stays, up to the counted end plus B.
- Every wait on another record needs that record watched from before the waiter can read it; a pool or fixed-set wait builds its set with `efs_progress_set` and merges each member again after every return.
- The append lock aborts on an unlock by another thread and on leaving a scope while holding it. The existing append-stripe sites are not checked against that (commit 3).
- Without a scope every wait is as before: the thread's RPC deadline, untimed with none. With one, that deadline and the scope's `absolute_ms` both clip.

## 16. Change 1, commit 2, part 1: the two job queues

**Verdict: PASS for a Linux build and the unit tests on macOS and Linux, at `f470b8442` (after the review of `ee22de498` and `656794757`: proceed with changes); NOTRUN for the gate, gcc 11 and every cluster case.** K171/K172 stay open. The other rows of commit 2 are in section 17.

**Built first: the rows of section 14 that wait only for their own place in line**, so nothing here reads another operation's record.

| Row | Was | Now |
|---|---|---|
| Writeback queue full (`writeback.c`) | 50 ms poll; 8 s or the caller's deadline; a later caller could take a freed slot first | first come, first served; the head is woken by the job that leaves. In a scope: B after the later of the place in line moving and progress of a job in a worker, clipped by the thread deadline. Without one: 8 s and the deadline, as before |
| PUT pool shard full (`write.c`, `put_pool_run`) | 50 ms poll to the batch's deadline; no order | first come, first served per shard; the batch's deadline clips; in a scope also B |

**The line** (`efs_line_wait`, `progress.c`): a waiter is served when it is first and there is room.

| Review item | Now | Case |
|---|---|---|
| 4. every pop broadcast to the whole line (live without a scope) | `efs_line_wake` signals the head only; a head that leaves signals the next, so a stop wakes the line one by one | `line_wakes_head`; shutdown with three callers in line in both queue tests |
| 5. the head gave up after B while the only worker was inside a job that was still being acknowledged | each worker's job record is watched by the line (`efs_line_busy`/`idle`) and the worker joins it. A queued caller gives up B after the latest of its start, the last caller ahead being served, and the progress of those jobs: events renew, steps keep, refusals neither | `line_follows_work`, `line_follower_follows_work`; PUT pool 7 (acknowledging) and 8 (refused) |
| 6. a waiter that left with room and then refused (deadline, stop) renewed those behind | only a caller that took its room calls `efs_line_served`, in the same mutex hold | `line_refused_renews_nobody` |
| 7. `test_write_queue.py` ordered threads by sleeping and had its timeout raised | a stopped clock (`tests/linehooks.py`), ordering on a caller asleep in line, 10 s again | the test |
| two cases asked for | a PUT shard line through `put_pool_run` (order, renewal, stop); shutdown with callers in line | `test_put_pool_budget.py` 5 to 9 |

**The argument for 5.** Every waiter in line follows the workers' records, not only the head: a follower renewed only by service would give up at B while the head is being renewed, against D64 (a departure from "the head must be renewed"). It ends: while anyone is in line nobody enters the queue except a caller ahead of them, each served once per pass, so the jobs a waiter can ever follow are a finite set; each is a finite operation, only its acknowledged progress renews, and a record's step counts once per event (section 15's bound). **At this part nothing stamped an acknowledgement** (no code in `src/client` called `efs_wait_event`); the PUT row of section 17 does. Nothing here is shown end to end. A caller whose record has joined jobs is a relay and is signalled on every change of what it follows.

**Found while testing, fixed** (`6dab0c4e0`): a caller in line whose own earlier job was in a worker passed that job's step to its own record, which it follows. After the real step closed the relay still read as open, so a refused step held the caller for B past the refusal's end (`line_own_job`; PUT pool 9). A set that holds the merger's own record is no longer passed on. Between two operations that follow each other the relayed step can still outlive the real one, by at most that step's end plus B (a cycle copies times and cannot renew itself).

**Test defect found on Linux, fixed** (`f470b8442`): a caller's first sleep in a line returns at once, so the queue test's "in line" did not mean asleep; `test_write_queue.py` failed 5 of 600 loaded runs, and 0 of 400 after (with the other two queue tests, 1200 runs).

**At this part no entry installed a scope,** so every row kept its old bound without one. The design put the entry scopes in commit 5; section 17 departs from that. Order, the head-only wake and the stop answer apply with or without a scope.

**A stop race found in review of this diff, fixed:** a waiter that ran only after a whole pool stop would have enqueued into the stopped pool and waited for ever (by reading, the old 50 ms poll could do the same). It returns `EIO`. **Not covered:** that `EIO` through a FUSE write. `efs_wb_stop` is called only from `efs_fuse_destroy` ([`main.c`](../../../src/client/efs_fuse/main.c):48), and the job was never enqueued, so no data reported written is lost.

**Cancellation.** The waits are not cancellation points (section 15). Nothing in `src/client` calls `pthread_cancel`; libfuse 3.16.2 upstream runs handlers with cancellation disabled, and the product no longer depends on that.

**Tests.** `test_k171_progress.py` as in section 15 (the line cases included). The queue tests: `test_write_queue.py`, `test_wb_worker_budget.py`, `test_put_pool_budget.py`; [`pool_mutants.py`](../../../scripts/evidence/k171/pool_mutants.py) breaks the two pools' use of the line 12 ways, all killed. Failing-before for items 4 to 6 is those mutants and the progress mutants; the older run of the scoped queue case against the `writeback.c` of `4752150e9` is the test of `3bab6a2a1`, on that checkout.

**Mac** (macOS 27.2, Apple clang 21.0.0, Nov 27): the progress test plain, TSan and ASan/UBSan; 130 of 130 mutants (one Linux only `NOTRUN`); the three queue tests under TSan and ASan/UBSan (5 runs each) and 576 loaded runs; the unit tests that slice the changed functions. `write.c` does not compile on macOS, with or without this change.

**Linux** (Nov 27): `xorinox`, Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, valgrind 3.26.0, 16 cores; no cluster, network or storage. Source: `git archive` of `2461be2e4` (`src/` as at `f470b8442`; the later commit changes the run script and a test's ordering). `progress_linux.sh`: part `core`: `make -j16 all` (no warning names `progress`), `test_wb_interface`, the progress test plain, TSan with the deadlock detector off, ASan/UBSan and memcheck, the three queue tests plain, TSan and ASan/UBSan, 131 of 131 and 12 of 12 mutants, 0 TSan warnings; part `loops`: 400 loaded runs of the progress test, the three queue tests 400 times each 48 at a time, 40 TSan runs in a row, no failure; part `tree`: `sliced_run.py` 164 of 164 commands (`test_code_graph.py` is not in the recipe it reads). Source SHA-256 (first 8 hex): `progress.c` `f7f749d3`, `progress.h` `2daeecd9`, `write.c` `aeab73cf`, `writeback.c` `f1740d27`. Logs, the earlier heads' included: `/Users/mike/efs-artifacts/k171-change1-20261127/fixes-f470b8442/` (`SHA256SUMS`, itself `382233cf5ba97f72f18894a4574436c090f6b2d4779896d83e562ace6f3c4667`); `~/efs-k171` on the host is deleted after the last run. Part 1's own run (`ee22de498`, `656794757`) is in `commit2-part1/` there.

```bash
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> core    # Linux, from the source root
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> loops
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> tree    # after core
python3 scripts/evidence/k171/pool_mutants.py
python3 scripts/evidence/k171/progress_wake_bench.py 5
```

The rows that were left in commit 2, and the questions open before them, are in section 17. The writeback inode lock and the held-unit writers go with commit 3.

## 17. Change 1, commit 2, part 2: the other rows and the entry scope

**Verdict: PASS for a Linux build and unit tests (`xorinox`, `9488c1c4c`), the touched sanitizer gate entries (`e2dd50f58`) and the mutants on macOS and Linux; NOTRUN for the gate, gcc 11, any daemon, mount or cluster, and RDMA.** K171/K172 stay open. Change 1 still lacks commits 3 to 5.

**The entry scope is a departure, and no mount had run it at this head** (section 18 mounts it on the merged head). Since `1fe90af51`, `efs_fuse_write`, `efs_fuse_write_buf`, `efs_append_flush_report` and `fuse_pressure_flush` install a wait scope that ends at the deadline they already set (the inherited one, at most now + 30 s). So every row below is live in a mount; section 14 put the scope in commit 5. The entry's own end does not grow. Under it the smaller totals of the rows (8 s, the 128 BUSY resends, the REPORT's 8 s) give way to "30 s without progress, clipped by that end". Leaving the outermost scope aborts the client if its record is still watched, joined or has an open step (section 19: in a product build a watched record is now logged and unlinked instead). It is the last code commit of commit 2, so it can be dropped alone.

As a caller sees it: a `write()` whose buffer drain got BUSY returned `EAGAIN` at once and now waits for room up to the entry's end (at most 30 s) before it returns `EAGAIN`. A record still watched when an entry leaves its scope aborted the client at this head, and then every open file on the mount failed (changed in section 19). No mount had run either path at this head: the tests that mount `efs-fuse` (among them `test_b_geometry.py`, `test_k33_bookkeeping.py`, `test_k33_interrupt.py`, `test_k171_close_slow_put.py`, `test_u1_flush_direct_mounted.py`) are the missing evidence for `1fe90af51`.

*Dropping it:* revert `1fe90af51`, rebuild the code graph, edit this section. The revert applies without a source conflict on `e2dd50f58` (`git merge-tree`, tree `d93041d6b`; `graph.json` goes through its merge driver, hence the rebuild); `test_write_budget`, `test_pressure_cohort`, `test_pressure_contention` and `test_append_lock_attribution` pass on that tree (`xorinox`). Nothing else was run on it.

*Cost on the write path: unmeasured.* Entering a scope takes no lock. Under the global `state_mu` of `progress.c`: leaving the outermost scope, a stamp that advances a record's time, `efs_cv_broadcast`, a watch set or dropped, a job joining, and line and wait bookkeeping. A `write()` can take it several times. The wake bench measured wake-ups, not the write path.

| Row | Commit | In a wait scope | Without one |
|---|---|---|---|
| Put-ticket ledger and stream | `035d3d579` | full ledger: first come, first served, woken by a settle or a never-sent release. Full stream: waits for a settle that retires an older ticket of the stream | ledger: the thread deadline; stream head still in its PUT: 1 s without a deadline |
| Publication slot of an inode; 64 slots; REPORT record budget | `f59e0fb9b` | in order of arrival; ends after B without progress of the holders; the budget is renewed only by a new low of records in use | writer 30 s or the thread deadline; budget 8 s |
| Buffer admission | `d3296d7ad` | oldest first; B after the head's last new low or a reservation ahead; a drain's BUSY keeps the writer waiting | the thread deadline, 800 ms with none |
| PUT retries; PUT call and pool defaults | `29f971749` | BUSY and a missing slot lose the 128 count and end B after the PUT's last new acknowledgement; no 30 s default; jobs carry the scope's end | unchanged |
| REPORT 8 s and report loop 8 s | `def30f9bf` | B after the later of the start and the last of its own records applied | unchanged |
| Writeback jobs of an inode; PUT windows (512 table and overflow gone) | `bee425885` | the jobs and windows present at entry; B after the last one left or advanced | the old bounds, woken by events instead of 50 ms polls |
| Ticket queued behind another batch | `89299d49a` | follows the sender; gives up unsent B after the later of its start, the sender's progress and a batch answered ahead | unchanged |

**Which threads still run without a scope** (by reading): the reclaim thread (PUT pool's 30 s, the PUT's 128 attempts, ticket waits, its PUT windows); the REPORT thread, `release` and unmount (`efs_client_report_dirty`), `ops.c` and `efs_bench` (the REPORT's 8 s, slot waits); the namespace flush (`namespace.c`, the 8 s window wait); the idle-append publisher (`append.c`, `pressure_flush_locked` under 1 s). The pressure thread enters by `fuse_pressure_flush` and is scoped. PUT pool and writeback workers join their submitter's record.

**Dead in a mount since the entry scope** (every caller is scoped; the cases that run them without a scope test nothing a mount does; commit 5 removes them): the admission loop's 800 ms fallback (already dead: both write entries set a deadline), its refusal on a drain's BUSY and the unscoped buffer wait; the writeback queue's 8 s, the job's 30 s default and the unscoped `efs_wb_sync_ino`; the writer's 30 s for a publication slot (`write_accept_begin`: the write path, writeback jobs, and `efs_client_write` of `efs_bench` only).

**Leaving the scope, expiry and error paths** (by reading; no mount run). No path found on which an entry returns with its record watched, joined or in a step:

| What names the record | Where it lets go |
|---|---|
| PUT pool job: line slot, join | `put_pool_thread` before it signals the batch; `put_pool_run` waits for every accepted job without a timeout, and a refused place queues nothing |
| Writeback job: queued and running watch, line slot, join | at the pop and before `done`; the enqueue waits for `done` without a timeout |
| Ticket sender watch | after the batch's answer; no return between |
| Publication slot watch and line slot | `pub_unfollow_locked` on every release; every exit of `report_dirty_ino_run` past the slot releases it; `write_accept_begin`/`end` pair |
| PUT window watch | every failure exit of both snapshot paths closes; a stolen body goes to the pipe, which closes it on refusal and on completion |
| Waits (`efs_wait_begin`) | each has its end on every exit; no steps or `efs_qlock` outside `progress.c` |

A `pthread_cancel` inside an entry would leave the scope installed on an exiting thread: nothing in `src/client` calls it and libfuse 3.16.2 runs handlers with cancellation disabled.

**Decisions on what section 16 left open, and departures from section 14.**

- *Stream full.* The client's own ledger count tells it; the wait ends on a retirement and is not first come, first served. Other BUSY causes keep the 20 ms pause, at most 50. A stream whose oldest ticket is still in its PUT ends at B.
- *Slots.* "Slots full" is its own line (`pub_room`); a held inode is waited on `pub_cv`, so one does not block the other. A slot is waited for before the table lock. A scoped synchronous REPORT follows the holder; a slot shared by writers follows the first writer's record only. Drains are asked for by events (100 ms only after a failed publication).
- *Buffer.* Order and the refusal of prefetch apply without a scope too; demand reads, drains and plain allocations are never refused for a queued writer; a request that can never fit is passed over as head. A drain's unknown outcome was still `EIO` here ([section 44](#44-commit-5-pieces-b-and-a-another-files-drain-and-uploads-and-reports-nobody-asked-for-again-nov-30) changes it); the `write-admission-stall` line waits for commit 5's last piece. Only `fuse_write_admit_run` reserves; the prefetch callers are `rdcache_put_inner` and `prefetch_ahead`; a refusal behind a queued writer still logs `failed=body`. The wait is no cancellation point: the case in `test_pressure_notifications.py` now expects the cancel after the wait. The cleanup handler of `bufpool.c` is gone; the one in `fuse_write_admit` stays, because the drains between registration and end contain cancellation points.
- *PUT.* The only acknowledgement stamp is in `put_recv_reply`; a local wait is renewed when its attempt returns.
- *REPORT.* Renewals are bounded by the chunk count. A replay's acknowledgements and another writer's changes renew nothing, nor do the rebuild loop's retirements. A resolved PARTIAL recovery whose replay finds records applied renews the shared wait (a departure); nothing reruns after expiry. The receipt lookup with its replay keeps 8 s inside the caller's deadline. With a scope and no deadline the held-unit wait ends at the REPORT's wait if the run began one; a run that holds back every record has not, and the caller gets BUSY at once (section 19, Q3). The 20 ms poll goes in commit 3 (gone, section 20).
- *Writeback.* `g_wb.mu` is a plain lock in the drains; the worker's overlap wait and `efs_wb_sync` are unchanged.
- *PUT windows.* The condition is still "no window of the inode open", so a window opened later keeps the waiter but renews nothing. A close matches only its opener's record; a window opened without a scope renews only by closing. Opening can fail with `NOMEM`. At this head a reader without a deadline waited while the holders progressed; section 19 (F1) returns it to 8 s. A flush fails on any negative window result. The trace patches of earlier investigations (`scripts/evidence/k106/trace_extra.py`, `k128/stage_trace_patch.py`, `task-gg/trace_patch.py`) match former text and apply only to their own trees.
- *Entry scope.* Under it a drain's BUSY no longer refuses a write, so `test_pressure_contention.py` restates that case.

**Not built:** section 14's "write path's reads" (the base-chunk fetch of `write.c` through `read.c` as a step with its own bound). It is needed before commit 5.

**Tests.** New: `test_k171_ticket_wait.py`, `test_k171_report_wait.py`, `test_k171_buffer_admission.py`; rewritten: `test_put_window_deadline.py`; cases added to the PUT, REPORT, writeback, window and entry tests. [`pool_mutants.py`](../../../scripts/evidence/k171/pool_mutants.py) breaks the rows' use of `progress.h`: 145 of 145 killed. That is the failing-before evidence; the new cases were not run against the former sources. The four entry mutants "scope has no end" die only on the test's field check, because the thread deadline clips the same waits.

**Linux** (Nov 27): `xorinox`, Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, valgrind 3.26.0, 16 cores; no cluster, network or storage. Source: `git archive` of `9488c1c4c`, with `progress_linux.sh` as committed with this section (it adds `rowloops`). SHA-256 (first 8 hex): `progress.c` `1582bee5`, `progress.h` `06b9729d`, `write.c` `b87c7a85`, `writeback.c` `e1febdb5`.

| Part | Result |
|---|---|
| `core` | `make -j16 all` (no warning names `progress`); `test_wb_interface`; the progress test plain, TSan, ASan/UBSan and memcheck; the three queue tests plain, TSan and ASan/UBSan; 133 of 133 progress mutants, 145 of 145 pool mutants |
| `tree` | `sliced_run.py`: 169 of 170 commands. The other, `test_k32_entry_count.py`, needs the verbs libraries on its link line and passes in `rows`, which adds them |
| `rows` | `test_put_window_interface`, `test_bufpool`, `test_buf_memory_limit`; ticket, REPORT, buffer and PUT-window wait tests under TSan and ASan/UBSan; 21 FUSE-source tests the Mac cannot build and `test_k32_entry_count.py`; every K170 drain-scratch mutant and held-unit mutant killed |
| `rowloops` | seven tests of this section's rows, 200 times each, 32 at a time: 0 of 1400 failed |
| `loops` | 400 loaded runs of the progress test, 1200 of the queue tests, 40 TSan runs in a row: no failure |
| `k153` | 14 mutants killed; the one that survives (`drop waiter fence`) is marked to survive on x86 |

No TSan warning. The deadlock detector is off, and gcc's TSan does not model the fences of `bufpool.c`. **NOTRUN:** `test_bufpool_cgroup` (built only), and the tests that start daemons, mount or bind cluster ports (the mount tests, the other `k33_*`, `w153_formation`, `qualify_driver`, the rest of the `DAEMONS` set of `sliced_run.py`).

**What the first run (`1fe90af51`) found,** fixed in `9488c1c4c`: `89299d49a` had broken the source patch of `test_k32_entry_count.py`; the buffer admission test, listed in the TSan gate since `d3296d7ad`, did not build under gcc's TSan; 8 of the pool mutants did not build under gcc and counted as survivors.

**Sanitizer gate entries** (`xorinox`, `git archive` of `e2dd50f58`, `EFS_SAN_TIMEOUT=60`): the entries of `tests/sanitizer_check.sh` whose test or linked client source changed since `3bab6a2a1`. TSan 37 of 37 passed, ASan/UBSan 24 of 24, no sanitizer report in any output. The other entries and the full gate are NOTRUN. Logs and the entry names (one `.out` per entry): `/Users/mike/efs-artifacts/k171-change1-20261127/san-e2dd50f58/` (`SHA256SUMS`, itself `9c8418ab2152d48910ca19213622d9d884773e74b5ad938cfcd57cee211eabe4`). `~/efs-k171` on the host is deleted.

```bash
EFS_SAN_ONLY="<entries>" EFS_SAN_TIMEOUT=60 EFS_SAN_LOGDIR=<dir> bash tests/sanitizer_check.sh tsan   # then asan
```

**Mac** (macOS 27.2, Apple clang 21.0.0, Nov 27): 255 `tests/test_*.py` that read client or FUSE sources, run with `EXTRA_CFLAGS="'-Dpthread_condattr_setclock(a,b)=0'"`: the same 28 fail with the code of `1fe90af51` and on `89299d49a`, with the same first errors (they need Linux or `libefs.a`); 145 of 145 pool mutants at `9488c1c4c`.

Logs, both runs: `/Users/mike/efs-artifacts/k171-change1-20261127/commit2-9488c1c4c/` (`SHA256SUMS`, itself `39c01df4b5a09785fd3628267e0cdc4ca5b5e2934385e19d7f3f31b49f2f79cf`). `~/efs-k171` on the host is deleted.

```bash
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> core       # Linux, from the source root
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> tree       # after core
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> rows       # after core
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> rowloops
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> loops
bash scripts/evidence/k171/progress_linux.sh <log directory> <commit> k153       # after core
python3 scripts/evidence/k171/pool_mutants.py
```

## 18. Devel `0fc2c0748` merged into the branch (Nov 27)

**Verdict: PASS on `xorinox` for the merged head: unit parts, devel's append tests, the touched sanitizer entries and five mount tests over loopback TCP on one host. NOTRUN: the gate, gcc 11, a cluster across hosts, RDMA.** One finding on devel's prepared append: `write()` on an `O_APPEND` descriptor can return `EAGAIN` after 800 ms (the reserve loop in a harness, its callers by reading; not mounted). K171/K172 stay open.

Commits: `a803ed77e` (merge), `3f3d820a8` (the U1 mounted test takes its work tree under `TMPDIR`; default still `/tmp`), `176d6b2c7` (G/H hooks).

### Conflicts

| Where | Holds | Why |
|---|---|---|
| `write.c`, `pub_release` | branch | `pub_free_locked` zeroes the slot (devel's `exclusive` with it), wakes the `efs_cv` and drops the watch `pub_take_locked` sets when `efs_client_append_stage_enter` runs in a scope. Devel's body keeps that watch: the entry would abort on leaving its scope |
| `write.c`, `write_accept_begin` | branch, with devel's `!exclusive` moved to `pub_enter_locked` | devel's body is the former 50 ms poll to 30 s plus that check. The branch's acceptor join is in `pub_enter_locked`, which merged without a conflict and without the check: a writer would have joined a prepared append's slot |
| `tests/budgets.tsv` | branch's `test_write_gate_refusal` row, devel's three new rows | the branch added a tag; no row's budget or slots differ from either parent; budgeted gate 1677 of 1750 s |
| `efs_fuse/README.md` | `.write` (7), `.append` (16) | `make docs-check` counts |
| `diagnostics.md` | regenerated by `gen_diagnostics.py` | |

`test_append_prepared.py` now slices the branch's publication-slot block, and runs a stage in a wait scope. Its negative controls (join an exclusive slot; keep the slot watch) are detected.

**Not a textual conflict:** devel's `test_stage3_h_correlation.py` failed on the merged tree, because `h_hooks.py` patches the REPORT's publication wait and the ticket admission slot, and `report_dirty_ino_run` has one more argument. `176d6b2c7` observes both publication waits of a REPORT (a wait with no slot owner refuses the capture) and the scoped ticket wait. The test passes and the instrumented client and daemon build; no live capture was taken.

### Devel's prepared byte admission under the wait scope (by reading, except where a test is named)

- **Inside a scope?** Yes. `fuse_append_prepared` runs under the scope of `efs_fuse_write` / `efs_fuse_write_buf`; its `efs_append_flush_report` nests on the same record. Its own waits (append stripe, publication handoff, operation identity, retry backoff) are polls that end at the thread deadline or an attempt count, as on devel: the scope changes none of their ends. The waits inside the nested flush are progress waits clipped by the same end.
- **`EAGAIN` at once?** No, and not at the deadline either. `efs_client_append_stage_enter` does not wait; `append_reserve_offset` sleeps 2 ms and asks again, does not double the delay on that path, and stops after 400 attempts. [`stage_busy_probe.py`](../../../scripts/evidence/k171/stage_busy_probe.py) (the real loop, stage refusing, stopped clock): `-EAGAIN` after 800 ms of sleeps, 29,200 ms of the budget left, no reserve RPC. Nothing above the loop retries (by reading): `fuse_append_prepared` returns the value, the admission wrappers give back their credit, and `ll_write_run` / `ll_write_buf_run` reply with it; the entry scope's drain wait comes earlier, in admission. As a caller sees it (the kernel writeback cache is off): `write()` with `O_APPEND` returns `EAGAIN`, nothing written and nothing reserved (a short count when a later request of a split `write()` gets it), when the inode's publication slot stays taken for about 0.8 s. A REPORT that does not hold the append stripe takes that slot (the batched flush thread, report-budget drains, whole-set REPORTs such as a forced metadata change and the unmount drain), so a slow healthy cluster can do it. Earlier refusals on the same call double the delay (up to 64 ms), and the bound grows with it. Devel has the same loop. Changed on this branch in section 19 (M2).
- **The unit-row path** (`stage_enter` AGAIN) publishes and asks again with no delay, against the same 400 attempts.
- **Leak a watch?** No path found. The only watch a stage sets is its slot's, in `pub_take_locked`; `pub_release` in `efs_client_append_stage_leave` drops it. Every exit of `fuse_append_prepared` after the allocation reaches `efs_client_append_stage_free`, which leaves; `append_reserve_offset` leaves after every reserve that did not grant; `stage_enter` releases the slot itself on AGAIN and BUSY.
- **Buffer room.** The stage's bodies and nodes fit the request's own admission (`(ceil(size/cs)+2) * 4` units reserved, `ceil(size/cs)+1` bodies allocated), so they take nothing ahead of a queued writer.
- **Devel's three lane wrappers** now register as acceptors. No product code reaches them: `efs_client_publication_admit_write`, the one caller of `efs_dcache_admit_lane_write`, is called only by its unit test, and the other two only by tests. None runs under an outer acceptor, so the queued join cannot wait on itself.

### Owed, found here and not changed in the merge

- The 400-attempt poll above: a refused stage no longer counts under a thread deadline (section 19, M2); the unit-row path and the polls themselves are commit 3's append rows.
- `stage_enter` takes any free slot, without `pub_queue` or `pub_room`: an appender can overtake a queued REPORT, and each such release renews that REPORT's `B`; its own end still bounds it.
- From K106 (listed with K171 by the coordinator): a member that hangs about 3.5 s into the commit step of `fsync` or `close` gave `EIO` after 21 s; the fixed 8 s waits. Neither was run here.

### Runs

`xorinox` (Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, 16 cores), buffered I/O, `git archive` trees under `$HOME`. Unit parts on `3f3d820a8`; the mount tests on `176d6b2c7`, which differs only in `h_hooks.py` and the code graph.

| Part | Result |
|---|---|
| `progress_linux.sh` `core` | PASS, 256 s: progress mutants 133/133, pool mutants 145/145, TSan, ASan/UBSan, memcheck |
| `tree` | 169 of 171. `test_k32_entry_count` needs the verbs link and passes in `rows`; `test_stage3_h_correlation` failed (above), then 16/16 on the fix, `test_stage3_gh_capture` 9/9 |
| `rows`, `k153` | PASS |
| `rowloops`, `loops` | 0 failures of 1400, 400, 1200 and 40 (TSan) |
| [`append_linux.sh`](../../../scripts/evidence/k171/append_linux.sh) | the seven tests devel's four commits added or changed: plain, TSan, ASan/UBSan, and the prepared test's five negative controls: PASS |
| Sanitizer gate entries touched | TSan 37/37, ASan/UBSan 24/24 |
| Mac | 146 of 171 client-source commands; the other 25 fail with the same error lines on `c7241ac62` and on devel (they need Linux or `libefs.a`); pool mutants 145/145 |

Mount tests ([`mount_run.sh`](../../../scripts/evidence/k171/mount_run.sh): 300 s cap, leftover processes and mounts stopped by exact pid, client and daemon logs kept; the geometry test runs through [`bgeo_keep.py`](../../../scripts/evidence/k171/bgeo_keep.py), which skips its final delete). Daemons and mounts on `127.0.0.1`, free ports, TCP:

| Test | Result | Seconds |
|---|---|---|
| `test_k171_close_slow_put.py` | PASS; close's REPORT waited 10,032 ms | 26 |
| `test_b_geometry.py` `grow-a`, `grow-b`, `full` | PASS | 55, 74, 54 |
| `test_k33_bookkeeping.py` | PASS | 31 |
| `test_k33_interrupt.py` | PASS | 33 |
| `test_u1_flush_direct_mounted.py` plain, `--zero`, `--restart` (fault tree) | PASS | 7, 6, 8 |

No leftover process or mount; no `progress-contract broken` line in any kept log. **What these mounts do not show:** none of these tests or their helpers opens with `O_APPEND`, so the prepared append is still unmounted; the buffer-pressure drain logs nothing, so no run shows the drain-BUSY wait of the entry scope: count it as unmounted. `grow-a` and `grow-b` ran above their budget rows (40 and 55 s, measured on other hosts), as devel does on this host (below).

**`grow` phases against devel on the same host** (a later session, devel `0fc2c0748` and `176d6b2c7` built afresh, run alternately, two runs each, load 1.6 to 7 on 16 cores):

| Phase | Merged, s | Devel, s |
|---|---|---|
| `grow-a` | 53, 51 | 53, 53 |
| `grow-b` | 78, 74 | 74, 73 |

All eight PASS, no leftover and no `progress-contract broken` line. No slowdown visible at two runs each. Logs and `binaries.sha256` in `grow-compare/` under the directory below (its `SHA256SUMS` is `361134071d281df421658f14aacaf8d694e62f73dcd3d40c5d018d817edaa738`).

**Against devel on the same host** (`full` phase, four runs each, [`fsync_close_gaps.py`](../../../scripts/evidence/k171/fsync_close_gaps.py)): on the full member, `close` returns the quota error 6.6 or 13.3 s after the failed `fsync` of the same file. First file: 13.3 s in 3 of 4 merged runs and 1 of 4 devel runs; second file 6.6 s in all eight. Too few runs to call a difference.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/merge-176d6b2c7/` (`SHA256SUMS`, itself `7c01e175339826fd07efb3a86345d0850bd3b436ffa3cce0799045bf8a7b0220`; `logs/binaries.sha256`). `~/efs-k171` on the host is deleted.

```bash
bash scripts/evidence/k171/progress_linux.sh <logs> <commit> core    # then tree, rows, k153, rowloops, loops
bash scripts/evidence/k171/append_linux.sh <logs>
python3 scripts/evidence/k171/stage_busy_probe.py
make -j16 efs-fuse efs-mgmt tests/faults/efsd EFS_GIT_ID=<commit>    # trees under ~/efs-k171: the head, and devel to compare
bash mount_run.sh <name> <tree> env EFS_B_PHASES=full EFS_B_ARTIFACTS=<new directory> python3 <path>/bgeo_keep.py   # grow-a, grow-b
python3 scripts/evidence/k171/fsync_close_gaps.py <logs>/mount
bash mount_run.sh <name> <tree> env EFS_K33_KEEP=1 python3 tests/test_k33_bookkeeping.py    # and _interrupt
bash mount_run.sh <name> <tree> env K171_KEEP=1 python3 tests/test_k171_close_slow_put.py
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd EFS_GIT_ID=<commit>   # a further tree, for U1
bash mount_run.sh <name> <tree> python3 tests/test_u1_flush_direct_mounted.py --work $HOME/efs-k171/tmp/efs-U1-<x> \
    --out <new directory> --build-root <tree> --source-id <commit>    # and --zero, --restart
```

## 19. Review of `9945efa89`: fixes, answers and what is owed (Nov 27)

**Verdict: PASS on `xorinox` for the merged head with the three gate fixes: unit parts, devel's append tests, the touched sanitizer entries and the five mount tests over loopback TCP on one host. NOTRUN: the gate on the final head, gcc 11, TSan of the whole gate on the final head (on `e85ae6164` one entry timed out, below), a cluster across hosts, RDMA.** K171/K172 stay open (Q1).

The reviewer reports (by reading): no watch leak, no lost wake-up and no use after free; nothing of devel's append fix lost in the merge; no `budgets.tsv` number moved; `close()` and `fsync()` cannot return success for data the members have not acknowledged. The review came in two halves; both ended "merge with fixes", with no further round before landing.

### Fixes

| | Change | Failing before, passing after |
|---|---|---|
| M1 `3bd412cb3` | A scoped writer whose drain got BUSY left the scratch wait armed. `fuse_write_admit_run` now calls `efs_buf_pressure_scratch` before that break, as on a scratch refusal | `test_k170_drain_scratch.py`, `lonebusy`: `EAGAIN` after 3,010 ms (the test's whole budget), one flush; now success after 9 ms, two flushes. `lonebusy2` (BUSY on every pass): two flushes, one wait, `EAGAIN` at the 200 ms deadline |
| M2 `2c8200117` | A refused stage no longer counts toward the 400 attempts when the thread has a deadline, so the deadline ends the loop. Same 2 ms pause | `test_append_stage_order.py`: 1,000 refusals then success; refused for ever, `-EAGAIN` at the deadline with no reserve RPC; with no deadline, still 400. `stage_busy_probe.py` now: 15,000 attempts, 30,000 ms |
| M3 `bdf530f75` | A record left while watched: a product build logs `progress-contract broken: ... unlinked and continuing`, unlinks every watch and goes on. Fault builds and unit harnesses still abort. A joined job, an open step and a held lock abort in every build. The `Makefile` sets `EFS_WATCH_LEAK_ABORT=0` unless `EFS_FAULTS=1` | `test_k171_progress.py`: product build survives with one line (`watches=2`), a late drop does nothing, the record is reusable; fault build aborts |
| F1 `3940554c2` | `efs_dcache_put_win_wait` installs no scope: a `read()` behind an open PUT window waits at most 8 s and to its thread deadline, as before this branch. It had waited as long as the openers progressed. **Reverses section 14's ruling 3.** Its two callers (`read.c:2331`, `:2438` on the merged head) serve `read` and `efs_bench`, on no scoped thread; a scoped caller of `put_win_wait` keeps the progress wait | `test_put_window_deadline.py`: holder events every B/2 do not carry a reader past 8 s and silence does not cut it to B. On the former source the test times out |
| F2 `956de45e6` | At a scoped wait's expiry the head whose room is there goes on instead of getting BUSY | `test_k171_buffer_admission.py`, `at_the_expiry_the_heads_room_comes_first`: fails on the former source; a waiter queued behind is still refused |
| T1 `e35fbd26c` | `test_write_queue.py` waited for any sleep (a global count); each producer now counts its own (`linehooks.py`, `slept_own`) | The other tests that use `SLEPT()` are unchanged and were not walked one by one |

**F2 is not the line move the review named.** With `changed` tested before the expiry, a writer notified before every wait never expires: `notifications_do_not_carry_past_the_bound` spun to its 10 s timeout. The expiry now tests the condition itself (head of the queue and room for its request); a notification alone still carries nothing past B. No mount shows the difference yet: `fuse_write_admit_run` refuses at its thread deadline whatever the wait returned (as devel does: no late acceptance), and B cannot run out before the entry's end while that end is 30 s.

Mutants: pool 152 of 152 killed; progress 135 of 135 on the Mac, 136 of 136 on Linux (one needs Linux).

**M1 does not cover a drain that stays BUSY.** The fix gives one further pass, and only when scratch room exists, the pass published nothing and no other thread posted a buffer event. After a second BUSY in a row the writer waits for a buffer event. Releasing a publication slot posts none, so a lone writer whose drain stays BUSY for a reason that is not the buffer still sleeps to its entry's end (at most 30 s) and then returns `EAGAIN`, where devel returned `EAGAIN` at once. In a scope the pressure REPORT waits for a held publication slot by progress and does not answer BUSY for it, which narrows the cases (by reading). Not mounted.

**M2, what remains** (by reading, not reproduced; section 20 replaced this loop's BUSY handling):

- `efs_client_append_stage_enter` also refuses for a cached chunk of the inode with typed writer state (no product caller), an unexpected length, or no base and a full range list. This loop does not clear them. A lasting one now returns `EAGAIN` at the deadline instead of after 800 ms, rescanning every 2 to 64 ms (the delay earlier refusals left); each round takes and releases a publication slot, which renews queued REPORTs. A dirty such chunk with a unit row takes the unit-row path instead.
- The unit-row path (publish, ask again) still counts toward the 400. So does a refused stage without a thread deadline.

**M3, what a leak leaves behind.** After the unlink, owners that read the record through the watch find none (`pub_holders_locked`, `put_window.c`, the ticket sender, the line workers, `g_wb.running`). `writeback.c` also keeps the pointer in its queued job, which the unlink does not clear; its submitter waits for `done`, so it cannot leave with a job queued, and the join check aborts. A thread that read `watch.rec` just before the unlink can still touch the dead frame, or hit the abort for a record that does not wake its condition. What was leaked stays: a publication slot never freed (publications of that inode end for lack of progress until remount), an open PUT window (`fsync` and `close` of that inode), the ticket sender flag of a group, or a line missing one progress source. No mount test fails on the log line by itself; `mount_run.sh` counts it.

### Q1. A `close()` or `fsync()` that needs more than 30 s still fails

Yes. `efs_append_flush_report` installs a scope that ends at now + 30 s (or an earlier inherited deadline), and every wait in the flush and its REPORT is clipped by it. A flush that needs longer ends in `EIO` while members still acknowledge. This branch moved the 8 s cuts to 30 s. D64 is not met and K171 is not closed.

`fsync` then runs `efs_client_data_commit` outside that scope, under its own 60 s (`data_commit.c:438`). For an `O_SYNC` write the whole `fsync` runs inside the write's scope and deadline, so flush and COMMIT share the write's 30 s.

**Commit 5 lifts the clip** (it removes the 30 s entry totals and the 60 s), after commit 4 and after section 14's "write path's reads" row, which no commit's row lists. A second gap: commit 3's COMMIT row changes the waits inside `efs_client_data_commit`, but no row gives the `fsync` call a scope. One has to before the 60 s goes.

Left after this head:

- **Commit 3:** FIFO append lock, held-unit writers, writeback inode lock, append publication handoff and the append stage's remaining polls, COMMIT group and proof reserve.
- **Commit 4:** RPC rows and the deadline-0 branches in `inode_rpc.c` and `node_cache.c` (receipt window and lookup, session start, member connections).
- **Commit 5:** entry totals removed, `EIO` for a blocking write, interrupts on a pending `SIGKILL`, step 1's `outer` tests.

### Q2. A failed REPORT can delay other background dispatches by up to 90 ms

Not intended, and this branch's change. Devel dispatches a burst of the meta-flush queue 10 ms after its first kick; later kicks never move that time. The branch added a 100 ms retry (`report_drain_again`, only while an admission waits for record room after a failed publication) and kept the rule. So any kick that joins a burst opened by the retry, for any inode and including the 10 ms drain request, goes out up to 100 ms after the burst began instead of 10 ms. In the other order the 100 ms retry goes out with the open burst, within 10 ms. `fsync`, `close` and the pressure drains do not use the queue; a writer waiting for record room does wait behind it. Not changed: moving the dispatch to the earlier time and waking the dispatcher is more than a line. Proposed with commit 3. Fixed there (section 20).

### Q3. The two waits of a scoped thread with no thread deadline

No mounted entry produces such a thread: each sets a deadline.

**Held-unit 20 ms poll: it does not run without end; it gives up at once.** A REPORT run that holds back every record returns `EAGAIN` before it begins its wait (`write.c:2720`; begun at `:2748`). `report_dirty_ino_complete` then takes `efs_wait_until` of a wait never begun, which is 0 + B on the monotonic clock: past on any host up longer than 30 s (probe on the Mac: `until=30000 now=436301677`). The loop breaks and the caller gets BUSY. After a held flush, a following all-held run finds the last record time still in the wait (`efs_wait_end` does not clear it), so the round ends B after the last applied record. `test_k171_held_unit_deadline.py` passes because its stub begins the wait in every run. Commit 3's held-unit row replaces the poll with a wait on those writers, which has to begin there. Not changed here; replaced in commit 3 (section 20).

**PUT pool jobs with deadline 0: no unbounded poll found.** By reading: a BUSY resend (50 ms) ends by the PUT's own wait, B after its last new acknowledgement; other resends end at 128 (quota) or 4 (hard) attempts; an attempt has its 30 s; the single ticket form 50 × 20 ms; session start 30 s; inode RPCs 16 attempts with at most 9.55 s of writer-retry pauses, because they choose the counted form on a zero deadline (`inode_rpc.c:1140`); a connection checkout 5 s; the read-buffer poll 30 s (`read.c:1129`); `read.c:1635` (merged head) is an untimed condition wait, not a poll ("write path's reads"). Ticket stream, ticket batch and the pool's queue place are progress waits. Not walked: buffer waits inside a job, and the degraded record. What such a job does get is those counts in place of progress: `efs_client_rpc_bounded()` has no caller until commit 4. If the review meant a particular loop, it needs naming.

### Owed to commit 3 (from the review; no code here)

Section 20 answers F3 to F6, Q2, Q3 and M2's unit-row path, and says what a reading found for M1.

- **F3** (`bufpool.c:91-104`, `:404`): queued admission followers are renewed only by a reservation ahead, never by the head's progress, so a follower gives up B after its own last move while the head is renewed. The entry's end fires first today. When the clip is lifted: stamp `moved_ms` on those behind the head in `pressure_head_near_locked` when it sets a new low.
- **F4** (`put_ticket_owner.c:389`): a scoped follower behind an unscoped sender has no record to follow, and returns BUSY at B with its ticket unsent while the batch RPC still runs.
- **F5** (`progress.h:30-42`): the stated bound charges d once. A held sleeper that looks after a step closes pays a second wake and relock: seen + B + 2 d + 2 L, and B more if a step overran. The comment is to be corrected. (Acknowledgements do stamp now: `write.c:3421` and `:2189`.)
- **F6**: every record change bumps the condition's generation, so the writeback-inode, line and window waiters rebuild their sets once per event, the first under `g_wb.mu`. Measure the write-path cost, also still unmeasured.

Also owed, from above: M1's lasting BUSY, M2's unit-row path, Q2's 100 ms, Q3's wait not begun.

### The gate on `e567dd256` + `e85ae6164`

The coordinator ran `make test` on `node9900` and `fstor007` (tree `b22866aa4`; their runs, not mine): 895 commands, the same 4 failures on both. `test_candidate_run` is devel's. Three were this branch's and were not in any of my parts:

| Test | Cause | Fix |
|---|---|---|
| `test_env_inventory.py` | `EFS_WAIT_B_MS`, `EFS_WAIT_HOOKS`, `EFS_WATCH_LEAK_ABORT` had no row | three rows in `settings.md` (`921c89122`); the generated counts do not change |
| `test_put_phase.py` | it builds its flow harness from `test_put_retry_budget.py`'s, which on this branch redirects `usleep` itself (redefinition under `-Werror`) and links `progress.c`; the patch that added the attempt event also no longer matched | `6aa2e4679`: one virtual clock for the harness and `progress.c`, `progress.c` linked, and every source patch asserts that its target is there. The seven scenarios print the same return code, event transcript, counts and times as on devel `e567dd256` (Mac) |
| `test_k32_entry_count.py` | the ticket ledger waits through `progress.o`, which pulls `network.o` and `rdma.o`; the link line had no verbs library | `-libverbs`, as other tests that link `libefs.a` (`f0b52fc05`) |

`test_k110_barrier_history.py` took 10.2 s against its 10 s row on `fstor007` and passed. On `xorinox`, three alternating solo runs each (the seconds the test prints): `e85ae6164` 8.5, 8.1, 9.1; devel `e567dd256` 9.6, 8.3, 6.5; all six pass with 50 fragments proven by the barrier history. No difference seen at three runs each. The test goes through `fsync`, which this branch changed; `fstor007` was not measured (`mount_run.sh <name> <tree> python3 tests/test_k110_barrier_history.py`).

### Runs

`xorinox` (Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, 16 cores), buffered I/O, `git archive` trees under `$HOME`, each run under 300 s. `f0b52fc05` differs from `e85ae6164` only in `settings.md`, two tests, the run script and the code graph: no product source.

| Part | Head | Result |
|---|---|---|
| `progress_linux.sh` `core` | both | PASS; no TSan warning |
| `mutants` | `e85ae6164` | PASS: progress 136 of 136, pool 152 of 152 |
| `tree` | `f0b52fc05` | PASS: 173 of 173 commands (on `e85ae6164`: 171 of 172, the one `test_k32_entry_count`) |
| `rows` | `f0b52fc05` | PASS, `test_k32_entry_count` without a wrapper; K170 and held-unit mutants |
| `k153` | `e85ae6164` | PASS: 14 killed, the one x86-redundant fence survives as the script expects |
| `rowloops` | `e85ae6164` | 0 failures of 1400 |
| `loops`, `tsanloop` | `f0b52fc05` | PASS: 0 failures of 400, 1200 and 40 (TSan). On `e85ae6164` the former single part hit the 300 s cap in its TSan loop (400 and 1200 loaded runs had no failure); it is two parts now |
| `append_linux.sh` | `e85ae6164` | PASS: devel's seven append tests plain, TSan, ASan/UBSan, five negative controls |
| Sanitizer gate entries touched | `e85ae6164` | TSan 37/37, ASan/UBSan 24/24 |
| The three failed tests and `test_put_retry_budget.py` | `f0b52fc05` | PASS; `test_put_phase.py` also built with ASan/UBSan |
| Leak policy in the binaries | `e85ae6164` | product `efs-fuse` has the log-and-continue line and no watch abort; the fault build the reverse; both keep the joined-job abort |

Mount tests on `e85ae6164` (`mount_run.sh`; daemons and mounts on `127.0.0.1`, free ports, TCP):

| Test | Result | Seconds |
|---|---|---|
| `test_k171_close_slow_put.py` | PASS; close's REPORT waited 10,040 ms | 25 |
| `test_b_geometry.py` `grow-a`, `grow-b`, `full` | PASS | 52, 75, 47 |
| `test_k33_bookkeeping.py`, `test_k33_interrupt.py` | PASS | 32, 34 |
| `test_u1_flush_direct_mounted.py` plain, `--zero`, `--restart` (fault tree) | PASS | 6, 7, 9 |

No leftover process or mount, no `progress-contract broken` line. As in section 18, none of these opens with `O_APPEND` and no run shows the drain-BUSY wait: both stay unmounted.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/merge-e85ae6164/` (`SHA256SUMS`, itself `4202e8d7e3e3e5061bce8b1b47b6eff1c88dd07d04d8a1998deffa3608447c29`; runner scripts, build hashes in `logs/mount-builds.txt` and `logs/leak-builds.txt`). That copy omits the sanitizer build trees and the mount fixtures' Raft logs (`PRUNED.txt`). `~/efs-k171` on the host is deleted. Reproduce with section 18's commands; `progress_linux.sh` now takes `mutants` and `tsanloop` as their own parts, and `test_k32_entry_count.py` needs no wrapper.

### Gate TSan on `e85ae6164`: the ticket stream binary timed out

**Verdict: PASS on `xorinox` for the shortened case; gcc 11 and the gate host NOTRUN. The evidence says slow, not stuck.** The coordinator's TSan run on `node9900` (gcc 11) failed 1 of 76 entries, `k171_ticket_wait`: the `stream` binary ran past its 10 s limit, after the `ledger` binary had succeeded. Their output shows nothing more, so a hang in that run cannot be excluded.

Reproduced as time alone. Test source `66a9d3721` (before) and the next commit (after), same product source; TSan, gcc 14.3.1, 16 cores; "busy" is that many shell loops beside the run:

| Busy loops | Before: runs, seconds (median, range) | After: runs, seconds (median, range) |
|---|---|---|
| 0 | 25: 6.98, 6.92 to 7.03 | 60: 2.17, 2.16 to 2.22 |
| 16 | 12: 14.1, 13.4 to 14.7 | 40: 3.32, 3.16 to 3.82 |
| 48 | 7: 29.5, 28.8 to 32.6 | 20: 6.59, 5.54 to 7.45 |

No run failed or was still running after 60 s: 53 before (these, 6 alone and 3 under 16 loops with timing prints) and 120 after, plus 10 under 16 loops with the committed script.

**Where the time went** (timing prints around each case and around `refill()`'s two halves): the test's `empty()` retired a full stream of 4,098 tickets from the head, and each retirement moves every later ledger entry, memory that TSan checks byte range by byte range. Alone, the six emptyings took about 4.8 of 7.0 s (0.8 s each); under 16 loops about 10.6 of 13.8 s. The rest is filling the stream six times (0.18 s each alone) and about 1 s of the product's real 20 ms pauses in `another_cause_pauses_and_gives_up`.

**Fix, in the test only:** `empty()` retires from the tail, which moves nothing. No case depends on that order; the head's removal is still exercised by the cases that retire `old[0]`. The 10 s limit, the cases and the product source are unchanged. With ASan/UBSan the binary went from 5.4 to 3.0 s (3 runs each). The `k171_ticket_wait` sanitizer entries pass (TSan 5 s, ASan/UBSan 11 s with their builds), and the pool mutants are 152 of 152 killed.

**The test's other two binaries**, under TSan on `13b495060` (on the gate host `ledger` succeeded and `batch` never ran: the test stopped at `stream`): `batch` 0.06 s alone, at most 0.11 s beside 16 loops and 0.17 s beside 48 (20, 20, 12 runs); `ledger` 0.06, 0.06 and 0.17 s at most (20, 20, 12 runs). No run failed. Logs `/Users/mike/efs-artifacts/k171-change1-20261127/ticket-stream-others/` (`SHA256SUMS`, itself `5dd3be8d629c13eb50d807bb05449ca5be01df6f411ddddb0d8384a853ee2491`; runner `xtk.sh`, series in `others.log`).

**In the product** (by reading, not measured): the removal is the product's, in `settle_forget` and `efs_client_put_release`, one `memmove` of every later entry per ticket under `g_ledger.mu`. Both are on devel `e567dd256` too. An entry is about 240 bytes and the ledger holds up to 65,536, so retiring the oldest of a full ledger moves about 16 MB. How many tickets a mount holds, and what this costs a write, are not measured.

```bash
bash scripts/evidence/k171/ticket_stream_loop.sh <log directory> <busy loops> <runs>    # Linux, from the source root
```

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/ticket-stream/` (`SHA256SUMS`, itself `1f50b8d21a6b87f352c659fdaf31219b3ed85d15850c61dc3d16a668f1cdb1b9`): the timed runs' output, the runner and the timing variant, the "after" series in `after.log`. The per-run seconds of the "before" series were not saved to a file. `~/efs-k171` on the host is deleted.

## 20. Change 1, commit 3: the flush, append lock, unit and COMMIT waits (Nov 27)

**Verdict: PASS on `xorinox` for product source `a92e6427a`: build, unit tests, mutants, the touched sanitizer entries, devel's append tests and five mount tests over loopback TCP on one host. NOTRUN: the gate, gcc 11, a cluster across hosts, RDMA, any mounted `O_APPEND`, and any mount in which a member is silent or restarted during the changed COMMIT wait (`test_k110_barrier_history.py`, which goes through `fsync`, was not run on this commit).** After the review's fixes (product source `c90309e92`, which differs by the ledger change only): PASS on `xorinox` for the parts in [Runs after the review](#runs-after-the-review); the other mount tests, `k153`, `rowloops`, `append_linux.sh` and the progress mutants were not rerun. With [the append identity change](#the-append-identity) (product source `c80a389a5`): PASS on `xorinox` for [those parts and the new ones](#runs-with-the-identity-change), `O_APPEND` mounted over loopback TCP included; NOTRUN: the gate, gcc 11, a cluster across hosts, RDMA. On `4739aeb0c` the tree, the touched sanitizer entries and the mounted `O_APPEND` tests pass, and **a [one-mount stress with 32 appending threads](#runs-on-4739aeb0c-and-the-one-mount-stress) FAILED in 2 of 12 runs (0 of 12 on `6edb2848d`): metadata group 0 stopped applying and `write()` and `close()` failed. Cause not found; not shown whether the identity change makes it reachable.** K171/K172 stay open: the 30 s cap per call and `fsync`'s 60 s stay until commit 5.

Base: `3a929a7a2` (devel `02af2b463` merged into the branch). `a92e6427a` also merges devel `56c751ff9` (K189, no conflict).

| Commit | Content |
|---|---|
| `130119d7f` | Retiring a put ticket moves no other; a completion finds its ticket by object (below) |
| `7da6acb86` | F3: a queued admission writer is renewed by the head's new low. F4: a sender without a scope takes a record for its batch, so a follower has one to follow. F5: the bound in `progress.h` reads seen + B + 2 d + 2 L |
| `566dede00`, `0fc0123d0` | The append lock (64 stripes) and the writeback inode lock are `efs_qlock`: first come, first served; a queued caller ends B after the latest of its start, a release and the holder's progress, clipped by its deadline. The 1 ms trylock poll is gone. Lock stubs refuse a release without a hold |
| `f5be3ffc2`, `6b3ba12ef`, `ad7b3d905` | The held-unit wait follows the writers registered when it starts, behind a unit gate (below). The 20 ms poll is gone (section 19, Q3) |
| `786a442f2` | The append reservation waits on the running publication's record, and its stage queues for the publication slot as a REPORT does, so it overtakes no queued REPORT. A background flush kick with a shorter delay moves the coalescing boundary earlier (section 19, Q2) |
| `a21a8ca3f` | The `fsync` proof also starts B after the last COMMIT answered OK (or after the start); **withdrawn Nov 28**, [below](#the-commit-wait) |
| `30c531c92`, `cbcf719c5` | F6 benchmark |
| `106834d1a`, `67404b8c3`, `248f03715` | Tests only: a link stub, two mutant patterns, a stage-queue case ordered on the queue |

### Departures from sections 14 and 19

- **The append lock is kept across the held-unit wait** (section 14 released it). Appends register no writer and nothing between unit begin and end takes the lock, so the cycle section 14 guarded against does not form, and there is no release hook.
- **Fixed set:** all writers of the inode registered when the wait starts, not only those of the held units.
- **Gate:** while a one-file REPORT in a scope waits, a write of that file that could hold a unit again is refused (any multi-chunk write; a single-chunk write inside a unit). It gives back its report and buffer credits, waits following the REPORT, and starts again. The next snapshot lifts the gate when it holds back none of the file's units. No gate for a whole-mount REPORT or a caller without a scope. If a STALE re-shape finds held units after the gate lifted, the next round raises it again.
- **A scoped caller without a thread deadline** (none in a mount) relies on the flush waits and, from commit 4, the RPC legs.
- **The stage** queued for its slot keeps the append stripe: a pressure drain of another inode on that stripe gets `CONTENDED` while it is queued, at most to the wait's end. No slot holder takes an append stripe (by reading).
- **The COMMIT group wait does not end for lack of progress** (section 14 started the proof B after the last answer): [below](#the-commit-wait).
- **A refused stage ends the write** (the slot wait already ran to its end). Section 19's M2 loop and its uncounted rounds are gone. Cached bytes or units in the way answer `AGAIN`: the loop waits for the writes in the file's units, publishes and enters again, each round counted in the 400.
- **Still polled or counted:** the 100 ms handoff window after a publication is one exact sleep; the receipt window's 1 ms poll is gone ([below](#the-append-identity)); the reserve's `BUSY`/`FOREIGN_OPEN` backoff and 400 attempts stay.
- **Log lines:** `flush-prepare-fail stage=append-lock rc=` BUSY can now mean B without progress of the holder, not only the caller's end. `append-wait` and `append-wait-timeout` also come from the writeback inode lock.

### The longest hold of the append lock

By reading. One hold now covers the data flush, the REPORT and then up to 16 rounds of held-unit wait, held flush and REPORT, all of one closer (the queued writeback jobs are waited for before the lock). The wait and the REPORTs end on lack of progress and at the closer's own end, 30 s until commit 5; after commit 5 there is no wall-clock bound while the holder advances.

The stripe is not the file's: 64 stripes (`APPEND_MU_N`) are shared by unrelated files. A `close()` or `fsync` of another file on the same stripe waits for that hold and fails with `EIO` at its own 30 s end (`flush-prepare-fail stage=append-lock rc=` BUSY; its data stays dirty); an appender's `write()` returns `EBUSY`. With a uniform stripe hash (assumed, not measured), two given busy files share a stripe with probability 1/64 (1.6%); a given file shares one with at least one of the others with probability 10% among 8 busy files, 21% among 16 and 63% among 64; some pair among them shares one with probability 37%, 87% and over 99.9%. **Owed, commit 5 at the latest:** the lock per file, or released across the wait; measure before choosing.

Section 12's signature (`stage=append-lock` after 30,000 ms: other flushes waiting on a stripe held through the held-unit leg) **can still occur until commit 5**: a waiter's own end is 30 s after its entry and the holder may use all of its own. The queue gives the lock in order of arrival but does not shorten a hold. After commit 5 a waiter ends only B without the holder's progress. Not reproduced.

**M1** (section 19, a pressure drain that stays `BUSY`): no code here. By reading, the typed-writer refusals have no source in a mount: nothing in `src/` calls `efs_dcache_bind_writer`, or `efs_client_publication_admit_write`, the one caller of `efs_dcache_admit_lane_write`. Other lasting causes were not walked to the end; not mounted.

### The COMMIT wait

**The proof starts when every COMMIT has ended, or at the reserve before the end, as on devel** (coordinator's ruling and the second static review, Nov 28). Marks are written when devel writes them: a COMMIT that answers before the reserve (about 55 s under the 60 s of a plain `fsync`) gets none.

The group wait (`commit_group_wait`) ends when all COMMITs ended, or at the reserve before the end (a quarter of the time left, at most 5 s; an enclosing scope's earlier end counts). It does not end for lack of progress, inside a wait scope neither. An answered COMMIT is still reported as progress to an operation around it. `stripe_prove` then joins every COMMIT thread before its second pass, so before the call returns.

So a fragment takes its mark when its own COMMIT has ended without an OK, **or** when that COMMIT still runs at the reserve. The second is needed: with one of three members frozen, two durable fragments must take their mark while the call has time, or `fsync` fails where it succeeds on devel (`test_data_commit.c` `slow-proof`, unchanged). A first ruling, to mark only after the member's COMMIT had ended unanswered, was withdrawn for that reason: over RDMA, or with a member that answers the probe while its COMMIT hangs, the COMMIT runs to the call's own deadline.

**Withdrawn:** `a21a8ca3f` also ended the wait B after the last answered COMMIT, and the first pass then marked every open fragment. A healthy member answering between B (30 s) and the reserve (about 55 s under the 60 s of a plain `fsync`) was marked although `fsync` waited for its answer all the same.

**What a mark costs** (by reading, not measured): repair work, not only a flag. It is a Raft command on the stripe's metadata group and a row there. The group leader's rebuild then reads the two other fragments (each half a chunk), recomputes the third, sends it to its member, has it made durable and proposes a second command that clears the mark; nothing on that path asks first whether the member already holds the fragment, and whether its store then writes it again was not checked. Until the clear, `efs-mgmt status` counts the chunk and shows the cluster `DEGRADED`. A mark whose object is superseded is only retired.

**What ends the join** (by reading; no mount with a silent member ran): the COMMIT's job deadline, which is 60 s from the start of the proof, or the calling thread's deadline if that is earlier. `fsync(2)` and `fdatasync(2)` carry no thread deadline at this call (`efs_append_flush_report` restores the previous one before it), so 60 s. A `write()` on an `O_SYNC` or `O_DSYNC` file proves under the write's own deadline, 30 s from its entry until commit 5. A sweep of a full stripe table runs under the deadline of the PUT thread that found it full, if it has one. A COMMIT ends before that deadline only if its connection does. Over TCP the member verdict (K106) cuts the connections of a member that does not answer the probe, after about 6 s, and the second attempt gets none; a member that answers the probe while its COMMIT is stuck is waited for to the deadline. Over RDMA this waiter runs no verdict, and an attempt's receive ends at the deadline or the connection's 30 s, with at most two attempts.

Tests: `test_k171_commit_wait.py` (stepped clock: silence past B, with and without an enclosing scope, ends nothing before the reserve; under a 60 s end a third COMMIT answering at 40 s is waited for, and one that never answers leaves the wait at 55 s; then `test_data_commit.c`'s `EFS_K171_SLOW_MEMBER` case with a 50 ms B: a third COMMIT answering after B is not marked, one that ends unanswered is marked then, one running at the reserve is marked there). Against `data_commit.c` of `7e86df96b` both parts fail: the stepped case ends early, and the slow member is marked (`DDK`, then the assertion that no mark was written).

### The append identity

Added before commit 3 landed (coordinator's ruling, Nov 28), from the review of the K170 fix: `a7cf2a1a4`, and `c80a389a5` for the log line.

**The defect.** An `O_APPEND` `write()` could sleep, for up to its 30 s, holding an operation identity it had not sent: in the wait for its file's append lock (also on devel), for another append's publication, for the file's other writers, or in the queue for the publication slot (new in this commit). A mount issues no identity 16 or more after its oldest unresolved one (`EFS_OPID_REPLY_CACHE`). So after about 15 later operations, every `create`, `open`, `unlink`, `rename`, `link`, `setattr`, xattr change, `flock` and append of the whole mount, on any file, blocked until that `write()` ended, up to its own deadline, or failed with its deadline errno. A local file system makes none of those calls wait for another file's writers.

**The fix.** `append_reserve_offset` takes the identity under the append lock, just before the send, with `efs_client_append_try_begin`, which does not wait (`opid_try_begin`, exported; admission, the window and the meaning of a sent identity are unchanged). The append lock stays held from the function's entry: the wait for it at entry no longer exists, and its retakes after a wait run with no identity. So no unsent identity is held in: the append lock's retake, the publication wait (the 100 ms handoff window included), the wait for the file's writers and the publication that follows it, the queue for the publication slot, and the `BUSY`/`FOREIGN_OPEN` backoff after a probe. A K137 probe's identity ends with its answer, whatever it is (the leader's append queue knows a mount by its client uuid, not by an identity, by reading); the reservation after a clear probe takes a new one.

**No identity free at the take** (`append_identity_take`): the append gives back its stage, then the append lock, sleeps in `efs_client_opid_wait_changed` until an identity ends or its deadline (the change counter is read before the last refused try), retakes the lock and starts its round again. Such a round counts none of the 400 attempts. What bounds the rounds: each follows a sleep that ends only on a change of the identity set (or `efs_client_opid_notify`) or at the deadline, and past the deadline neither the loop nor the lock retake goes on. Without a deadline the sleeps share one second (`opid_begin`'s). A used-up sequence space ends the write at once (the old loop polled it to the deadline). The `write()` then returns `EAGAIN` with nothing sent, and the mount logs `append-no-identity`.

**Sent.** The identity is sent from `sent = 1;` in `append_reserve_offset`, the statement after the take: no call and no exit lies between them. From there it is kept as before: replayed after `BUSY`, fenced after `FOREIGN_OPEN`, abandoned when the write gives up, ended at the one `efs_client_append_end` after the loop. The probe's take, send and end are three consecutive statements.

**What can still hold the window** (unchanged by the ruling, by reading): a **sent** identity goes through the same waits when its reservation answered `BUSY` or its fence was not delivered, and through the abandon's own 10 s. It can close admission to the whole mount for that long, as an unsent one did. A replay needs the identity.

**Limits.** A woken append retakes the lock, passes the publication wait and queues its stage before it tries again, while a namespace operation tries at the wake. Under a window that stays full an append can lose every race and end `EAGAIN` at its deadline. [Measured](#runs-on-4739aeb0c-and-the-one-mount-stress) with 32 appenders on one mount: no call ended that way in a run without the stall below, but calls over 2 s went from 0 to 4 per run to 4 to 42, longest 6.9 s against 2.7 s. `efs_client_opid_wait_changed` sleeps on `CLOCK_REALTIME`: a clock stepped back lengthens that sleep until some identity ends (`opid_begin` rechecks every 50 ms). `efs_client_append_begin` has no caller in `src/` any more and is left in place (`test_append_sequence.py` uses it).

**Test.** [`test_k171_append_identity.py`](../../../tests/test_k171_append_identity.py) (5 s row, in the sanitizer gate): the real loop over the real admission. For each of the four waits sixteen appends, one per file, are parked in it and 48 creates are admitted and ended meanwhile; one sent append parked in each wait keeps its identity and replays it; six cases for the full window (the sleep holds neither lock nor stage, a change between the refused try and the sleep is seen, 1,000 rounds, the deadline, no deadline, a used-up sequence). The lock case parks the retake after the writers' wait; the entry wait of the old code is the same call there. **Control:** with `append.c` of `6edb2848d` the four unsent cases fail with `a create on another file was not admitted: 16 identities held by parked appends`; its full-window cases fail too (it polled instead), and the sent cases pass.

```bash
python3 tests/test_k171_append_identity.py
git show 6edb2848d:src/client/efs_fuse/append.c > <file> && EFS_FUSE_SOURCE=<file> python3 tests/test_k171_append_identity.py    # control: must fail
python3 scripts/evidence/k171/pool_mutants.py 'identity:'
```

### The put-ticket ledger (settling from the head)

`LEDGER_MAX` is 65,536 tickets, 248 bytes each. Every retirement was a `memmove` of all younger entries under `g_ledger.mu`, and `efs_client_put_done` scanned the ledger for each published chunk. Now a retired slot is marked, head and end pass the marked ones, the array is compacted when more than a quarter is retired or it reaches its largest size, and completions use a hash index by object, so a retirement is amortized O(log n): a binary search for each entry of the object's hash chain walked, plus compaction, which moves a ticket a bounded number of times per one added.

**A broken index fails closed** (review of commit 3). If a chain of the index does not lead to a live ticket, the retirement, the completion or the terminal verdict is refused (`efs_client_put_terminal` returns `EFS_ERR_PROTO`, never "absent"), the tickets stay owned and `put-ticket ledger broken` is logged once; an `EFS_FAULTS=1` build aborts there. A refused ticket's stripe is not closed, and a settle pass that retires nothing reports no progress. This mount never retires a ticket behind the broken link.

[`ledger_bench.py`](../../../scripts/evidence/k171/ledger_bench.py), no sanitizer, `xorinox`, microseconds, before (`3a929a7a2`) → after:

| Tickets | Settle 32 at a time from the head: total | one batch, worst | One completion, mean | Settle pass total |
|---|---|---|---|---|
| 256 | 63 → 3 | 16.4 → 0.8 | 0.08 → 0.04 | 61 → 39 |
| 4,096 | 18,313 → 58 | 665 → 1.3 | 1.63 → 0.09 | 13,181 → 637 |
| 65,536 | 5,079,194 → 4,049 | 7,490 → 14.6 | 39.1 → 0.34 | 5,010,701 → 53,903 |

Cost: the array can reach about 81,900 slots (about 20.3 MB, was about 15.7 MB) plus a 1 MB static index. **Typical fill in a mount** (a throwaway print in a copy of the tree, not committed; one host, small fixtures): `grow-b` 2,273 settle passes, mean 2, high water 28; `test_k33_bookkeeping` 73 passes, mean 10, high water 87. The fill of a large-I/O workload was not measured.

The from-the-head case is back: `empty()` of `test_k171_ticket_wait.py` retires oldest first again (`13b495060` had changed it to the tail for TSan time); on `xorinox` that test takes 5 s under TSan and 11 s under ASan/UBSan, builds included. `test_put_ticket_compact.py` gains the retired-slot cases (compaction, order, index by object); its row stays 30 s plain and it is not in the sanitizer gate (run once on `xorinox` plain, TSan and ASan/UBSan during `130119d7f`). The checklist's parked per-batch compaction (P3-C, `a6457a8af`, not in the repository) is superseded by this; P3-C's own gates stay NOTRUN.

### F6: what the wait bookkeeping costs a write

[`write_cost_bench.py`](../../../scripts/evidence/k171/write_cost_bench.py) (`cbcf719c5`, `xorinox`, 3 s a row) repeats the `progress.c` calls one write makes, N threads on N files; only the global `state_mu` is shared. `mutex` is the lock a write took before. The call lists come from reading the code, not from a mount trace; the job row runs the job inline, so it lacks the cross-thread record traffic.

| Calls | No other work: ops/s at 1 / 16 threads | CPU ns/op, 1 / 16 | 16 threads, 20 µs work between writes (~0.8 M/s): mean (p99) ns | 2 µs between: ops/s, mean (p99) ns |
|---|---|---|---|---|
| `mutex` | 220 M / 1,847 M | 5 / 9 | 25 (50) | 7.7 M, 25 (50) |
| buffered write | 32 M / 11.8 M | 31 / 1,211 | 82 (125) | 7.4 M, 89 (125) |
| `O_APPEND` write | 10.9 M / 5.1 M | 91 / 2,821 | 176 (425) | 5.3 M, 969 (6,425) |
| writeback job | 6.6 M / 2.1 M | 151 / 6,848 | 590 (4,325) | 1.86 M, 6,530 (20,100) |

48 waiters watching 48 records that are stamped each millisecond: 932 wakes/s and 0.152 cores, against 0.140 with no waiter. **No code change.** `state_mu` does limit these loops: at 16 threads with 2 µs of work between writes the job calls reach 1.86 M/s where the mutex reaches 7.7 M/s; with 20 µs they keep 774 k of 796 k/s. Leaving it is a judgement without a mount profile: the request rate of a mount was not measured.

### Tests

New: `test_k171_unit_gate.py`, `test_k171_append_handoff.py`, `test_k171_commit_wait.py` (5 s row), all three in the sanitizer gate; cases added to the ticket, append, lock, writeback, REPORT, flush-kick and COMMIT tests; `linehooks.py` adds `slept_until`. [`pool_mutants.py`](../../../scripts/evidence/k171/pool_mutants.py): 189 mutants (183 and six of the broken index); 202 with the identity change's 13.

After the review: `test_write_queue.py` counts released buffers atomically (TSan reported two producers of its stop case, a race in the test since commit 2); `test_put_ticket_compact.py` gains the broken-index cases (a link naming no ticket, a chain that ends early; a second `-DEFS_FAULTS=1` build must abort). The earlier-boundary case of `test_meta_flush_batch.py` now starts only when all four workers are counted asleep to the old boundary, where it waited 20 ms.

**K170's callers.** The refused drain copy and its callers belong to K170's branch. This commit changes three of the four callers, in their waits only: `fuse_unit_begin` registers the unit writer and returns the gated result; `append_publish_burst` carries the publication's watch; `append_reserve_offset` takes the queued lock, waits on the running publication, ends on a refused stage and waits for the unit writers before its unit-row flush. The flush call that receives the refused copy and its errno mapping are unchanged; `efs_fuse_sync_write_result` is untouched. K170's branch changes the same functions, so the two need a merge.

Edited outside this commit's own tests: `test_k170_drain_scratch.py`, the K170 probe `scripts/evidence/k170/open_flush_probe.py`, the K129 mutant script `scripts/evidence/task-gh/k129_mutants_r2.py`, and builds of old drivers that now link `progress.c` (`tests/measure/k55_qualify.py`, `scripts/evidence/an/an_qualify.py`, `scripts/evidence/p3d/run.py`, five files of `tests/review_graph_20261028/`). Already broken on devel and left so: `scripts/evidence/append-tail/repro.py`, `scripts/evidence/k170-append-tail-open.py`, `scripts/evidence/enomem-branches/run.py` (which now also has `efs_qlock` type errors), and the `index` case link of `tests/review_graph_20261028/run.py`.

### Runs

`xorinox` (Rocky 10, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, valgrind 3.26.0, 16 cores), buffered I/O, `git archive` tree under `$HOME`, each run under 300 s. The tree was `a92e6427a`; the three later commits' test and script files were copied in as they were made, and product source is the same in all four.

| Part | Test files of | Result |
|---|---|---|
| `progress_linux.sh` `core` | `a92e6427a` | progress and queue tests plain, TSan, ASan/UBSan, memcheck: PASS, no TSan warning. Its build step **failed** (`test_open_interface` link), fixed in `106834d1a` |
| `make -j16 all`; `test_open_interface`, `test_data_commit`, its index case | `106834d1a` | PASS; warnings only in files this commit does not change |
| `tree` | `106834d1a` | 179 of 179 commands |
| progress mutants | `106834d1a` | 136 of 136 |
| pool mutants | `67404b8c3` | 182 of 183; the survivor (`stage: queued as a write`) killed with `248f03715`'s case (`stage:` 3 of 3) |
| `rows` (with K170 and held-unit mutants), `rowloops` | `248f03715` | PASS, held-unit 24 of 24; 0 failures of 1400 |
| `k153` | `248f03715` | PASS: the x86-redundant fence survives as the script expects |
| [`append_linux.sh`](../../../scripts/evidence/k171/append_linux.sh) | `248f03715` | all rc=0, no TSan warning; `stage_busy_probe`: `rc=-EAGAIN attempts=1 reserve_rpcs=0 waited_ms=0` (its stub refuses at once) |
| five new or changed wait tests, 200 loaded runs each, 32 at a time | `248f03715` | 0 failures of 1000 |
| Sanitizer gate entries touched | `106834d1a` | TSan 28 of 28, ASan/UBSan 29 of 29 |
| Mac (macOS 27.2): 90 client-source harnesses | `a92e6427a` | fail only `test_code_graph` (90 s timeout in this runner), `faults_env_ignored`, `k150_collector`, `put_drain` (the last three PASS on Linux in `rows`) |

Mount tests (`mount_run.sh`; daemons and mounts on `127.0.0.1`, free ports, TCP; binaries built with `EFS_GIT_ID=a92e6427a`, SHA-256 prefixes `efs-fuse` `4e9f200c`, `efs-mgmt` `62b602ab`, `efsd` `239b3e36`, `tests/faults/efsd` `48e4f89f`; U1's fault tree from `248f03715`: `678ddf55`, `a22572b7`, `7aaedca7`):

| Test | Result | Seconds |
|---|---|---|
| `test_k171_close_slow_put.py` | PASS; close's REPORT waited 10,036 ms | 24 |
| `test_k33_bookkeeping.py`, `test_k33_interrupt.py` | PASS | 31, 34 |
| `test_b_geometry.py` `grow-a`, `grow-b`, `full` | PASS; `dcache-flush-fail`/`flush-meta rc=-11` lines only in `full` (quota, expected) | 50, 75, 48 |
| `test_u1_flush_direct_mounted.py` plain, `--zero`, `--restart` | PASS | 6, 5, 9 |

No leftover process or mount; no `progress-contract broken` line in any kept log. None of these opens with `O_APPEND`, so the changed reservation is **unmounted**.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/commit3/` (`SHA256SUMS`, itself `25bf255af6b28da27b1405b6ab20610fc1ab388242b2df6f5cd8562767577b83`); member Raft stores are removed (`PRUNED.txt`). `~/efs-k171` on the host is deleted.

```bash
bash scripts/evidence/k171/progress_linux.sh <logs> <commit> core    # Linux, from the source root; then tree, mutants, rows, k153, rowloops
bash scripts/evidence/k171/append_linux.sh <logs>
EFS_SAN_ONLY="<entries>" EFS_SAN_TIMEOUT=60 EFS_SAN_LOGDIR=<dir> bash tests/sanitizer_check.sh tsan   # then asan; entries: san-entries.txt
python3 scripts/evidence/k171/ledger_bench.py          # run in the old tree and the new
python3 scripts/evidence/k171/write_cost_bench.py 3
make -j16 efs-fuse efs-mgmt efsd tests/faults/efsd EFS_GIT_ID=<commit>      # tree under ~/efs-k171
bash mount_run.sh <name> <tree> env K171_KEEP=1 python3 tests/test_k171_close_slow_put.py
bash mount_run.sh <name> <tree> env EFS_K33_KEEP=1 python3 tests/test_k33_bookkeeping.py    # and _interrupt
bash mount_run.sh <name> <tree> env EFS_B_PHASES=<phase> EFS_B_ARTIFACTS=<new directory> python3 <path>/bgeo_keep.py
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd EFS_GIT_ID=<commit>              # a further tree, for U1
bash mount_run.sh <name> <tree> python3 tests/test_u1_flush_direct_mounted.py --work $HOME/efs-k171/tmp/efs-U1-<x> \
    --out <new directory> --build-root <tree> --source-id <commit>    # and --zero, --restart
```

### Runs after the review

Same host and tool versions, Nov 27 and 28, `git archive` of `c90309e92` under `$HOME`, each run under 300 s. `da6edd68f` changes one test file only, copied in.

| Part | Test files of | Result |
|---|---|---|
| `progress_linux.sh` `core` | `c90309e92` | 14 of 15 steps PASS, build included; `test_write_queue` under TSan **failed** on the race in the test's release counter, fixed in `da6edd68f` |
| `test_write_queue.py` under TSan, 200 runs, 16 at a time | `da6edd68f` | 0 failures, 0 warnings |
| `tree` | `c90309e92` | 179 of 179 commands |
| `rows` (with K170 and held-unit mutants) | `c90309e92` | every step rc=0, held-unit 24 of 24; the one TSan warning its summary counts is the `core` log above |
| pool mutants | `c90309e92` | 189 of 189, 265 s |
| `test_put_ticket_compact.py` plain, TSan, ASan/UBSan | `c90309e92` | PASS: 8, 30, 17 s (its 30 s row is the plain one; not in the sanitizer gate) |
| `test_meta_flush_batch.py` plain, TSan; 800 runs, 32 at a time | `c90309e92` | PASS; 0 failures of 800 |
| the two earlier-boundary mutants, 10 rounds | `c90309e92` | both killed in every round (the test's 10 s limit) |
| sanitizer gate entries touched | `c90309e92` | TSan 28 of 28, ASan/UBSan 29 of 29 |
| `test_k171_close_slow_put.py`, `test_k33_bookkeeping.py`, `test_k33_interrupt.py` (loopback TCP) | `c90309e92` | PASS: 26 (close's REPORT waited 10,045 ms), 28, 34 s; no leftover, no `progress-contract broken` and no `put-ticket ledger broken` line |

Mount binaries (`EFS_GIT_ID=c90309e92`), SHA-256 prefixes: `efs-fuse` `070efc21`, `efs-mgmt` `10b4b691`, `efsd` `c7ef607d`, `tests/faults/efsd` `5c9122b3`. The signature of `settle_forget` changed, so the anchor of `scripts/evidence/p3c/mutations.py` follows it (`6b4fbcea0`; Mac: control passes, 5 of 5 controls killed). The other commands are as above, plus (from the source root, after `core`, which writes `<logs>/cc-thread/cc`):

```bash
seq 1 200 | PATH=<logs>/cc-thread:$PATH TSAN_OPTIONS="halt_on_error=1 detect_deadlocks=0 exitcode=66" \
    xargs -P 16 -I{} sh -c 'python3 tests/test_write_queue.py >/dev/null 2>&1 || echo FAILED {}'
seq 1 800 | xargs -P 32 -I{} sh -c 'python3 tests/test_meta_flush_batch.py >/dev/null 2>&1 || echo FAILED {}'
for i in $(seq 10); do python3 scripts/evidence/k171/pool_mutants.py 'kick:'; done
python3 tests/test_put_ticket_compact.py; EFS_TEST_TSAN=1 python3 tests/test_put_ticket_compact.py; EFS_TEST_SANITIZE=1 python3 tests/test_put_ticket_compact.py
EXTRA_CFLAGS=-fsanitize=thread python3 tests/test_meta_flush_batch.py
python3 scripts/evidence/p3c/mutations.py --out <new directory>
```

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/review/` (`SHA256SUMS`, itself `1cec517ee01c0df24f8c442cc88f6ed982f063d37843bb4773ebbc58bf656c28`; `PRUNED.txt`). `~/efs-k171` on the host is deleted.

### Runs with the identity change

Same host and tool versions, Nov 28, `git archive` of `c80a389a5` under `$HOME`, each run under 300 s; `core` ran on `a7cf2a1a4`, whose files that part tests are unchanged.

| Part | Result |
|---|---|
| `progress_linux.sh` `core` | 15 of 15 steps, build included |
| `tree` | 180 of 180 commands |
| `rows` (with K170 and held-unit mutants) | every step rc=0, held-unit 24 of 24, no TSan warning |
| progress mutants; pool mutants (two halves, 174 and 116 s) | 136 of 136; 202 of 202 |
| `k153`, `rowloops` | PASS |
| `append_linux.sh` (plain, TSan, ASan/UBSan) | 23 of 23 steps, no TSan warning; `stage_busy_probe` `rc=-EAGAIN attempts=1 reserve_rpcs=0 waited_ms=0` |
| `test_k171_append_identity.py`, 400 runs, 16 at a time | 0 failures |
| sanitizer gate entries touched | TSan 29 of 29, ASan/UBSan 31 of 31; the `k171_append_identity` entry ran **without** a sanitizer (the test ignored the gate's flags until `4739aeb0c`, [rerun](#runs-on-4739aeb0c-and-the-one-mount-stress)) |
| `test_k171_close_slow_put.py`, `test_k33_bookkeeping.py`, `test_k33_interrupt.py` | PASS: 26 (close's REPORT waited 10,027 ms), 31, 34 s |
| `test_b_geometry.py` `grow-a`, `grow-b`, `full` | PASS: 55, 70, 48 s |
| `test_u1_flush_direct_mounted.py` plain, `--zero`, `--restart` | PASS: 7, 7, 9 s |
| mounted `O_APPEND`: `test_k137_shared_append.py`, `test_k137_foreign_hold.py`, `test_k129_idle_appender.py`, `test_k129_dead_appender.py`, `test_k142_ordered_wait.py`, `test_k114_false_cut.py append` | PASS: 10, 23, 21, 31, 14, 13 s |
| Mac: `k137_mutants.py` C1 to C11 on `test_append_reserve_budget.py` (anchors of C4 and C6 follow the code) | 11 of 11 killed; its mounted and server mutants not run |

All mounts: daemons and mounts on `127.0.0.1`, free ports, TCP, buffered; no leftover process or mount, no `progress-contract broken` line in a kept log (the six `O_APPEND` tests keep no member or mount log). **No mounted test parks an append in one of the four waits or fills the identity window**, so these runs do not exercise the full-window sleep (the [one-mount stress](#runs-on-4739aeb0c-and-the-one-mount-stress) does). Binaries (`EFS_GIT_ID=c80a389a5`), SHA-256 prefixes: `efs-fuse` `e7a1aba4`, `efs-mgmt` `3357a5d7`, `efsd` `3a724f22`, `tests/faults/efsd` `54858141`; U1's fault tree: `fe1b123c`, `69a2c43d`, `12438c8f`.

Commands are those above, plus:

```bash
python3 scripts/evidence/k171/pool_mutants.py writeback: PUT: stamp: "a refused step" ledger: stream: RPC: admission: batch:
python3 scripts/evidence/k171/pool_mutants.py append: identity: handoff: commit: stage: kick: lock: slots: budget: REPORT: window: entry:
seq 1 400 | xargs -P 16 -I{} sh -c 'python3 tests/test_k171_append_identity.py >/dev/null 2>&1 || echo FAILED {}'
bash mount_run.sh <name> <tree> python3 tests/test_k137_shared_append.py    # and the other O_APPEND tests; k114 takes the argument append
```

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/identity/` (`SHA256SUMS`, itself `981b177d1031dc6ab0bc92a26a0de057a63f06541444b304ede0a1d3848ff67b`; `PRUNED.txt`: build trees and Raft logs removed). `~/efs-k171` on the host is deleted.

### Runs on `4739aeb0c` and the one-mount stress

**Verdict: the parts the landing asks for PASS; the one-mount stress FAILS.** `4739aeb0c` differs from `c80a389a5` in the identity test, in one log string of `append.c` and in README counts. `xorinox` (Rocky 10, gcc 14.3, 16 cores), Nov 28, `git archive` under `$HOME`, each run under 300 s. Binaries (`EFS_GIT_ID=4739aeb0c`), SHA-256 prefixes: `efs-fuse` `3f9a4d57`, `efs-mgmt` `abcc97a1`, `efsd` `d3587991`, `tests/faults/efsd` `71bed0fc`; baseline `6edb2848d` (the head before the identity change): `30c82840`, `6b0075e4`, `06888a70`, `26be4a98`.

| Part | Result |
|---|---|
| `progress_linux.sh` `tree` | 180 of 180 commands |
| sanitizer gate entries touched | TSan 29 of 29, ASan/UBSan 31 of 31; the identity test built with `-fsanitize=thread` and `-fsanitize=address,undefined` (read from its compile line through `CC`) |
| `test_k171_append_identity.py` solo, then 16 at a time | 0 failures in 400 plain, 80 TSan and 80 ASan runs; longest 1.48, 1.83 and 1.95 s against its 5 s row |
| the six mounted `O_APPEND` tests | PASS: 10, 25, 21, 31, 13, 13 s |
| one-mount stress, 32 threads | **FAIL**, below |
| `core`, `rows`, mutants, `k153`, `rowloops`, `append_linux.sh`, slow put, `k33`, `b_geometry`, U1 | not rerun; ran on `c80a389a5` |

**Stress.** Three members (`tests/faults/efsd`, `--quota 1G`) and one mount on `127.0.0.1`, TCP, buffered; `EFS_OPID_TRACE_VERBOSE=1` (set by the driver). 32 threads append 4 KiB records for 45 s: 32 threads exceed the 16 identities of a mount. Server sources are the same in both heads (the diff is in `src/client/`).

```bash
# in a built tree, for each head; EFS_OPID_STATS=1 on the runs named why-* and rate-*; --pause 0 is the shape counted below
EFS_OPID_STATS=1 K137_KEEP=<existing dir> bash scripts/evidence/k171/mount_run.sh <name> <tree under ~/efs-k171> \
  timeout 200 python3 scripts/evidence/task-gh/k137_shared.py --mounts 1 --threads 32 --files 32 --seconds 45 --pause 0
```

32 files, no pause, the two heads in turn; 8 of the 12 runs per head are alternated pairs whose count was fixed in advance:

| Measure | `4739aeb0c` | `6edb2848d` |
|---|---|---|
| runs; runs that failed | 12; **2** | 12; 0 |
| records per passing run | 3,913 to 6,069 | 3,592 to 4,596 |
| calls over 2 s, each passing run | 4, 31, 37, 42, 35, 7, 8, 11, 32, 11 | 1, 1, 0, 0, 1, 0, 0, 4, 0, 1, 2, 0 |
| longest call, passing runs | 2.6 to 6.9 s | 1.8 to 2.7 s |
| slowest thread's records, passing runs | 50 to 86 | 73 to 110 |

With a 50 ms pause (one run each): 5,620 against 4,631 records, no call over 2 s, longest 1.6 against 1.4 s. With 4 files and no pause: 2,268 against 2,278 records, no call over 2 s, longest 1.0 s in both. All PASS.

**The two failures.** Both: group 0 stopped applying and did not resume while its log went on; a sent reservation stayed unanswered as the mount's oldest identity, so the mount admitted none for more than 30 s. No member log has a line that explains the stop. `apply-sleep` waits of 100 ms or more: 724 and 1,579 in the two failed runs, none in any passing run whose logs were kept (the 15 passing `rate-*` runs whole, the earlier ones their tails).

| Run | Group 0 | Client |
|---|---|---|
| `why-head-c` | members 1 and 2 report `applied=14146` from 06:37:44.9 on; commit 14,286 at shutdown, 06:38:32 | no identity taken from 06:37:44 to 06:38:23 (the oldest then 39 s old); 11 `append-no-identity`; 7 `close()` returned `EIO`. My wrapper ended the driver at 66 s, so the `write()` errnos are unknown |
| `rate-src-1` | all three members report `applied=10589` from 06:44:49.3 to the end, 69.6 s; 13 s after the group got its leader | 56 failed calls; the first 12, the only ones printed, are `write()`: 1 `EBUSY` after 18.0 s, 6 `EAGAIN` and 5 `EIO` after 30 s; 9 `append-no-identity`. No data check (the driver then printed `OK` for the skipped check; fixed) |

2 of 12 against 0 of 12 does not tell the heads apart (two-sided Fisher p about 0.5). The cause was found later the same day and is in the server: next section. The failed runs' stores and Raft logs are kept.

**The slow calls** (a throwaway probe, one line per identity take, not committed; two runs of the new head, both in the faster mode of about 6,000 records): 5,306 of 5,942 takes and 5,300 of 5,981 slept; one take slept at most 81 times; 52 and 47 takes waited more than 1 s and 3 and 2 more than 2 s (longest 3.1 and 2.5 s), in runs with 7 and 5 calls over 2 s. So the identity wait explains part of the tail there. The runs of about 4,000 records, with 31 to 42 slow calls, were not probed: **their cause is not shown.** By reading, a woken append retakes the lock and queues its stage before it tries again, so a new arrival can take the freed identity first. Seen on the members, not shown to be a cause: the three runs of the new head with about 4,000 records logged about 18,000 `apply-sleep` waits (over 20 ms) each, those with about 6,000 records 4,400 to 5,400, the base runs 1,400 to 1,900, and the slowest base run (3,592 records) 10,263 (the alternated runs, whole logs).

The driver now counts a failed `close()` as a failed call (before, it printed a traceback and could still say `PASS`; of the earlier runs only `why-head-c` has a traceback), prints the log-line counts over the whole logs, keeps whole logs, and keeps the run directory of a failed run.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/stall/` (`SHA256SUMS`, itself `6288802a6bdbc47bc5c4011da24a575958b8aee727efb0114efd0453ca315ce6`; `PRUNED.txt`). **Kept for the open investigation:** `stall-head-c-work.tar.gz` and `rate.tar.gz` (stores of both failed runs). `~/efs-k171` on the host is deleted.

### The stall's cause: two transactions under one id

**Verdict: FAIL, a server defect that this branch does not fix.** `fill_txid`, `src/meta/txn.c` and `src/meta/append_plan.c` are byte-identical in `55a6483a0`, `6edb2848d` and devel `f4b28bb59`. In POSIX terms: metadata operations of one Raft group stop completing; `write()` returns `EAGAIN` or `EIO` after 30 s and `close()` returns `EIO`; no member applies another entry of that group, and by reading a restart replays the same entry.

**Observed in a third stall** (head, `K137_CAPTURE_AT=90`, captured with every process running; the watchdog pauses processes, so it is not a table run). All three members: `applied=18220` in every status from 90.3 to 101.2 s; commit and last index equal and growing, 18,496 to 18,525 in the first 10 s; term 1, one leader. So the log grows and commits. Thread stacks of the three members, twice, and of the mount, once: no member thread is in apply or in a KV scan and none waits for a mutex; leader threads wait in `host_wait_applied` for later indexes. These stacks come from this run only; the two failures above have none.

**From the three stalled runs' Raft logs.** The first entry group 0 did not apply is a `RESOLVE` (COMMIT) on shard 1 in all three (index 14,147, 10,590 and 18,221). Its transaction id carries 20 `PREPARE`s on that shard: the append cleanup pages of **two files**, 10 records each (inode, cursor, 8 reservations). No earlier resolve of those logs carries more than 10.

| Step | How known |
|---|---|
| A node-issued id is the `CLOCK_REALTIME` nanosecond plus per-node constants (node, `boot_id ^ salt`), with no counter: equal ids mean two calls read the same value | `fill_txid`, `src/server/raft_host.c` |
| Handler threads read it close together: 10 to 13 pairs of distinct ids under 100 ns apart in each stalled run (1,407 to 2,665 ids) | `txid_census.py` |
| RESOLVE builds at most 48 batch items (`EFS_TXN_RESOLVE_ITEMS`) and each committed record costs up to three: 20 records need 60. `append_plan.c` sizes a page for one per id (`APPEND_PRUNE_PAGE`, "fit the resolver's fixed 48-item per-participant atomic batch") | by reading |
| 10 keys under one id resolve; 20 answer `EFS_ERR_NOMEM`, again on a repeat, and all 20 intents stay | `resolve_overflow.c` (memory KV, macOS) |
| `host_apply` passes `NOMEM` up without a log line; `apply_committed` leaves the applied index and tries the same entry again | by reading |

**Shared ids without a stall.** The first failed run holds a second one (`286c533d…`): two transactions with participant sets (1, 868) and (1, 868, 1735), append cursors of two files, 8 records on shard 1. It applied. By reading, a decision then resolves both transactions' records on a shared shard, so one can be committed or aborted by the other's decision, or resolved half prepared. No wrong data was observed.

**What the client has to do to reach it:** appends to different files whose cleanup the leader starts in the same nanosecond. No request that is new in this change is needed. [K175](../k/K175.md) is not this: no reader holds the KV view while apply waits, and apply is not waiting.

**For the owner of the fix (not built, not tested):** make an id unique per node (for example the larger of the clock and the last issued value plus one, which keeps the first word a birth time), and make a resolve that cannot be built stop the member with a line instead of retrying in silence.

```bash
python3 scripts/evidence/k171/txid_census.py <member>/mdraft/log/raft.log [--show <id prefix>]
```

```bash
cc -std=gnu11 -Iinclude -Isrc -ffunction-sections scripts/evidence/k171/resolve_overflow.c src/meta/txn.c src/kv/kv_mem.c src/kv/kv_key.c -Wl,-undefined,dynamic_lookup -o /tmp/k171-resolve && /tmp/k171-resolve
```

### Three sources alternated: devel stalls too

**Verdict: the stall is a server defect of devel; commit 3 is not needed to reach it.** Coordinator, Nov 28: the same one-mount stress alternated over head `55a6483a0` (product source `4739aeb0c`), the previous head `6edb2848d` and devel `f4b28bb59`, at least 30 rounds, a source dropped after two stalls. `xorinox`, Nov 28; binaries built there, SHA-256 prefixes in the order `efs-fuse`, `efs-mgmt`, `efsd`, `tests/faults/efsd`: head `c59f866c`, `057e388a`, `bed0f807`, `aa72642c`; previous `bfaf8ca3`, `67312a3f`, `58a3c34f`, `a615c251`; devel `f2e0931f`, `1cad6204`, `97aaecca`, `215707c7`.

| Source | Runs | Stalls (round) | Passing runs: records, median | calls over 2 s, median / max | longest call s, median / max | Census: runs, with a shared id, shared ids |
|---|---|---|---|---|---|---|
| head | 29 | 2 (14, 29) | 5,736 | 12 / 41 | 3.6 / 5.9 | 26, 15, 27 |
| previous head | 19 | 2 (10, 19) | 4,528 | 2 / 9 | 2.3 / 3.0 | 15, 7, 12 |
| devel | 30 | 1 (24) | 3,955 | 6 / 17 | 2.7 / 4.0 | 27, 12, 23 |

- The census line was added to the driver while the series ran, so rounds 1 to 3 (previous head: 1 to 4) have none. Its "shared" means one node-issued id with two participant sets or the append cursors of two files.
- Shared ids occur on all three sources. A group stops only when one id puts more than 16 records on one shard; the stalled runs hold 20, no passing run more than 16.
- The head writes more records per run, so it starts more cleanup pages. 2 stalls in 29 runs, 2 in 19 and 1 in 30 tell no source apart; no rate is claimed for any of them.

**All five stalls of the series**, captured before anything was stopped (member stacks twice, mount stacks once, `raft status` four times, the last 200 log lines per process; the stalled member is paused only for the stack dump):

| Run | `applied` on all three members | commit = last index, at the trigger and 10 s later | Files sharing the id (inodes) |
|---|---|---|---|
| previous, round 10 | 23,989 | 24,020, 24,041 | `20001`, `f001` |
| head, round 14 | 26,704 | 26,737, 26,755 | `12001`, `f001` |
| previous, round 19 | 6,887 | 6,905, 6,924 | `6001`, `7001` |
| devel, round 24 | 26,102 | 26,133, 26,156 | `14001`, `9001` |
| head, round 29 | 34,679 | 34,720, 34,739 | `16001`, `c001` |

In each: term 1 and one leader, no election; the first unapplied entry is a `RESOLVE` (COMMIT) on shard 1 of an id with 20 `PREPARE`s, 10 per file. No member thread is in apply, in a KV scan or holding a view, and none waits for a mutex; leader threads wait for a read index or for apply to reach an index. So: apply is not blocked on a lock (it fails and, by reading, retries the same entry), the leader does commit, and the log grows. [K175](../k/K175.md) is not this.

```bash
# in screen; each tree built under ~/efs-k171/<tree> with EFS_GIT_ID set, carrying this commit's k137_shared.py and txid_census.py
bash scripts/evidence/k171/stall_series.sh series 2 head prev devel
python3 scripts/evidence/k171/stall_table.py ~/efs-k171/logs/series
```

The series itself ran under an earlier form of the script with the same commands and order (its client outputs are named `s-<source>-<round>.out`: pass `s` as the table's second argument). Logs and the stores of the five stalled runs: `/Users/mike/efs-artifacts/k171-change1-20261127/series/` (`SHA256SUMS`, itself `e225f19dbdd8cc3eec2992f25e4dee738ef636d3789bffa8d2df378574e1f869`), kept for the owner of the server fix; the passing runs' stores were deleted by `mount_run.sh`.

### The identity sleepers leave in arrival order

On `55a6483a0` every identity that ended woke every sleeping append and each ran a round, so the one asleep longest could lose many times (above: up to 81 sleeps in one take). As built (`6c8d2bce6`, `48750c78a`; the coordinator allowed an ordering, not an admission change):

- A sleeper's place is set by its first sleep. After a change (an identity ended, or one that left said so), at most one sleeper leaves: the first in order, when `opid_take_locked`'s two conditions would admit it. One that leaves notifies once it has taken or given up.
- The sleep is on `CLOCK_MONOTONIC` (`pthread_cond_clockwait`; since [section 24](#24-tsan-with-gcc-11-the-identity-sleep-nov-28) `pthread_cond_timedwait` on a monotonic condition). `opid_begin`'s slice, `efs_client_opid_wait` and the K21 wait, all older than this branch, still sleep on the wall clock.
- Not changed: `opid_take_locked`, the slot count, `EFS_OPID_REPLY_CACHE`. This is not a queue in front of the take: an append that is not asleep may take first, and one that has left and then waits for its stripe or a publication holds nobody back (the next change lets the next go).

Unit: `test_k171_append_identity.py` `order`, `room`, `parked`, `gaveup` (18 cases). `pool_mutants.py identity:` kills 19 of 19 (macOS), seven of them on this code (any sleeper leaves; no notify after a take; newest first; several per change; no room test; the window ignored; a sleeper that gives up says nothing; the last survived until `gaveup` was added). The mutant that read the change count after the refused try went with that code. Linux (`xorinox`, build of `48750c78a` with this test at `a97a0f20f`): PASS: `progress_linux.sh tree` 180 of 180, `append_linux.sh` 23 of 23, sanitizer entries TSan 29 of 29 and ASan/UBSan 31 of 31, the identity test 400 plain, 80 TSan and 80 ASan/UBSan runs 16 at a time without a failure, `pool_mutants.py identity: append:` 24 of 24 killed, the six mounted `O_APPEND` tests. The measurement: [below](#the-arrival-order-measurement).

**Criterion for the measurement, stated before it ran.** `6c8d2bce6`..`48750c78a` (`line`) against `6edb2848d` (`prev`), the one-mount stress above, 30 runs each, alternated. Over each source's passing runs: median and maximum of the calls over 2 s per run, and median and maximum of the longest call. `line` is "not worse" if none of the four is above `prev`'s. Runs that fail are counted per source and left out of these four.

### The arrival-order measurement

**Ruling (coordinator, Nov 28): accepted for commit 3 with the verdict below standing.** The longest call is not worse (3.0 against 3.3 s at most, 1.7 against 2.1 median) and the median run has no slow call. The cause of the slower mode's count is owed to commit 4.

**Verdict: FAIL by the criterion above: one of its four figures is above the previous head's** (the most calls over 2 s in one run, 15 against 8). `xorinox`, Nov 28; `line` = `48750c78a` (before devel was merged), binaries SHA-256 prefixes `c73a47c3`, `73a39a8a`, `9848902d`, `0848bc70` (`efs-fuse`, `efs-mgmt`, `efsd`, `tests/faults/efsd`), built with `EFS_GIT_ID=48750c78a`.

| Source | Runs | Stalls (round) | Passing runs | Records, median / max | Calls over 2 s, median / max | Longest call s, median / max |
|---|---|---|---|---|---|---|
| `line` | 30 | 2 (4, 27) | 28 | 5,543 / 5,759 | **0** / **15** | **1.7** / **3.0** |
| previous head | 30 | 1 (30) | 29 | 4,541 / 4,640 | 1 / 8 | 2.1 / 3.3 |

All three stalls are the server defect of the sections above (census: 20 records of two files under one id on shard 1). For comparison only, `55a6483a0` without the ordering, in the earlier series: calls over 2 s 12 / 41, longest call 3.6 / 5.9 s.

**Both sources run in one of two modes**, which the number of records separates; the split was made after the runs and is no part of the criterion:

| Source, mode | Passing runs | Records | Calls over 2 s per run: median (range), sum | Per 1,000 records | Longest call s |
|---|---|---|---|---|---|
| `line`, fast | 15 | 5,481 to 5,759 | 0 (0 to 0), 0 | 0.00 | 1.3 to 1.7 |
| previous, fast | 19 | 4,485 to 4,640 | 0 (0 to 2), 7 | 0.08 | 1.6 to 3.1 |
| `line`, slow | 13 | 3,610 to 3,747 | 10 (6 to 15), 132 | 2.76 | 2.3 to 3.0 |
| previous, slow | 10 | 3,444 to 3,581 | 5 (1 to 8), 46 | 1.31 | 2.2 to 3.3 |

- In the fast mode the ordered head has no call over 2 s and a shorter longest call.
- In the slow mode it has about twice the previous head's calls over 2 s. Over all passing runs: 132 calls over 2 s against 53 (0.99 against 0.43 per 1,000 records).
- What puts a run into the slow mode is **not shown**; it happens to both sources (13 of 28 and 10 of 29 passing runs). Why a slow run has more slow calls with the ordering is not shown either.

```bash
# in screen, trees ~/efs-k171/line and ~/efs-k171/prev built as above
bash scripts/evidence/k171/stall_series.sh series2 0 line prev
python3 scripts/evidence/k171/stall_table.py ~/efs-k171/logs/series2
```

Logs and the stores of the three stalled runs: `/Users/mike/efs-artifacts/k171-change1-20261127/line/` (`SHA256SUMS`, itself `39de1bb89348f25be88aee01dc852894756cebbc29d5b19ba2174cff2a9f0348`; `PRUNED.txt`).

### What commits 4 and 5 still need

By reading; no code for any of it. Items marked review come from the one static review of commit 3.

**Commit 4** (RPC rows, deadline-0 branches, `efs_client_rpc_bounded()`; `inode_rpc.c`, `node_cache.c`): no open design question. Section 13 leaves one trace to do inside it: the data-wait callers of the 8- and 16-attempt caps that stay. One thing to decide in it:

- **The unscoped sender's batch** (review). Commit 3 does not change its RPC: a wait scope sets no thread deadline, the ticket RPC chooses its 8-exchange cap and its socket waits by the thread deadline, no code on that path waits on the scope, and neither caller of `admit_wait_end()` runs while the sender's scope is open. With deadline 0 it had, and keeps, 8 exchanges. What commit 3 adds is the record followers watch, which nothing stamps yet. Section 13 turns `deadline != 0` into `efs_client_rpc_bounded()` (a deadline **or a scope**; no caller in `src/` today), and the ticket RPC is one of those branches. Then, because of the scope commit 3 gives this sender, its batch would lose the 8-exchange cap and end B without progress. Commit 4 either keeps the cap for a sender that took the scope itself, or lists that change.

**Commit 4 or 5, with the other admission stages:**

- **`write()` returns `EAGAIN` at the unit gate** (review; `fuse_unit_gate_wait`). While a scoped `fsync` or `close` of the same file waits for held units, multi-chunk writes of that file, and single-chunk writes inside a unit, now block where they never did. The wait ends B after the latest of its start and the REPORT's progress, or at the write's own end; until commit 5 the write's 30 s comes first. No byte is consumed. A blocking `write()` may not return `EAGAIN`.

- **First item of commit 4, ahead of the rest: a reservation sent when the caller can no longer wait for it** (`append_reserve_offset`; coordinator, Nov 28: its own row, **blocks alpha**; devel `026632195` opens K191, a failed `O_APPEND` write leaving NUL bytes). Measured by the K170 session, not on this branch (`claude/k170-flush-wait` `666849e8d`, which holds the reproducer and evidence page), with all drain buffers held for about 30 s, on devel `56c751ff9` (4 of 4) and on its fix (11 of 11): a `write()` of 1,040,384 bytes on an `O_APPEND` file returns -1 `EIO` after 30.02 to 30.12 s with no byte reported written, and **the file keeps 1,040,384 NUL bytes at that offset**; a later append lands after them and a fresh mount reads the same. All 18 late reservations were cut by the deadline 1 to 25 ms after the send; none had waited in K170's room wait. Taking the identity last does not by itself stop the late send. `append_abandon_identity` runs on its own 10 s, not capped by the caller (`bounded` = 0). To do: **Items 1 and 3 and the write-down of item 2 are done ([section 26](#26-k191-no-reservation-the-write-cannot-wait-for-nov-28)); the server change is not built.**
  1. decide before the send, from the time left, that the caller can still wait for the answer; **a reservation the caller can no longer wait for is not sent**;
  2. a sent reservation whose answer is lost must leave no hole: first say what the server does with an abandoned reservation today (who resolves it as a hole, and when) and what must change so the file does not grow by bytes nobody wrote. A server change is written down before it is built;
  3. a test that fails on devel: force the case, read the file back, assert its size and that it holds no NUL run.

**Commit 5** (entry totals, `EIO` for a blocking write, `SIGKILL`-only interrupts, step 1's `outer` tests):

- **What bounds `fsync`'s proof RPCs once the 60 s goes: ruled by the coordinator, Nov 27.** A bound per proof RPC with no total is not enough: a sweep over N stripes that each time out waits N bounds with no acknowledgement at all. Three things bound the sweep:
  1. one no-progress clock for the whole sweep: it ends 30 s after its last successful answer, and a timeout, refusal or failure never counts as progress;
  2. a fixed set: the stripes are taken at entry; bytes written later are not this `fsync`'s to prove, so a file that keeps being written cannot extend it;
  3. no further proof RPCs to a member once the node verdict marks it down; with members down beyond the promise the call fails with `EIO` 30 s after the last answer.

  The 60 s job deadline of `stripe_prove` and its join before the second pass follow the same rule; the group wait then needs an end of its own for a COMMIT that never ends, and it must end that COMMIT (cut its connection) before it marks, or it marks a running one again. To check there: over RDMA the COMMIT waiter runs no verdict (by reading), so rule 3 needs another source of "down".
- **`fsync()` on a full store with steady delete and refill** (coordinator, Nov 28; K176). A PUT refused as over quota may stamp progress when the member's reclaimed count has risen (the exception in `src/client/progress.h`). With that stamp such an `fsync` runs to its deadline instead of stopping at 128 attempts. Once the 30 s cap is lifted it needs an end of its own.
- **To commit 4, ruled Nov 28:** (a) a sent identity that can no longer end in time holds the mount's identity window for at most the write's 30 s, one 1 s holder query on the foreign-hold path and the abandon's 10 s (about 41 s, by reading): with K191 above; (b) the older wall-clock sleeps of `inode_rpc.c` move to the monotonic clock.
- **From the second static review of the delta since `0c442e115` and of the devel merge** (Nov 28; verdict merge with fixes, the only fix required before landing being the COMMIT wait above; it reports no slot leak, no unidentified send, no lock-order problem, and the merge right):
  - the arrival order's turn is used up when the head leaves the sleep, not when it takes an identity: the head then blocks retaking the stripe, in `append_publication_wait` or in `stage_enter` while later sleepers lie beside a free identity; a failed take gives back the file's FIFO publication slot, so a slept appender queues at the back again; new arrivals take ahead of sleepers. Its reading is that this is the head-of-line wait behind the slow runs (not measured). Use the turn only on a successful take, or let the next sleeper look once the head has left the list;
  - `test_k171_append_identity.py` proves an absence with `usleep(50000)` (`parked_head`), paces with `usleep(10000)` against a real 1 s (`wake_soon`), polls every 1 ms and uses real-clock deadlines: use hold points or the stepped clock;
  - `opid_room_locked` copies the two conditions of `opid_take_locked`: one shared predicate;
  - `ledger_remove` refusing in a product build leaves a ticket that was never sent `putting` for ever (only under a corrupt ledger);
  - `efs_client_append_begin` has no caller: remove it;
  - at the deadline `write()` returns `EAGAIN` with no byte consumed on this path, as on devel: with the errno mapping below.
- **The slow runs under the arrival order** (owed, ruled Nov 28): why runs in the slower mode have about twice as many calls over 2 s with the order ([above](#the-arrival-order-measurement)). First guess to test: a head that left the sleep and then waits for something else. **Can it give its place back while it waits for a stage or stripe?** By reading: its place in the list it has already given back, because it unlinks when it leaves the sleep and keeps only its order number. What it keeps is the change it left on: one sleeper leaves per change, so until it takes, gives up, or another identity ends, no other sleeper leaves although an identity is free, and it takes the identity only after the stripe, the publication wait, the writers wait and the stage. Giving that back needs no new mechanism: `efs_client_opid_notify()` when it is about to block lets the next sleeper look, and the first one sleeps first again if it loses. Not built, not measured; not shown to be the cause.
- **Errno mapping** (K170 session's run): one `write()` returned `EIO` instead of `EAGAIN` when the deadline cut write admission's own report, with nothing written (`efs_fuse/write.c:164`).
- **The identity sleep** has no progress watch, and without a thread deadline it is one second over all rounds: once the 30 s goes, an append on a full window would end `EAGAIN` after one second. Give it the wait's own end.
- **The append stripe** (review): per file, or released across the wait; measure first (above).
- **The queued append stage keeps its stripe** (review): pressure drains of other files on it get `CONTENDED` until the stage ends. **The case of a writer that holds an acceptor slot and waits for cache room only this file's flush can free: at this head it does not form** (by reading). Between `write_accept_begin` and `write_accept_end` a writer does not wait for cache room (`efs_buf_alloc` never waits; without a buffer the writer leaves the bracket). It waits only for the fetch of a base chunk (member replies, a connection, a retry pause) and, for a packed base, for a read buffer from the read headroom, which writes never spend. So it ends: the fetch ends at its own bound and the writer leaves; meanwhile the stage, which follows that writer's record (a fetch stamps nothing), ends `BUSY` B after the holder's last progress or at the appender's own end; the `write()` returns `EAGAIN` with nothing reserved and releases the stripe. **Walk it again on the tree merged with K170**, whose writer waits for cache room while it holds the stage or a publishing burst.

From the review of `ab612c48a` and the K176 review (coordinator, Nov 28):

- **Commit 4:** a background pass looks at the waiter's mark once, after a failed send and before the retry pause. A mark set during that pause costs the waiter one more receive bound (`pwrite()` `EAGAIN` at 30 s, `close()` `EIO`). Look again after the pause, just before the next send.
- **Commit 5:** quota resends of a PUT are no longer bounded by the 128 attempts (`counted--` in `write.c`); in a wait scope without a deadline a member that keeps reclaiming and never has room keeps the PUT resending.
- **Commit 5, to check:** `fsync()`/`close()` return `EIO` when the call's 30 s end cuts a ticket exchange before the "full" verdict (K176). That case goes away with the cap.

**Commit 4, after the wave 151 devel head (K176) is merged** (row K172; coordinator and the K176 session, by reading, not reproduced; built as [section 32](#32-commit-4-write-errno-at-the-unit-gate-on-a-full-store-k172-nov-28)):

- A blocking multi-chunk `write()` (or one into chunks another multi-chunk `write()` is still writing) held by `fuse_unit_gate_wait` while another thread's `fsync()`/`close()` holds new writes back returns `EAGAIN` (`stage=unit-gate`) at its own 30 s end with nothing stored, also on a store that refuses as full, where a local file system waits or returns `ENOSPC`; the gate wait is outside `fuse_write_admit*`, so K176's `ENOSPC` rule does not see it.
- The same hold released late: `fuse_write_admit` takes K176's refusal mark anew on each pass, so refusals heard earlier no longer count and a pass out of time returns `EAGAIN` unless the "full" verdict is final.
- To check with it: K191's `append-late` `EAGAIN` also leaves outside `fuse_write_admit*` (a write that spent its time in admission is what reaches that gate); whether the rename sees it.
- Proposed: take the mark once per call in `efs_fuse_write_run` and `efs_fuse_write_buf_run`, hand it to the pass and to the gate wait's failure, and rename there under K176's condition (a quota refusal reached the mount after the call began and no whole chunk was stored after it; only for `EAGAIN` or an exchange the call's own deadline cut; a fenced session keeps its errno). The K176 session writes the two unit cases under "For K171 commit 4" in its hand-over note (not there yet).

Two items are designed or noted but in no commit's row: the base-chunk fetch ("the write path's reads"; proposed for commit 4) and section 14's fence and unmount checks.

## 21. Devel `b3efcf2b8` merged into commit 3 (Nov 28)

### Conflicts

`03894a982` merges devel `b3efcf2b8` (wave 143: [K188](../k/K188.md), [K192](../k/K192.md)) into `a97a0f20f`.

| File | Resolution |
|---|---|
| `tests/test_append_reserve_budget.py` | both sides' stubs: the identity ones, and devel's `efs_client_append_reserved` |
| `tests/test_pub_units.py`, `tests/unit_block.py` | the unit row structs, which devel moved above the gate in `write.c`, now come from the source with the gate's declarations |
| `src/client/README.md`, `src/client/efs_fuse/README.md` | test counts recomputed: 87, and 18 for `.open` |
| `docs/how-it-works/diagnostics.md` | regenerated |

`write.c`, `open.c`, `open.h`, `append.c` and `client_internal.h` merged without textual conflict. `test_k171_append_identity.py` needed a stub for `efs_client_append_reserved`.

**Where the two changes meet** (by reading; no test forces it): K188's `report_claim_sizes` can hold a whole file's records after the shape step, so a synchronous REPORT answers `AGAIN` with no writer to wait for. Under a wait scope the loop of `report_dirty_ino_complete` then raises the unit gate, and the shape step of the next run lifts it again, in each of at most 16 rounds; a unit write of that file waits during a round's flush. The call ends `EBUSY` after the rounds, as on devel.

### Runs on the merged head

**Verdict: PASS on `xorinox`** for the steps below. Nov 28, Rocky 10, gcc 14.3, 16 cores; `git archive 6cae8a3f0` (product source as in `03894a982`); `EFS_GIT_ID=6cae8a3f0`; loopback TCP, buffered; each step under 300 s. SHA-256 prefixes: `efs-fuse` `4b93720c`, `efs-mgmt` `618d4662`, `efsd` `4ddfa7fb`, `tests/faults/efsd` `1fac55c7`. The build has 5 warnings, the same count as the earlier builds of the branch.

| Part | Result |
|---|---|
| `progress_linux.sh` `core`, `tree` | 15 of 15 and 181 of 181 commands |
| `progress_linux.sh` `rows` | 36 of 36 steps (K170 mutants 37 killed, held-unit 24 killed, no TSan warning) |
| `progress_linux.sh` `k153` | 14 killed, 1 survivor marked expected on x86 (`drop waiter fence (begin)`) |
| `progress_mutants.py`, `pool_mutants.py` | 136 of 136 and 208 of 208 killed |
| `append_linux.sh` | 23 of 23 |
| sanitizer gate entries touched | TSan 29 of 29, ASan/UBSan 31 of 31 |
| `test_k171_append_identity.py`, 16 at a time | 0 failures in 400 plain, 80 TSan and 80 ASan/UBSan runs |
| the six mounted `O_APPEND` tests | PASS: 14, 26, 25, 33, 15, 15 s |
| `k188_flush_after_truncate`, `k192_mknod_burst`, `k188_held_append` `rewrite` and `cut` | PASS: 9, 25, 7, 8 s |
| `k171_close_slow_put`, `k33_bookkeeping`, `k33_interrupt` | PASS: 26, 32, 36 s |
| `b_geometry` `grow-a`, `grow-b`, `full` | PASS: 56, 73, 50 s |
| `get_integrity`, `host_view_spin`, `stage_evict_lru`; `k106_halt_fsync_live`; `k120_flock_resend` `parked`, `granted`, `leader` | PASS |
| U1 plain, `--zero`, `--restart`, client built with `-DEFS_FAULTS=1` | PASS: 7, 6, 10 s |

U1 waits for a fault hook, so a client without it ends `event deadline expired`. The first run used the production build and failed 3 of 3 for that reason, as production builds of `48750c78a`, `6edb2848d` and devel `f4b28bb59` did. The passing three used a second tree of the same commit built `EXTRA_DEFS=-DEFS_FAULTS=1` (`efs-fuse` `2c14f008`, `efs-mgmt` `caddde48`, `tests/faults/efsd` `4eebca5d`). `head_linux.sh` now rebuilds the tree that way before U1; that step was checked once on this tree (`make -B`, then U1 plain PASS) and ran whole in [section 22](#22-the-commit-wait-changed-back-the-runs-nov-28).

NOTRUN: `make test-all` (the gate), gcc 11, across hosts, RDMA, and the one-mount stress series on this head.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/merged/` (`SHA256SUMS`, itself `fab24df71c324bc6b9aa9bc4ce0611d6d90c6dfefaa45fc96843cb83675949f5`; `PRUNED.txt`).

### Reproduce the Linux runs

```bash
# xorinox, tree ~/efs-k171/<tree> from `git archive <commit>`; in screen; each step under 300 s
bash scripts/evidence/k171/head_linux.sh <tree> <commit> unit
bash scripts/evidence/k171/head_linux.sh <tree> <commit> mounted
```

## 22. The COMMIT wait changed back: the runs (Nov 28)

**Verdict: PASS on `xorinox`** for the steps below; the change is in [section 20](#the-commit-wait). Rocky 10, gcc 14.3, 16 cores; `git archive c276403cc` (product source of `480f7ce08`) in a fresh tree; `EFS_GIT_ID=c276403cc`; loopback TCP, buffered; each step under 300 s. SHA-256 prefixes: `efs-fuse` `d5782e8a`, `efs-mgmt` `601bb9fe`, `efsd` `b9eea4ca`, `tests/faults/efsd` `2f77ba66`; for U1, built `-DEFS_FAULTS=1`: `aad94af6`, `712ef476`, `tests/faults/efsd` `f28c3143`. 5 build warnings, as before.

| Part | Result |
|---|---|
| `head_linux.sh` `unit` | `core` 15 of 15, `tree` 181 of 181, `rows` 36 of 36 (K170 mutants 37 killed, held-unit 24), `k153` 14 killed and the survivor expected on x86, `progress_mutants.py` 136 of 136, `pool_mutants.py` 208 of 208, `append_linux.sh` 23 of 23, sanitizer entries TSan 29 of 29 and ASan/UBSan 31 of 31, identity loops 400, 80 and 80 runs without a failure |
| `head_linux.sh` `mounted` | every step PASS: the six `O_APPEND` tests, `k188_flush_after_truncate`, `k188_held_append` twice, `k192_mknod_burst`, `k171_close_slow_put`, `k33` twice, `b_geometry` three times, U1 three times, and now `k35_fsync_degraded` (153 s; member down, degraded marks, `EIO` without proof, death during `COMMIT`) and `k110_barrier_history` (6.6 s inside the test, 10 s for the wrapped step) |
| `test_k171_commit_wait.py` as of `b30241bbc` (adds the two plain-`fsync` cases) | PASS, 1.9 s alone; 16 at a time 200 plain, 80 TSan and 80 ASan/UBSan runs without a failure; sanitizer entries `k171_commit_wait`, `data_commit`, `k171_progress` 3 of 3 under TSan and under ASan/UBSan; `pool_mutants.py commit:` 9 of 9 killed |
| control: `data_commit.c` of `7e86df96b` | **fails, as it must:** the stepped part ends before the reserve (`stays`), and the slow-member part marks the slow member (`!marks`) |
| `tests/test_data_commit`, `tests/test_data_commit_index` | PASS |
| a member halted during `COMMIT`, production binaries rebuilt in the same tree (`b107be2c`, `d61ea7c6`, `f6b16d9e`, `0400b0cc`): `test_k106_halt_fsync_live.py`; `K106_EXPECT_VERDICTS=2 test_k106_inflight_live.py commit` | PASS: 3,548 operations without an error, longest `fsync` 6.2 s; the held `COMMIT` served after 6.2 s |

NOTRUN: the gate, gcc 11, across hosts, RDMA, the other tests of section 21's table (`get_integrity`, `host_view_spin`, `stage_evict_lru`, `k120_flock_resend`: they passed on the merged head and were not rerun), a mount with a member whose `COMMIT` answers between 30 s and the reserve or stays unanswered to it (over TCP the member verdict cuts a halted one at about 6 s), and the one-mount stress.

```bash
# xorinox, fresh tree ~/efs-k171/<tree> from `git archive <commit>`; in screen
bash scripts/evidence/k171/head_linux.sh <tree> <commit> unit
bash scripts/evidence/k171/head_linux.sh <tree> <commit> mounted
python3 tests/test_k171_commit_wait.py
git show 7e86df96b:src/client/data_commit.c > /tmp/commit-old.c   # control, on a host with the repository
EFS_COMMIT_WAIT_SOURCE=<that file> python3 tests/test_k171_commit_wait.py
EFS_SAN_ONLY="k171_commit_wait data_commit k171_progress" EFS_SAN_LOGDIR=<dir> bash tests/sanitizer_check.sh tsan   # then asan
python3 scripts/evidence/k171/pool_mutants.py commit:
```

The loops are `head_linux.sh`'s identity loop with this test's name and `slow member` as the pass line. The control's slow-member part alone: build `test_data_commit.c` with its include pointed at the old file and `-DEFS_WAIT_B_MS=50u -DEFS_K171_SLOW_MEMBER`, linked with `progress.c`.

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/mark/` (`SHA256SUMS`, itself `fc064697d4db7e55a2d1728b9b3ea7a1f3d62c5a5eda83075d8314d13691d2a3`; `PRUNED.txt`).

## 23. The 15-minute K122 run: cause, fix, runs (Nov 28)

**Verdict: PASS on `xorinox`** for the fix (limits and NOTRUN below). The failure: gate of devel `3fb2b260d` plus `2edbaa798` (tree `394e1927b`) on fstor007, `python3 tests/test_k122_late_report.py`, started 14:11:08Z, cut by the gate's own limit (`TIMEOUT after 900s`, exit 124); the same test passed on node9900. The gate kept the test's output (`fail-765.log`, SHA-256 prefix `0e94731c`): `close()` returned `EIO` with 26 copies held, and the second write and `close()` passed before the late copy. The client log has the send answered at 14:24:23.138Z (`slow-ok type=67 attempts=6 status=0`): the 27th copy ran unheld and the resends stopped. At the capture (`ps.txt`: 13:51 elapsed, the test runnable) node 3's log had no `dispatched` line, so the held copies were not yet released; the test printed its step-2 line, and nothing after step 3's waits, before the limit cut it. Captures: `/Users/mike/efs-artifacts/merge-wave146-20261128/fstor007-k122-hang/` (all 16 entries of `SHA256SUMS` verify; the file itself hashes `38fead03d5823787…`, not the `911ea2ee…` first quoted).

### What an application saw

The metadata leader accepted the file's REPORTs and answered none (the test's hold hook). Measured with `k122_order_probe.py --probe` on blocking descriptors, in the order where the background REPORT is first:

| Call, in order | devel and `2edbaa798` | fixed |
|---|---|---|
| `close()` of the first write | `EIO` after 30 s | `EIO` after 30 s |
| second `pwrite()` of the same file, after that `close()` returned | **`EAGAIN` after 30 s** (not allowed for a blocking regular file) | returns the full count at once: the background pass has left by then |
| `fsync()`, then `close()` of it | `EIO` after 30 s each | `EIO` after 30 s each |
| another file: `pwrite()`, `close()` | full count; `EIO` after 30 s | the same |

Nothing was published while the leader was silent; the bytes stayed marked in the client's cache. A `pwrite()` issued while the background pass still holds the file was not measured; by the code it waits until that pass's send ends and then goes on. When the held copies ran, a fresh mount read the newer bytes (the K122 property).

### Cause

- **Sender.** Not `close()`: a meta-flush pool thread, `meta_flush_main` → `efs_client_report_dirty_ino(ino, 0)` → `report_dirty_ino_run`, asked for by `write_accept_end` 10 ms after the write (`419aa90f3`, on devel). Commit 3 did not change that request. `gdb` shows it on devel and on the gate tree; for the fstor007 run it follows from the client log's attempt pattern (no backtrace names the sender there).
- **Hold.** A background pass had no deadline: 8 attempts of up to 16 tries, 30 s a receive, holding the file's publication slot; about 32 minutes by those counts (not run to the end). `close()` waited for the slot and returned `rc=-13`, which `efs_fuse_flush_ino` returns as `EIO`.
- **Why 15 minutes.** The test ended it, not the product. Its wait for the n-th held copy was one regex of n parts joined by `.*`, whose search time about doubles per part (23 copies 5.6 s on the captured node 3 log). Past 30 s the hold was armed too late, copy 27 ran, the second write passed, and the following wait for 26 `dispatched` lines, built the same way, did not finish.
- **Not new in commit 3.** Natural runs on `xorinox`: 88 on devel and 88 on `394e1927b`, all pass, none in this order. With the order forced, devel fails like the gate tree.

### The change (`ab612c48a`)

- A background send (`!sync`, no caller deadline) is bounded by one receive bound, 30 s plus 0.5 ms a record, and a resend keeps the publication id.
- A caller that finds its file's slot held marks the holder (`pub_want_locked`). A background pass whose send got no answer then leaves (`report-yield`); its records stay marked. A `sync` REPORT never leaves for a waiter. The yield also fires on a fast refusal (`BUSY`, `NOT_PRIMARY`, `NO_QUORUM`, `NOT_FOUND`), not only on a silent leader; nothing is lost, the records are marked again before the slot is released and a new flush is queued (review of `ab612c48a`).
- Test, same order of events and same checks: it counts matching lines instead of the joined regex, and fails if more than 3 copies are held.

### Runs

Rocky 10, gcc 14.3, 16 cores, loopback TCP, buffered, three daemons, quota the fixture default. Tree: `git merge-tree --write-tree 3fb2b260d fd40c6866` = `69d8999f73` (one conflict, in the generated `docs/how-it-works/diagnostics.md`, left with markers). `head_linux.sh` gained its K106 steps afterwards (`06c833fc9`). SHA-256 prefixes: unit and mounted `efs-fuse` `d5b1e7e3`, `efs-mgmt` `ceed9dc0`, `efsd` `17c319e0`, `tests/faults/efsd` `54a798c8`; U1 (`-DEFS_FAULTS=1`) `67a908a5`, `f2267a2b`, `fcc9b054`; loops, forced runs and probe (rebuilt, the build time differs) `de10a618`, `116c960a`, `09cebe47`; devel `2fed6ef4`, `8381c1c2`, `4692139f`; `394e1927b` `09d4ef96`, `41d54686`, `ccb406e3`.

| Part | Result |
|---|---|
| `head_linux.sh` `unit` | every step rc=0: `pool_mutants.py` 215 of 215, `progress_mutants.py` 136 of 136, TSan 29 of 29, ASan/UBSan 31 of 31, identity loops 400, 80, 80 without a failure, ten `write.c` unit tests; 5 build warnings, none in `write.c` |
| `head_linux.sh` `mounted` | 35 of 35: five `test_k122_late_report.py` modes (45 to 49 s), five `test_k122_same_chunk.py` modes, K106 `inflight` `commit`, `report`, `reportrewrite` (6.2 s), `test_k106_halt_fsync_live.py` (3,768 operations, no error, longest `fsync` 6.2 s), and section 22's list |
| natural loop, fixed tree, 8 at a time | 96 of 96 pass, 45 to 48 s, one copy held each, **0 runs with a copy held over 40 s after `close()` returned**; devel 88 and `394e1927b` 88: also 0 |
| forced order, old test, devel | 3 of 3 not finished in 120 s, 4 copies held |
| forced order, new test, devel binaries | 3 of 3 fail at 96 s: `4 REPORT copies held; the close is over` |
| forced order, fixed tree | 9 of 9 pass (default 5, `control` 2, `two` 2); one default run held 2 copies and took 78 s, the others 1 copy and 46 to 48 s; 0 late holds |
| forced order, `delta`, `two-delta` | NOTRUN: 4 runs, the order did not form (no REPORT before `close()`); they ran as natural ones and pass |
| devel moved to `e05447ac8` (K199): tree `1f9b251f4b` = merge of it and `0b6a0d15c`; `efs-fuse` `de4c6120`, `efs-mgmt` `5ea0bb5a`, `tests/faults/efsd` `cac52a8b`; 4 build warnings in that three-target build | `test_k122_report_loop.py`, `test_k171_report_wait.py` PASS; forced default 2 of 2 and `control` 3 of 3 pass, 1 copy, 46 to 47 s (a third default run did not form the order, passed); natural 32 of 32, 45 to 48 s, 1 copy, 0 late holds. NOTRUN on this base: the unit, mutant, sanitizer and other mounted steps |

### Limits

- **The first `close()` still fails** in this order, on devel as before: its 30 s wait and the holder's 30 s receive end within milliseconds of each other. One lost reply to a background REPORT on a healthy cluster fails the `close()` that waits behind it.
- A REPORT of many records has a receive bound above 30 s (0.5 ms a record), so a waiter can still time out first; `write()` then returns `EAGAIN`. Also so behind a `sync` holder. For commit 4.
- A background pass that nobody waits for now gives up after its 8 attempts, about 4 minutes (about 32 before). The records stay marked until the next write, `fsync` or `close` of the file.
- **The 70 s rows can be passed.** In this order the holder may leave a moment before the `close()` gives up; the `close()` then sends a second copy with under 0.3 s left, and the test waits its 40 s after that copy. The one default run with it took 78 s. In `control`, `delta` or `two-delta`, whose rows are 70 s, the same would be over the row (not seen: 0 natural runs in this order, 5 forced `control` runs 46 to 48 s). Not sending with that little left is commit 4's rule.
- NOTRUN: the gate, gcc 11, fstor007, across hosts, RDMA, a live leader that answers after more than 30 s.
- While the unit run was going I replaced `head_linux.sh` in its tree; after its last step bash ran one U1 step without the fault build (rc=1, no leftovers). The unit steps had finished.

### Reproduce

```bash
# xorinox; trees ~/efs-k171/k122-<devel|gate|fix> from git archive, built: make -j16 efs-fuse efs-mgmt tests/faults/efsd
bash scripts/evidence/k171/head_linux.sh k122-fix <commit> unit      # in screen, then mounted
TREES="devel gate" bash scripts/evidence/k171/k122_loop.sh <batch> 4           # in screen; fixed: TREES=fix, 8
TREES=fix CMD=<abs>/scripts/evidence/k171/k122_forced.py ARG=<mode> START_S=1 bash scripts/evidence/k171/k122_loop.sh <batch> 3
python3 scripts/evidence/k171/k122_order_probe.py --probe   # from a tree root; gdb of the sender: without --probe
```

devel "new test": a copy of the devel tree with the fixed `tests/test_k122_late_report.py` and `tests/k33_daemons.py`. A run that `timeout` kills can leave its `efs-fuse`; one did (stopped by pid).

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/k122/` (`SHA256SUMS`, itself `0daffec2d9494bdfea8fbf0b8b7bbb868002b0515ff68ea852833b71269e70ec`; `PRUNED.txt`).

## 24. TSan with gcc 11: the identity sleep (Nov 28)

**Verdict: PASS on `xorinox` (gcc 14, with gcc 11's blindness imitated); NOTRUN with gcc 11.** A test-gate failure, no effect on a file system call. The gate of tree `394e1927b` on node9900 (gcc 11.5 and its libtsan) failed `k171_append_identity`: 46 reports in `noslot`, `order`, `room`, `parked` and `gaveup`, the five cases that sleep in the real identity wait. Reports: `/Users/mike/efs-artifacts/merge-wave146-20261128/node9900-tsan/`.

**Cause.** `efs_client_append_turn_wait` slept with `pthread_cond_clockwait`, the only such call in `src`. Inferred (the reports and the imitation below; the library's symbols were not read): that libtsan does not intercept it, so it saw neither the unlock nor the relock inside the sleep. `scripts/evidence/k171/tsan_class.py` over the five report files:

| Reports | node9900 | `xorinox`, old code with the shim |
|---|---|---|
| double lock of `opid_mu` | 5 | 5 |
| data race, both accesses holding `opid_mu`, a side or its history inside the turn wait | 36 | 44 |
| data race, both accesses holding `opid_mu`, no turn-wait frame shown | 4 | 13 |
| other data race | 1 | 1 |
| total | 46 | 63 |

- Two accesses that hold the same mutex cannot race, and a real double lock of this mutex would hang the case; every case ran to its end.
- The one other report, in `noslot`, is the same line pair on both hosts: the main thread reads the sleeper's `reserves` counter, then frees an identity (`opid_end`, under `opid_mu`); the sleeper writes the counter only after it takes that identity under `opid_mu`. The order is real and passes through the relock that the tool did not see.

**Change (`cf8a3fdd1`).** These sleepers have their own condition, `opid_turn_cv`, set to `CLOCK_MONOTONIC` at load (the process aborts if that fails), woken by the two places that broadcast `opid_cv`, and they wait with `pthread_cond_timedwait`. No suppression. Same deadline, same clock. The identity harness slices the new condition; seven other harnesses that slice `inode_rpc.c` declare it. Three mutants added: an end wakes no turn sleeper, a notify wakes none, the condition left on the wall clock.

**The imitation.** `scripts/evidence/k171/clockwait_shim.c`, preloaded into the harness binary alone, forwards `pthread_cond_clockwait` to libc and so past gcc 14's interceptor. Trees: old = `git merge-tree` of `e05447ac8` and `ae7642633` (`d04670de22`), new = of `e05447ac8` and `cf8a3fdd1` (`0a4c2c9f4c`).

| Identity test under TSan | Old code | New code |
|---|---|---|
| plain | 18 cases pass | 18 cases pass |
| with the shim | **fails (66) in `noslot`, `order`, `room`, `parked`, `gaveup`**; 5 double locks, 58 races | 18 cases pass, 0 reports |
| the binary imports a `clockwait` symbol | yes | no |

On node9900, `nm -D /lib64/libtsan.so.0 | grep -E 'cond_(clockwait|timedwait)'` should list `pthread_cond_timedwait` and no `clockwait` (gcc 14's library has both); not run here. On the merged head of section 25 the shim also finds nothing: 18 cases pass, 0 reports, no `clockwait` symbol in the harness or in `efs-fuse`. Shim logs: `shim/` in the evidence directory of section 25. SHA-256 prefixes of the node9900 files: `k171_append_identity.out` `9334c8e8`, its five reports `f82919cc`, `20488a5f`, `53158df1`, `f09fa665`, `82d1f6f2`.

```bash
# xorinox; trees ~/efs-k171/tsan-old and tsan-new from git archive; clockwait_shim.c copied to ~/efs-k171
bash scripts/evidence/k171/shim_run.sh
python3 scripts/evidence/k171/tsan_class.py <report files>
```

## 25. Devel `595b1266d` merged into commit 3 (Nov 28)

**Verdict: PASS on `xorinox`** (NOTRUN below).

Merge `f996fa762` (waves 147 and 148: K199 on the server; K194, in `write.c`, `append.c`, `inode_rpc.c`, protocol 7). Conflicts: `append.c` `append_reserve_offset` (the reserve's content epoch beside the identity state); the stubs of `test_append_reserve_budget.py`; `test_k122_report_loop.py` (devel removed the K188 cases this branch's K171 cases followed); the generated diagnostics page. `test_k171_append_identity.py` takes K194's two signatures. `b6acbeea0` adds the K176 quota exception to the rule in `src/client/progress.h` (no code stamps it on this branch).

`xorinox`, environment as section 23, tree `git archive b6acbeea0`; SHA-256 prefixes: `efs-fuse` `91334a5c`, `efs-mgmt` `91bf4097`, `efsd` `d3065512`, `tests/faults/efsd` `3cf2c008`; 5 build warnings.

| Part | Result |
|---|---|
| `head_linux.sh` `unit` | every step rc=0: `tree` 181 of 181, `pool_mutants.py` 218 of 218 (with section 24's three), `progress_mutants.py` 136 of 136, TSan 29 of 29, ASan/UBSan 31 of 31, identity loops 400, 80, 80 without a failure |
| `head_linux.sh` `mounted` | 35 of 35 rc=0, no leftover process or mount, no `progress-contract broken` line: the `O_APPEND` tests, `k188`, `k192`, `k171_close_slow_put`, `k33` twice, `k35_fsync_degraded`, `k110`, five `test_k122_late_report.py` modes (47 to 48 s), five `test_k122_same_chunk.py` modes, K106 `inflight` three (6.2 s) and halted `fsync` (3,632 operations, no error, longest 6.1 s), `b_geometry` three times, U1 three times (`-DEFS_FAULTS=1` binaries `9495b1da`, `10399b92`, `a264614e`) |
| rebuilt in the same tree (`b0ca8685`, `5418ae5b`, `17cd1ba5`, `c6b0259a`): K194's mounted cases `test_k188_held_append.py` `open closed stale-cut`, `lost`, `relen held` | PASS, 5 to 6 s each (`head_linux.sh` runs them from here on) |
| the same binaries: `test_k122_late_report.py`, order forced (`k122_forced.py`), 3 runs at a time | default 3 of 3 and `control` 2 of 2 in that order pass, 1 copy held, 0 late holds, 46 to 47 s; a third `control` run did not form the order and passed (48 s) |
| the same binaries: natural loop, 8 at a time | 24 of 24 pass, 45 to 48 s, 1 copy held each, 0 late holds |
| the same `unit` part before this merge (tree `0a4c2c9f4c` of section 24; `d01e8c44`, `2c1ee9f9`, `aaab9db9`, `8a35e098`) | all rc=0 but `tree`, 180 of 181: `test_node_probe_exchange.py` failed once among 16 commands at a time (line 214 of its harness, `DECLARES==1` right after a probe was started: by reading the probe thread may have declared already). 20 of 20 pass run one at a time on that tree and 20 of 20 on `d04670de22`; it passes in the merged head's run. Not changed here; this branch does not change the probe |

After these runs one source comment was reworded (`inode_rpc.c`, above `opid_turn_cv`; no code). NOTRUN: the gate, gcc 11, fstor007, across hosts, RDMA, forced `delta` and `two` modes on this head.

```bash
# xorinox, fresh tree ~/efs-k171/<tree> from `git archive <commit>`; in screen
bash scripts/evidence/k171/head_linux.sh <tree> <commit> unit
bash scripts/evidence/k171/head_linux.sh <tree> <commit> mounted
# K122 slice: the tree also reachable as ~/efs-k171/k122-<name>; in screen, once per mode
TREES=<name> CMD=<abs>/scripts/evidence/k171/k122_forced.py ARG=<mode> START_S=1 bash scripts/evidence/k171/k122_loop.sh <batch> 3
TREES=<name> START_S=100 bash scripts/evidence/k171/k122_loop.sh <batch> 8
```

Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/tsan-cond/` (`SHA256SUMS`, itself `a56d471e4afbe287ae4560749bf466ecbde233b9b6a4af803f48b273f608ef06`; `PRUNED.txt`). The run stores and trees on `xorinox` are deleted.


## 26. K191: no reservation the write cannot wait for (Nov 28)

**Verdict: PASS for the forced condition on `xorinox` (client change); K191 stays OPEN.** A sent reservation whose answer is lost still leaves a hole until the server releases it. Item: [K191](../k/K191.md), commit 4, first item.

### What an application saw

One client, healthy cluster, a file opened with `O_APPEND`. A `write()` that had waited almost its 30 s returned -1 `EIO` with no byte reported written, and the file was longer by that write's length, NUL bytes where its data would have been. A `write()` that fails must leave size and content as they were.

### Cause, confirmed

The forced case of K170 (all drain buffers held about 30 s) on unchanged `10056e673`: 0 holes in run 1, 3 in run 2 (three appenders, 1,040,384 NUL bytes each, read back through a fresh mount). A third run with temporary timing marks (not committed) shows where the time goes: the failing `write()` spent 29.70 to 29.98 s in write admission, before any append step, and sent its reservation with 16 to 297 ms left. Five of those were answered, 97 to 130 ms after the send. The one with 16 ms left was cut, abandoned (`retired=1`) and left the hole. 302 reservations of that run were answered in 145 ms at the median, 289 ms at the 99th percentile and 317 ms at most.

### The change

`append_reserve_offset` (`src/client/efs_fuse/append.c`) judges the time left before every reservation it would send: with less than `EFS_RPC_ANSWER_MS` (1000 ms, `efs_client_rpc_too_late()`, `src/client/inode_rpc.c`) nothing is sent. No identity is taken, the append stage is let go, and the client logs `append-late ino= len= left_ms= sent=`.

- Never sent (`sent=0`): `write()` returns `EAGAIN`, nothing to abandon.
- Re-send after `BUSY` (`sent=1`): not sent either; the identity is abandoned and `write()` returns `EIO`, as at the deadline before. A `BUSY` does not say whether an earlier copy applied. If none did, the abandon claims the identity and there is no hole; if one did, the abandon makes a hole where a re-send might have learned the offset.
- No thread deadline: nothing changes.
- Cost: a reservation that would have been answered in the last second is refused now (five of the six late sends of the marked run were answered).

### What stays open

The server turns an abandoned reservation that applied into a hole (`abandon_inner` → `ABORTED_HOLE` → `base_size = off+len`), and so do the close step (`efs_meta_finish_append_close`) and the session fence (`efs_meta_finish_append_fenced`) for an undelivered abandon. A reservation sent in time can still lose its answer. No server code is changed here. What the server must do (by reading at `10056e673`, nothing built or tried):

1. Abandoning an open reservation by its owner **releases** it when it is the file's tail and nothing was published at or past its offset since the grant: row deleted, watermark back to the offset, `base_size` not raised for it, lane append bars moved with it in the same exact-image transaction; if it was the last open row, cursor deleted and bars cleared, keeping the `frontier == watermark` rule of barrier retirement.
2. A row with anything published in its range is never rewound.
3. Nothing is rewound twice: a replayed abandon stays a no-op, a late reserve copy still gets `STALE`, and no reader of a retired receipt's offset (session retirement, prune, catch-up) may take a later grant of that offset for the released row.
4. The close step and the fence follow rules 1 and 2; several unpublished tail rows release from the highest offset down.
5. No lane or catch-up state names a range past the new watermark (`catchup_row` refuses that as `PROTO`).

Rule 1 alone does not cover a row that is no longer the tail: the client releases the file's append lock before it abandons, so a second `write()` of the same mount can reserve behind it. The client must then send no later reservation of that file before the abandon is answered (not built; alone it only adds waiting). A client-side alternative after commit 5: replay the identity until answered instead of abandoning; give-up cases still need the server rules. Longer text with what was not checked: `/Users/mike/Library/Application Support/Claude/side-session-notes/local_f78da5ba-b5e9-4c85-9bfa-66d14d829502/k191-server-needs-20261128.md`.

**What the client gate does not judge.** `append_reserve_offset` is the only caller of `efs_client_rpc_append_reserve` (`efs_client_append_begin` has no caller). The gate judges each such call; a re-send the RPC layer makes inside one call (another leader or member, an identified replay, a new session registration) is not judged.

### Test

`tests/test_k191_late_reserve.py` (`test-long`): the member cannot complete the file's appends, so the second `write()` waits for the first one's publication; the hold is removed 1.05 s before that `write()`'s deadline. The held publication is re-sent every 0.8 s (`rpc_writer_retry_pause`'s longest pause; the probe's client log shows 41 attempts in 29.6 s) and the appender reaches the gate 0.1 s after the answer (the publication handoff), so every phase of that schedule leaves 0.15 to 0.95 s at the gate. The client with the RPC fault hooks (`tests/faults/symlink-replay-client`) drops the second reservation reply. Wanted: `EAGAIN`, nothing sent, another mount reads the first chunk only. The one clock wait is the forced condition.

| Source | Runs | `write()` | Another mount reads |
|---|---|---|---|
| `10056e673` | 4 of 4 FAIL | `EIO` after 29.74 to 29.77 s | 196,608 bytes, NUL run of 65,536 at 131,072 |
| with the change (3 solo runs and the mounted suite's) | 4 of 4 PASS | `EAGAIN` after 29.70 s | 131,072 bytes, no NUL run |
| `10056e673`, hold removed 0.8 s early | 2 of 2 FAIL | `EIO` after 29.73 and 29.74 s | 196,608 bytes, same NUL run |
| with the change, 0.8 s (3 solo runs and one printing the log) | 4 of 4 PASS | `EAGAIN` after 29.70 s where printed | 131,072 bytes, no NUL run |

| with the change (`a593cf817`), 1.05 s, beside load: four at once, an `O_DIRECT` disk writer, 8 busy loops | 12 of 12 PASS | `EAGAIN`, 313 to 339 ms left at the gate | 131,072 bytes, no NUL run |
| `af91becf4` (no K191), 1.05 s | 2 of 2 FAIL | `EIO` after 29.74 s | 196,608 bytes, same NUL run |

Earlier rows removed the hold 0.6 or 0.8 s early (the mounted suites below too). Those leads were shorter than the 0.8 s schedule plus the handoff: the runs passed because the phase was the same each time, and a drifting host could have missed the gate. The committed test uses 1.05 s, prints the gate's lines, and reports a passing build that never reached the gate as `SETUP:`. The load was light (load average 8.2 at most on 16 CPUs).

Unit: `test_append_reserve_budget.py` runs the real gate on its stepped clock (floor, exact boundary, no deadline, re-send, after an identity sleep); `test_append_stage_order.py` checks the stage is let go; the identity harness's short-deadline case now sleeps 200 ms above the floor. `pool_mutants.py` has four K191 mutants.

### Runs (`xorinox`: gcc 14.3.1, Python 3.12.15, 16 CPUs; three members and two mounts on one host, TCP on loopback)

Tested source: tree `478df4e66140cc34084e54c1552d522cf214c20f` (`10056e673` with this change's `src`, `tests`, `Makefile` and mutant script; `head_linux.sh` copied after). The committed test differs from it in the hold lead, the `SETUP:` prefix and one printed line; the 1.05 s runs used the committed file.

| Run | Result |
|---|---|
| unit: build, core, tree, rows, K153, append and 10 more unit binaries | all rc=0 |
| mutants: progress, pool part 1, pool part 2 (with the four K191 ones) | 136/136, 92/92, 130/130 killed |
| progress test and loop test: plain, ThreadSanitizer, AddressSanitizer | rc=0 |
| mounted: 38 steps, among them `k191_late_reserve` (38 s, the 0.6 s file), K171, K188, K137, K129, K142, K122, K106, U1 | 38 of 38 rc=0 |

Binaries, SHA-256 prefixes. Suite build: `efsd 36dc027a`, `efs-fuse 41228cb1`, `efs-mgmt 4cb50b5c`, `tests/faults/efsd 1fcd06e6`. 0.8 s runs, with the change (same tree after the suites rebuilt parts of it): `efsd 36dc027a`, `efs-mgmt 85a7a31a`, `tests/faults/efsd 4134c563`, `symlink-replay-client 9631a2d0`. Unfixed: `efsd 8aedde7a`, `efs-mgmt 599e1b0f`, `tests/faults/efsd e2588024`, `symlink-replay-client 585eb58f`. K170 forced case, unfixed: `efs-fuse 8cc0986b`.

Raw text logs, run drivers and the temporary trace patch: `/Users/mike/efs-artifacts/k171-change1-20261127/k191/` on the Mac (`k191-forced-and-red-green-logs.tar.gz` `2789dde4`, with the load runs; `k191-suites-logs.tar.gz` `2e2dbd5d`, `SHA256SUMS`). Sanitizer build trees were not kept.

**Merged head** `eb0666a3c` (this change on devel `af91becf4`, wave 149; the only source difference from devel is this change), same host and `head_linux.sh`: unit 24 of 24 steps rc=0 (mutants 136/136, 92/92, 130/130; ThreadSanitizer, AddressSanitizer, loops), mounted 38 of 38 rc=0 with the 0.8 s version of `k191_late_reserve` (39 s, `EAGAIN` after 29.70 s). Binaries: `efsd 0e91b431`, `efs-fuse a43d317b`, `efs-mgmt 0fdd886a`, `tests/faults/efsd 386c7b4f`, `symlink-replay-client 6dbed4b7`. `server_raft_host_append`, `abandon_inner` and `meta_apply/append.c` are unchanged from `10056e673`, so the server rules above stand. Logs: `k171m-merged-suites-logs.tar.gz` (`88121dfb`) in the same directory.

Load runs: `scripts/evidence/k171/k191_load.sh`. Binaries, with the change: `efs-mgmt 19d3b790`, `tests/faults/efsd 0d0562cb`, `symlink-replay-client e3e6e391`; `af91becf4`: `2a8c8eb3`, `7b12c95e`, `d93cf14d`.

Not run: `make test-all`, `node9900`, `fstor007`, RDMA, and the new test inside a real gate pool.

### Reproduce

```bash
# xorinox, fresh tree ~/efs-k171/<tree> from `git archive <commit>`; in screen
bash scripts/evidence/k171/head_linux.sh <tree> <commit> unit
bash scripts/evidence/k171/head_linux.sh <tree> <commit> mounted
# the test alone
make -j16 efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client && timeout -s INT -k 15 120 python3 tests/test_k191_late_reserve.py
```

The forced case of K170 is its driver `scripts/evidence/k170/open_flush_mounted.py` of branch `claude/k170-flush-wait` (`666849e8d`, SHA-256 `59e11142`), on `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt`: `timeout -s TERM -k 15 270 python3 open_flush_mounted.py run --tree TREE --arm head --attempt N --out OUT --work DIR --port-base 19100 --hard-mib 128 --drain-mib 32 --per-shape 4 --pulse 2 3 --no-kick --trace --readback`. Whether a run forces a late send is chance (K170: 4 of 4 on `node9900`; here 2 of 3).

## 27. Commit 4, first items (Nov 28)

K191 ([section 26](#26-k191-no-reservation-the-write-cannot-wait-for-nov-28)) is the first item. The others, all client only. What is not built is [listed below](#commit-4-not-built).

### A background REPORT and a waiter (`0533d4a42`)

A caller that started to wait during a background REPORT's retry pause waited for one more send, up to its receive bound (`pwrite()` `EAGAIN` at 30 s, `close()` `EIO`). The pass now looks again after the pause and leaves before that send. Also removed: `fuse_unit_begin`'s `append_held` branch, the one place that could still return `ENOMEM` to a writer; `O_APPEND` never reaches that function.

### No first REPORT with too little time left (`b2d39883a`)

- **What an application saw** (forced K122 order): the first `close()` failed with `EIO` after sending a second copy of a REPORT with under 0.3 s left to hear the answer.
- **Rule.** A REPORT that spent at least one answer time behind another publication of the file, and has less than that left, sends no first copy. One line, `report-late`; the records stay marked. Narrower than the reservation rule on purpose: judging every short deadline would stop the 1 s idle publication (`append_publish_idle`) from ever sending, and would fail an `fsync()`/`close()` that a healthy leader answers in time.
- **Cost.** In that state `fsync()`/`close()` return `EIO` with nothing sent, and `truncate()`/`utimens()` can return `EBUSY` (they could already, by `report-slot-timeout`). The answer time is `EFS_RPC_ANSWER_MS` (1,000 ms), reused from the reservation rule; it is not measured for REPORT.
- **`write()`.** `BUSY` from the publication before a unit or before an append reservation consumed nothing and came back as `EBUSY`; now `EAGAIN`.
- **Not changed, waits for the wave 151 head:** the errno at `efs_fuse/write.c:164` (K176 rewrites those lines). The rule to apply: rename to `EAGAIN` only when the call's own deadline cut the report and nothing was consumed, keeping `ENOSPC`; a fenced session and members down keep `EIO`; `EIO` for a blocking write stays commit 5. The not-sent case already ends `EAGAIN` by the rule above. After the K176 merge it is still not built: [section 32](#32-commit-4-write-errno-at-the-unit-gate-on-a-full-store-k172-nov-28).

### A sent append identity and the two long waits (`b46d9deff`)

- **What an application saw** (by reading, not reproduced): a `write()` on an `O_APPEND` file whose reservation answered `BUSY` kept the request identity through the wait for a running publication, and through the wait for the file's other writers and the publication after it. Once 16 later identities were issued, every create, rename and other append of the mount stopped, for up to about 30 s.
- **Change.** Before those two waits the identity is fenced (the K137 form) and freed when no copy had applied; an applied copy or an undelivered fence keeps it. It also ends before the 1 s holder query (since [section 28](#28-k191-the-client-half-of-the-release-nov-28) only when its abandon was answered there; an unanswered one stays owed through the query). Cost: one Raft entry per such wait.
- **Still held** (a `shortcut:` comment in `append.c`): across the retake of the append stripe, across the queue for the publication slot, and during the 10 s abandon of a failed write. A fence there would cost a Raft entry on every `BUSY` replay.
- **Found in K191's change and fixed here:** a write that ended "no time left to send" after a foreign refusal whose fence was not delivered forgot the refusal (no `append-foreign-open` line).

### The clock of the identity sleeps (`98a4262ab`)

Three sleeps of `inode_rpc.c` waited on the wall clock: set back, each sleep stretched until some identity ended. They use the monotonic clock now. `test_k171_append_identity.py` no longer paces with timed sleeps; its old "parked" proof broadcast a condition nobody was on and so proved nothing.

### A wait scope ends the data RPC loops and the identity sleep (`9c53a24a8`)

- **What changes for an application.** In a wait scope these loops no longer count attempts and no longer stop after a fixed time: they end B (30 s) after the later of their start and the operation's last progress, or at the scope's or the thread's deadline, whichever is first. Only an accepted answer is progress. In a mount every data call still has its 30 s or 60 s deadline (commit 5 lifts them), so two things differ there: the chunk map no longer stops a scoped thread at 16 attempts (it asks until B or the deadline), and under a deadline further than B (`fsync()`'s 60 s) a loop with no progress for B now ends there. No mounted run forces either case.
- **Found while verifying, fixed:** without its cap the chunk map retried a "not the leader, ask X" answer at once, so two members naming each other would spin until the wait ended. From the 16th attempt on it pauses before such a retry too (`test_getchunks_budget.py`; the test fails without the fix). The two inode ladders retry a named leader at once, as they did under a deadline before; not changed.
- **Converted:** the two inode ladders, the session command, the PUT ticket, the degraded mark, the chunk map, and the admission sleep for a request identity (before: one second without a deadline). The append identity sleep gets B in a scope, started again each time an identity ends.
- **Unchanged:** a caller without a scope keeps 8 or 16 attempts and the one second. The ticket admission sender takes a scope only so that queued callers can follow its record (`follow_only`); its batch keeps the 8 exchanges (the choice section 20 left open).
- **Overshoot:** the pause between two attempts is clipped by the thread deadline only, so in a scope without one a loop can pass B by one pause (800 ms at most).

The caps that stay, and who calls them for data (by reading):

| RPC (attempts) | Data callers | What the cap's end gives |
|---|---|---|
| publication (8) | `publication_writeback.c`, which only tests call | none in the product |
| lane writer view and bootstrap (8) | `efs_client_rpc_writer_admission_view`, which has no caller | none |
| writer view (8) | the repull check in `write.c` | `BUSY`, an ordinary repull or replay; no error to the application |
| chunk map (16) | ticket admission (`file_generation`), the map pull in `ops.c`, the `fsync` proof (`efs_client_rpc_object_live`), `open.c` | removed for a scoped thread, in the callee; `open()` is not a data wait |
| query snapshot (16), session revoke (8) | not data | unchanged |

### The head of the arrival order: measured, not built

Question (section 20): is the slower stress mode's longer wait caused by the woken head keeping the order's turn while it waits for something else? Tree `98a4262ab` plus a probe patch that is not committed; 8 runs of `scripts/evidence/task-gh/k137_shared.py --mounts 1 --threads 32 --files 32 --seconds 45 --pause 0`, all PASS. A "take" is the head from leaving the sleep to holding an identity.

| Run | Records | Calls over 2 s / longest | Takes | Take p99 / max (ms) | Head hold, sum (s) | of it: stripe retake / publication wait / stage (s) |
|---|---|---|---|---|---|---|
| 1 | 5711 | 0 / 1.3 s | 3900 | 229 / 375 | 41.6 | 41.3 / 0.001 / 0.044 |
| 2 | 3634 | 8 / 2.4 s | 2340 | 384 / 734 | 33.0 | 32.9 / 0.001 / 0.012 |
| 3 | 5504 | 0 / 1.7 s | 3625 | 220 / 632 | 34.5 | 34.3 / 0.003 / 0.031 |
| 4 | 5812 | 0 / 1.6 s | 3999 | 223 / 382 | 41.8 | 41.6 / 0.001 / 0.042 |
| 5 | 5738 | 0 / 1.4 s | 3874 | 227 / 422 | 36.9 | 36.7 / 0.001 / 0.039 |
| 6 | 5646 | 0 / 1.6 s | 3811 | 227 / 430 | 38.5 | 38.3 / 0.000 / 0.051 |
| 7 | 5699 | 0 / 1.5 s | 3883 | 196 / 455 | 37.2 | 36.9 / 0.001 / 0.056 |
| 8 | 5435 | 0 / 1.6 s | 3654 | 252 / 680 | 37.2 | 37.0 / 0.002 / 0.042 |

- The head's hold is the retake of the append stripe, nearly all of it. Publication and stage are not it.
- The slow run has fewer and longer takes and no larger sum than the fast ones: consistent with the whole run being slower. Over 45 s the sum is under one of the 16 identity slots left idle.
- **Verdict: the head-of-line wait is not shown to be the cause; nothing changed.** Giving the turn back before blocking (`efs_client_opid_notify()`) would need its own comparison. One slow run of eight; the cause of the slower mode stays unknown.
- Binaries, SHA-256 prefixes: `efs-fuse 52251f1a`, `efs-mgmt 87d2b81a`, `tests/faults/efsd 4b425aac`.

### Removed (`13ec0ec86`)

`efs_client_append_begin` had no product caller. `test_append_sequence.py` now runs `efs_client_append_try_begin`.

<a id="commit-4-not-built"></a>
### Commit 4: not built

| Item | Why not |
|---|---|
| Receipt lookup with its own bound B, and asking the next member after 2 s while still listening (sections 13 and 14) | Ruled Nov 28 and built: [section 35](#35-commit-4-the-rulings-of-nov-28-and-the-receipt-lookup) |
| Member connection pool wait (`node_cache.c`, 5 s) in arrival order | Ruled Nov 28: commit 5. First the two lost wake-ups behind the 50 ms slices (`shortcut:` in `node_cache.c`): arrival order, measured before and after against a criterion stated first; only then may the 5 s bound follow the scope. Commit 4 changes neither |
| Session start's wait (own 30 s end, 1 ms poll) | Dropped by ruling, Nov 28: in a mount no application call reaches it ([section 30](#session-starts-wait-not-built-by-reading)) |
| Untimed `writeback.c` waits without a deadline | left: each ends with the jobs it waits for |
| The 400-attempt reservation loop of `O_APPEND` | unchanged |
| Append stripe per file or released across the wait; the queued stage keeping its stripe, and the walk of that case on the K170 tree | not built, not walked again |
| One predicate for `opid_room_locked` and `opid_take_locked` | a shared helper has to be added to every harness that slices `opid_take_locked` |
| A refused `ledger_remove` leaving an unsent ticket `putting` | only under a corrupt ledger |
| K172's end-of-call errno and the mapping at `efs_fuse/write.c:164`, with the unit gate's `EAGAIN` | the unit gate and the per-call mark are built after the K176 merge, the mapping is not: [section 32](#32-commit-4-write-errno-at-the-unit-gate-on-a-full-store-k172-nov-28) |
| Base-chunk fetch; section 14's fence and unmount checks | in no commit's row |

### Runs (`xorinox`: gcc 14.3.1, Python 3.12.15, 16 CPUs; three members on one host, TCP on loopback)

| Source | Run | Result |
|---|---|---|
| `b2d39883a` | mounted: `k191_late_reserve`, `k137_shared_append`, `k137_foreign_hold`, `k129_idle_appender`, `k129_dead_appender`, `k142_ordered_wait`, `k188_flush_after_truncate`, `k171_close_slow_put`, `k188_held_append-k194`, five `k122_late` modes | 14 of 14 rc=0 (9 to 49 s each) |
| `b2d39883a` | forced K122 order: default, control, two-copy, and 16 more | every run whose order formed passed (20 of 25); 5 runs rc=3, order not formed; every run one failed close, one hold, no late hold, 45 to 48 s. One run logged `report-late ino=4097 recs=1 waited_ms=29999 left_ms=1`: the order that sent the second copy |
| `98a4262ab` | build, and `test_` k171_append_identity, append_sequence, create_request, create_retry_ack, lease_admission_lock, lease_request, opid_admission, u4_wait_owner, append_reserve_budget, append_stage_order, append_prepared, k122_report_loop | all rc=0 |
| `98a4262ab` | `pool_mutants.py identity: append: REPORT: errno: K191:` | 71 of 71 killed, among them the two realtime-clock mutants (they cannot die on macOS) |

Binaries of the `b2d39883a` runs, SHA-256 prefixes: `efs-fuse 0b7e8217`, `efs-mgmt ab9f5d39`, `tests/faults/efsd 7a11de2c`, `symlink-replay-client e6471547`.

Limits: one host, loopback TCP. `b46d9deff` has no run that forces its two waits on a mount; its evidence is the unit cases and mutants. Not run: `make test-all`, `node9900`, `fstor007`, RDMA, gcc 11.

## 28. K191, the client half of the release (Nov 28)

The server part (K191, branch `claude/k191-append-release`, not on this branch) releases an abandoned append reservation, so that the failed `write()` does not lengthen the file, only when the abandon arrives while the range is still the file's last reservation and before the last close resolves it. Its design asks four things of the client (C1 to C4). Built here, client only, no wire change (`d805100f8`).

### What an application sees

All on one file opened `O_APPEND`, after a `write()` that returned -1 `EIO` because its reservation got no answer and the abandon was not answered within its 10 s.

| Call, while the abandon is owed | Before | Now |
|---|---|---|
| `write()` of that file, any thread of the mount | reserves behind the abandoned range, which then reads as NUL bytes | waits to the call's deadline, then `EAGAIN` with nothing sent (since section 33 a write that has sent holds the file, so it cannot be the one waiting) |
| `close()`, last descriptor | returns; the lease CLOSE goes out and the server resolves the range as a hole | returns as before; no lease CLOSE of the file is sent |
| `open()` of that file after the last close | waits for the CLOSE | waits up to 30 s, then `EBUSY` |
| controlled stop | passes | refused (`stop-refused`, `ownership-rc` busy) |
| unmount | session revoke | the revoke ends what is owed; destroy first joins the worker, so it can wait out a send in flight (up to 10 s) |
| other files | | unchanged until the window below fills |

Nothing in this table shows "no NUL bytes" on a mount: that needs the server part.

### The change

- The identity is owed from the moment the write gives up and abandons. It is not ended (never ACKed) until a verdict. It is registered under the append stripe only where the reserve loop still holds it; the endings through the retry pause, the publication wait or a failed relock register without it (most `BUSY` endings; see "Reserved behind" below).
- The abandon cannot be shut out by the window it pins. By reading: it is sent under its own sequence with ack = lowest pending - 1, and the session admission before it, and the resend on `UNREGISTERED` (`efs_client_session_admit`, `efs_client_rpc_publication_session`), send session commands that carry no operation sequence and take no identity position.
- Verdicts: `EFS_OK`, `EFS_ERR_FENCED` or a fenced session, `EFS_ERR_INVAL`, `EFS_ERR_PROTO`, and `EFS_ERR_NOT_FOUND`. The last is not in the design note's list: by reading, the abandon answers it when the file's row is absent after the leader's read barrier (an unknown session is mapped to `UNREGISTERED`), so nothing can be published into it, and retrying it would hold the identity for the life of the mount. Not every row lookup under the abandon was read; another one answering it would leave the hole of before. Everything else is sent again.
- Sender: the write itself for the first 10 s, as before; then one worker thread, each send under the same 10 s, with the write's own backoff (2 ms doubling to 100 ms) between rounds. Not the lease retry pass: its share would have cut each send to 250 ms. One line when it is answered, one every 30 s while it is not (`append-abandon-answered`, `append-abandon-owed`).
- A reservation, a re-send included, is not sent while the file is owed. The waiting write holds no stripe, no stage and no unsent identity; a sent one is fenced first as before the other long waits. The wait is on the answer (no poll) and counts no attempt.
- A reservation granted past the largest chunk index (`EFBIG`) is abandoned too (the design note's last line).

### The cost: one identity position of the mount

An owed identity is one of the mount's 16. Once 15 later ones were issued, no create, rename, append or lease change of the whole mount is admitted until the abandon is answered. Before this change the identity was ended after 10 s. A retained lease CLOSE or an unproved CREATE already holds a position the same way. With one metadata group unreachable this stops operations on the other group too (it matters from 6 members on). The design's C4 forces it without a wire change: an ACKed identity cannot be abandoned. A way out needs the server to accept an abandon for an acknowledged identity, or a window per group: **needs a ruling**, nothing built.

### What remains

- **Reserved behind before the hold** (closed in [section 33](#33-k191-c2-a-write-holds-its-file-from-its-first-send-nov-28), which also found that the Linux kernel does not let it happen). While write A is still retrying its reservation (the stripe is free between sends), or after A gave up and before its entry is registered (where A does not hold the stripe), write B of the same file can reserve behind A's applied copy. A's later abandon then finds a later reservation and the server writes a hole. C2 starts at the abandon; closing this needs the file held from A's first send, which serialises appends behind a slow reservation.
- Another mount is held off by the server (`OPEN` rows), not by this change.
- **One worker, one send at a time.** Each owed abandon whose group does not answer takes its 10 s of the round, so a deliverable one behind it can wait 10 s per such entry. The unit case "holds back no other" uses refusals that answer at once.
- `EFS_ERR_NOT_FOUND` as a verdict goes past the design note's C1. If another lookup under the abandon answers it for a file that exists, the outcome is the hole of before.
- A controlled stop refused only for an owed abandon prints `retained-releases=0` with a busy `ownership-rc` (`release.c`, not changed): nothing in `stop-refused` names the abandon; the `append-abandon-owed` line does.
- A worker thread that cannot be created leaves the file owed until another abandon goes unanswered and starts it.
- **The lease CLOSE after a failed flush** (the design note's question). By reading: `efs_fuse_release_ino` sends the lease CLOSE without looking at any flush result, and the mount keeps the dirty bytes. No comment or page states this as intended. The server design keeps the hole for a live owner because of it. Not changed: holding the CLOSE while bytes are dirty would keep the lease, and with it the collection of an unlinked file, as long as publication fails. Whether late bytes are accepted into a range holed this way was not checked.

### Tests

| Test | What it holds |
|---|---|
| `test_k191_owed_abandon.py` (new; the real table and worker over the real `progress.c`) | not ended before a verdict; every other answer re-sent under 10 s; one abandon refused at once holds back no other; waiters woken by the answer, ending at deadline or B; fence; 16 at once; destroy joins the worker and ends nothing |
| `test_append_reserve_budget.py`, `test_append_stage_order.py` | owed under the stripe where the loop holds it; the send gate, re-sends included; no stripe, stage or unsent identity through the wait; no attempt counted; the `EFBIG` abandon |
| `test_fuse_lease_retention.py` | no CLOSE of an owed file, no turn in the retry pass, no wait for an identity position, `open()` waits, the pass answers busy |
| `pool_mutants.py "K191:"` | the mutants of both, with section 26's |


### Runs of sections 27 and 28 (`xorinox`: gcc 14.3.1, Python 3.12.15, 16 CPUs; three members on one host, TCP on loopback, buffered)

[`head_linux.sh`](../../../scripts/evidence/k171/head_linux.sh) `<tree> <commit> unit`, then `mounted`, in a tree made with `git archive` under `~/efs-k171/` (each step under 290 s).

| Source | Run | Result |
|---|---|---|
| `98a4262ab` | build; `k191_late_reserve`, `k137_shared_append`, `k137_foreign_hold`, `k129_idle_appender`, `k129_dead_appender`, `k142_ordered_wait`, `k188_flush_after_truncate`, `k171_close_slow_put`, `k188_held_append-k194`, five `k122_late` modes | 14 of 14 mounted rc=0 (9 to 49 s each) |
| `782873537` (before the client half of K191) | unit | `progress_mutants.py` rc=1 (a mutant's pattern was stale; fixed `466a8f912`); one of 46 `identity:`/`append:`/`K191:` mutants did not compile with gcc (fixed `9916cda2f`); `stage_busy_probe.py` did not compile, hidden under the append step's rc=0 (fixed `9900c9692`); every other step rc=0: 108 and 104 of the other mutant sets killed, TSan 29 of 29, ASan/UBSan 31 of 31, identity loops 400 plain, 80 TSan, 80 ASan |
| `782873537` | mounted | 37 test steps and the fault-hook build rc=0 |
| `9900c9692` | unit | `progress_mutants.py` 137 of 137; `pool_mutants.py` 108, 28 (`K191:`) and 104 killed, 41 of 42 `identity:`/`append:` (the survivor is equivalent since K191 ends or owes the identity before the holder query; removed `a9db1a5fe`); all edited and listed unit tests, append step (probe included, no TSan warning) and loops rc=0. **core, TSan and ASan rc=1: `tests/test_open_interface` did not link** (two stubs missing; fixed `1c2f98765`) |
| `a9db1a5fe` (`src/`, `include/` as `9900c9692`) | build, core, TSan, ASan/UBSan | rc=0; TSan 30 of 30, ASan/UBSan 32 of 32 |
| `a9db1a5fe` | mounted | 37 test steps and the fault-hook build rc=0 (7 to 154 s each): append (K129, K137, K142, K114, K188, K191), close and fsync (K171, K35, K110, K106, U1), K122, K33, geometry. No kept log has `stop-refused`, `unmount-unclean` or `left to the stop`; the append tests keep no mount log, so this says nothing about K191's paths |

Binaries, SHA-256 prefixes: `98a4262ab` `efs-fuse d1461274`, `efs-mgmt 52758649`, `tests/faults/efsd dd43b54f`, `symlink-replay-client b9ff852f`; `782873537` `efs-fuse c8d034fb`, `efs-mgmt 4fe53f91`, `efsd ced407e0`; `9900c9692` `efs-fuse 81d21e5b`, `efs-mgmt 3a7e45b4`, `efsd 976a670b`; `a9db1a5fe` `efs-fuse 3c72bafa`, `efs-mgmt 04055e74`, `efsd dadeb6fe`, `tests/faults/efsd ba6bea1a` (the fault-hook rebuild of the U1 steps: `efs-fuse 8b7f07d8`, `efs-mgmt 06da7634`, `tests/faults/efsd 7e686481`).

Text logs, outside Git, in `~/efs-artifacts/k171-change1-20261127/commit4/` (SHA-256; the trees and sanitizer builds of the last three heads were removed from the host, listed in `PRUNED.txt` there):

- `xorinox-commit4-first-items-logs.tar.gz` `5bcc7880b34872e504f64200a707a8c85bffd483246623e336ef4e82eb887887` (`b2d39883a`, `98a4262ab`)
- `xorinox-head8-logs.tar.gz` `671b5dcd2675805aa1591f489154cc640cfe57d6fa349191786b8400af53f989` (`782873537`)
- `xorinox-head9-logs.tar.gz` `4015fb3bfb71cc4b41f43599df06b45bc5fbadad6fc71524aa922a9fcf7b4592` (`9900c9692`)
- `xorinox-head10-logs.tar.gz` `84ab639c75971703ac482667a6adb45baabf5d32ac61b92d912046c960f77741` (`a9db1a5fe`)

Limits: one host, loopback TCP. **No mounted run forces an owed abandon**, a refused CLOSE or a refused stop; K191's client half rests on the unit cases, the mutants and mounted runs of the append paths around it. "No NUL bytes" needs the server branch, never run together with this one. Not run: `make test-all`, `node9900`, `fstor007`, RDMA, gcc 11, valgrind on the K191 test.

## 29. Devel `93be1366f` (wave 152, K170) merged (Nov 28)

K170's wait for cache room sits in `efs_append_flush_report`, on commit 3's waits. Merge `382815af2`.

### Where the two meet

| Place | Resolution |
|---|---|
| `fuse_unit_begin`, `fuse_append_prepared` | one shape (no `append_held`, removed in `0533d4a42`); `EFS_ERR_BUSY` (out of time before anything was consumed, section 27) and `EFS_ERR_AGAIN` (no cache room by the deadline) both answer `EAGAIN`. K170 names `AGAIN` only after a flush has waited, so its line alone would have brought `EBUSY` back for one that never did |
| `tests/test_k170_open_flush.py` | follows the branch's reserve loop. Its `admission` and `handoff` cases now assert that no identity had to be fenced (an identity taken before the wait is freed by section 27's fence, so the old assertions did not see it); `late` runs `utimensat()`, where the `BUSY` to `AGAIN` rename still decides the errno |
| `pool_mutants.py` (3 patterns), `k170/open_flush_mutants.py` (3) | follow the merged lines; the host script runs K170's open-flush and replay mutant sets and its two new sanitizer entries |

### What a thread holds across the room wait (by reading; the walk section 27 left for this tree)

| Caller | Held | Not held |
|---|---|---|
| `write()`, `O_APPEND`, "reserve" (old units in the way) | its prepared stage's buffers; **a sent identity whose fence found an applied copy or was not delivered, up to the call's deadline** | append stripe, publication slot (the refused entry released it), unsent identity |
| `write()`, `O_APPEND`, "burst" | its stage's buffers; the file's publishing mark (other appenders of the file wait behind it, holding their own buffers, no stripe and no unsent identity; a sent one as in the row above) | append stripe, publication slot, identity |
| `write()`, other, "unit" | the call's admission | append stripe, unit writer record |

No cycle found: the room waited for is a drain copy, taken from the drain headroom, which no writer's buffers can use; other drains give it back as their PUTs end. A publisher that waits records no progress, so the appenders behind its mark end at their own end (`EAGAIN` with nothing sent, `EIO` after a send), as behind any stalled publication. Not run: a mount with a publisher held in the room wait and appenders behind it.

### An owed abandon could free its file before its identity (`d0e25a021`)

Found by the ASan run of the merged head: `test_k191_owed_abandon` failed once (`wait_ms(...) == EFS_OK && ends(...) == 1`). A defect of section 28's code (`d805100f8`), not of the merge; its earlier passes were timing.

- **Application view.** A `write()` or `close()` waiting for the file's owed abandon could go on while the answered operation's identity (one of the mount's 16 positions) was still held, for the few instructions between the two steps. By reading, nothing reached the application and no data was affected: the abandon was already answered.
- **Cause.** `append_owed_settle` freed the entry under `g_owed.mu` and ended the identity after unlocking. A 1 ms delay in that gap fails the test 3 of 3 on the Mac.
- **Fix.** The identity ends under `g_owed.mu`, before the entry is freed. Ending it first without the lock would let a newer operation take the freed position, give up, and find the owed table full (`abort()` in `append_owe`). The new order nests `opid_mu` (and the collector's mutex, taken after it) inside `g_owed.mu`; by reading no holder of either calls into the owed table (`inode_rpc.c` has no reference to it).
- **Test.** The stub that ends an identity asserts that its entry still holds the file, so the order is checked without timing; a mutant restores a free-before-end order and is killed.

### For commit 5 (from K170's limits)

- `ftruncate()`, `truncate()`, `open(O_TRUNC)` answer `EAGAIN` when no cache room came and `EBUSY` when the append lock or the write-back jobs were not got in 8 s; neither is a result POSIX gives `ftruncate()`. The size report the truncate sends afterwards is outside the wait and can still answer `ENOMEM`.
- `fuse_unit_begin` still answers `EBUSY` after eight rounds that each published and found the unit full again.
- The room wait ends at the call's deadline and follows no progress.

### Runs of this section (`xorinox` as in section 28; three members on one host, TCP on loopback, buffered)

Reproduce: `head_linux.sh <tree> <commit> unit`, then `mounted`, as for [sections 27 and 28](#runs-of-sections-27-and-28-xorinox-gcc-1431-python-31215-16-cpus-three-members-on-one-host-tcp-on-loopback-buffered); no cleanup beyond removing the tree.

| Source | Run | Result |
|---|---|---|
| `d4805cd84` (merged) | unit | `progress_mutants.py` 137 of 137; `pool_mutants.py` 108, 41, 28 (`K191:`) and 104 killed; K170's open-flush and replay-delta mutant sets, the edited and listed unit tests, append step, TSan 32 of 32 and identity loops (400 plain, 80 TSan, 80 ASan) rc=0. **ASan/UBSan rc=1: 1 of 34 failed, `test_k191_owed_abandon`** (above) |
| `d4805cd84` | mounted | 37 test steps and the fault-hook build rc=0 |
| `d0e25a021` (the fix) | unit | every step rc=0: mutants 137, 108, 41, 29 (`K191:`) and 104 killed, TSan 32 of 32, ASan/UBSan 34 of 34, loops 400, 80, 80 |
| `d0e25a021` | mounted | 37 test steps and the fault-hook build rc=0 (6 to 157 s each); no kept log has `stop-refused`, `unmount-unclean` or `left to the stop`; the append tests keep no mount log, so this says nothing about K191's paths |

Binaries, SHA-256 prefixes: `d4805cd84` `efs-fuse 9a1e61b6`, `efs-mgmt 1c1bc97f`, `efsd 340f24ae`, `tests/faults/efsd 9c5858fc` (U1 rebuild: `efs-fuse ec9a5270`, `efs-mgmt ff0f68b9`, `tests/faults/efsd d2e1c6cf`); `d0e25a021` `efs-fuse de318126`, `efs-mgmt 16fbecf8`, `efsd a67ecdff`, `tests/faults/efsd 6ef23171` (U1 rebuild: `efs-fuse fcd96db4`, `efs-mgmt b26f25be`, `tests/faults/efsd 315806bd`).

Text logs, outside Git, in `~/efs-artifacts/k171-change1-20261127/commit4/` (SHA-256; what was removed from the host is in `PRUNED.txt` there):

- `xorinox-head11-logs.tar.gz` `b2adda7795b60c49fb1ebd5112fa0fb72335620a4bb5afba61320820758eef60` (`d4805cd84`)
- `xorinox-head12-logs.tar.gz` `7f5c3d054b24f936e4d00dfae8b34fca8392445c8c663b745bbeac63ebe71b4d` (`d0e25a021`)

Limits: as for section 28. No mounted run holds a publisher in the cache-room wait with appenders behind it, and none forces an owed abandon. NOTRUN: `make test-all`, `node9900`, `fstor007`, RDMA, gcc 11.

## 30. Commit 4: the clock of the member waits; two rows not built (Nov 28)

### What an application sees

A system call that needs a connection to a member while all 64 are in use waits for one, at most 5 s or until its own deadline. The wait slept on the wall clock in slices of at most 50 ms: a step backward during a slice stretched it by the step, and with no release the call passed its end by that much. The slice now ends on the monotonic clock. No errno, byte count or on-disk effect changes. Found by reading; not reproduced.

### The change (`9470590e6`, `d3fd8f2d1`)

`conn_cv` and the member-view condition of `node_cache.c` are monotonic conditions (the process aborts at start if one cannot be made); their three timed waits use that clock. This extends the Nov 28 ruling on the older wall-clock sleeps, which named `inode_rpc.c`.

| Left as it was | Why |
|---|---|
| The 5 s bound | a longer one waits for the ruling on raised bounds |
| Arrival order (section 14, "Connections to a member") | not built: every RPC of the mount passes through this wait, and the identity arrival order failed its own stress criterion with the cause still open. It needs a before and after measurement against a criterion stated first |
| The 50 ms slices | marked `shortcut:`. By reading they cover two lost wakes: a signalled waiter already past its end returns without passing the signal on, and `node_probes_stop` (shutdown) sleeps on the same condition |
| Other wall-clock timed waits of the client: `put_ticket_owner.c` (`admit_deadline`), `efs_fuse/writeback.c` (idle wait), `read.c`, `stage_evict.c`, the reclaim thread of `write.c` | found by search, not examined |

### Session start's wait: not built (by reading)

Section 13's row replaces a 30 s wait with a 1 ms poll in `efs_client_session_start`. In `efs-fuse` no application call can reach it: the mount establishes its session before it serves requests (`main.c`, `efs_client_session_start()` ahead of the loop) and exits if that fails, nothing sets `session_started` back to 0, and the only thread the serving process starts before that line, the metrics reporter, sends no RPC. The poll can run only in a program that uses the client library and lets several threads start the session. Proposed: take the row out of commit 4. (Ruled Nov 28: dropped.)

### One predicate for `opid_room_locked` and `opid_take_locked`: not built

The two agree today. A shared helper has to reach ten tests that compile `opid_take_locked` alone.

### Tests

`test_conn_checkout_budget.py`: each sleep of a waiting checkout ends within one slice on the monotonic clock, and a 200 ms wait sleeps at most 20 times (a condition left on the wall clock returns at once). Two mutants (`conn:`); the condition's clock can only be seen on Linux. The three member-view waits have no sliced harness: a source check that `node_cache.c` has no `CLOCK_REALTIME`, and the unit binary `test_member_view`.

### Runs of this section (`xorinox` as in section 28)

| Source | Run | Result |
|---|---|---|
| `9470590e6` | unit (stopped) | **build FAIL**: `cv_init_monotonic` stood below its first use, which the sliced harnesses could not see; fixed in `d3fd8f2d1` |
| `d3fd8f2d1` | unit (stopped after `core`, `tree`, `rows`, `k153`) | **`tree` FAIL, 164 of 183**: 19 of the 21 cases of `test_node_waiter_cut.py` (those that take the pool slice) defined the helper twice; test fixed in `29bafeaaf` (`src/` unchanged) |
| `29bafeaaf` | unit | every step rc=0: `progress_mutants.py` 137 of 137; `pool_mutants.py` 108, 41, 29 (`K191:`) and 106 (with the two `conn:`) killed; edited and listed unit tests, `test_member_view`, append step, TSan 32 of 32, ASan/UBSan 34 of 34, identity loops 400, 80, 80 |
| `29bafeaaf` | mounted | 37 test steps and the fault-hook build rc=0 (6 to 153 s each); no kept mount log has `checkout deadline reached`, `stop-refused` or `unmount-unclean` (the append tests keep none) |

Binaries, SHA-256 prefixes: `29bafeaaf` `efs-fuse ab055be2`, `efs-mgmt 860b7dd1`, `efsd bfd1dc40`, `tests/faults/efsd 8e9bf42d` (U1 rebuild: `efs-fuse f05ad3cc`, `efs-mgmt 80f2ba56`, `tests/faults/efsd e3eea490`).

Text logs, outside Git, in `~/efs-artifacts/k171-change1-20261127/commit4/` (SHA-256; the trees and sanitizer builds were removed from the host, listed in `PRUNED.txt` there):

- `xorinox-head13-logs.tar.gz` `ce110e932d5b5f7e1a441a5d8bc0bb82c1b9e41de255e34fe3229e65d1ccd07b` (`9470590e6`)
- `xorinox-head14-logs.tar.gz` `761cfcbe453a81edac17039ea06eeafb7f8adbdc1ae3629a02540a1f8e72e319` (`d3fd8f2d1`)
- `xorinox-head15-logs.tar.gz` `9005e33122611683bb45e745573328af520053ec65e6f670fc2ba4f8bd8a5378` (`29bafeaaf`)

Limits: one host, loopback TCP; no run steps the wall clock or fills a member's pool on a mount. NOTRUN: `make test-all`, `node9900`, `fstor007`, RDMA, gcc 11.

## 31. Devel `fea6134da` (wave 154, K176) merged (Nov 28)

Merge `d5e339d67`. K176 makes a store that refuses as full end `write()`, `fsync()`, `close()` and the truncate calls in `ENOSPC` ([its page](k176-full-store-20261127.md)).

### What an application sees: one errno differs from K176 alone

An `O_APPEND` `write()` sent its reservation request, was told to retry, and the flush before the retry is refused as full.

| Source | `write()` | State afterwards |
|---|---|---|
| devel `fea6134da` | -1, `EIO` | no byte accepted; the reservation is abandoned |
| this branch, the client's cancel of the request is answered and nothing had been reserved | -1, **`ENOSPC`** | no byte accepted, no reservation exists |
| this branch, the cancel is not answered, or a copy of the request had reserved | -1, `EIO` | as devel; the abandon is owed until answered (section 28) |

The cause: since commit 4 the client cancels (fences) a sent request before a wait of unknown length (section 27), so on the first of the two branch rows K176's "nothing was sent" test is true again, and truthfully: nothing exists on the server for this call. `test_k170_open_flush.py` held the `EIO` expectation (`sent_full`); it now has `sent_full` (`ENOSPC`) and `sent_full_kept` (`EIO`, two cancel exchanges), so a change that moves the `ENOSPC` return ahead of the "nothing sent" test still fails one of them. The table row in K176's page that reads "`EIO`, unchanged" describes devel, not this branch.

### Other meeting points

The coordinator's commit 5 notes from this merge (`fsync()`/`close()` can still return `EIO` on a full store when the call's 30 s end cuts an exchange before the verdict; quota resends without a deadline have no count bound) are the two K176 rows already [listed for commit 5](#19-review-of-9945efa89-fixes-answers-and-what-is-owed-nov-27).

Textual conflicts: the generated `diagnostics.md`, two test counts in the client READMEs, and the stubs of `test_k170_open_flush.py`. `append.c`, `efs_fuse/write.c` and `write.c` merged without a conflict. Not walked by reading beyond the row above: K176's resend of a refused `PUT` inside the progress-bounded loops, and the controlled stop's drain with an owed abandon.

### Runs of the merged head (`xorinox` as in section 28)

**Verdict: PASS for the unit run of `d5e339d67`; mounted NOTRUN on this head** (run on the head of section 32, which contains it). Reproduce: `head_linux.sh <tree> d5e339d67 unit` on a `git archive` tree, as for [sections 27 and 28](#runs-of-sections-27-and-28-xorinox-gcc-1431-python-31215-16-cpus-three-members-on-one-host-tcp-on-loopback-buffered); remove the tree after.

| Source | Run | Result |
|---|---|---|
| `d5e339d67` | unit | 66 of 66 steps rc=0: mutants 137 (progress), 108, 41, 106 and 29 killed, K170 15 and 27 killed, K153 14 killed and the waiter-fence survivor (expected on x86-64); TSan 32 of 32, ASan/UBSan 34 of 34; identity loops 400 plain, 80 TSan, 80 ASan without a failure |

Binaries, SHA-256 prefixes: `efs-fuse 1e87a00d`, `efs-mgmt d2cec997`, `efsd 28f0a5e5`, `tests/faults/efsd 522822b9`. Log: `~/efs-artifacts/k171-change1-20261127/commit4/xorinox-head16-logs.tar.gz`, SHA-256 `077e6acf64e4bb212b933166bf4a9303695386c073e3ec9c210018ca781f0573`.

## 32. Commit 4: `write()` errno at the unit gate on a full store, K172 (Nov 28)

Spec: the K176 session's (cases A and B). Code `246d8ea22`. Found by reading; not reproduced.

### What an application sees

A `write()` of two or more chunks (or into chunks that another such write holds) waits while another thread's `fsync()` or `close()` of the file holds new writes back.

| Case | Before | Now |
|---|---|---|
| Still held when the wait gives up (the call's end at the latest); the store is full for good, or refused a `PUT` since this call began and no whole chunk was stored after that | -1, `EAGAIN`, nothing stored | -1, **`ENOSPC`**, nothing stored |
| The same on a store that did not refuse, or on a fenced session | -1, `EAGAIN` | unchanged |
| Released; a later pass runs out of time in admission; the refusal came during an earlier pass or the hold | -1, `EAGAIN` (the mark was taken anew per pass) | -1, **`ENOSPC`** |

`efs_fuse_write_run` and `efs_fuse_write_buf_run` take K176's mark once per call and hand it to the pass (admission) and to the gate wait; `fuse_write_full` holds the condition for both. No wait, bound or log line changes, except that the `ENOSPC` cases print no `unit-gate` line, as K176's other `ENOSPC` answers print none.

### Limits: `write()` ends that still do not say `ENOSPC` on a full store (by reading)

| Where | `errno` |
|---|---|
| **A pass that starts after the call's end:** the REPORT record admission runs first and refuses it, so the row "a later pass runs out of time in admission" needs the end to fall between the two admissions. The spec's cases stub the first | `EBUSY` (stage `report`) |
| The REPORT record room is full to the call's end | `EBUSY` (stage `report`) |
| The call arrives with its time already gone | `EAGAIN` (stage `entry-deadline`) |
| The flush at the unit size cap ends busy (its own K176 rule covers only a refused cache room, with its own mark); after 8 rounds | `EAGAIN`; `EBUSY` |
| A body store or patch refused by the publication slot's wait | `EAGAIN` |
| `O_APPEND`: the burst publication or the append stripe ends busy | `EAGAIN` |
| `O_APPEND`: no reservation was sent (too little time left, no request identity) | `EAGAIN` |

The first two sit in the two pass functions this item edits; renaming them is not part of the spec and waits for the coordinator.

### The admission errno mapping: not built (by reading)

The [section 27](#27-commit-4-first-items-nov-28) rule (a `write()` returns `EAGAIN`, not `EIO`, when its own deadline cut the report inside admission and nothing was consumed; a fenced session and members down keep `EIO`) is not built, because the code that reaches the mapping does not separate its last two cases:

- A synchronous `REPORT` of the pressure flush that was sent and cut goes to the receipt lookup with no time left, ends `outcome=unknown` and returns `EFS_ERR_IO` (`efs_client_rpc_report_resolve`, `inode_rpc.c`). K176's cut sentinel covers `EFS_ERR_NET` only, so this is `-1 EIO`.
- With more members down than the promise covers, the same lookup ends the same way, and an exchange cut by the deadline gives the same `EFS_ERR_NET` as one cut on a healthy cluster.

Renaming either code at the mapping would turn the members-down `EIO` into `EAGAIN` in those orders. It needs a members-down verdict, or a distinct code from the lookup for "this caller's deadline left no time", neither of which this item may invent. No byte of the new `write()` is consumed in any of these; the older records stay marked.

### Tests

`test_pressure_admission.py`: a pass that starts after the call's end with an earlier refusal (`ENOSPC`), none (`EAGAIN`), fenced (`EAGAIN`); the stubbed counter gives the call's mark once, so admission taking its own fails. `test_write_budget.py`: cases B1 to B5 through both entries over the real passes, loops, gate wait and admission wrapper, with the admission run stubbed. Five mutants (`K172:`). Eight harnesses follow the new signature. The older evidence scripts under `scripts/evidence/enomem-*` slice the admission function without K176's stubs (by reading, on devel too) and were left. No mounted run holds a `write()` at a unit gate on a full store.

### Runs of this section

**Verdict: **PASS** on `xorinox` (unit and mounted); PASS on `fcstor005` for what can run there without TCP (two entries NOTRUN; the two K153 fence survivors are the recorded ones).** Purpose: K171 and K172 (neither closes here). Source `d915c8b32` (product code as `246d8ea22`; the later commit changes `head_linux.sh` only). NOTRUN: `make test-all`, `node9900`, `fstor007`, RDMA, a cluster across hosts, any mounted run on gcc 11.

| Host and build | Run | Result |
|---|---|---|
| `xorinox` (gcc 14.3.1, Python 3.12.15, 16 CPUs) | unit | 75 of 75 steps rc=0: mutants 137, 108, 41, 106 and 29 killed, K170 15 and 27, K153 14 and the waiter-fence survivor; TSan 32 of 32, ASan/UBSan 35 of 35; identity loops 400, 80, 80. The five `K172:` mutants were in none of the script's groups (added after the run) |
| `xorinox` | mounted (three members on one host, TCP on loopback, buffered) | 38 test steps and the fault-hook build rc=0 (6 to 153 s each), `test_k176_full_store.py` among them; `head_linux.sh <tree> d915c8b32 mounted` |
| `fcstor005` (gcc 11.5.0, Python 3.9.25, 24 CPUs), no TCP | TSan list; ASan/UBSan list | 69 of 71; 85 of 87. `pump_logging` and `stop_blocked_stderr` need a TCP socket, which the wrapper refuses: NOTRUN there |
| `fcstor005` | mutants | progress 137 of 137; `pool_mutants.py` 289 of 289 (the five `K172:` included); K170 drain-scratch 37, open-flush 15, replay-delta 27, held-unit 24 killed; K153: 13 killed, 2 survived (waiter fence: expected on x86-64; signaler fence: [K153](k153-wake-completion-20261122.md) records it killed in 5 of 13 runs) |
| `fcstor005` | loaded rounds, 48 at a time | 4,400 runs of 11 tests, 1,200 of the 3 queue tests, 300 TSan and 300 ASan runs of 3 tests: no failure |

**A failure of the run itself.** The first `fcstor005` run broke that host's rule (listeners only on ports 18300 to 18399): the TSan entry `k109_stalled_member` started three `efsd` on `127.0.0.1` ports 49421, 50845 and 55367. It reaches daemons through `tests/live/` and `client.sh`, which the scan of the lists did not follow. The run was stopped by exact pid about 35 s later; no mount of the test remained. Nothing of it counts above. The rerun ran under [`nonet.c`](../../../scripts/evidence/k171/nonet.c) (seccomp: no process can open an IPv4 or IPv6 socket, checked inside the run) with [`gcc11_run.sh`](../../../scripts/evidence/k171/gcc11_run.sh); a 2 s sample saw no new listener.

Reproduce on such a host: extract the commit under `<dir>/src`, put a libfuse 3.16 prefix with a correct `lib64/pkgconfig/fuse3.pc` at `<dir>/fuse` (the host's shared `$HOME/efs-deps/libfuse` copy of that file names another prefix), then `EFS_FUSE_PREFIX=<dir>/fuse make -j24 EFS_GIT_ID=<commit> efs-fuse efs-mgmt efsd tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client libefs.a`, `gcc -O2 -Wall -Wextra -Werror -o <dir>/nonet scripts/evidence/k171/nonet.c`, and `<dir>/nonet bash scripts/evidence/k171/gcc11_run.sh <dir> <commit>`. `<dir>/tsan.run` and `asan.run` hold the names of `tests/sanitizer_check.sh`'s lists without these: TSan: `member_view read_proof_shutdown k36_recovery k36_segment_recovery k110_barrier_history mkfs_salt_race k37_segment_rebuild d4_progress k38_swept_hint_live k88_chunk_hints_live k96_status_slots_live k109_stalled_member member_limit`; ASan: `resolver_deadline member_view read_proof_shutdown env_removed k36_recovery k36_segment_recovery k110_barrier_history k37_segment_rebuild d4_progress k109_stalled_member`. Cleanup: remove `<dir>`.

Binaries, SHA-256 prefixes: `xorinox` `efs-fuse b277dcf0`, `efs-mgmt c6cd1aba`, `efsd 4989f0ae`, `tests/faults/efsd 972bb3f1`; `fcstor005` `efs-fuse 4c07f56a`, `efs-mgmt d8290384`, `efsd ff42ad93`, `tests/faults/efsd 713a3416`.

Text logs, outside Git, in `~/efs-artifacts/k171-change1-20261127/commit4/` (SHA-256; what was removed from the hosts is in `PRUNED.txt` there):

- `fcstor005-d915c8b32-logs.tar.gz` `b66659efa3bb98165a96a1d3f1dfd5f664d641ceb7c5ed2d97fed9176a75ea01` (both runs)
- `xorinox-head17-logs.tar.gz` `6a8762559c68563cc8cf35e4e1d70b48c40097d42e0503c01610765ca255ab44` (unit and mounted; the U1 rebuild: `efs-fuse 33afd56d`, `efs-mgmt ba1d8196`, `tests/faults/efsd e3fadcb3`)

## 33. K191 C2: a write holds its file from its first send (Nov 28)

Coordinator ruling of Nov 28 on the three items of the commit 4 hand-over. This section is ruling 3; the case it closes is "Reserved behind before the hold" in [section 28](#28-k191-the-client-half-of-the-release-nov-28).

### On Linux FUSE the second writer does not reach the daemon

Read this first: **through the kernel, write B of one mount cannot reach `efs-fuse` while write A to the same file is in it**, for `write()` and for Linux AIO. The kernel takes the inode lock exclusively for an `O_APPEND` write, and A registers its owed abandon before its reply. So the case section 28 describes (B reserves behind A on the same mount) does not occur there. [`append_serial.py`](../../../scripts/evidence/k171/append_serial.py) counts the write requests of one inode inside the daemon at once: on `xorinox` (kernel `6.12.0-211.67.1.el10_2`, source `2209c06cb`, TCP on loopback) at most 1 for 16 threads on their own descriptors, 16 threads on one descriptor, `O_DIRECT` (1,600 requests each) and 64 AIO appends submitted at once; 16 with one file per thread, the control, which saw 16. PASS. Reproduce: `python3 scripts/evidence/k171/append_serial.py` in a `git archive` tree after `make efs-fuse efs-mgmt efsd tests/faults/efsd` (the script patches `write.c` and refuses a checkout). Binaries, SHA-256 prefixes: `efs-fuse 39a75666` (with the counter), `efsd edcf3633`, `efs-mgmt a775da1a`, `tests/faults/efsd af1f33b2`; output `xorinox-append-serial-2209c06cb.out`, SHA-256 `6745a972ca899fa3c7464fdc3b1ef2ccd6938b0219d7afadef3c930e60fae286`, in the commit 4 artifact folder of section 32. Another kernel, or a request path that is not this one, was not measured. The hold below is built as ruled: it makes the property the client's own.

### The change (`append.c`)

- Before a reservation's first send the write takes the file in the owed-abandon table (under the append stripe, which every taker holds). It keeps it over its re-sends. It ends it, with the identity, when the reservation is granted, when a delivered fence proves that no copy applied (a foreign refusal, the two long waits), or when the session is fenced. A write that gives up turns its entry into the owed abandon, which stays until the verdict.
- A write that finds its file taken has nothing sent: it holds no identity, no stripe and no stage, waits for the release (an event, no poll) to the call's deadline or B, and counts no attempt. At the end of that wait it returns `EAGAIN` with nothing sent.
- The lease `CLOSE`, the lease retry pass and the controlled stop still look only at owed abandons.
- The table has one entry per identity position (16); each entry holds its own unended identity, so it cannot fill.

In the calls, all on one mount: while one `write()` on an `O_APPEND` file is unresolved, another append of that file waits instead of reserving behind it. Through the kernel that other `write()` is already waiting for the inode lock, so nothing an application can see changes there.

### Tests

[`test_k191_one_file.py`](../../../tests/test_k191_one_file.py) (new): the real loop, table, abandon and worker over `progress.c`, two threads of one file and an owner that keeps the file's end. A's reservation applies and its answers are lost until it gives up; B appends meanwhile. B sends nothing before A's abandon is answered (by A itself, and, second case, by the worker after A returned `EIO`), A fails with size and content unchanged, B lands at the old end. On `append.c` of `2209c06cb` (`EFS_APPEND_SOURCE`) both cases fail: B gets offset 8, the file ends at 16, A's 8 bytes are a hole. `test_k191_owed_abandon.py`: a hold is not an owed abandon, is not sent by the worker, is waited for, and its release ends the identity and wakes the waiter. `test_append_reserve_budget.py`: every send and fence with the file held, one hold over the re-sends, released on grant and delivered fence, kept on an undelivered one, no identity taken while the file is taken. In `pool_mutants.py "K191:"` nine mutants are new (`K191: hold:`), five follow the new code, and two of the old send gate's identity handling went with that code. Mac, before the Linux runs: 86 FUSE-source tests (four fail as on devel there), the K191 and append mutants 75 of 77 (the two survivors are the condition-clock mutants of `test_k171_append_identity.py`, which a Mac cannot kill), `test_k191_one_file.py` and `test_k191_owed_abandon.py` under TSan and ASan/UBSan.

### Cost on the healthy path: criterion, stated before the run

By reading, a healthy append takes the table's mutex three times and signals its condition once, beside a reservation that is a Raft entry. Measured with [`append_cost.py`](../../../scripts/evidence/k171/append_cost.py): one cluster of three members on one host, 16 threads of one mount appending 4 KiB records to one file, `efs-fuse` of `2209c06cb` (before) against this change, mounts alternating A B B A after a warm-up round. **Because of the kernel lock above, the figure is the rate of a queue of one**, not of 16 concurrent appends.

1. The same binary as both arms first: the medians must be within 3 % of each other. If not, 3 % cannot be decided; more rounds are run until it can, before any comparison.
2. PASS when the median rate with the change is at least 97 % of the median before. A drop of more than 3 % stops the work and the numbers go to the coordinator (ruling).

### Cost: measured

**Verdict: **PASS** by the criterion above.** Source `94163e2c8` (the change; the criterion is in that commit) against `2209c06cb` (before). `xorinox`: gcc 14.3.1, Python 3.12.15, 16 CPUs, Rocky 10, kernel `6.12.0-211.67.1.el10_2`; three members on one host, quota 4G each, TCP on loopback, buffered, store on a Kingston NVMe (xfs). Both arms run on the daemons of `94163e2c8` (`src/server`, `src/meta`, `src/raft`, `src/kv` are the same in both commits). 10 counted mounts per arm after a warm-up, 160 appends per mount (16 threads, 10 each).

| Run | A median (appends/s) | B median | B/A | per-round range A; B | median of one `write()`'s p50, A; B |
|---|---|---|---|---|---|
| A/A: `2209c06cb` both arms | 45.6 | 45.1 | 0.9899 | 42.2 to 47.1; 42.1 to 47.2 | 318; 328 ms |
| before (A) against the change (B) | 41.5 | 40.8 | **0.9835** | 37.3 to 44.8; 38.1 to 43.7 | 363; 369 ms |

The A/A medians differ by 1.0 %, inside the 3 % the criterion asks for. The change's median rate is 1.7 % under the old one: it passes, and the difference is not much larger than the one between two runs of one binary; the two runs also differ from each other by about 10 % (host state), so only the ratios within a run mean anything. The figures are a queue of one (the kernel lock).

Not part of the criterion, seen while sizing the rounds and **not investigated**: the old binary alone appended at 22 per second when one file took 2,400 appends (two mounts, then the script's 300 s limit ended it), against about 45 per second with 160. Each 4 KiB append takes about 22 to 25 ms of the queue on this host.

Reproduce: in a tree of the change with `make efs-fuse efs-mgmt efsd tests/faults/efsd`, and the old `efs-fuse` built from a `git archive` of `2209c06cb`: `python3 scripts/evidence/k171/append_cost.py <old efs-fuse> <old efs-fuse> 10 10`, then `<old efs-fuse> $PWD/efs-fuse 10 10` (about 95 s each). Binaries, SHA-256 prefixes: old `efs-fuse 818f350a`; `94163e2c8`: `efs-fuse 1f4a12ba`, `efsd b80d8dbb`, `efs-mgmt 441ede88`, `tests/faults/efsd 467aecb9`. Logs: `xorinox-append-cost-94163e2c8.tar.gz`, SHA-256 `eb2d0669bb7ef7f2695f8bf1dd2b8245c3d786938bcdfdce8e97453a82ea8de2`, in the commit 4 artifact folder of section 32. NOTRUN: a second host, more than one mount, other record sizes, `O_DIRECT`, RDMA.

## 34. K191: the identity window, accepted for commit 4 under three conditions (Nov 28)

Ruling 2. [Section 28](#28-k191-the-client-half-of-the-release-nov-28) "The cost": an abandon that gets no answer keeps one of the mount's 16 operation identities, and once 15 later ones were issued the mount issues no more until the answer.

### The limit, in calls

One mount, one metadata group that does not answer the abandon of one failed `O_APPEND` `write()`. After 15 further identities (in the run: 5 creates):

| Call on that mount | Result while pinned | Ends after |
|---|---|---|
| `open(O_CREAT)`, `mkdir`, `symlink`, `link`, `unlink`, `rmdir` | `-1 EBUSY` | 30 s |
| `open()` of an existing file, **`O_RDONLY` included** | `-1 EBUSY` | 30 s |
| `write()` on an `O_APPEND` file | `-1 EAGAIN`, nothing sent | 30 s |
| `rename`, `truncate` | `-1 EBUSY` | 8 s |
| `chmod`, `utime`, `setxattr`, `removexattr` | `-1 EBUSY` | 1 s |
| `fcntl(F_SETLK)` | `-1 EAGAIN` | 1 s |
| `pwrite` + `fsync` and `close` on a file opened before, `flock`, `stat`, `listdir` | succeed | at once |

- No call that needs an identity succeeds, so **this is more than "mutations stop"**: no file of the mount can be opened.
- Each call ends at its own deadline, counted from when the daemon receives it. The kernel hands the daemon one create, unlink or rename of a directory at a time, so calls waiting on **one directory** end one after another (three creates: 30, 60, 90 s). With N such calls queued the last waits N times its deadline.
- The errnos are what a refused admission returns today; none was changed. `EBUSY` is not an errno POSIX lists for these calls.
- Other mounts are not affected. An unmount ends it (session revoke). The unmount while pinned was not run.

### The three conditions

| Condition | Held by | Result |
|---|---|---|
| (a) every held call ends at its own deadline with its usual errno, none hangs | `test_opid_admission.py` (the real admission: refused at the caller's deadline or when a scope stalls, no identity used); `test_k171_append_identity.py` (the append's sleep); mounted run below | **PASS**, with the per-directory queue above |
| (b) the abandon is retried, and when answered the held calls go on without a remount | `test_k191_owed_abandon.py` (the real worker: re-sent until a verdict, the identity ended then); `test_opid_admission.py` (an ended identity admits the waiters); mounted run | **PASS**: 813 sends in 90 s; with the drop removed 0.3 s into a second batch, all 21 calls succeeded, the waiting ones 0.34 to 0.40 s after they started |
| (c) on a healthy cluster the abandon is answered in one round, so the window never fills | mounted run | **PASS**: 40 give-ups (more than the window), 40 sends for 40 identities, all answered 0, no owed line, 20 creates afterwards, the file's size 0 |

The mounted run is also the first with the client half and [K191's server half](k191-append-release-20261128.md) together: every failed `write()` left the file at size 0, the owed one included (`append-abandon-answered ... retired=1 owed_ms=103418`).

### Would a new identity for the retried abandon free the window? (by reading, not built)

No, not without a wire and server change.

- The abandon carries one identity, and that is its target: uuid, epoch, sequence and length of the reservation to give up (`append_flagged`; `abandon_inner`, `abandon_receipt` in `src/meta/append_plan.c`). There is no field for a second, sending identity.
- It is a no-op when repeated only **while the identity is not acknowledged**: the second time its receipt reads `STALE` and the answer is OK. Freeing the position means ending the old identity, so the mount's next request acknowledges it; an abandon of an acknowledged identity is refused `EFS_ERR_PROTO`, which the client takes as a verdict. The reservation would then stay: NUL bytes for a live mount at the last close, the failure K191 is about.
- It would cost: a second field in the abandon (protocol version), the server finding the reservation by identity once the receipt is gone (reservation rows carry uuid, epoch and sequence, so by a scan of the file's rows or a new index), and a new rule for a delayed reserve of an acknowledged sequence. The alternative in section 28, a window per metadata group, does not change the wire but changes the receipt cache on the server.

### Run

**Verdict: **PASS**.** [`window_probe.py`](../../../scripts/evidence/k171/window_probe.py) on `xorinox` (host of section 33), source `25501143a`, three members, one mount, TCP on loopback, buffered; 110 s. The script patches a throwaway tree: every abandon send is logged, and dropped (nothing sent) while a file exists; the mount is the client fault build, and each give-up is made by its lost reservation answer (`EFS_FAULT_APPEND_LOSE_EVERY=1`, 41 grants). Without a fault, a healthy cluster gives up a sent reservation only when a call fails after its send. Reproduce: in a `git archive` tree, `make efs-mgmt efsd tests/faults/efsd`, then `python3 scripts/evidence/k171/window_probe.py`. Binaries, SHA-256 prefixes: client fault build `3eeda2b1` (patched), `efsd 94a7524f`, `efs-mgmt 702c3839`, `tests/faults/efsd c4f9b70e`. Logs `xorinox-window-probe-25501143a.tar.gz`, SHA-256 `4f7310980d80869c05e61add8ff3a10ba8d0bc2e354ac251d4687d46ab5216f0`; it also holds two earlier runs of earlier script versions, which failed on the script (the first made no give-up; the second put every call in one directory and read the kernel's queue as calls that hang). NOTRUN: `mknod`, `fallocate`, unmount while pinned, two metadata groups, 6 members.

## 35. Commit 4: the rulings of Nov 28, and the receipt lookup

**Verdict for the lookup: PASS in the unit harness on macOS at `ef65dafec` (clang; cases K to N and 10 mutants; the ASan/UBSan switch of the test gave no report) and on Linux at `b35c5b6c7` ([section 36](#36-commit-4-the-last-head-with-wave-157-nov-29)). NOTRUN: a mount with a halted member, RDMA, a cluster across hosts, `make test-all`.** Purpose: K171 (stays open). Code: `ef65dafec`.

### The rulings

| Question | Ruling (coordinator, Nov 28) | State |
|---|---|---|
| Bounds raised against the standing rule | Replacing an inner fixed deadline by the wait scope of the design (D64) is not raising a number: the identity sleep in a scope and the removed attempt caps of scoped loops stay | kept |
| The receipt lookup | build it: the next member after 2 s, the call bound as the overall end; one silent member costs seconds | below |
| The member connection pool's 5 s | not raised in commit 4 | commit 5, [section 27](#commit-4-not-built) |
| Session start's wait | dropped | [section 30](#session-starts-wait-not-built-by-reading) |
| The identity window under an unanswered abandon | accepted on three conditions | [section 34](#34-k191-the-identity-window-accepted-for-commit-4-under-three-conditions-nov-28) |
| A second write of a file behind an unresolved one | not accepted: hold the file | [section 33](#33-k191-c2-a-write-holds-its-file-from-its-first-send-nov-28) |
| The lease CLOSE after a failed flush | unchanged in commit 4, looked at again with K201 | [below](#a-close-that-failed-unchanged) |

### The lookup: what an application sees

When the answer to a synchronous `REPORT` is lost (`close()`, `fsync()`, a `write()` that has to publish first), the client asks the members that received it whether it applied, and sends it again, under the same identity, when none says it is still running. A record already committed is skipped, so a re-send on another member applies nothing twice.

| One of these calls, when | Before | Now |
|---|---|---|
| one member that got the `REPORT` stops answering, the others are healthy | the re-send went to that member again. It ended at the member's down verdict (about 6 s on TCP by the code's comment, none on RDMA) or at the lookup's 8 s with -1 `EIO` (the harness has no verdict: `EIO`) | the query waits 2 s and the re-send tries another member first: returns 0 after about 2 s and one exchange (case K) |
| in a data wait scope, no answer for more than 8 s | -1 `EIO` at 8 s | the lookup goes on for 30 s (B), inside the caller's end |
| nobody answers, in a scope | -1 `EIO` after 8 s | -1 `EIO` after 30 s: the same error, later |
| a member answers each query later than 2 s and re-sends stay unanswered | -1 `EIO` | TCP: the late answer is read, at the latest when the lookup ends, and the call returns what it says. RDMA: unchanged |
| a caller without a wait scope (drains of a stop or unmount) | 8 s inside its deadline | 8 s inside its deadline, with the same turns |

`close()` keeps its 30 s total until commit 5, so its lookup gets at most what is left of that.

### The change

- `efs_client_rpc_report_resolve` (`inode_rpc.c`): in a scope the end is a wait of its own, begun with the lookup and renewed by nothing (B, cut by the caller's end and the thread deadline); without a scope as before. The scoped lookup is a step of B, so a write waiting for this `REPORT`'s publication slot waits to the step's end, once, as for the base-chunk fetch.
- `rpc_report_receipt_query`: a member has `EFS_RECEIPT_TURN_MS` (2 s) for its answer to begin. Over TCP the connection of an unanswered query is kept, looked at on later rounds and once more after the end, without waiting, and dropped when the lookup ends. Over RDMA it is dropped at once and the member asked anew, as before.
- The re-send takes the last unanswered member as the one to try last (`rpc_tl_avoid`).
- `write.c`: a scoped `REPORT` no longer clips its lookup and the replay after a `PARTIAL` answer to an 8 s allowance; both get the caller's end, and the replay follows the scope.

### Limits

- A re-send that has started holds the thread until it is answered or the lookup ends; a late answer is read only then (case L: at 8 s, not at 3 s).
- Only one member is tried last. A `NOT_PRIMARY` answer naming a silent member is still followed: on TCP the down verdict cuts that wait, on RDMA it can take the rest of the lookup.
- An unanswered query holds one of the 64 connections to that member until the lookup ends, and up to 64 `REPORT`s can be looking up at once; before, each held one for 2 s of every round. Not measured.

### Tests

`test_w155_report_resolve.py` (criteria stated before the first run), on its own clock, with a pool of distinct fake connections, a receive that costs the timeout set on it, and no connection left checked out after any case: K silent member, answered 2,000 to 2,600 ms after the lookup began, the re-send run on member 2; L answers 3 s late with re-sends unanswered, success; M in a scope, nobody for 12 s, success between 12 and 15 s; N nobody ever, `EIO` between 30 and 31 s, one step, ended. Against `inode_rpc.c` of `57f12c392` case K fails (`rc=-1` at 8,000 ms). Ten `lookup:` mutants in `pool_mutants.py`, all killed on macOS. `test_k122_report_loop.py` and `test_report_resolved_retry.py` asserted the scoped 8 s allowance and now assert the caller's end; five harnesses that slice the report loop declare `rpc_tl_avoid`; two mutants of the removed clip are gone. The clock rules of the real wait are `test_k171_progress.py`'s.

### A `close()` that failed: unchanged

`close()` returned -1 `EIO` because its flush failed. By reading; not run for this section; looked at again with [K201](../k/K201.md), which changes what a failed flush leaves behind.

- **The descriptor is gone** (Linux frees it whatever `close()` returns). A second `close()` of the same number gives `EBADF` and flushes nothing. Another descriptor of the file, a `dup()` included, flushes again at its own `close()` or `fsync()` and returns that attempt's result.
- **The lease CLOSE is still sent** when the mount's last open of the file ends: `efs_fuse_release_ino` does not look at the flush's result.
- **The mount keeps the bytes and publishes them later.** `read()` on this mount returns them. Another mount sees the old size and content until a flush and a `REPORT` succeed here, which can be long after the `EIO`. What happens without a further call, and what waits for one, is in [section 2](#2-state-after-a-failed-close) (of its base).
- **No error is remembered** for the file (section 2; whether the K176 merge changed that for a full store was not checked): a later `fsync()` or `close()` can return 0.
- **A controlled stop** is refused while the bytes cannot be flushed (`stop-refused`, the mount is kept). **A forced unmount** retries for 60 s (a full-store refusal ends it at once); then `efs-fuse` exits 1, and what it names as given up is lost, as are the bytes of a client that dies first. The `EIO` of `close()` was then the application's only notice, and the file's size can still cover lost bytes, which read as zeros ([K201](../k/K201.md)).
- **`O_APPEND`:** a last `close()` by a live owner makes the server resolve a reservation not yet published as a range that reads NUL bytes ([K191](k191-append-release-20261128.md), "a live owner's last close keeps the hole"). Whether the bytes published later are accepted into that range was not checked.

## 36. Commit 4: the last head, with wave 157 (Nov 29)

**Verdict: PASS for the units, mutants, sanitizer runs, loaded rounds and loopback mounts listed, product code of `b35c5b6c7`.** Not clean in those runs: one `xorinox` step failed on a test that missed a mutant (fixed in `fa8cf17df`, its parts rerun at `28b6e6723`: PASS), the two entries of each `fcstor005` sanitizer list that need TCP fail there, and the K153 fence mutants survive as before. Purpose: K171, K172 and K191 (none closes here). Source `b35c5b6c7`: commit 4 (last `src/` change of this branch `ef65dafec`) with devel `9265e5116` (wave 156: K187, K195, K203, and K202's start-up waits in `node_cache.c`) merged in `cf2f870d3`, devel `a1898c463` (four efficiency fixes) in `ec85fc935` and devel `510e9a496` (wave 157: K193, K182, protocol 9) in `c01143fda`; after them a test change (`e0293dc9e`) and one of the run scripts. A second test change (`fa8cf17df`) and its script (`28b6e6723`) followed the first runs; the parts that use that test were run again at `28b6e6723` (rows below). No file under `src/` changed after `c01143fda`; later commits change this page and the code graph only. NOTRUN: `make test-all`, `node9900`, `fstor007`, RDMA, a cluster across hosts, any mounted run on gcc 11, a mount with a halted member.

| Host and build | Run | Result |
|---|---|---|
| `xorinox` (gcc 14.3.1, Python 3.12.15, 16 CPUs) | `head_linux.sh <tree> b35c5b6c7 unit` | 99 of 100 steps pass; one fails: 40 of 41 mutants of `pool_mutants_2` killed (second harness case below). Mutants: progress 137 of 137; pool 108, 40 of 41, 114 and 41; K170 15, 27 and 37; held unit 24; K153 14 killed, 1 survivor (the waiter fence). TSan 33 of 33, ASan/UBSan 36 of 36. `k171_append_identity` under load, 16 at a time: 400 plain, 80 TSan, 80 ASan, no failure |
| `xorinox` | `head_linux.sh <tree> b35c5b6c7 mounted` (three members on one host, TCP on loopback, buffered) | 47 of 47 steps pass; no leftover process or mount, no `progress-contract broken` line |
| `xorinox` | `window_probe.py` through `mount_run.sh` | PASS, 130 s |
| `fcstor005` (gcc 11.5.0, Python 3.9.25, 24 CPUs), no TCP | TSan list; ASan/UBSan list | TSan 70 of 72, ASan/UBSan 86 of 88; both times `pump_logging` and `stop_blocked_stderr`, which need a TCP socket |
| `fcstor005` | mutants | progress 137 of 137; pool 304 of 304; K170 15, 27 and 37; held unit 24; K153 13 killed, 2 survivors (the two fence mutants) |
| `fcstor005` | devel's unit tests of the three merges; loaded rounds, 48 at a time | 18 of 18 pass; 4,400 plain rounds over 11 tests, 1,200 over 3 pool tests, 300 TSan and 300 ASan: no failure, no listening socket |
| `xorinox`, `28b6e6723` | the test, its mutants, `late_sleeper.py` 20 runs with the new and the old test, TSan, ASan/UBSan, loaded rounds 16 at a time | test PASS, 41 of 41 mutants; `late_sleeper.py`: new test passes 20 of 20 and misses the mutant 0 of 20 times, old test misses it 7 of 20; TSan and ASan PASS; 400, 80 and 80 rounds, no failure |
| `fcstor005`, `28b6e6723` (the two files laid over the built tree) | the same, loaded rounds 48 at a time | the same under `nonet`: 41 of 41 mutants; new test misses 0 of 20, old test 6 of 20; TSan and ASan PASS; 400, 80 and 80 rounds, no failure |

### Devel `a1898c463` against commit 4's identity code (by reading)

- The ACK refresh change moves the body that `opid_refresh_ack` and `opid_refresh_wait_ack` each had into `opid_refresh_window_ack(q, window)`; the conditions are the same: the request owns its sequence in that window, the ACK stays below the oldest sequence in flight there, and uuid and epoch match.
- The append reservation and the abandon do not call it. `efs_client_rpc_append_reserve` and `append_flagged` set the ACK themselves, one below the oldest mutation sequence in flight at or below their own. An owed identity stays in flight until its abandon is answered, so no request's ACK, by either path, reaches it (the server's condition C4 holds).
- The identity window (`opid_room_locked`, `opid_take_locked`) is unchanged by it.
- Section 27's "about 41 s" (a sent identity that can no longer end in time holds the window): with K191's client half the `write()` still returns in that time, but the identity is kept until the abandon is answered ([section 34](#34-k191-the-identity-window-accepted-for-commit-4-under-three-conditions-nov-28)), so the window is no longer bounded by it. The merge changes neither.
- None of the tests of the three rulings contains the changed function (`test_w155_report_resolve.py` stubs its caller `opid_retry_ack`); they pass unchanged.
- In `write.c` devel changed `report_claim_sizes` and `report_units_shape` and added `report_size_hash`; this branch's changes of that file are in other functions.

### Devel `510e9a496` (wave 157, protocol 9)

- Conflicts: two generated documents only (regenerated).
- In the client files this branch changes, the wave adds two `case` lines to `rpc_status_to_efs` (`inode_rpc.c`: the two new reply codes, "is a directory" and "not a directory"). The errno they become is set in `efs_fuse/namespace.c`, which this branch does not change. This branch changes no wire message.
- No test of this branch builds a client declaration of its own: `test_live_protocol_version.py` reports 33 hand-built declarations, all on protocol 9.

### Two test failures, both in harnesses

Both harnesses moved on without waiting for a second thread to look at the state they had just made. No time limit and no product code changed. The other cases of these and the other pool tests were not searched for the same pattern.

#### `k171_ticket_wait`, the batch case

Seen once in 4,400 loaded rounds on `fcstor005` at `6c1fe4936`: the batch case ran into the test's 10 s limit. The owner (`put_ticket_owner.c`) did what its rules say; the harness assumed an order between two threads that nothing enforced.

| Step of the case | What went wrong under load |
|---|---|
| the sender's wait ends; the case checks that caller `c` returns busy and moves on | caller `b`, behind it, had not yet looked at its own expiry |
| the next step raises the batch count by hand and counts the sleeps of caller `e` | `b`, looking late, saw the raised count, renewed and stayed in the line; its sleeps stood in for those of `e` |
| the clock takes its last step | `e` had looked late too, renewed at that step and never expired: the fake clock had stopped |

Fix (`e0293dc9e`, test only): the case waits until `b` is asleep in the owner's wait for a ticket whose own wait is over, before it moves on.

Reproduce, Linux, from a built tree: this makes a copy of the test that keeps its binaries instead of running them, then runs the batch binary 40,000 times, 96 at a time on 16 CPUs, 8 s each.

```bash
sed 's|subprocess.run(wrap()+\[exe\],check=True,timeout=10)|__import__("shutil").copy(exe,__import__("os").environ["KEEP"]+"/"+name)|' tests/test_k171_ticket_wait.py >tests/zz_ticket_keep.py
```

```bash
mkdir -p /tmp/k171-ticket && KEEP=/tmp/k171-ticket python3 tests/zz_ticket_keep.py
```

```bash
seq 40000 | xargs -P 96 -I{} sh -c 'timeout 8 /tmp/k171-ticket/batch >/dev/null 2>&1 || echo failed {}'
```

Before the fix (test of `acde0f3da`), by a script that stops at the first hang: 6 hung of 43,431 runs, and 9 of 39,422 with trace lines added; the stacks showed `e` asleep until 6600 at a fake time of 5600 and the trace showed `b` sleeping after the batch count moved. After it: 1,023,769 runs, none hung. Cleanup: remove `tests/zz_ticket_keep.py` and `/tmp/k171-ticket`.

#### `k171_append_identity`, the arrival-order case

Seen once, in the unit run of `b35c5b6c7` on `xorinox`: the pool mutant `identity: leaves without room` (a sleeper for an append identity leaves its sleep although the window is shut) passed the test, so 40 of 41 mutants of that step were killed. The case ends the oldest identity, waits until the sender it freed has ended its own, and ends the next one at once. A sleeper that had not looked in between found room again, and the mutant's wrong leave looked right. Fix (`fa8cf17df`, test only): after each step the case wakes the sleepers and waits until every one has looked and sleeps again.

Reproduce, from a source tree: `python3 scripts/evidence/k171/late_sleeper.py 10` makes a woken sleeper that finds no room 20 ms late, in a copy of the tree, and runs the case with and without the mutant. A second argument runs another test file, here the old one (`git show fa8cf17df^:tests/test_k171_append_identity.py`). On macOS with 10 runs each: the unmodified code passed 10 of 10 under both tests; the mutant passed 5 of 10 under the old test and 0 of 10 under the new one. Linux: the table above.

### The client half against the server half, on a mount

[`window_probe.py`](../../../scripts/evidence/k171/window_probe.py), whose server code is devel's (K191's server half). PASS at `b35c5b6c7`: 40 given-up appends with answered abandons left their file at size 0; with one abandon dropped the mount went as in [section 34](#34-k191-the-identity-window-accepted-for-commit-4-under-three-conditions-nov-28) (813 sends of the owed identity), and once it was answered the held calls went on without a remount, the file at size 0. The new case, a second mount of the client fault build:

| Step | Seen |
|---|---|
| a 131,072-byte `O_APPEND` record, `fsync()` | success |
| a second record whose reservation answer and abandon are both lost | `write()` = -1 `EIO` |
| a second thread appends 131,072 bytes through another descriptor | held by the mount's file hold (a line the script adds in the daemon), still waiting after 2 s |
| the abandon gets through (`retired=1`) | the second `write()` returns 131,072 |
| a mount of the plain `efs-fuse`, on another node, reads the file | 262,144 bytes: the first record, then the second, no NUL byte |

Both appenders are on one mount, the case the hold is for. Another mount appending to the file while the abandon is owed meets the server's `OPEN` row and waits; this script does not run it.

### Earlier heads (baselines only)

- `acde0f3da` / `6c1fe4936` (wave 156 and `a1898c463` merged, protocol 8; product code of the two the same): `xorinox` unit 93 of 93, its mounted part stopped when wave 157 arrived. `fcstor005`: TSan and ASan failed only the two TCP entries, every mutant set but K153 clean, K153's two fence survivors, and 6,199 of 6,200 loaded runs passed (the failure above).
- `d8c80fd83` (wave 156 merged): `xorinox` unit 85 of 85; mounted 41 of 44, the three read tests of wave 156 not started because the script's build lacked `tests/faults/mapttl-client` (added in `acde0f3da`); the probe passed. `fcstor005`: TSan 70 of 72 and ASan 86 of 88 (the two TCP entries), every mutant set but K153 clean, K153's two fence survivors, 6,200 loaded runs without a failure.
- `bf315c0fd` (before wave 156): `xorinox` unit 78 of 80, both failures one harness (`test_create_retry_identity`: gcc `-Werror`, a declared variable unused; fixed in `2da69e93f`), mounted 40 of 40. `fcstor005` clean but for the same two TCP entries.

### Reproduce

`xorinox`-like host: `git archive` the commit into `~/efs-k171/<tree>`; run `scripts/evidence/k171/head_linux.sh <tree> <commit> unit`, then `mounted` (each step under 300 s). The probe patches its tree, so it gets one of its own: there `make efs-fuse efs-mgmt efsd tests/faults/efsd`, then from `~/efs-k171`: `bash <tree>/scripts/evidence/k171/mount_run.sh <name> <tree> python3 scripts/evidence/k171/window_probe.py`. A host without TCP: the recipe of [section 32](#32-commit-4-write-errno-at-the-unit-gate-on-a-full-store-k172-nov-28) with this commit. The rerun of the changed test: `python3 tests/test_k171_append_identity.py`, `scripts/evidence/k171/pool_mutants.py append: identity:`, `scripts/evidence/k171/late_sleeper.py 20`, the entry `k171_append_identity` of `tests/sanitizer_check.sh` for `tsan` and `asan`, and the loaded rounds of `head_linux.sh`. Cleanup: remove the trees.

Binaries, SHA-256 prefixes. `xorinox` `b35c5b6c7`: `efs-fuse 20c7de65`, `efs-mgmt 9e2153e0`, `efsd 135f94bf`, `tests/faults/efsd 6535d53a`; the U1 rebuild `efs-fuse 45d5856a`; the probe tree `efs-fuse e5c60384`, `efsd 5b0ce6c2`. `fcstor005` `b35c5b6c7`: `efs-fuse c5782851`, `efs-mgmt 0d553969`, `efsd 3b09e1a6`, `tests/faults/efsd b7cf3524`. Baselines: `xorinox` `acde0f3da` `efs-fuse 6a12193f`, `efsd afeadac3`; `d8c80fd83` `efs-fuse 24976b80`, `efsd 37070993`; `bf315c0fd` `efs-fuse c58e876e`, `efsd 209ff779`; `fcstor005` `6c1fe4936` `efs-fuse 60b780fc`, `efsd 4bb46bce`; `d8c80fd83` `efs-fuse bc4f61e2`, `efsd 6e91be27`; `bf315c0fd` `efs-fuse 31dd5547`, `efsd 84369828`.

Text logs, outside Git, in `~/efs-artifacts/k171-change1-20261127/commit4/` (SHA-256; what was removed from the hosts is in `PRUNED.txt` there):

- `xorinox-head39-b35c5b6c7-logs.tar.gz` (with the `28b6e6723` rerun) `938852ddef037ecf4064cbdd7d6cef608068b0de51d57a7fa61fa4a4eb416806`
- `fcstor005-b35c5b6c7-logs.tar.gz` (with the `28b6e6723` rerun) `2a6482c493ced663d9bd39f31fea2b19c05d2ea958e24e67f9d9f030791815c0`
- `xorinox-head38-acde0f3da-and-ticket-repro.tar.gz` `fabbb8d685ed44ae54e81f83f2aed6c81ace9d6119d18d6ae97aa4ab69e29a1b`
- `fcstor005-6c1fe4936-logs.tar.gz` `38d92a2624f12a6b508827f3b4ef0a961895f6aec58cf8882afc3693b12aa95a`
- `xorinox-head37-d8c80fd83-logs.tar.gz` `d97ffebd23fa2fc2ad30c8e8c2bffbdc3267a9fa7bcbb1f53cc64f8d73e9dc4b`
- `xorinox-window-probe-d8c80fd83.tar.gz` `fe5e46c0fd5f203218b2919ebb78738128390eebf18536d236ea5a28bd3c983b`
- `fcstor005-d8c80fd83-logs.tar.gz` `cb88ccca251dfc996f7a23dd9d059006233e4a351b80990eb88c7aa888b79102`
- `xorinox-head36-bf315c0fd-logs.tar.gz` `a2534406570225f550e99dadfa0784ca1c459772f0dfc3175b2636cf3ce8001a`
- `fcstor005-bf315c0fd-logs.tar.gz` `b27698b53d9d6f6cee45fc3df74187ddeffc43329d788705da06e7c52851aa0a`

## 37. Commit 4: the review of Nov 29 (a halted leader while an abandon is owed)

**Verdict: B1 of the review is not confirmed on TCP; RDMA live NOTRUN. A defect of commit 4 found by the run (below) and S1 and S2 are fixed: PASS on `xorinox` (loopback TCP, three members on one host) for the units, sanitizer entries, mutants and mount tests listed. S3 is not changed (question open) and S4 needs no change.** Purpose: K171 and K191 (neither closes). Code: `db5750838` (parent `09125086b`). NOTRUN: `make test-all`, gcc 11, RDMA, `node9900`, `fstor007`, a cluster across hosts.

### B1: does one silent member keep the abandon unanswered?

In POSIX terms, had it been so: on a mount of a cluster that still has quorum, `open()` of any file and `mkdir()` return -1 `EBUSY` after 30 s for as long as one member is silent. No call of any run failed.

Run ([`test_k171_halted_leader_abandon.py`](../../../tests/test_k171_halted_leader_abandon.py)): both groups led by node 1, the lowest voter id; the mount entered by node 3. One `O_APPEND` `write()` succeeds; members 2 and 3 are stopped (`SIGSTOP`), the next `write()` fails and its abandon is owed; node 1 is stopped with its connections open and 2 and 3 are resumed. Two threads then loop `open(O_RDONLY)` of another file and `mkdir()`. Times from the resume. "Before" is the product code of `09125086b`, "after" that of `db5750838`. "No cut" is a stand-in for a transport without the client's reply-wait cut: `efs_client_conn_await_reply` made to return at once.

| Build and run | Abandon answered | Longest `open()` / `mkdir()` |
|---|---|---|
| before, TCP, probes from the resume (1) | 6.1 s | 6.1 / 6.0 s |
| before, TCP, probes only once answered (1) | 6.2 s | 0.0 / 0.0 s |
| after, TCP, probes from the resume (3) | 6.1 to 6.2 s | 6.1 / 6.1 s |
| after, TCP, probes once answered (1) | 6.1 s | 0.0 / 0.0 s |
| before, no cut, probes from the resume (1) | 10.1 s | 30.4 / 10.1 s |
| before, no cut, probes once answered (2) | 15.1 s | 5.0 / 5.0 s |
| after, no cut, probes from the resume (2) | 15.1 s | 30.2 to 30.5 / 30.2 to 30.5 s |
| after, no cut, probes once answered (1) | 15.1 s | 5.0 / 5.0 s |
| before, no cut, **nothing owed**, 39 s outage (1) | none owed | 30.4 / 10.1 s |
| after, no cut, **nothing owed**, 39 s outage (1) | none owed | 30.3 / 10.1 s |
| after, no cut, **nothing owed**, 30 s outage (2) | none owed | 30.2 and 30.5 / 10.1 and 30.6 s |

What the code and the logs say about the review's three steps:

- **`INODE_APPEND` is under the reply-wait cut.** `rpc_identified` is only the first clause of `rpc_reply_wait_cut`; its switch has `case EFS_MSG_INODE_APPEND` for a request that carries the ACK suffix (`src/client/inode_rpc.c:1169`, devel the same), and `append_flagged` builds exactly that request. After 1 s of silence (`EFS_NODE_PROBE_MS`) the client probes the member with an exchange of at most 5 s (`EFS_NODE_ADMISSION_MS`); a silent one is marked down and the waits on it are cut. That is the 6 s of the TCP runs: in the run with no other call, `node-waiter-cut: node=1`, then `retry type=71 attempt=0 why=recv`, and the answer 83 ms later.
- **The next send can go to the halted member again: seen without the cut.** With no cached leader the voters are taken in id order and `skip` starts at 0 in each call. In the stand-in's quiet run the first send ends at its own 10 s, the next dials node 1, gives up after 5 s ("node 1 refused or did not answer the protocol 9 declaration") and the same call takes the next voter (`slow-ok type=71 ... us=5079458`): 15 s. In the one run of the old build with probes beside it, the abandon was answered at 10 s, when its first send ended. The abandon is not pinned.
- **RDMA, by reading only:** `efs_client_conn_await_reply` returns at once for a connection with an RDMA channel (`conn->rc`, `node_cache.c:1150`), so there is no cut, which is what the stand-in does for every connection. A receive that fails at the thread deadline marks the connection broken and returns a network error (`message_pause`), and the declaration of a new connection is exchanged over TCP before the upgrade, so RDMA behaves as the stand-in does: the send's 10 s, then the dial's 5 s.
- **The 30 s calls of the stand-in are `LOOKUP`s (type 43) sent to the halted member without the cut.** They occur with nothing owed. Such a call succeeded at about 30.4 s, close to the 30 s at which a call gives up; this is not fixed here and not an abandon matter. Which probe meets one varies between runs.

Not exercised: on TCP, the order in which a send starts with less than 5 s of its 10 s left (by reading it ends within 10 + 5 s). Two runs of the old build with the leader's stop shifted by 6 s, through a knob since removed, gave 5.9 and 6.0 s. Remembering the silent member across the worker's rounds (the review's first proposal) would save about 5 s without the cut; the second proposal, the abandon under the cut, is already so. Neither is built.

The test's bounds (20 s, TCP) hold only with the cut: with `EFS_TEST_TRANSPORT` set to a transport without it, its probe bound can fail as the stand-in does. The test sets TCP itself, and no recipe or gate script of the repository sets that variable.

### The defect the run found: a `write()` past its end spun on its own abandon

In POSIX terms: on a mount of a cluster without quorum, an `O_APPEND` `write()` that fails returned -1 `EIO` after about 39 s instead of at its 30 s, and in the last 9 s sent nothing. Another mount read no NUL byte in any run.

`append_abandon_identity` gives the writer's own abandon up to 10 s. Past the end of the call's wait scope an RPC sends nothing, so the loop repeated an empty call until its 10 s ran out (about 70 `retry-stop type=71 attempts=0` lines). It now stops there and the owed worker, which has no scope, sends the abandon. Behaviour change against devel: past the call's end `write()` returns at once with the abandon still owed; devel gives it up to 10 s to cancel before returning. Until it is answered the file stays held ([section 33](#33-k191-c2-a-write-holds-its-file-from-its-first-send-nov-28)).

| Quorum back 31 s into the `write()`, leader not stopped | `write()` returns | Calls that sent nothing | Abandon seen answered |
|---|---|---|---|
| before | -1 `EIO`, 39.1 s | 71 | 39.2 s |
| after (2 runs) | -1 `EIO`, 30.3 s | 0 | 31.1 s |

Not fixed, same cause, seen by reading and in the log: after a foreign-open refusal at the call's end `append_holder_query` sends nothing, and the line says `holder=unknown`. The errno does not change.

### S1 to S4

| Item | State |
|---|---|
| S1, a refused `pthread_create` of the owed worker | Fixed. Before: the reservation was never cancelled until unmount, and later `write()`s of that file returned -1 `EAGAIN`. The open retry worker's pass now calls `append_abandon_pass`, which starts the worker if something is owed. `efs_fuse_init` cannot fail the mount (it returns `void`), so the mount is not failed. Unit case in `test_k191_owed_abandon.py` |
| S2, `append.h` | The contract states the file hold and the owed abandons as built |
| S3, the worker's `usleep` backoff (2 to 100 ms) | **Not changed at this commit; changed in [section 39](#39-s3-the-owed-abandons-pace-and-the-halted-leader-over-rdma-nov-29).** An abandon can be answered early with no later client event: the server's `BUSY` (a member not running; a stale exact-image conflict, which `host_append_abandon` maps to it). A wait on events only would leave it owed for ever on a quiet mount. Two more early answers, a session the owner reports `FENCING` and a second `UNREGISTERED`, were not traced to any client event either. The older loop in `append_abandon_identity` (devel code) is listed for commit 5 |
| S4, `follow_only` and the wait stubs | No change. On macOS, removing `own.follow_only = 1` in `put_ticket_owner.c` fails `test_put_ticket_owner.py` and `test_put_ticket_compact.py`; dropping the `follow_only` test in `efs_client_rpc_bounded` or `efs_wait_over` (`progress.c`) fails `test_k171_progress.py`. `test_k171_ticket_wait.py`, which uses the stubs, passes each of those three |

### Two notes of the review, answered by reading

- **The receipt lookup's last TCP pass after the caller's end:** the held connections are polled with a timeout of 0 (a member gets a turn only with a new query), so a silent member costs nothing there. Only an answer that has begun and not finished can take up to the 2 s receive timeout (`EFS_RECEIPT_TURN_MS`) for each held member. RDMA holds none.
- **The sync `REPORT` not sent with too little time left (`report-late`):** the run returns busy, the held loop repeats only on a held unit or a resolved stale record, so `fsync()` and `close()` return -1 `EIO`, an `O_SYNC` `write()` likewise; the records stay marked for the next flush. On a full store it is `EIO` too: the room wait turns busy into `EAGAIN`, then `ENOSPC`, only if the call had waited for room and its end had passed.

### Runs (`xorinox`: Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; mounts: three members and the mounts on one host, 1 GiB quota each, TCP on loopback, buffered)

| Run | Result |
|---|---|
| units: `test_append_reserve_budget`, `append_idle_publish`, `k191_owed_abandon`, `k191_one_file`, `k170_open_flush`, `k171_append_identity`, `k171_append_handoff`, `fuse_lease_retention`, `k150_collector`, `k159_lookup_pin`, `open_retry_fairness`, `stop_dirty_drain`, `append_stage_order`, `put_ticket_owner`, `put_ticket_compact`, `k171_progress` | PASS |
| TSan (`EFS_TEST_TSAN=1`) and ASan/UBSan (`EFS_TEST_SANITIZE=1`) of `k191_owed_abandon` and `k191_one_file` (the reserve-budget harness takes neither) | PASS |
| mounted: `k191_late_reserve`, `k191_failed_append`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k42_peer_stop_open`, `k188_held_append` (open, closed, stale-cut, lost, relen, held) | PASS |
| `halted_leader_mutants.py` | 2 of 2 killed, 157 s |
| `pool_mutants.py K191: identity: append: handoff: lock:` (two of them new) | 87 of 87 killed, 208 s |
| budget row of the new test: 44.7, 45.2, 45.2 s solo | 60 s |

The new test failed no unit or mount run above. Without the fix, `test_append_reserve_budget.py` fails its new case (a send past the scope's end). The control mode of the new test was changed after the runs with a 39 s outage: it now stops the members for 30 s, as long as the fixed `write()` takes; its gated path is unchanged. NOTRUN here: gcc 11, `make test-all`, RDMA, other hosts.

**Missed by those runs:** at `db5750838` the C test `tests/test_open_interface`, which links the real `open.c`, does not link (`append_abandon_pass` undefined), so `make test` and both sanitizer gates fail to build it. Found by the sanitizer build of the whole-file gate's tree; the stub is in the commit that adds this paragraph. With it, on `xorinox`: `make -k test-bins` builds every test binary and `./tests/test_open_interface` passes.

### Reproduce

A Linux host with FUSE, from a tree of the commit that carries this section; each step under 300 s.

```bash
make -j16 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
python3 tests/test_k171_halted_leader_abandon.py
```

```bash
python3 scripts/evidence/k171/halted_leader_mutants.py
```

```bash
python3 scripts/evidence/k171/halted_leader_variants.py quorum-back
```

```bash
python3 scripts/evidence/k171/halted_leader_variants.py no-cut
```

`K171H_QUIET=1` (probes only once the abandon is answered) and `K171H_CONTROL=1` (nothing owed) apply to the test and pass through the `no-cut` variant. A "before" figure: the same commands in a tree of `09125086b` with these test and script files laid over it. Cleanup: remove the tree; a failed test run keeps its directory under `TMPDIR` and says where.

Binaries, SHA-256 prefixes: after, `efs-fuse 0cfb624e`, `efs-mgmt ecdbb8d3`, `tests/faults/efsd 344187fc`; before, `efs-fuse bf2704a6`; after with no cut (the first runs), `efs-fuse 3120ecbb`. Text logs, outside Git, in `~/efs-artifacts/k171-commit4b-20261129/xorinox/` (SHA-256): `logs-b1.tar.gz` `a80740f4c347bf47b41f449b44c4ff02c0e435f3230d7681cb95365902251203`, `logs-v.tar.gz` (the script runs and the 30 s controls) `35eb7369b4d6c36fabc1e4792cbb8fd423113130901b10260ceb6738a168ca10`.

## 38. The whole-file gate for K201's cut (Nov 29)

**Verdict: PASS on macOS and on `xorinox` (gcc 14.3.1) for the gate's unit tests, 33 of 33 mutants and the runs below, with six mounted runs on `xorinox` that never raise the gate; NOTRUN on gcc 11, `make test-all`, RDMA, a cluster across hosts, and any mount in which the gate goes up.** Nothing on this branch calls the new function, so no mount behaves differently with it. Purpose: K201 (its review's blocking finding B1), asked for by the coordinator. Source: this section's commit, on `038a7b1e6` (first written on `09125086b` as `49f9b9a81`).

**The failure it is for (by reading; K201 reproduces it first).** K201 makes `fsync()` and `close()` hold the records above the lowest byte of the file that is accepted and not stored. A second thread writing single chunks lower in the file can leave such a byte in every one of the 16 rounds: `fsync()` then returns -1 `EIO` on a healthy store. The unit gate stops only writes that form or touch a publication unit.

**What is built** (`src/client/write.c`).

- `unit_gate_cut(floor)`: a run of a one-file REPORT calls it when it holds records behind its cut. It flags the REPORT's gate; the held loop raises that gate as before (only for a caller in a wait scope) and lowers it when the REPORT ends. While it is up, no new write of the file that ends past `floor` begins; the lowest floor of the REPORT stands.
- The first run of a REPORT now has the gate to flag. `report_units_shape` leaves a flagged gate up, units or none.
- `unit_gated` asks every gate of the file: two REPORTs of one file each have one.
- No new wait, deadline or round count.

**In POSIX terms, once K201 calls it.** A `write()` at or above the floor waits while an `fsync()` of the file is in these rounds. It follows that REPORT's progress, and returns -1 `EAGAIN` (`ENOSPC` on a full store) when its wait ends, as a unit write does today.

**Limits.** A single-chunk `write()` that had already begun is not waited for and can leave one more round held (`shortcut:` comment). `O_APPEND` writes do not ask the gate: `fsync()` and `close()` hold them out with the append stripe during their REPORT. The REPORT that `efs_client_truncate` (`ftruncate()`, `truncate()`, `open()` with `O_TRUNC`, a `fallocate()` that grows the file) and the time-setting paths of `ops.c` run has no wait scope, so its gate never goes up: by reading, `ftruncate()` beside any lower writer of the file can still use up the 16 rounds and return -1 `EBUSY` under K201 (the time-setting drain ignores that result). A whole-mount REPORT has no gate.

**Not built.** A pressure pass that applied no chunk record still counts as a drain. Reporting it busy changes what both pressure loops do next (the `write()` loop stops trying other files, the background pass stops and logs) and the harnesses of the held loop; it belongs with commit 5's cache wait.

**Runs.** macOS (27.2.1, Apple clang 21.0.0): of the 53 unit tests that compile `write.c` and start no daemon, 52 pass; `test_meta_flush_batch` fails there on `09125086b` too. `report_units_mutants.py` (needs the git checkout): 2 of 2 killed. `held_unit_mutants.py`: 33 of 33 killed.

`xorinox` (Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; mounts: three members on one host, TCP on loopback, buffered), a copy of the tree `be324be57` plus the stub of `038a7b1e6`; `src/client/write.c` SHA-256 `ba9e9fbd`:

| Run | Result |
|---|---|
| `make -j16 tests/faults/efsd efs-fuse efs-mgmt` | built; no warning in `write.c` |
| `make -k -j16 test-bins`; `./tests/test_open_interface` | every binary builds; PASS |
| the 53 `write.c` unit tests; 9 unit tests that read `open.c` or `append.c` | 52 and 8 pass; both times only `test_code_graph` fails, which needs the git checkout (PASS in it) |
| `sanitizer_check.sh` `tsan` and `asan`, `EFS_SAN_ONLY='k171_unit_gate k122_report_loop k171_report_wait'` | PASS, 3 of 3 each |
| `test_k171_unit_gate.py` 15 times each plain, TSan, ASan/UBSan | no failure |
| `held_unit_mutants.py`; `k122/report_loop_mutants.py` | 33 of 33 killed, 70 s; head passes, 6 of 6 killed |
| mounted: `test_k171_halted_leader_abandon`, `test_k191_failed_append`, `test_k171_close_slow_put`, `test_k122_late_report` (default and `delta`), `test_k38_swept_hint_live` | PASS; no mount or process left |

Binaries, SHA-256 prefixes: `efs-fuse be016cd9`, `efs-mgmt 67ffd801`, `tests/faults/efsd 4aae059f`. Text logs, outside Git: `~/efs-artifacts/k171-commit4b-20261129/xorinox/logs-gate.tar.gz`, SHA-256 `6529d7440ac525ddea01e688fd73ce727eb234d40f874e149659d9c343656186`.

**Reproduce:** from a tree of this section's commit, `python3 tests/test_k171_unit_gate.py` (`EFS_TEST_TSAN=1` or `EFS_TEST_SANITIZE=1` for the sanitizer builds), `python3 tests/test_k171_held_unit_deadline.py`, `python3 scripts/evidence/k171/held_unit_mutants.py`, `python3 scripts/evidence/e2/report_units_mutants.py`, and the commands of the table. `sanitizer_check.sh` needs a tree that has not been built. `k122/report_loop_mutants.py <output directory>` takes its baseline from Git, or from `K122_BASELINE_SOURCE`: a file with `src/client/write.c` of `ac1862cc5`. Cleanup: remove the tree and the output directory.

## 39. S3: the owed abandon's pace, and the halted leader over RDMA (Nov 29)

**Verdict: S3 is built: PASS on `xorinox` (gcc 14.3.1) for the build, unit tests, mutants, TSan, ASan/UBSan and mounted runs over loopback TCP listed. The halted-leader case ran over RDMA on `fcstor005` (gcc 11.5.0): the owed abandon is answered, and `open()` and `mkdir()` do not fail, but with an abandon owed they took 30.1 s, so the test's 20 s probe bound FAILS there, with this change and without it.** NOTRUN: `make test`, `make test-all`, the unit tests and mutants on gcc 11, a cluster across hosts, `node9900`, `fstor007`. Purpose: K171 and K191 (neither closes); the coordinator's rulings on S3 and B1 of [section 37](#37-commit-4-the-review-of-nov-29-a-halted-leader-while-an-abandon-is-owed). Code: `a9bd9dfb1` (parent `7a77fb889`); the tree tested is `faad56e0b`, which adds the code graph only.

### The change

In POSIX terms: after an `O_APPEND` `write()` fails, the mount cancels its reservation in the background. Until that is answered a further `write()` of the file waits (-1 `EAGAIN` at its end). No call returns anything new.

Before, the worker slept 2 to 100 ms (`usleep`) before every round. Now:

- A send that ends **before its own 10 s bound** without a verdict is followed by a wait on a condition, on the client's `BUSY` ladder: 50, 100, 200, 400, then 800 ms. The ladder has one definition (`include/efs/busy_pace.h`), shared with `rpc_writer_retry_pause`. This covers the server's `BUSY` and every other early answer: a session reported `FENCING`, a second `UNREGISTERED`, a local failure.
- Why timed: the server answers `BUSY` for a member that is not running and for a conflict with another transaction on the file's row, and no client event says that either has passed.
- A new owed abandon, a `write()` that starts to wait for the file, a change of a group leader noted by another thread, and unmount end the wait at once. Such an event gives one immediate round; the ladder is not started again. A leader noted by the worker's own send is no event: that send already went on to it, and a note that changed on every send would remove the pause.
- A send that **ran to its bound** is followed by the next at once. It spent its 10 s waiting for the reply or a connection. This is the reading taken of "every other outcome waits on an event": a further wait for some event would leave the reservation uncancelled on a mount with nothing else to do.

Against the old head, a lasting `BUSY` is now asked at most 1.25 times a second for each round instead of 10, and the first repeat comes after 50 ms instead of 2 ms. The writer's own loop (`append_abandon_identity`, devel code) is unchanged.

Code: `append.c` (the worker), `inode_rpc.c` (a hook, `efs_client_leader_moved`, called when the noted leader of a group changes). Tests: `test_k191_owed_abandon.py` gains the ladder's call count, each wake-up within 400 ms on the 800 ms step, the ignored own note, the immediate resend after a send at its bound, and unmount during a wait; its first new assertion fails on the old `append.c`. `test_client_leader_forget.py` checks that the hook runs once per change. Twelve other test harnesses gain the new header or the hook's declaration.

### Runs on `xorinox` (Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; mounts: three members and the mounts on one host, 1 GiB quota each, TCP on loopback, buffered)

| Run | Result |
|---|---|
| `make -j16 tests/faults/efsd efs-fuse efs-mgmt`; `make -k -j16 test-bins` | built, no warning in `append.c` or `inode_rpc.c`; every test binary links |
| the 154 test commands that read `inode_rpc.c`, `efs_fuse/append.c` or `client_internal.h` and start no daemon, 6 at a time | 154 pass, 21 s |
| `pool_mutants.py 'K191: owed'` | 27 of 27 killed, 71 s (macOS also 27 of 27) |
| `sanitizer_check.sh` `tsan` and `asan`, `EFS_SAN_ONLY='k191_owed_abandon k191_one_file'` | PASS, 2 of 2 each |
| `test_k191_owed_abandon.py` repeated about 60 s each: plain, TSan, ASan/UBSan, plain beside 32 busy loops | 8, 8, 8 and 7 runs, no failure (row 30 s; one run with its compile about 8 s) |
| `halted_leader_mutants.py` | 2 of 2 killed, 160 s |
| mounted: `k171_halted_leader_abandon` (abandon answered 6.2 s, `open()` and `mkdir()` longest 6.1 s), `k191_failed_append`, `k191_late_reserve`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k188_held_append` (open, closed, stale-cut, lost, relen, held), `k42_peer_stop_open` | PASS; no mount or process left |
| `k137_foreign_hold`, six runs in all | PASS. In the first, one waiting mount sent 9 cancel requests for its one acknowledged cancel, the test's upper bound; the other mounts of that run and all mounts of the five repeats sent 1. These come from the writer's own loop, not from the worker |

Binaries, SHA-256 prefixes: `efs-fuse 034ca5c0`, `efs-mgmt 00526203`, `tests/faults/efsd 99c49dfe`.

### The halted leader over RDMA (`fcstor005`)

Host: gcc 11.5.0, Python 3.9.25, 24 CPUs, `mlx5_0` with an Ethernet link layer (RoCE), port active; `EFS_TRANSPORT=rdma`, `EFS_RDMA_DEV=mlx5_0`; three members and the mounts on this one host, set up over TCP on 127.0.0.1 (listeners seen: ports 18300 to 18306), 1 GiB quota each, buffered. Every member and mount of every run logged `transport rdma` (`transport tcp` in the TCP run). Test and steps as in [section 37](#b1-does-one-silent-member-keep-the-abandon-unanswered); "without the change" is the product code of `7a77fb889` built on the same host. Times from the return of the quorum.

| Run (count) | Abandon answered | `open()` / `mkdir()` | Test |
|---|---|---|---|
| RDMA, abandon owed, probes at once (2) | 15.0 s | one call each, success, **30.1 / 30.1 s** | FAIL (20 s bound) |
| the same without the change (2) | 15.0 s | one call each, success, **30.1 / 30.1 s** | FAIL (20 s bound) |
| RDMA, abandon owed, probes once it is answered (1) | 15.0 s | one call each, success, 5.0 / 5.0 s | PASS |
| RDMA, **nothing owed**, 30 s outage (2) | none owed | 133 and 134 / 125 calls, none failed, longest 5.0 / 10.0 s | PASS |
| TCP, abandon owed, probes at once (1) | 6.1 s | 16 / 15 calls, none failed, longest 6.1 / 6.1 s | PASS |

In every run that had the failing `write()` it returned -1 `EIO` at 30.3 s, and another mount read the first append's 131,072 bytes and no NUL byte.

- **The abandon's 15 s:** its first send, to the halted member, ends at its own 10 s; the next dials that member, gives up after 5 s and is answered by another voter (`slow-ok type=71`, 5.0 s). No run over RDMA logged `node-waiter-cut`: there is no reply-wait cut.
- **The 30.1 s calls:** two `LOOKUP`s (type 43) sent to the halted member when the probes start. Each receive fails with a network error 30 s later (`why=recv rc=-6`) and the call then succeeds on another member. A program sees `open()` and `mkdir()` succeed, 30 s late, close to the 30 s at which a call gives up.
- **Not explained:** why the first calls meet the halted member for 30 s with an abandon owed and for at most 10 s with nothing owed. [Section 37](#b1-does-one-silent-member-keep-the-abandon-unanswered)'s stand-in showed 30 s calls with nothing owed too; this run did not repeat that over real RDMA. The wait is a `LOOKUP`'s, which this branch does not change (K106's subject).

Limits: one host, loopback addresses through one adapter, one halted member, three members; no InfiniBand link, no cross-host run.

Binaries, SHA-256 prefixes: with the change `efs-fuse 553aed9a`, `efs-mgmt f6a96282`, `tests/faults/efsd cd28fbdc`; without it `efs-fuse 49d3b61a`, `tests/faults/efsd 4a7063e8`.

### Added to the commit 5 list

- **A server that holds the abandon until it can answer** (S3, option b; server code, not designed): on a conflict with another transaction on the file's row, `host_append_abandon` waits for that transaction to resolve and runs again; while the member is not running it parks the request until the member runs or can name the leader. Both end at the sender's deadline, and the client's pace for these two answers then goes.
- **errno:** an `fsync()`, `close()` or `O_SYNC` `write()` whose sync `REPORT` was not sent for lack of time returns -1 `EIO` also on a full store, where the K176 rule says `ENOSPC` ([section 37](#two-notes-of-the-review-answered-by-reading)).
- **A 3.2 s resend wait** reported by the K190 client work: its five refusals on devel each show 3.15 to 3.22 s between two `stale-class` lines of one unit's records, which the writer-view `BUSY` pauses (3,150 ms) would fit. Looked at on Nov 29 as [K208](../k/K208.md), by reading and the [facts session](facts-four-findings-20261129.md)'s logs, nothing run: `stale_retry_owned` asks for a writer view that stays `BUSY` while the chunk's lane is unswept (8 asks, 3,150 ms of pauses), and an overwrite resent after that wait carries an epoch older than the newest shrink. Commit 5 as listed removes neither that wait nor the `EIO`: the `REPORT`'s own 30 s without an applied record stays. A client change is proposed, not designed in detail or built.
- The `REPORT` re-send in `write.c` keeps its own copy of the ladder (50 ms doubling to 400 ms).
- Listed before: the `usleep` of `append_abandon_identity`; the cache wait and the report-room wait do not follow the PUT; a pressure pass that applied nothing counts as a drain.

### Reproduce

Linux with FUSE, a tree of this section's commit; each step under 300 s.

```bash
make -j16 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
python3 tests/test_k191_owed_abandon.py && python3 tests/test_client_leader_forget.py
```

```bash
python3 scripts/evidence/k171/pool_mutants.py 'K191: owed'
```

```bash
EFS_SAN_ONLY='k191_owed_abandon k191_one_file' bash tests/sanitizer_check.sh tsan
```

(`asan` likewise; the script wants a tree that has not been built.) The mounted tests of the table are `python3 tests/test_<name>.py`. The 154 commands are those of `tests/budgets.tsv` and the remaining files of `tests/` whose source names one of the three files and does not use `k33_daemons`; the list as run is in the log archive.

RDMA, on a host with an active RDMA device (build with `EFS_FUSE_PREFIX` set if the system's libfuse is too old):

```bash
EFS_TEST_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 MEMBER_PROOF=1 python3 scripts/evidence/k171/ports_run.py 18300-18399 tests/test_k171_halted_leader_abandon.py
```

Add `K171H_QUIET=1` or `K171H_CONTROL=1` for the other two modes, and `EFS_TEST_TRANSPORT=tcp` for the TCP run. Without the change: the same in a tree with `git diff a9bd9dfb1 7a77fb889 -- src include Makefile` applied. Expected with an abandon owed and probes at once: FAIL on the probe bound. Cleanup: remove the tree and `TMPDIR`; a failed run keeps its directory there and says where.

Text logs, outside Git, in `~/efs-artifacts/k171-s3-20261129/` (SHA-256): `xorinox/logs.tar.gz` `950ee3dffe1fc21a279e9d1265a1d57c9dd9356477e89c9692d3f5588eb7212d`, `fcstor005/logs.tar.gz` `dc37f4aacb7035fc8ccd4d92014ded942214c8e69e26e4aebf65dd4602046e20`. The remote trees were deleted.

## 40. The idle writer: a file's REPORT is asked for when its last upload ends (Nov 29)

**Verdict: PENDING-VERIFY.** Purpose: the second finding of [K201](../k/K201.md)'s review (S2), released by the coordinator: when a writer makes no further call, nobody sends the REPORT that would publish what an earlier one left out. Source `fb9d7b807` and `2ee514e14`; test `d623f15cb`.

**In POSIX terms.** A process `write()`s and then does nothing more with the file: no `fsync()`, no `close()`. Another mount's `stat()` and `read()` show only what a REPORT has published; the rest reads as the previous size and content, without an errno, for as long as the writer idles. With this change one more REPORT is asked for once the file's uploads have ended. No errno and no wait changes. It does not make every written byte visible (limits below).

### The trigger

`report_idle_ask` asks the flush thread for the file when it has **no open PUT window** and a chunk has landed since the last REPORT took its dirty record. It runs after every window close but the retired base fetch's (nothing was uploaded), after a landing, and at the end of a REPORT run for each file the run detached marks from. At the close inside the reclaim flush, under the cache locks, it asks without the landing condition. `put_win_busy` (`put_window.c`) answers the window question.

**Lock order.** New: cache mutexes, then `meta_flush_mu`. No path takes a cache mutex, or any other mutex, while it holds `meta_flush_mu`: its holders are `meta_flush_queue` (queue operations only), `meta_flush_main` (unlocks before the REPORT) and `efs_client_stop_meta_flush` (sets the stop flag); found with `grep -rn meta_flush_mu src include`. The first build of the reclaim site had an inversion: without a flush pool the enqueue takes `dirty_mu`, which a REPORT's snapshot holds while it takes cache mutexes. Not seen to happen (reclaim stops before the pool); `2ee514e14` makes that site ask a running pool only, through a function that takes `meta_flush_mu` and nothing else.

It is **not** the trigger as released ("when that chunk lands"), nor K201's design note items 1 to 4. The first build (`2edae973a`) marked a file a REPORT had held records of and asked at every landing. Measured with an earlier form of the script below: 147 to 176 REPORTs for the 256 MiB streamed file against 11 to 14 without it, about 200 to 215 against about 103 for the paced one, and a writer could be left up to 21 MiB short with every upload done, because a file no REPORT had held was not asked for. The new trigger needs no mark of why records were held. Item 4 of the note (a 100 ms re-enqueue of a failed round) is not built.

### Measured (`xorinox`, 5 runs per tree, alternating)

Three members and two mounts on one host, TCP on loopback, 1 GiB quota per member, 1 MiB `write()`s into 128 KiB chunks. `stream`: 256 writes back to back. `paced`: 100 writes 50 ms apart. `slow`: 40 writes 50 ms apart, every member answering a fragment PUT 300 ms late. Each file is left until no new REPORT appears for 2 s, then `fsync()`ed. Before: `9c81ce0d3`; after: `b025a9829` (`2ee514e14` changes only the reclaim site's call, which with the pool running does the same).

| File | REPORTs before `fsync()`, before / after (runs 1 to 5) | Chunks uploaded and unread by the other mount, before / after | Whole uploaded 1 MiB writes unread, before / after |
|---|---|---|---|
| stream | 17 19 25 17 17 / 17 19 20 24 18 | 168 112 0 182 210 / 189 196 105 98 105 | none / none |
| paced | 103 103 102 103 103 / 197 194 194 192 192 | 69 63 112 70 56 / 70 63 49 126 49 | none / none |
| slow | 42 in every run / 42 in every run | 24 0 14 24 32 / 0 0 0 0 0 | 3 0 0 3 4 / none |

- **Gain:** with late PUTs, the tree before left 3 or 4 writes, uploaded in full, unreadable on the other mount in 3 of 5 runs; the head in none of these 5. In 100 further slow files (`report_rounds.py 25`, 2 runs per tree, alternating): before, such a write in 8 of 50 files (6 and 2); head, in 0 of 50. A chunk was left not uploaded in 17 of 50 files before and 19 of 50 on the head, in every case the split last chunk of a newest write (next but one bullet).
- **One run of the head failed the same way** and has no explanation: the fifth of a second series of 5 left 23 uploaded writes unread and the size at 16,777,216 of 41,943,040 bytes, 1 of 320 chunks not uploaded. The claim stops at that chunk's `write()`, so it is one of 128 to 135, with the 184 chunks of the later writes uploaded; its log was not kept. Not seen again in the 50 files above; **cause not traced.** The lost upload below is not ruled out (read in `dcache_reclaim_main`: a lost count stays one short, so each later sweep leaves some whole chunk behind, and the walk order picks which). Against it only: no slow file of the 100, nor of the 50 on `report-next` below, had a whole chunk missing at quiet. Whether the proposed fix covers this run is unknown.
- **Cost:** the paced writer sends about 1.9 times the REPORTs (one more per write: its uploads end between two writes). The streamed and slow files send what they sent. [Small files pay too](#small-files-what-they-pay).
- **Limit, both trees:** in `stream` and `paced` the last 128 KiB chunk of each of the newest writes (up to 30 chunks; at least 7 in all but one of 20 file runs) is not uploaded before `fsync()`. A 1 MiB `write()` is published whole or not at all, so those writes stay unreadable elsewhere and the size short by up to 30 MiB for as long as the writer idles. A REPORT cannot change that.
- **Why that chunk waits** (found with the mounted test below): from a buffer that is not page-aligned, as in this script, the kernel sends a 1 MiB `write()` as two requests that share its last chunk. A chunk filled in two parts is not uploaded when it becomes full; the background drain (once the cache holds an eighth of `EFS_DCACHE_HARD_BYTES`, 32 MiB by default), `fsync()` or `close()` uploads it. So a mount below the threshold keeps such a write unpublished however small it is: in one run with 40 MiB written and the threshold raised to 128 MiB, chunk 7 of the first write was not uploaded within 10 s. Devel behaviour, not changed here.
- **Not covered:** a REPORT that fails is asked again only by a later landing, window close or call ([section 44](#44-commit-5-pieces-b-and-a-another-files-drain-and-uploads-and-reports-nobody-asked-for-again-nov-30) adds: by the next REPORT that works).

### Checks

- `test_k171_report_wait.py` links the real `put_window.c`; case `the_last_upload_asks` (with 200 rounds of two threads landing at once) and counts of the five release sites, nine window closes and eight asks. `test_put_window_callers.py` counts an ask or a stated silence for every close. 13 `K201: kick` mutants in `pool_mutants.py`.
- **Mounted, without a helper that asks again:** `test_k171_idle_kick.py` (three members, TCP on loopback, two mounts): one page-aligned 1 MiB `write()` with the upload of chunk 0 held, then no call on the writer; the second mount must read the bytes within 10 s of the release. PASS 3 of 3 with the kick (0.11 to 0.14 s), FAIL 3 of 3 on `9c81ce0d3`, where the writer log shows no REPORT in those 10 s. Two earlier forms of the test proved nothing: they also passed, or failed, because of the background drain. **The test is not stable:** 30 later runs on the head gave 27 PASS and 3 failures in its setup (next subsection).

### A whole chunk can lose its upload (devel code; found with the new test)

**In POSIX terms.** A `write()` has returned its full count, and the process makes no `fsync()` or `close()`. 128 KiB of it are not sent to the members, so no REPORT can publish that `write()`: another mount keeps reading the previous size and content, without an errno, while the writer idles and its cache stays under the drain threshold. `fsync()` and `close()` upload it; no lost byte was seen.

**Mechanism.** A chunk that a `write()` fills whole is uploaded by the reclaim threads: it is counted, and they are woken (`dcache_kick_complete`). `dcache_reclaim_main` walks the 64 dirty lists one at a time; when it finds nothing it stores 0 in the count. A chunk filled during the walk, in a list already passed, was counted before that store, so its count is erased and, under the cache limit, no thread is woken for it. A later whole chunk brings one count, for one chunk, so one stays behind until a drain. The line is on devel since `292fc6da0` (Oct 1); this branch does not change it. It is outside the kick: a chunk that never lands asks for nothing.

| Evidence | Result |
|---|---|
| Throwaway probe built from the `test_k176_flush_park.py` harness (real `dcache_reclaim_main` and `dcache_kick_complete`): a chunk is stored as the walk unlocks its last list | `d623f15cb`: the threads park, chunk dirty, count 0 (FAIL). With the proposed change in a scratch copy: chunk taken (PASS), and the K176 test passes |
| `test_k171_idle_kick.py`, 30 runs on `d623f15cb`, alone, `xorinox` | 27 PASS; 3 failed with `not within 10 s: chunks 1 to 7 uploaded`. On throwaway variant trees 1 run of 3 and 2 of 5 failed the same way |
| The writer logs of those 6 failures | in each one, whole chunk 6 or 7 is not taken for upload (no `snap-copy`) before the hold on chunk 0 runs out; the other chunks are |

The probe shows the window; the mounted logs show the symptom; no trace line joins the two. **Proposed at the time** (built since, [section 41](#41-the-flush-threads-count-of-waiting-chunks); the probe, as it stood at `be88a5a09`, is now `tests/test_k171_reclaim_count.py`): empty the count only if no chunk was counted since before the walk (a second counter that never decreases; six lines in `write.c`). Until then `test_k171_idle_kick.py` in `test-long` would fail about one run in ten on this host.

#### Small files: what they pay

`report_smallfiles.py`: 300 files, 8 threads, open, 4 KiB `write()`, `close()`; JSON per run. 8 alternating runs per tree, each tree built with uncommitted trace lines (who asks for a REPORT, what each snapshot carries, when the flush thread takes the file). Before: `9c81ce0d3`; after: `d623f15cb`; "sent first": a throwaway variant of the head in which the new ask is made only for a file this mount has already sent a REPORT for (the cheaper condition the coordinator asked about). The runs fall into two groups by how long uploads took on this host, 5 and 3 of 8 in every tree: the median time from the end of the `write()` to its upload landing is 7 to 9 ms or 12 to 15 ms, and `close()` takes about 15 or 21 ms with it.

| Runs | Background REPORTs per 300 files, before | after | sent first | `close()` median, ms, before / after |
|---|---|---|---|---|
| upload lands within 9 ms (5, 5, 5 runs) | 74 to 125, mean 100 | 180 to 202, mean 194 | 100 to 223, mean 182 | 14.8 to 16.8 / 14.5 to 15.8 |
| upload takes 12 ms or more (3, 3, 3 runs) | 282, 284, 290 | 289, 285, 221 | 292, 287, 291 | 21.3 to 21.8 / 21.1 to 22.1 |

- **REPORTs per file.** A call's own REPORT: 1 per file in every run. All REPORTs: about 1.33 before and 1.65 after with quick uploads (+24 %), about 1.9 in both with slow ones.
- **Raft entries:** 1,800 to 1,803 per run in all trees, 6.0 per file. The extra REPORT adds none.
- **Wall time:** 3.8 to 5.0 s in all trees.
- **What the extra REPORT is.** Not the new ask's. In two traced runs of the head every background REPORT (187 and 189 of them) was asked for by the old trigger, the end of a `write()` (`write_accept_end`), left some milliseconds later, **before** the file's upload had landed, and carried no chunk record (the inode record only, size 0). It completes before `close()`'s REPORT is sent, and `close()`'s still carries the file's one chunk record: it carries no less. The new ask, made when the upload lands, sent no REPORT of its own in those runs: `close()` had taken the file by then.
- **Why it is sent more often** (read in `meta_flush_queue`; the timing agrees, no trace line joins them). The flush queue has one 10 ms batch delay, begun by the first ask of a batch. The new asks begin batches that a later file's end-of-`write()` ask joins, so that file leaves sooner: median 7 to 8 ms after its ask instead of 10 (142 of 300 files under 8 ms, against 38 before, run 1). Uploads take 7 to 9 ms in those runs, so the REPORT now often beats the upload.
- **The cheaper condition does not help.** "Sent first" held the new ask back for 8 to 203 files a run and sent about as many background REPORTs: the asks it still makes, for files that had already sent one, begin batches all the same.
- **A condition that does remove most of it** (second series, 6 runs per tree, the trees in turn, built with the committed `report_trace_patch.py`: before, after, and `report-next`, the head with the idle ask dropped on a thread while it runs the data flush of `efs_append_flush_report`, whose REPORT follows). With uploads landing within 9 ms (4, 5 and 5 runs):

  | | before | after | `report-next` |
  |---|---|---|---|
  | background REPORTs per 300 files | 61 to 124, mean 96 | 178 to 221, mean 197 | 96 to 131, mean 114 |
  | all REPORTs per file, about | 1.32 | 1.66 | 1.38 |
  | end-of-`write()` ask to the flush thread, median ms | 10 | 7 to 8 | 10 |
  | `close()` median, ms | 14.2 to 15.2 | 15.0 to 15.8 | 14.8 to 16.1 |

  The other runs: 274 and 186 before (uploads 14 and 11 ms), 226 after (10 ms), 286 `report-next` (14 ms). Raft entries 1,800 to 1,803 and wall time 3.8 to 4.7 s in all trees. Dropping the ask made during `close()` puts the batch timing back to the old one, which supports the explanation above.
- **`report-next` keeps the benefit where it was measured.** `report_rounds.py 25` twice: 0 of 50 slow files with a whole `write()` uploaded and unread (6 and 10 files left chunks out, 104 chunks, all split ones). Its default run: 19, 200 and 42 REPORTs for stream, paced and slow, none with a whole `write()` unread; the paced writer's cost stays. `test_k171_idle_kick.py`, 5 runs: 3 PASS (0.08 to 0.13 s), 2 stopped in setup with chunk 6 never taken (the lost upload above).
- **As measured it is not a build.** When that flush fails no REPORT follows and nobody asks: a build has to ask then. When the flush succeeds and the REPORT that follows fails, `report_release` asks only for a file with a chunk landed since that REPORT took it, and re-marked records carry no such flag (read, not run); on this head an ask queued during the flush can still send them later, which the variant drops, so a build has to ask then too or give that up. It should also hold back only the flushed inode's ask, not every ask of the thread. **Not built.** Ruled by the coordinator on Nov 29: the head's trigger stays and the +24 to +26 % REPORTs per small file are its measured cost; the variant is a possible later saving. No failure case has been written or run.
- **Also not tried** (both change older code): a delay counted from each file's own ask instead of the batch's; the end-of-`write()` ask made only when no upload of the file is open, which must still publish a `write()` that a REPORT held.

Without trace lines, 3 further runs per tree gave 61, 134, 129 background REPORTs before and 295, 166, 287 after, in the same two groups. An earlier variant for the cheaper condition flagged files by the low 16 bits of the inode number, which different files share; its numbers are discarded.

### Checks on the final head (`xorinox`, `d623f15cb`)

| Run | Result |
|---|---|
| `make -j16 tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client`; `make -k -j16 test-bins` | built (up to date with the head's sources, checked by SHA-256 of 2,565 files); every test binary links |
| 264 test commands (every `budgets.tsv` row of `client/write` and `client/efs_fuse*`, and section 39's list; some start daemons), 6 at a time | 260 pass; 4 failed, all pass alone (next table) |
| `pool_mutants.py 'K191: owed' 'K201: kick' 'budget: a failed send asks at once'` | 42 of 42 killed |
| `halted_leader_mutants.py` | 2 of 2 killed |
| `sanitizer_check.sh` `tsan` and `asan`, 10 entries each (`k191_owed_abandon`, `k171_report_wait`, `k122_report_loop`, seven `put_window_callers`) | PASS, 10 of 10 each |
| mounted, one at a time: `k171_halted_leader_abandon`, `k191_failed_append`, `k191_late_reserve`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k188_held_append` (six cases), `k190_swept_base_live`, `k171_close_slow_put`, `k188_flush_after_truncate`, `k38_swept_hint_live`, `k38_shared_chunk_pressure`, `pub_unit_forward_abort`, `k122_late_report`, `k176_full_store`, `k102_removed_inode_flush`, `k130_rewrite_after_span`, `k146_flock_release_retry` | PASS, 19 of 19; no mount or process left |

**Failed parts of the two parallel runs** (on `b025a9829` and on the head), each then run alone, one at a time, 290 s cap, the runner's cap in the parallel run being 150 s per command:

| Command | In the parallel run | Alone, head / before (`9c81ce0d3`) | Cause |
|---|---|---|---|
| `test_k35_fsync_degraded.py` | both runs: no output | PASS 155.8 s / not run | over the 150 s cap on this host |
| `test_k131_rename_open.py` | both runs: no output | PASS 163.3, 171.7 s / PASS 164.5, 169.4 s | over the cap; the same without the kick (its row is from `node9900`) |
| `test_mount_silent_member.py` | both runs: stopped in its seventh start | PASS 162.0 s / not run | over the cap |
| `test_stop_progress.py` | `b025a9829`: no output; head: passed in 133.5 s, 122.5 s of it creating 1,500 directories | PASS 54.5, 47.8, 54.6, 49.2, 48.6 s / PASS 55.0, 47.7 s | the cap under load (inferred for the first run: the unbuffered output is lost at the kill) |
| `test_k122_same_chunk.py 4k-same` | both runs: longest call 3.69 s and 3.23 s, bound 1.00 s; content and replicas correct | 7 of 7 PASS, longest 0.14 to 0.27 s, 68 to 72 calls/s / 7 of 7 PASS, 0.14 to 0.20 s, 69 to 76 calls/s | load: both trees fail it in the same third of the list (below); with three daemon tests beside it both pass (2 runs each, longest 0.42, 0.42 s head, 0.31, 0.31 s before) |
| `test_meta_flush_batch.py && test_kv_flush_finish.py` | `b025a9829` only: failed | passes in the head's parallel run | my runner: the compound command made an invalid log path |

**The third part of the list on both trees** (6 at a time, alternating, 2 runs each): 85 of 88 pass in every run, before and after, and the same three fail: `k131_rename_open`, `mount_silent_member`, and `k122_same_chunk 4k-same` (longest call 4.87 and 3.95 s before, 3.11 and 4.18 s after; each run 77 to 85 s against about 8 s alone). The capped tests leave mounts and daemons behind for a short time; none was left at the end.

**TSan with real PUT windows.** A throwaway copy of `d623f15cb`, client and daemons built with `EXTRA_DEFS=-fsanitize=thread`, with three uncommitted lines that append a word to a file: where `report_idle_ask` asks, where the reclaim flush asks, and where `put_win_close` removes a window. `TSAN_OPTIONS` as in `sanitizer_check.sh` (`halt_on_error=0 die_after_fork=0 detect_deadlocks=0`, so **lock order is not checked** by these runs).

| Run | Windows closed | `report_idle_ask` asked | Reclaim-flush ask | TSan reports | Result |
|---|---|---|---|---|---|
| `test_k171_idle_kick.py`, 3 runs | 8 in each | 1 in each | 0 | 0 | PASS (0.09 to 0.11 s) |
| `report_rounds.py` | 3,168 | 110 | 0 | 0 | ran to its end |
| the same with `EFS_DCACHE_BYTES=1048576` | 3,168 | 111 | 0 | 0 | ran to its end |
| `test_k38_shared_chunk_pressure.py` | 3,510 | 159 | 0 | 0 | PASS |

**The reclaim flush's ask fired in no mounted run** (also not in two throwaway drivers, not kept). It runs only in the unit harness `test_put_window_callers.py`, under TSan and ASan/UBSan, with a stand-in for `meta_flush_queue`.

Binaries of the checks and of the small-file measurement, SHA-256 prefixes: `efs-fuse 9787be80`, `efs-mgmt 6270120f`, `tests/faults/efsd 26b4d5e9` (built from `2ee514e14`, the same product code). Binaries of the five-run measurement: after `efs-fuse f1b35350`, `efs-mgmt 42a575c4`, `tests/faults/efsd c678a033`; before `efs-fuse 4b8bc0e6`, `efs-mgmt 2eb8f00c`, `tests/faults/efsd f8a6fe95`. The 100 slow files used those two trees' builds (`efs-fuse 9787be80` head, `4b8bc0e6` before); the traced small-file builds were `efs-fuse b6b3874c` (before), `f2f0a9f7` (head), `233ce1b4` (sent first), and in the second series `67ab20d7` (before), `acf67d2a` (head), `a1b4106b` (`report-next`), with the same daemons and `efs-mgmt` as their trees. `xorinox`: Linux 6.12.0-211.67.1.el10_2, XFS, 16 CPUs, gcc 14.3.1, Python 3.12.15; default feature set, no direct-I/O option.

### The rest of the delta review (Nov 29)

- **An owed abandon without a sender** (`bde358f88`). If the `open()` retry worker never started, nothing restarted a refused sender. `efs_open_retry_pass` now does, so a controlled stop's passes and a `write()` waiting for the file make the call. Cases in `test_k191_owed_abandon.py` and the open-retry tests.
- **The halted-leader test** (`a18aab5c9`, `9c81ce0d3`) now asserts what another mount reads after the failed append.
- **A halted lowest-id leader over RDMA keeping the abandon unanswered without end:** not seen. The run of [section 39](#the-halted-leader-over-rdma-fcstor005) had that shape with the mount idle: answered after 15 s, by another member.

### The stopped member of [K205](../k/K205.md) and commit 5 (by reading)

Neither of devel's two paths is covered by commit 5 as listed.

- **Client, RDMA** (`write()` -1 `EAGAIN` at 30.2 s, one member frozen): the mount waited on a PUT-ticket request to that member until the call's 30 s end cut it. `efs_client_conn_await_reply` returns at once for an RDMA connection, so the reply-wait cut of [K106](../k/K106.md) does not exist there. Removing the call's total leaves the receive's own 30 s and the 30 s since last progress: the same moment, as `EIO` under commit 5. **Added to the commit 5 list:** the RDMA reply-wait cut comes first.
- **Server** (`write()` -1 `EIO` at 30.04 s, then a short count): a running member spent 30.01 s in the REPORT's unit phase and answered after the client had given up. By reading, a member's forwarded mutation to a group leader waits 30 s and does not pick the newly elected one (`host_remote_cmd_impl`); which forward blocked is not logged. Client work cannot shorten it.

### Reproduce

Linux with FUSE, a tree of `d623f15cb`; each step under 300 s (the 264 unit commands in three parts). Prerequisite for the comparisons: a second tree of `9c81ce0d3` with `scripts/evidence/k171/report_rounds.py`, `report_smallfiles.py` and `tests/test_k171_idle_kick.py` copied in.

```bash
make -j16 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
python3 scripts/evidence/k171/report_rounds.py
```

One JSON line per run; alternate the trees. The script removes its work directory.

```bash
python3 tests/test_k171_report_wait.py && python3 tests/test_put_window_callers.py
```

```bash
python3 scripts/evidence/k171/pool_mutants.py 'K201: kick'
```

```bash
python3 scripts/evidence/k171/report_smallfiles.py
```

The sanitizer entries: `EFS_SAN_ONLY='k191_owed_abandon k171_report_wait k122_report_loop put_window_callers_ok put_window_callers_fail put_window_callers_retired put_window_callers_drain put_window_callers_nomem put_window_callers_fetch put_window_callers_fetch_retired' bash tests/sanitizer_check.sh tsan` (and `asan`). The mounted TSan runs: build with `make EXTRA_DEFS="-fsanitize=thread" LDFLAGS="-lpthread -lm -ldl -libverbs -fsanitize=thread" tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client` in a copy with the three counting lines, then run each command with `EFS_TEST_TSAN=1` and the `TSAN_OPTIONS` above plus a `log_path`.

```bash
make -j16 tests/faults/fullwait-client tests/faults/efsd efs-mgmt && python3 tests/test_k171_idle_kick.py
```

Run it 30 times, one at a time, for the rate. The lost chunk, no daemons needed (section 41):

```bash
python3 tests/test_k171_reclaim_count.py
```

The 100 slow files, alternating the trees:

```bash
python3 scripts/evidence/k171/report_rounds.py 25
```

Who asks for the small files' REPORTs: in a throwaway copy of each tree (`report_smallfiles.py` of the head copied in), patch (add `sent-first` or `report-next` for a variant of the head), build, run with a log, sum up. 8 rounds for the first series, 6 for the second, the trees in turn; the `report-next` copy also ran `report_rounds.py 25` twice, `report_rounds.py` once and `test_k171_idle_kick.py` 5 times (build `tests/faults/fullwait-client` too):

```bash
python3 scripts/evidence/k171/report_trace_patch.py && make -j16 tests/faults/efsd efs-fuse efs-mgmt && REPORT_LOG=/tmp/efs-k171-small.log python3 scripts/evidence/k171/report_smallfiles.py && python3 scripts/evidence/k171/report_trace_sum.py /tmp/efs-k171-small.log
```

Text logs, outside Git, in `~/efs-artifacts/k171-kick-20261129/`: the host's logs `xorinox-logs.tar.gz` (SHA-256 `a23367a48ce646f38365ac04e06abc5ead4c8098ac13910390f94abf0fabebd0`), the failed runs' writer logs in `lost-kick/`, the slow-file logs in `slow-logs/`, the second series in `variant-logs.tar.gz` (SHA-256 `c37bb2f5a5f666316edb3735fed2f49a20da8b30158639590b10772fb5025344`) with its summary `runner-outputs/variant.txt`, and `SHA256SUMS`.

## 41. The flush threads' count of waiting chunks

**In POSIX terms.** Section 40: a `write()` returned its full count, no `fsync()` or `close()` followed, and 128 KiB of it were never sent, so another mount kept reading the previous size and content, without an errno.

**Change** (`src/client/write.c`, `dcache_reclaim_main` and `dcache_kick_complete`):

- A second counter, `full_kicks`, is raised by each whole-chunk kick before the count of waiting chunks and is never lowered. A walk that found nothing takes the count away and puts it back if `full_kicks` moved since before the walk; the same thread then walks again.
- A thread spends one count while it still holds the lock of the list it claimed the chunk in, with a compare-and-swap that stops at zero. Before: after the unlock, as a read followed by a subtraction. Two threads could both read 1 and leave the largest 64-bit value, to which the next kick adds one: 0, with that chunk waiting. A second thread could also empty the count between the claim and the subtraction, which then took the count of a chunk filled since.

**Unit case** `tests/test_k171_reclaim_count.py`: the real two functions, one thread, each interleaving placed by a hook on the walk's own lock and atomic calls. `scripts/evidence/k171/reclaim_mutants.py d623f15cb`: 8 mutants and the code before the fix, each fails the cases named in the script.

```bash
python3 scripts/evidence/k171/reclaim_mutants.py d623f15cb
```

The review's three guarantees and their cases: a chunk counted after a walk began keeps its count (`behind`, `half-kicked`); the count never goes below zero (`last-count`; `claim` for the count a claim spends); a walk that finds nothing, with no kick since it began, empties the count, so the K176 re-send loop cannot return (`stale`).

**Read, not changed.** A count is also gone, with its chunk still dirty, when (a) a sweep is refused as full: the K176 rule empties the whole count, including that of a chunk filled during the sweep; (b) the thread that claimed the chunk gets no buffer, finds the chunk owned by another publication, or its upload fails. In each the chunk waits for a later drain, `fsync()` or `close()`, unless a surplus count reaches it. All need a full cluster, a spent buffer budget or a failed upload.

### Did the fix remove the idle test's failures (`xorinox`)

| Run | Result |
|---|---|
| `test_k171_idle_kick.py`, the fix on `d623f15cb`, 60 runs | 60 PASS |
| the same with a line printed for each count kept, 30 runs | 30 PASS; the count was kept in 18 of them (29 times) |
| `d623f15cb` with a line printed for each whole chunk whose count is erased, 45 runs | 41 PASS, 4 FAIL. Each failing run had such a line for a whole chunk of the file, in 3 of the 4 for the chunk that was never uploaded; 15 passing runs had such lines too |
| the fixed tree with the same lines, 15 runs | 15 PASS |

The two printing patches are `scripts/evidence/k171/erased_count_patch.py` (argument `old` before the fix).

### Uploaded writes the other mount does not read, on the final head (`xorinox`)

**In POSIX terms.** A process `write()`s and makes no further call. While uploads of the file are still running, or while one chunk of an earlier `write()` is not uploaded, another mount reads the previous content and size for that `write()` and for every later one, although the later ones were sent. No errno; `fsync()` and `close()` publish all; no byte lost.

`report_rounds.py`, files of 40 writes. Counted: slow files with a whole 1 MiB `write()` uploaded and unread at the script's quiet (2 s without a new REPORT).

| Series | Tree | Such files |
|---|---|---|
| PUTs 300 ms late, 4 runs of 25 | `d623f15cb` with the erase lines | 2 of 100 |
| the same | the fix with the erase lines | 0 of 100 |
| 300 ms, 5 runs of 18 | `d623f15cb` with the erase lines | 0 of 90 |
| the same | `67e12b506` (final product code) | **2 of 90** |
| 300 ms, 5 runs of 18, with the capture below | `67e12b506` | 0 of 90 |
| 600 ms, 10 files, with the capture | `67e12b506` | **7 of 10** |

- **The 7 captured files ended by themselves.** 5 s after the quiet, in all 7: every one of the 320 chunks uploaded, every chunk that had been uploaded and unread at the quiet now read by the other mount (those uploaded after it were not read by the check), the size 41,943,040 bytes, no REPORT with a result other than 0. In each trace some upload of the file was in flight without a break from the first to the last; a synchronous REPORT, before the script's `fsync()`, followed the last upload by 45 to 64 ms (which caller sent it is not traced). So at the quiet uploads were still running: while one is, `report_idle_ask` asks nothing (section 40), and the 2 s ran out.
- **The 2 files of the 300 ms series** (before the capture existed; each size 15,728,640 bytes, 18 and 20 writes unread). In both, uploads that had begun ended after the quiet. In one, every chunk was uploaded 5 s later. In the other, the split last chunks of the newest five writes were not (the limit of section 40); whether its earlier writes had become readable was not recorded.
- **An older write can hold the later ones too.** In the first of those two, the split last chunks of the 16th to 18th writes were still not uploaded at the quiet while chunks of later writes were. The background drain does not take chunks oldest first. If it stopped before reaching such a chunk, that write and every later one would stay unpublished until a drain, `fsync()` or `close()` (by reading; not seen to last).
- **Section 40's unexplained run** (23 writes unread, size 16,777,216 bytes, one of chunks 128 to 135 not uploaded; the 1 of 60 files): **whether the fix of this section covers it is not shown.** The final head produces the same shape. That run's log was not kept, so whether its chunk was still in flight, was a split chunk the drain left (135), or a whole one whose count was erased is unknown. The 0 of 100 above is no evidence for the fix: the final head showed 2 of 90 afterwards.

Reproduce, in a throwaway copy of the tree (Linux with FUSE), `K171_CAPTURE` an existing directory:

```bash
python3 scripts/evidence/k171/unread_capture_patch.py 600 && make -j16 tests/faults/efsd efs-fuse efs-mgmt && K171_CAPTURE=/tmp/efs-k171-capture python3 scripts/evidence/k171/report_rounds.py 10
```

```bash
python3 scripts/evidence/k171/put_windows.py /tmp/efs-k171-capture/*-later.log
```

### The review of Nov 29 (`7a77fb889..d623f15cb`, merge after fixes)

**A file that found every REPORT slot taken was not asked for again** (point 2). In POSIX terms: while 64 files were being published, or a call waited for a slot, a `write()` of a further idle file stayed unread on other mounts, without an errno, until a later call or upload for that file. Now the background REPORT records the file, and each slot release asks for one recorded file, the oldest first; with more than 64 recorded it asks for the whole set once. No timer. Lock order: the release asks while it holds `dirty_mu`, so there is now the edge `dirty_mu`, then `meta_flush_mu`; no holder of `meta_flush_mu` takes `dirty_mu` (the three holders of section 40). Unit case `a_report_without_a_slot_is_asked_for_by_a_release` in `test_k171_report_wait.py`; mutants:

```bash
python3 scripts/evidence/k171/pool_mutants.py 'K171: missed ask'
```

Limits (read, not run): an ask dropped because the file's own slot was held by an append stage is not made again by that release; if every call queued for a slot gives up without taking one, a recorded file waits for the next release.

**The pace cases no longer depend on the wall clock** (point 5): `test_k191_owed_abandon.py` redefines the pause in its harness (the real ladder first, then an hour), checks only lower bounds on the first seven sends, and after that lets events alone cause sends. `pool_mutants.py 'K191: owed'` covers it.

### Limits stated, not changed

- **A failed background REPORT** (point 3, as before this branch's kick): `dirty_snap_remark_locked` puts the records back without the mark that a chunk landed, so no release asks for the file; `report_drain_again` asks only while a call waits for REPORT room. An idle writer's `write()` stays unread on other mounts, without an errno, until a later upload, `write()`, `fsync()`, `close()` or drain. Changed by [section 44](#44-commit-5-pieces-b-and-a-another-files-drain-and-uploads-and-reports-nobody-asked-for-again-nov-30): the next REPORT of any file that works asks for it.
- **A leader forgotten and learned again** by another thread wakes the owed-abandon sender (point 4, `rpc_forget_leader`, `rpc_note_leader`): during an election storm its resends are paced by round trips, not by the ladder. Each is still one blocking send, so no CPU spin (by reading).
- **An owed abandon without a sender**, two cases: in a fault build the K146 hold file returns from `efs_open_retry_pass` before the owed pass; and if the retry worker never started and no `write()` of the file or stop comes, nothing retries a sender whose thread did not start.
- **From the review's notes:** an out-of-memory in a REPORT's snapshot of a record leaves it marked, and it is asked for again every 10 ms while memory stays short; a background REPORT can take the file's slot during `close()`, which then waits for one REPORT more.

### An ask that races the unmount (by reading)

An ask can be left in the flush queue; no byte depends on it. `efs_client_shutdown` first stops the reclaim threads and waits for them, then flushes the cache on its own thread (that flush can still ask), then `efs_client_stop_meta_flush` stops and joins the flush threads, dropping whatever is queued. A queued ask is a hint only: the file's records stay in the dirty table, and the stop sends the whole table in one synchronous REPORT when any record is left. Its result is discarded there. Before the shutdown, the FUSE client's drain (`efs_fuse/main.c`) already repeats flush and forced REPORT until they succeed, the store is full, the session is fenced or the drain deadline passes, and prints `UNMOUNT DATA LOSS` otherwise; a controlled stop is refused while records are pending. The read of `meta_flush_started` without the lock in the reclaim flush: at that point of an unmount the only thread that writes the flag is the one running the flush. Not observed, and not traced whether a failure of the last REPORT is reported anywhere else.

### Mounted runs that make the two new asks fire (`xorinox`, `67e12b506`)

Throwaway counting copies, patched by `scripts/evidence/k171/count_asks_patch.py`.

- **Reclaim-flush ask** (`reclaim_flush_fire.py`: dirty cache limit 1 MiB, PUTs 1 s late, one 128 KiB `write()` per file, kept open): with 60 files, one upload from the writing thread and 1 reclaim-flush ask; every file read back right on the other mount. With 10 files the path was not reached.
- **Slot-release ask** (`report_slots_fire.py`). With the product's 64 slots no run filled them: 0 missed asks with up to 240 threads calling `fsync()` (about 360 calls a second here). **At 64 slots the path is NOTRUN mounted.** With 4 slots (`--slots 4`), 32 callers, 20 s:

  | PUT delay | Release asks (missed file / whole set) | Held files the other mount does not read 5 s after the load stopped |
  |---|---|---|
  | none, 3 runs | 788 / 113, 583 / 84, 2308 / 213 | 0 of 320, 0 of 320, 0 of 251 |
  | 50 ms, 1 run | 578 / 78 | 0 of 320 |
  | none, release ask removed (`--no-slot-ask`), 3 runs | none | **125 of 226, 180 of 282**, 0 of 311 |
  | 50 ms, ask removed, 1 run | none | 0 of 300 |

  A held file there is one whose `write()` returned its count and whose process makes no further call: without the ask the other mount kept reading the old size and content, without an errno.

Reproduce, each in a throwaway copy of the tree (Linux with FUSE), then `sort $K171_FIRES | uniq -c`:

```bash
python3 scripts/evidence/k171/count_asks_patch.py && make -j16 tests/faults/efsd efs-fuse efs-mgmt && K171_FIRES=/tmp/efs-k171-fires python3 scripts/evidence/k171/reclaim_flush_fire.py 60
```

```bash
python3 scripts/evidence/k171/count_asks_patch.py --slots 4 && make -j16 tests/faults/efsd efs-fuse efs-mgmt && K171_FIRES=/tmp/efs-k171-fires python3 scripts/evidence/k171/report_slots_fire.py 20 0 32
```

The control adds `--no-slot-ask` to the patch of a fresh copy; the delayed run passes `50` for the `0`.


## 42. The runs on the heads of the commit 4 hand-over (`xorinox`, Nov 29)

Purpose: the runs behind the hand-over of commit 4 ([K171](../k/K171.md), [K172](../k/K172.md), [K191](../k/K191.md)). **PASS for what ran on `xorinox`; NOTRUN: gcc 11, `make test-all`, `node9900`, `fstor007`, RDMA, a cluster across hosts.**

`xorinox`: Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs. Mounted tests: three members and the mounts on one host, TCP on loopback, buffered I/O, quota and features as each script sets them. Each head: `git archive` into an empty directory, built as under "Reproduce". An ordinary build printed 4 compiler warnings on `0d2191025` and `bdd897d43`, in `src/server/` and `include/efs/kv.h`.

| Head | What it adds | `src/` and `include/` against the head above |
|---|---|---|
| `67e12b506` | section 41's fix; contains devel `5ec369398` | |
| `be86d4dc7` | devel `d7529ac5a` | `meta/`, `server/` and `sim/` only |
| `0d2191025` | devel `3244243f0` (wave 159, K205 path b) | `src/client/node_cache.c` only |
| `bdd897d43` | devel `22d7a1f73` (wave 160) | `server/` only |

| Step | `67e12b506` | `be86d4dc7` | `0d2191025` | `bdd897d43` |
|---|---|---|---|---|
| `make test-bins`, `test_open_interface` | PASS | PASS | PASS | PASS |
| `handover_units.txt`, 271 commands, 6 at a time, 150 s each | 267 PASS, 4 FAIL | 267 PASS, 4 FAIL | 267 PASS, 4 FAIL | 267 PASS, 4 FAIL |
| those 4, alone | NOTRUN | 4 PASS | 4 PASS | 4 PASS |
| `test_node_waiter_cut.py`, 22 cases | NOTRUN | NOTRUN | 22 PASS | 22 PASS |
| 19 mounted tests, one at a time | 19 PASS | 19 PASS | 19 PASS | 19 PASS |
| `test_k171_idle_kick.py` | 60 of 60 | 15 of 15 | 30 of 30 | 30 of 30 |
| `test_k191_owed_abandon.py`, 20 runs, 6 at a time | 20 of 20 | 20 of 20 | 20 of 20 | NOTRUN |
| the same, TSan, one at a time | 7 of 7 | 10 of 10 | 10 of 10 | NOTRUN |
| the same, ASan/UBSan, one at a time | NOTRUN (the step passed the runner's 297 s cap) | 1 of 1 | 10 of 10 | NOTRUN |
| 11 K171, K191, K122 and PUT-window sanitizer entries, TSan and ASan/UBSan | PASS | NOTRUN | PASS | NOTRUN |
| 11 `waiter_cut_*` entries, TSan | NOTRUN | NOTRUN | PASS | NOTRUN |
| mutants | pool 340 of 340 killed, reclaim count 8 of 8, halted leader 2 of 2 | NOTRUN | NOTRUN | NOTRUN |

- **The 4 parallel failures** are the same on all four heads: `test_k35_fsync_degraded.py`, `test_k131_rename_open.py` and `test_mount_silent_member.py` need 151 to 179 s alone and were cut at 150 s; `test_k122_same_chunk.py 4k-same` missed its latency bound under load with the content check passing (longest call 3.26, 4.20 and 4.41 s on the last three heads, bound 1.00 s; alone 0.20, 0.18 and 0.17 s).
- **`test_k205_forward_cut.py`** (wave 160's new test), alone on `bdd897d43`: PASS.
- **Devel `0908af396` (wave 161, K206: client change in `ops.c`, which this branch does not touch) is not merged into these heads.** On a trial merge of it (`git merge-tree`; conflicts only in `tests/budgets.tsv` and `graphify-out/graph.json`), `xorinox`: build, both K206 tests, `test_k131_rename_open.py`, `test_k171_idle_kick.py` 5 of 5, `test_k171_close_slow_put.py` and `test_k188_held_append.py` PASS; nothing else ran on it. `test_make_test_recipe.py` with the conflict markers removed (macOS): 1,714 of 1,750 s (1,712 on `bdd897d43`).
- **The `waiter_cut_*` entries have no ASan counterpart,** here or on devel: all 11 are in the TSan list only. The ASan step written for them selected nothing and printed `FAIL (no entries selected)`.
- **The 19 mounted tests:** `k171_halted_leader_abandon`, `k191_failed_append`, `k191_late_reserve`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k188_held_append` (cases `open closed stale-cut lost relen held`), `k190_swept_base_live`, `k171_close_slow_put`, `k188_flush_after_truncate`, `k38_swept_hint_live`, `k38_shared_chunk_pressure`, `pub_unit_forward_abort`, `k122_late_report`, `k176_full_store`, `k102_removed_inode_flush`, `k130_rewrite_after_span`, `k146_flock_release_retry`.

**TSan mounted, `0d2191025`** (a copy patched by `count_asks_patch.py`, so each ask is counted). No ThreadSanitizer report in any step; the TSan build's compiler warnings were not read.

| Run | Result | Asks counted |
|---|---|---|
| `test_k171_idle_kick.py`, 3 runs | 3 PASS | 1 idle ask each |
| `report_rounds.py`; again with `EFS_DCACHE_BYTES=1048576` | both completed, no file with a whole `write()` unread at the script's quiet | 109 and 111 idle asks |
| `test_k38_shared_chunk_pressure.py` | PASS | 187 idle asks |
| `reclaim_flush_fire.py 100` | 0 files wrong after `close()` | 2 reclaim-flush asks |
| `report_slots_fire.py`, 64 slots, 20 s | 0 of 297 held files unread, 0 wrong | 4,708 idle asks, no missed ask |
| the same, `PUB_SLOTS` 4, 32 callers | 0 of 243 unread, 0 wrong | 2,406 missed-file and 224 whole-set asks |

**Capture, `0d2191025`** (section 41's script, PUTs 600 ms late, 10 files): at the quiet all 10 had a whole `write()` uploaded and unread; 5 s later the other mount read every chunk that had been uploaded and unread, all 320 chunks of each were uploaded and its largest published size was 41,943,040 bytes (those uploaded after the quiet were not read by the check). In each trace some upload was in flight without a break; no REPORT returned other than 0; the last REPORT line followed the last upload by 36 to 83 ms. In two files read line by line that last line publishes less than the file's size and follows one that publishes all of it by about 45 ms.

Binaries (SHA-256 prefixes, `efs-fuse`, `efs-mgmt`, `tests/faults/efsd`): `67e12b506` `16e33fe2`, `79d207de`, `998e3b6c`; `be86d4dc7` `4568f3dd`, `86a753ef`, `c8c4d54c`; `0d2191025` `7b09b4ae`, `a48bc513`, `43be828f`; `bdd897d43` `4a68de9e`, `a49e1e16`, `e0510dfb`. `src/client/write.c` is the same on all four heads (SHA-256 prefix `43912987`).

Text logs, outside Git, in `~/efs-artifacts/k171-kick-20261129/`: `xorinox-logs-67e12b506.tar.gz` (SHA-256 `8cd3deaac0b306f5d256547cdb2f2efdf03c67daeadf50f7ac853482058a3789`), `xorinox-logs-0d2191025.tar.gz` (`f4170313aed755e2e80e46c7ed0c7e4959bf293bfae1796bd62201ceeca0ce3c`), `xorinox-logs-bdd897d43.tar.gz` (`b425384a3730a79573406d5d8d8ad1fefebc0f19d4bf845a97fcd2888bb799a7`), `xorinox-logs-trial-0908af396.tar.gz` (`614c190c1d46fc2cfa1efaa6a8ebc00f6b4b828f502be2b1f6682cd4ec8e1f15`), the step summaries `full_out-<head>.txt` and `trial_out-0908af396.txt`, and `SHA256SUMS`. **Not kept:** the raw logs of the `be86d4dc7` run and the per-run logs of the 60 idle runs on `67e12b506` (deleted on the host before they were copied); their step summaries are.

Reproduce, from a fresh copy of the head (Linux with FUSE):

```bash
make -j16 tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client && make -k -j16 test-bins && ./tests/test_open_interface
```

```bash
tr '\n' '\0' < scripts/evidence/k171/handover_units.txt | xargs -0 -P6 -I{} sh -c 'timeout -k 5 150 {} >/dev/null 2>&1 || echo "BAD {}"'
```

```bash
for c in $(grep -o 'test_node_waiter_cut.py [a-z_]*' Makefile | awk '{print $2}'); do python3 tests/test_node_waiter_cut.py $c || echo BAD $c; done
```

```bash
seq 20 | xargs -P6 -I{} sh -c 'timeout -k 5 150 python3 tests/test_k191_owed_abandon.py >/dev/null 2>&1 || echo BAD {}'
```

```bash
EFS_SAN_ONLY='k171_reclaim_count k191_owed_abandon k171_report_wait k122_report_loop put_window_callers_ok put_window_callers_fail put_window_callers_retired put_window_callers_drain put_window_callers_nomem put_window_callers_fetch put_window_callers_fetch_retired' bash tests/sanitizer_check.sh tsan
```

The mounted and idle tests run as `python3 tests/test_<name>.py`; the repeated owed-abandon runs add `EFS_SAN_ONLY=k191_owed_abandon`; `asan` replaces `tsan` for the other sanitizer; the waiter entries are `EFS_SAN_ONLY` with the `waiter_cut_*` names. TSan mounted: patch a copy with `count_asks_patch.py` (`--slots 4`, or edit `PUB_SLOTS` after the first build), build with `EXTRA_DEFS=-fsanitize=thread LDFLAGS="-lpthread -lm -ldl -libverbs -fsanitize=thread"`, and run each script with `EFS_TEST_TSAN=1`, `K171_FIRES=<file>` and `TSAN_OPTIONS="log_path=<file> halt_on_error=0 die_after_fork=0 detect_deadlocks=0 exitcode=66"`. Mutants: `pool_mutants.py` (no argument: all), `reclaim_mutants.py d623f15cb`, `halted_leader_mutants.py`, all in `scripts/evidence/k171/`. Cleanup: remove the copied tree.

## 43. K208: `fsync()` beside another mount's shrinks (Nov 29)

**In POSIX terms.** Mount A `pwrite()`s 1 MiB and calls `fsync()` while mount B calls `ftruncate()` every 0.2 s, each call cutting 4 KiB at the far end of a 1 GiB file and none of A's bytes. `pwrite()` returns the full count; `fsync()` returns -1 `EIO` after 30.0 s. Expected: 0, as without B. After one shrink, `fsync()` returns 0 about 2.4 to 3.2 s late. The bytes stay in A's cache and are published by a later flush.

**Cause.** Each shrink raises the file's truncate epoch, and the server refuses every publication that captured an older one. Before sending again, A pulls the chunk rows (the reply shows the new epoch) and then asked for the writer view, which answers `BUSY` until the metadata lane is swept: 8 asks, 3,150 ms of pauses. A chunk that already has a row is sent again with the epoch pulled before that wait, so after about 15 more shrinks it is refused again, in every round.

**Change** (`src/client/write.c`, client only; three parts, each after a run that showed the need):

1. *No view for a record already behind* (`stale_repull_replay`). When a reply has shown the mount an epoch newer than the record's (`efs_client_epoch_seen`), the record is replayed at once. A file's epoch only rises, so the writer view could have answered only `BUSY` or a newer epoch, and both end in the same replay. No such epoch, or an incomplete table (`EFS_ERR_NOMEM`): the view is asked as before.
2. *Its siblings too.* When such a record captured its epoch, the server refused the whole unit, so the other records of that file in the same pull replay as well. Part 1 alone left one `fsync()` at 2.4 to 3.2 s in 5 of 10 rounds of the `single` cell: in one traced round a `GETCHUNKS` reply arrived during the flush, 1 of 8 uploads carried the newer epoch, that record asked the view alone and held the unit. A record that captured no epoch cannot have been refused for it and pulls nobody along.
3. *A shrink counts as movement* (`dcache_cycle_epoch`). A chunk with no row reports generation, epoch and span count 0 for every refused round, so 8 rounds counted as "nothing moved" and `fsync()` returned `EIO`. The 3.15 s waits had spaced those rounds over more than 25 s; without them `EIO` came after 0.54 to 0.59 s, where the unchanged code returned 0 after 4.96 s in the `storm mixed` cell. The epoch a cycle is judged under is now the newest one a reply showed.

Cost: while shrinks continue, the rounds are not paced. In the `storm over` and `storm mixed` cells (B shrinks back to back for 2 s) `fsync()` returned when the storm ended (2.07 to 2.13 s), after A had sent 25 to 35 refused rounds and uploaded 200 to 280 chunks again to publish 8. A file whose epoch keeps rising never counts as stalled; the 30 s bound of `fsync()` stays.

**Test** `tests/test_k208_shrink_beside_fsync.py` (mounted, three members on loopback TCP; cells in its header). Not wired into `make test-all`: its latency bound fails under load ([rerun](#rerun-on-devel-442c86344-results-and-recommendation)). Unit cases in `tests/test_stale_recovery.py`, `tests/test_wb_runtime.py` and `tests/test_k38_stale_span_replay.py`; `scripts/evidence/k208/mutants.py` kills 11 of 11 mutants (macOS).

**Stress** `scripts/evidence/k208/stuck_resolve.py`: several files written and `fsync()`ed on one mount while another shrinks them in turn. It looks for a committed publication that a shard refuses at `RESOLVE` (`resolve sh=N dec=1 rc=-14`), seen in mounted runs of the fixed builds and of devel (below). `scripts/evidence/k208/refuse_hooks.py` (evidence only, never merged) makes a scratch tree's members log the reason and the order of pins, stages, shrinks and retires at such a refusal.

### Criterion, written before any run of the fixed head

| Run | PASS means |
|---|---|
| The new test on the unchanged product code (`31a9bc0f7`) | it FAILs (seen once before the change: `fsync()` `EIO` after 30.00 s in both burst cells) |
| The new test on the fix, alone and 6 at a time | every run PASS: full counts, no errno, no stale round of 2,000 ms or more, the other mount reads A's last bytes |
| The facts burst cell `multi:other:20:burst` (`scripts/evidence/facts/truncate_beside.py`), 60 s | base: `fsync()` `EIO` (4 of 4); fix: no failed call and no stale round of 2,000 ms or more, 4 of 4 |
| Shrinks closer together (`K208_GAP_S` 0.05, 0.02, 0) | no criterion: measured on both, this is the case the change does not close |

### Results

**Verdict: not green.** The criterion's second row FAILs. The first and third rows PASS.

| Criterion row | Verdict | Measured on the merged head |
|---|---|---|
| New test on the unchanged code | PASS (it fails) | `31a9bc0f7`: FAIL after 70 s. Devel `3c8386d72`: FAIL after 67 s, stale rounds waited 2,357 to 3,157 ms, the burst cells logged 3 and 4 rounds, no errno |
| New test on the fix, alone | PASS | 6 of 6, 28 to 29 s each. Longest `fsync()`: `single` 0.129 s, `large` 0.378 s, `storm first` 2.86 s (2 and 3 rounds in the two runs over 2 s, pull at most 2 ms), `storm over` and `storm mixed` 2.13 s (the storm lasts 2 s), `burst` 0.297 s, `chunk` 0.141 s; longest pull 18 ms. Before the merge, `83f5179be` (same `write.c`), alone: 10 of 11 PASS, 1 `fsync()` `EIO` after 30 s (the refused publication below) |
| New test on the fix, 6 at a time | **FAIL** | 12 of 18 PASS (166 s in all). 6 runs had 1 or 2 stale rounds of 3,151 to 3,186 ms, none an errno; longest `fsync()` 10.7 s |
| Facts burst cell, 60 s | PASS | 4 of 4: 553, 576, 572, 584 `fsync()` all 0, longest 482, 350, 366, 308 ms, 215 to 218 stale rounds, longest pull 19 ms, `close()` 0. `31a9bc0f7`: 4 of 4 `EIO` after 30 s, 17 or 18 writes each, longest pull 3,165 to 3,173 ms |

Gaps below 0.2 s, one run each on the merged head and on devel:

| `K208_GAP_S` | Head | Head, longest `fsync()` in `burst` / `chunk` | Devel `3c8386d72` |
|---|---|---|---|
| 0.05 | PASS, 20 s | 0.85 / 0.32 s | FAIL (waits), 56 s |
| 0.02 | PASS, 19 s | 2.06 / 0.10 s | FAIL (waits), 59 s |
| 0 | PASS, 17 s | 1.06 / 0.58 s | FAIL (waits), 58 s |

**The six loaded failures.** All were read. Each of their 7 long rounds follows a member's `report-receipt ... rc=-14 outcome=partial` for the unit, with no `pub-stale` line before it; 6 of the 7 also follow `txn-commit coord=1 ... decide rc=-7 (finisher abort)`. Inference, not traced: the unit was aborted for another reason than an older epoch while its records carried the current one, so change 1 does not apply and the pull waits for the writer view as before.

**Earlier FAILs, all before the fixed head was complete** (each produced the next part of the change): part 1 alone, `single` 2.36 to 3.16 s in 5 of 10 rounds; parts 1 and 2, `fsync()` `EIO` after 0.59 s with gap 0 (unchanged code: `EIO` `publish-stalled` after 28.9 s); `storm mixed` `EIO` after 0.54 s (unchanged code: 0 after 4.96 s); on `ad38dd526`, 6 at a time: 5 of 18 PASS, 11 failed only a rate check the test no longer has, 1 `fsync()` `EIO` (`publish-stalled` on never-written chunks), 1 `read()` `EBUSY` (the stuck publication below).

**Residue: back-to-back shrinks for 35 s** (`K208_STORM_S=35`, one run each, both FAIL). Head: `storm over` and `storm mixed` `fsync()` `EIO` after 30.0 s (439 and 586 refused rounds, 3,512 and 4,688 chunks uploaded again), `storm first` 0 after 0.63 s. Devel: `storm first` and `storm mixed` `EIO` after 30.0 and 28.7 s, `storm over` 0 after 0.27 s. Both log `report-resolve ... outcome unknown after the bound`. On both, later calls on the same file failed although B no longer shrank: head `fsync()` `EIO` after 0.09 and 0.01 s, devel `pwrite()` `EIO`, both `close()` `EIO`. At the end B read other bytes than A's last successful writes in 2 of 82 chunks on the head, at the offsets of two failed calls (devel's printed list stops before that line). Why the later calls fail is not traced.

### A committed publication that a shard refuses (pre-existing on devel, server code, open)

**In POSIX terms.** A `pwrite()`s and `fsync()`s several files while B `ftruncate()`s them in turn, cutting none of A's bytes. B's `read()` of one such file then returns -1 `EBUSY` after 9.7 s, and again 40 s later with no writer and no shrink running. Expected: the bytes. In the devel run no `pwrite()`, `fsync()` or `ftruncate()` had failed (972 `fsync()` returned 0). In other runs `fsync()` returned `EIO` after 30 s, again and again for about 2 minutes.

**On disk and in the logs.** The transaction was decided COMMIT; one shard answers `RESOLVE` with `STALE` and keeps the stage (`pub_stage_commit` keeps it on every refusal), and `txn-recover` retries about every 5 s: 14 refusal lines in the 66 s to the second read. Seen only on a shard of the inode's own metadata group (3019, 2691, 1, 1285). The one traced refusal (all 3 members): `ci=44 why=1 rec_epoch=7 row_epoch=8`: at `RESOLVE` the row's truncate epoch is newer than the staged record's. Either a shrink moved the row after the publication was pinned, which the inode pin should prevent, or the stage was accepted already old; not traced. The `read()` that failed was of chunk 0; the refused record was chunk 44. How long it lasts beyond about 2 minutes is not known. `docs/status/2026-11/k190-reader-unused-lane-20261129.md` shows what an injected stuck stage does to a reader.

| Hit | Build | Seen as |
|---|---|---|
| Test run, 6 at a time | `ad38dd526` | `read()` on B `EBUSY` (sh=2691) |
| Test run | `83f5179be` | `fsync()` `EIO` after 30 s, repeatedly (sh=3019) |
| Stress, 8 files, at 52 s | `83f5179be` | `read()` on B `EBUSY` (sh=1) |
| Stress, 16 files, gap 0.3 s, at 69 s | **devel `3c8386d72`**, logging hooks only | `read()` on B `EBUSY` twice (sh=1285) |

Hits per mounted runs seen: `ad38dd526` 1 of 18 loaded test runs; `83f5179be` 1 of 11 test runs and 1 of 4 stress runs; merged head 0 of 29 test runs (logs of passing runs are not kept) and 0 of 6 hooked stress runs; `31a9bc0f7` 0 of 4 test and 0 of 4 stress runs; devel `3c8386d72` 0 of 5 test runs and 1 of 6 hooked stress runs. K208 lets many more publications through beside shrinks, so it likely meets this more often; the counts are too small and unlike to give a rate. No refusal line was found in the member logs of the failed criterion runs on the merged head that were kept.

### Stress counts

`stuck_resolve.py`, `ftruncate()` gap 0.02 s unless stated. "ok" is `fsync()` calls that returned 0.

| Series | Head | Base or devel |
|---|---|---|
| 8 files, 200 s, `83f5179be` and `31a9bc0f7`, run 1 | 4,966 ok, 757 shrinks, 2 `EIO` | 5,075 ok, 24 shrinks, 25 `EIO`, 25 `ftruncate()` `EBUSY` |
| run 2 | 4,725 ok, 425 shrinks, 7 `EIO`, 3 `EBUSY` | 97 ok, 4,267 shrinks, 47 `EIO` |
| run 3 | stuck at 52 s (1,267 ok, 229 shrinks, no failed call) | 84 ok, 4,285 shrinks, 48 `EIO` |
| 32 files, 150 s, merged head and devel `3c8386d72`, hooked, 4 pairs, no hit (the one shrinking thread sits about 8 s in each `ftruncate()` that returns `EBUSY`, so these test few shrinks) | 5,685 to 5,810 ok, 8 to 21 `EIO`, 17 to 19 `EBUSY`, 7 to 17 shrinks | 5,698 to 5,806 ok, 6 to 12 `EIO`, 19 `EBUSY`, 5 to 12 shrinks |
| hunt, hooked, 150 s, head 8 files, devel 16 files gap 0.3 s, round 1 | 1,793 ok, 240 shrinks, 1 `EIO` | 2,163 ok, 220 shrinks, 1 `EIO`, 1 `EBUSY` |
| round 2 | 2,523 ok, 513 shrinks, 1 `EIO` | stuck at 69 s (table above) |

The `EIO`s that came after 0.8 to 9 s are on both sides; the ones read (`report-no-progress rounds=2`) are retained records refused twice. The head had more of them in some pairs (one 100 s, 32-file trial of `83f5179be` against `31a9bc0f7`: 14 `EIO` and 10 `EBUSY` against 3 and 1, with 50 against 319 shrinks; the four hooked pairs: 48 against 36, ranges overlap). Neither a difference nor its absence is established. The `ftruncate()` `EBUSY` is on both sides.

### What stays open

- Shrinks that keep coming faster than one publication, for 30 s: `fsync()` `EIO` (needs server code).
- The loaded-run failures, a unit refused while (inferred) its records carry the current epoch: the pull waits for the writer view, about 3.15 s each time. Not traced; whether the fix is in the client or the server is not known.
- Two writers and an unswept metadata lane: the view stays `BUSY` as before (needs server code).
- The refused committed publication above (server code).

### Reproduce

Linux with FUSE, from the root of the built tree; loopback TCP, 3 members, buffered, private ports. Host: `xorinox` (Rocky 10, gcc 14.3, 16 cores). Built with `make -j16 tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client` (4 warnings). For the devel runs the K208 test file was copied into the devel tree.

```bash
python3 tests/test_k208_shrink_beside_fsync.py
```
```bash
seq 18 | xargs -P6 -I{} sh -c 'python3 tests/test_k208_shrink_beside_fsync.py > run{}.log 2>&1 || echo BAD {}'
```
```bash
EFS_EVIDENCE_PORTS=19000-19199 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/facts/truncate_beside.py --seconds 60 --cells multi:other:20:burst,multi:other:20:burst
```
```bash
K208_GAP_S=0.3 python3 scripts/evidence/k208/stuck_resolve.py 150 16
```

The unchanged-code runs: the same commands in a tree of `31a9bc0f7` or `3c8386d72` with the test file copied in. A passing test removes its directory under `$TMPDIR`; a failing test, and the stress after a hit or a failed call, print `logs kept in DIR`: copy the logs, then remove DIR. The hooked trees: `python3 -I scripts/evidence/k208/refuse_hooks.py TREE`, then `make` in TREE. The devel hit was recorded with the hooks of `b021e8f41`, which dump at the first two refusals of any kind; the script now dumps only at `STALE` ones, and that version has not run.

| Build | `efs-fuse` sha256 | faults `efsd` sha256 |
|---|---|---|
| merged head `1c9c186ce` (`write.c` `e525e312…`) | `80ac5f208abaa017…` | `31fc514666f9ccd1…` |
| merged head, hooked | `d7bff022cf37784c…` | `f9f37302f4a04d65…` |
| devel `3c8386d72` (`write.c` `43912987…`) | `4dec3f7d128089ea…` | `1b83747fe5de042a…` |
| devel, hooked | `321924a287b88f49…` | `709e2751980e69ce…` |
| `83f5179be` | `1479cfd0…` | `a23b6558…` |
| `31a9bc0f7` | `7caeee2c…` | `9035db8c…` |

The criterion runs used the test file of `99ab89b04` (sha256 `4da317bf…`). Its failure message now names the failing call and that call's duration (before, a failed `pwrite()` printed the previous `fsync()`'s time); with that file (`15fb98ed…`) one more run on the merged head PASSed in 29 s.

Raw logs (and the stopped stores of the devel hit, kept while the refusal above is open) are on the Mac in `/Users/mike/efs-artifacts/k208-20261129/`, sha256 in its `SHA256SUMS`: `xorinox-logs-criterion.tar.xz` `cfd3b391…`, `xorinox-logs-final-k208.tar.xz` `74095748…` (the run logs again, with the last run), `xorinox-stuck-devel-stores-3s7aljml.tar.xz` `c0cc6125…`, `xorinox-logs-series2-hunt.tar.xz` `24496c92…`, `xorinox-stress-series1.tar.gz` `3ded0e9b…`, `xorinox-orphan-run7-jjry41fd.tar.gz` `27f1e450…`.

### Rerun on devel `442c86344` (Nov 30): the criterion, written before its runs

**Question** (tech lead): merge or drop the held change, now that K201 (`write.c`) and K204's F2 and F3 (server) are on devel. K209, the refused committed publication above, is still open.

**Trees:** M = `328b3aee6` (`claude/k208-fsync-beside-shrink` `7357c2ff8` merged onto `442c86344`; the only conflicts were in `tests/test_wb_runtime.py`, both sides' cases kept, and `write-path-map.md`); D = devel `442c86344`, with the K208 test and stress scripts copied in. Host `xorinox`, three members and two mounts on one host, TCP on loopback, no logging hooks.

**Runs:** (1) the facts cell `multi:other:20:burst`, 60 s, 4 cells per tree; (2) the K208 test, 18 runs 6 at a time per tree, and 6 alone on M; (3) `stuck_resolve.py 150 16` with `K208_GAP_S=0.3`, 6 pairs, M and D at once. Every cluster of every run is counted by [`census_run.py`](../../../scripts/evidence/k208/census_run.py): `TXN_RETIRE`s over a chunk stage written again after its `RESOLVE` (K209's precursor, session K204's `order.py`), publication transactions, and refusal lines in the member logs.

| # | Merge needs |
|---|---|
| 1 | M, burst cell 4 of 4: no call returns an errno and no stale round lasts 2,000 ms or more |
| 2 | Loaded test: M shows no more application errnos than D, and each errno of M of a kind D does not show comes with a K209 refusal line; M has fewer runs than D with a stale round of 2,000 ms or more |
| 3 | K209, pooled over (2) and (3): M's runs with a refusal line are at most D's plus 1, and M's precursors per 1,000 publication transactions are at most twice D's |

Drop if 1 fails, or if 2 shows an errno kind of M's without a refusal line. If only 3 fails: merge after K209's fix.

### Rerun on devel `442c86344`: results and recommendation

**Recommendation: merge.** All three rows PASS. Merging does not make `fsync()` beside shrinks free of 3 s waits, and does not close K209.

| # | Merged tree M | Devel D | Row |
|---|---|---|---|
| 1 Burst cell, 4 of 4 | no errno; 592 to 614 `fsync()` in 60 s, longest 0.45 s; longest stale round 5 ms | `fsync()` -1 `EIO` after 30.0 s, 4 of 4; 16 or 17 `fsync()` before it; stale rounds 3.16 to 3.18 s | PASS |
| 2 K208 test, 18 runs 6 at a time: application errnos; wrong bytes or size on B | 0; none | 0; none | |
| runs with a stale round of 2,000 ms or more (such rounds); runs that pass | 10 of 18 (26); 8 of 18 | 18 of 18 (363); 0 of 18 | PASS |
| longest `fsync()`; `fsync()` calls in all 18 runs | 8.46 s; 1,294 | 12.03 s; 687 | |
| 3 K209, loaded and stress pooled: runs with a refusal line | 0 of 24 | 0 of 24 | |
| precursors per 1,000 publication transactions | 6.1 (102 of 16,674) | 7.0 (103 of 14,800) | PASS |

M alone, 6 runs one after another: 6 PASS, longest `fsync()` 2.28 s.

**Row 3 per workload.** The pool is dominated by the stress runs.

| Workload | M | D |
|---|---|---|
| Loaded test: precursors per 1,000 transactions (count; runs with one) | **72.6** (50 of 689; 16 of 18), 3.7 times D: this workload alone would fail the row | 19.7 (10 of 508; 7 of 18) |
| Stress | 3.3 (52 of 15,985) | 6.5 (93 of 14,292) |
| Stress, only the runs whose shrinks went through (below) | 6.5 (51 of 7,832) | 10.3 (91 of 8,867) |
| Burst cell (not in the row) | 5.8 (16 of 2,769) | 0 of 77: devel stalls and publishes little |

**What the count is** (diagnosis, run after the criterion and not part of it, 14 further clusters). `order.py` counts a `TXN_RETIRE` over a stage written again after any `RESOLVE`; it counted 51 on M and 3 on D. [`census_split.py`](../../../scripts/evidence/k208/census_split.py): every one followed a stage written again after an **abort** `RESOLVE`, none after a commit. [`rerun_retire.py`](../../../scripts/evidence/k208/rerun_retire.py), on the saved Raft logs: 41 of M's 51 and all 3 of D's had a commit `DECIDE` in the log between that stage and the retire, M's other 10 had no `DECIDE` between, and **none of the 54 transactions has a commit `RESOLVE` anywhere**. In the 9 clusters whose member logs were kept (all 6 loaded runs of D, its stress run, and 2 loaded runs of M), the commit `DECIDE`s that only abort `RESOLVE`s followed equal the members' `decide rc=-7 (finisher abort)` lines cluster by cluster (D 4, M 14): those commits were refused. In those clusters the counted retires belong to attempts a finisher aborted, not to K209's sequence (a stage written again after an applied commit, then retired over). For the other 5 clusters and for the criterion runs, whose logs were not kept, this is not determined; no refusal line appeared in any of the 72 clusters. A stage written again after a **commit**, with no retire over it, was more frequent on M: 118 in 223 transactions against 14 in 166 under the loaded test, 81 in 2,631 against 12 in 2,639 in the stress run (D's shrinks did not go through in that one). That is K209's first ingredient; its fix is still needed on either tree.

**The 3 s rounds that remain on M.** All 26 follow a finisher abort and a `partial` receipt in the member logs, within the round or 0.5 s before it ([`rerun_slow.py`](../../../scripts/evidence/k208/rerun_slow.py)); on devel 12 of 363 do, the rest are the writer-view wait the change removes. A bound is not raised for this: the test stays out of `make test-all` (listed in `tests/test_make_test_recipe.py` as run by hand) until that server path is changed.

**Not K208's, K204's symptom still reachable: every later `ftruncate()` -1 `EBUSY`.** Devel `442c86344` carries K204's F2 and F3. In 7 stress runs per tree (6 of the criterion, 1 of the diagnosis), 3 of M and 3 of D had 1 to 4 shrinks go through and then each `ftruncate()` returned -1 `EBUSY`, about 8.3 s apart, until the run ended (17 or 18 calls), while `fsync()` kept returning 0. Expected: 0. So only 3 stress runs of M and 4 of D in the criterion had shrinks throughout; row 3 pooled with only those is 11.9 against 10.8 per 1,000, still inside it. Nov 29 hooked runs on `xorinox` of devel `3c8386d72` and of the K208 head before the waves show the like, after 5 to 17 shrinks. The one member log read has `txn-recover ... -> COMMIT` lines for transactions 7 to 10 s old; cause not traced (server and shrink path, which this change does not touch). Mount and member logs kept, stores removed.

**Not run:** `make test-all`, gcc 11, RDMA, a cluster across hosts, `fcstor005`, mounted tests other than those above. Units on the merged tree: 54 of 56 client harnesses PASS on `xorinox` (one needs `graphify-out`, left out of the copy; one is a tool that needs arguments); on macOS 54 of 56 (one does not compile there, on devel either; the same tool); the four changed harnesses PASS under TSan and ASan/UBSan, no report; mutants 11 of 11.

**Reproduce.** Trees: `git archive 328b3aee6` and `git archive 442c86344` (without `graphify-out` and `results`), each into `~/efs-k171/<k208m|k208d>`; into D also `census_run.py`, `stuck_resolve.py` and the test. `order.py`: `git show f11d2855b:scripts/evidence/k209/order.py` (branch `claude/k204-truncate-pins-8bdca0`; sha256 `12f279d5280cf4ac471a52bfc2f6ae119ab4100203f7f93e6a3cad2089b73945`). Then [`rerun.sh`](../../../scripts/evidence/k208/rerun.sh): `build`; `facts <tree> a|b`; `load <tree> 1 6`, `7 12`, `13 18`; `test k208m 1 6`; `stress <tree> 1`..`6`, both trees at once. Totals: [`rerun_sum.py`](../../../scripts/evidence/k208/rerun_sum.py). Binaries (sha256 prefixes): M `efs-fuse` `99fb7600de252430`, `tests/faults/efsd` `03e268a089eea07d`; D `54b261aebebea1eb`, `32a9b82d9b47ba88`. Rocky 10, gcc 14.3, Python 3.12, 16 cores, buffered I/O; run directories on `/`, 11 GB free, no run stopped for space. Every call ended within 300 s; no mount or process left; trees and run directories removed.

Raw logs, kept cluster logs and the diagnosis Raft logs: `/Users/mike/efs-artifacts/k208r-20261130/` on the Mac, `SHA256SUMS` sha256 `a14ec29dd602a707a5638c1cad0e8a4cb3a4c9dedda35756f95940fc86bf5ffa`.

### The path of the slow rounds, and two corrections (Nov 30, after the merge verdict)

**In POSIX terms.** On the writing mount, `fsync()` returns 0, but while another mount shrinks the same file it can take seconds (longest 8.7 s over the rerun above and the runs here), because a repair round can wait 3.15 s before it sends the data again. No errno in these runs.

**Method.** `xorinox`, `8063a5547` built in a throwaway copy with [`view_path_patch.py`](../../../scripts/evidence/k208/view_path_patch.py) (log lines only), `tests/test_k208_shrink_beside_fsync.py` six at a time, read by [`view_path_sum.py`](../../../scripts/evidence/k208/view_path_sum.py). Series 1 logged what the client knew when it asked the writer view; series 2 also what the view answered. Binaries (`sha256`, first 16 digits): series 1 `efs-fuse` `34d1109e622a1fca`, series 2 `79d1129272d2e6df`.

| | Series 1 | Series 2 |
|---|---|---|
| Runs: PASS / FAIL | 15 / 9 | 10 / 8 |
| Rounds that spent 2,000 ms or more before their replay | 22 | 22 |
| of those, asked with the newest shown epoch **equal** to the record's (not 0; the record had captured it) | 22 | 22 |
| the view answered `BUSY` after its whole pause schedule | not logged | 18 |
| the view answered with a newer epoch, after the same 3.15 s | not logged | 4 |
| records the answer let the client keep | not logged | 0 |

- So these rounds are the case the change cannot shortcut: no reply had yet shown this mount an epoch above the record's. In 4 of series 2 the file's epoch was newer by the time the view answered; for the other 18 that is not determined.
- The first chunk's ask spends the time; the round's other chunks of the file take the same answer at once.
- Only failed runs keep their mount logs. In those, 1 of 639 and 1 of 561 faster rounds asked the view at all.
- **The test has a second way to fail**, to be settled with the latency bound before it is wired: a storm cell can see no refusal ("A logged 0 stale rounds, under 1: the cell tested nothing"). With the change: 1 of the 10 failed runs of the rerun above, 1 of series 1's runs, 3 of series 2's; in none of the 60 runs was it the only line.
- **A truly stuck publication under continuous shrinks** is no longer reported after 8 unchanged rounds (`publish-stalled`, `fsync()` -1 `EIO`): each round shows a newer epoch, so the count starts over. It ends where the `REPORT`'s own bound ends, with `EIO`. By reading the code; no test forces it.
- **Corrected: when the rebase's epoch is read.** The baseline of the 8-round count was read after the re-upload returned, so a shrink that a reply first showed during the upload became part of it, and the refusal that followed counted as unchanged. It is now read with the fetched (or absent) row. `tests/test_k38_stale_span_replay.py` has both rows; each fails on the earlier line. That this could end in `EIO` after 8 such rounds follows from `tests/test_wb_runtime.py`'s count; it was not reproduced mounted.
- `tests/test_stale_recovery.py` gains an `only_ino` round: a lower-numbered file whose record is in the sent table alone passes nothing to the judged file. `scripts/evidence/k208/mutants.py` 13 of 13 killed; the new `file-rule-any-file` mutant survived the earlier test.

Logs: `/Users/mike/efs-artifacts/k171c5-20261130/k208-view/logs-view.tar.gz` (`sha256` `a63db096688246e8f1b5203e93da508c4873dff7c8e93b4ef85b5961f845649d`). Reproduce, in a throwaway copy on Linux with FUSE:

```bash
python3 scripts/evidence/k208/view_path_patch.py . && make -j16 tests/faults/efsd efs-fuse efs-mgmt tests/faults/fullwait-client
```

```bash
seq 1 6 | TMPDIR=/tmp/efs-k208-view xargs -P6 -I{} sh -c 'python3 tests/test_k208_shrink_beside_fsync.py > /tmp/efs-k208-view/load-{}.log 2>&1'; python3 scripts/evidence/k208/view_path_sum.py /tmp/efs-k208-view/efs-k208-*
```

Create `/tmp/efs-k208-view` first and remove it afterwards.

## 44. Commit 5, pieces B and A: another file's drain, and uploads and REPORTs nobody asked for again (Nov 30)

**Verdict (current head: [the second drain, `aedf50cf9`](#results-of-the-second-drain-aedf50cf9), PASS for every row of its criterion but the full-store timing, which shows no stable difference from devel; before it [devel `d6f4aee8e` merged](#with-devel-d6f4aee8e-waves-173-and-174-k207-merged-the-criterion-written-before-its-host-runs), `30838889b`, PASS for units and mounted runs; [review fixes, `123bcee77`](#results-of-the-review-fixes-123bcee77), PASS for every row of their criterion; before them [wave 170 merged](#with-devel-21bcc61cf-wave-170-tooling-merged), the same). Earlier, PASS for what ran on `34c75eebb`: unit, sanitizer, mutant and mounted runs, and two new mounted checks that fail on devel. Piece B's [mounted run](#piece-b-mounted-nov-30) PASSes where devel FAILs; `make test-all` is NOTRUN: this is not a gate.** Purpose: [K171](../k/K171.md), commit 5 (neither piece closes it). Branch `claude/k171-commit5` from devel `48893f6a4`; product commits `eab0b72bb` (piece B), `4137015a5` and `34c75eebb` (piece A). Order: B, then A, then C (the 30 s cap of a call, not built).

### In POSIX terms

| | Before | Now |
|---|---|---|
| **B.** The cache is full; a `write()` on file A publishes file B to make room, and that REPORT ends with no known outcome | A's `write()` returned -1 `EIO` at once, nothing stored; B's data and B's verdict stayed with B | A's `write()` tries other files, sends B a second time when there is no other file to free, and waits for room. It returns its count when room appears. Ending without room: -1 `EIO` if it met such a file since the last drain that worked, else -1 `EAGAIN` (`ENOSPC` when the store refuses as full, K176) |
| **A.** A `write()` returned its count, the process makes no further call, and one upload or one REPORT fails | Other mounts kept reading the old size and content, without an errno, until a later `write()`, `fsync()`, `close()` or a cache drain | It is asked for again after the next flush-thread upload of a whole chunk that is stored, or the next REPORT that applies, in this client |

Expected by POSIX: another file's writeback error is not the errno of this `write()`; B's loss, if any, is B's `fsync()` or `close()`.

### Limits

- **A client with nothing else to send** still leaves the write unpublished: one that only reads, calls `stat()` or writes parts of chunks causes neither event, so nothing says that the next attempt may work. `fsync()` or `close()` of the file still publishes it. Ruled by the tech lead (Nov 30): a stated limit; no pace timer and no further hook.
- **A waiting `write()` and a file whose drain ends `EFS_ERR_IO`** ([the second drain](#a-second-drain-for-a-failed-file-nov-30-the-criterion-written-before-its-host-runs)): it drains that file once more, only in a pass that found no other file to free. If that works the file is an ordinary one again. A second `EFS_ERR_IO` of it, and the call sends no further `REPORT` of it: B is then sent again only by its own `fsync()` or `close()`, the re-ask after another `REPORT` that applies, or another `write()`. So one lost reply costs nothing when nothing else is going on; a fault that outlasts two sends ends -1 `EIO` at the call's 30 s unless one of those makes room. A second drain that ends busy, held or without drain scratch is not used up.
- **With 16 or more candidate files** a pass of 16 steps never comes round, so none of them gets a second drain (by reading and the unit case with 100).
- **B, a lone writer:** the `EIO` that came at once now comes when the wait gives up: at the call's 30 s (both write entry points set that deadline, and the wait scope's own bound, 30 s without movement, cannot end first; piece C, which lifts the cap, changes this). One pass tries candidates until it is back at the first failed one, at most 16. Up to 64 failed files are remembered, per admission (a pass repeated by a unit gate admits again); with 64 the call drains no further file, also a healthy one, and waits. If B's REPORT uses up A's whole 30 s, A still ends `EIO` (piece C). Every `EFS_ERR_IO` from a drain takes this path, not only an unknown outcome.
- **A, uploads:** only the flush threads give counts back, and only for a PUT of their own that was stored; a PUT stored by `fsync()` or `close()` does not. An upload refused as full (`QUOTA`) is not given back (K176). A chunk that keeps failing is sent again at most once per chunk done (stored, superseded by a newer one, or of a file that is gone). Partial chunks are not given back, except that the count is of chunks, not of names: in a sweep that also claimed a whole chunk, a partial chunk's failure can count as the whole one's, which costs one more walk (by reading).
- **A, REPORTs:** one failed file is asked for at a time; above 64 failed files, one ask for the whole set. A file that keeps failing is asked for after REPORTs that work and holds at most one of the 4 REPORT threads meanwhile. An ask that finds the file's own slot held (section 41) is dropped, and the file has already left the failed list: if the holder is not a REPORT that records it again, it waits for a later upload, `write()`, `fsync()`, `close()` or drain. If the ask was dropped because a call was queued for that file ahead of it and that call gives up without a slot, the file also stays the one asked, and no other failed file is asked for until a REPORT of it leaves a slot or it is published. Devel asks for none (both by reading).
- **"Busy steal"** (a take refused because a writer owns the chunk) cannot happen: no product code binds an owner (`efs_dcache_bind_writer` has no caller outside tests). What can refuse a take of a whole chunk: the buffer budget or `malloc()`, and the upload window's `malloc()`.

### Which event asks

| What failed | Who asks again |
|---|---|
| Take or PUT of a whole chunk in a flush thread | The next flush-thread sweep that gets a chunk done (stored, superseded or gone) gives one count back (`g_reclaim.owed`, `dcache_reclaim_main`) |
| A REPORT, background or a call's | The next REPORT that applies asks for one failed file (`pub_fail_locked`, `report_ask_failed`) |
| PUT refused as full | Nobody (K176: the threads park until a writer kicks) |

### Runs

`xorinox`: Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; three members and the mounts on one host, TCP on loopback, buffered I/O. Source: `git archive` of `34c75eebb`; devel `48893f6a4` beside it, with `lost_take.py`, `lost_report.py` and `stream_cpu.py` copied in. Binaries and logs are named at the end.

| Step | Result |
|---|---|
| Updated and new unit tests on devel's `write.c` files | FAIL as intended (macOS): `pressure_admission`, `pressure_contention`, `pressure_wait_budget`, `client_memory`, `k170_drain_scratch` (`reporterr`), `k171_reclaim_count` (`put-failed`, `take-failed`, `once-per-stored`), `k171_report_wait`, `report_pressure`, `k122_report_loop` |
| `make -j16` | PASS; 13 compiler warning lines, the same as devel |
| `sliced_run.py`, 12 at a time, 120 s each, under `nonet` | 189 of 193 PASS. The other 4 open sockets: `resolver_deadline` and `stage3_h_correlation` fail the same on devel there; `k171_halted_leader_abandon` and `k171_idle_kick` are in the mounted row |
| TSan, 14 harnesses of the changed code | 13 PASS without a report; `pressure_notifications` reports one race on its own harness variable `woke`, as on devel. Three (`pressure_notifications`, `pressure_signals`, `pressure_wait_budget`) need `-Wno-tsan`: gcc does not model the two fences in `bufpool.c` |
| ASan/UBSan, 16 harnesses | PASS, no report |
| Mutants, `pool_mutants.py` `K171: drain:`, `K171: claim`, `K171: failed report` | 20 of 20 killed; the 22 of `K201: kick` and `K171: missed ask` still killed; `reclaim_mutants.py` 8 of 8 (macOS) |
| `lost_take.py`: chunk 0 of a file refused, then one 128 KiB `write()` to a second file; the other mount reads both within 10 s | Head PASS 3 of 3; devel FAIL 3 of 3 (the second file unread) |
| `lost_report.py`: every REPORT of one file's chunk refused until the writer is still, then one 128 KiB `write()` to a second file; the other mount reads both within 10 s | Head PASS 3 of 3; devel FAIL 3 of 3 (the first file unread) |
| Mounted tests, one at a time | 20 of 20 PASS (section 42's 19 and `k171_idle_kick`), 4 to 74 s each, no NOTRUN line |
| `k171_reclaim_count` and `k171_report_wait`, 20 runs each, 6 at a time (macOS) | 40 of 40 PASS |
| The 12 changed harnesses on `git merge-tree` of this branch with devel `6a0621528` (macOS; that devel changed `tests/csrc.py` and server code) | 12 of 12 PASS |
| `test_client_memory.py` alone, 3 runs each | head 3.2 s, devel 2.4 s: its last case now ends at the 800 ms bound of a call without a deadline; its 5 s budget row is unchanged |
| `stream_cpu.py`: two threads, 256 MiB each, 1 MiB cache target; 16 pairs of runs, devel first in 8 and head first in 8 | `efs-fuse` CPU: devel 1.28 to 1.37 s (mean 1.33), head 1.27 to 1.38 s (mean 1.33). Wall: devel 6.6 to 9.1 s (mean 7.7), head 6.9 to 9.0 s (mean 7.9); both gather near 7 s and 8.5 s; head slower in 8 pairs, faster in 7, equal in 1: no difference established. Whether a failure path ran was not recorded. An earlier series on `4137015a5` had the head slower in 9 of 12 pairs, which led to finding the defect fixed in `34c75eebb`; that it was the cause is not shown |

**NOTRUN:** a mounted PUT that fails after it was sent (`lost_take.py` refuses the take, the step before it), TSan on a mounted client, `make test-all`, gcc 11, RDMA, a cluster across hosts.

### Piece B, mounted (Nov 30)

**In POSIX terms.** The mount's write cache is full of file B and every flush of B ends with no known outcome. A `write()` on file A of the same mount: devel returns -1 `EIO` within milliseconds; this branch returns the count when room appears, and -1 `EIO` only after the call's 30 s. The same for `write()`s on B itself that need room while its uploads are in flight: devel answered some with -1 `EIO`, this branch none.

**The fault** is evidence only: [`report_lost_patch.py`](../../../scripts/evidence/k171/report_lost_patch.py), applied to a throwaway copy of each tree, makes the fault client answer every `REPORT` that carries B with an error of unknown outcome and send nothing. So the outcome arrives at once. A real lost reply arrives after the `REPORT`'s own send and receipt look-up, which can use up the whole 30 s (limit above).

[`unknown_drain.py`](../../../scripts/evidence/k171/unknown_drain.py): `xorinox`, three members and two mounts on one host, TCP on loopback, a 32 MiB write cache (the smallest), B created first so that a drain takes it first, 1 MiB `write()`s on A. Written criteria are in the script; `lifted` is recorded, not judged.

| Case | This branch (`34c75eebb` product code), 3 runs | devel `48893f6a4`, 3 runs |
|---|---|---|
| `room`: B holds 24 MiB, A writes 16 MiB | PASS: 16 of 16 returned 1 MiB, slowest 0.08 to 0.11 s, with 159 to 192 `REPORT`s of B lost meanwhile; then `fsync()` 0 on both and the other mount reads both | FAIL: 0, 2 and 2 of 16; the others -1 `EIO`, each within 20 ms |
| `stuck`: B holds 28.75 MiB, no room | PASS: -1 `EIO` after 30.001 to 30.002 s | FAIL: -1 `EIO` after 2 to 10 ms |
| `freed`: as `stuck`; at 5 s the fault ends and another thread calls `fsync()` on B | PASS: 1 MiB after 5.15 to 5.17 s | FAIL: -1 `EIO` after 6 to 8 ms |
| `lifted`: as `stuck`; at 5 s the fault ends and nobody calls anything | -1 `EIO` after 30.001 to 30.002 s | -1 `EIO` after 3 to 21 ms |
| B's own `write()`s while it is filled that returned -1 `EIO` first (the script writes again) | none; slowest 0.06 to 0.59 s | 1 to 36 in each case |

Binaries (`sha256`, first 16 digits): `fullwait-client` head `c1d46569bae5ed7f`, devel `4add31e4f269bc67`. Logs: `/Users/mike/efs-artifacts/k171-commit5-20261130/b-mounted/` with `SHA256SUMS` (its own sha256 `5bb3d1105f6551d6e00ebbd42eaf0468ea49cb24d07e1a4eed23b242cb2ed428`); `head-1` and `head-2` there ran an earlier script without the count of B's own errors and passed the same cases. Reproduce, in a throwaway copy (Linux with FUSE; a failed case keeps its run directory, remove it):

```bash
python3 scripts/evidence/k171/report_lost_patch.py . && make -j16 efs-mgmt tests/faults/efsd tests/faults/fullwait-client && python3 scripts/evidence/k171/unknown_drain.py
```

### Proposal, unassigned: the server holds an owed append cancel

Server code, not designed in detail, not built or measured. **Today:** after a failed `O_APPEND` `write()` the mount cancels its reservation, and no later append of that file is reserved until the cancel is answered; when the server answers `BUSY` (a member not running, or a conflict with another transaction on the file's row) the mount sends it again after 50, 100, 200, 400 and then every 800 ms ([section 39](#39-s3-the-owed-abandons-pace-and-the-halted-leader-over-rdma-nov-29)). **Proposed:** `host_append_abandon` waits for the conflicting transaction to resolve and runs again; while the member is not running it holds the request until the member runs or can name the leader. Both waits end at the sender's deadline. The client's pace for these two answers then goes; a later `write()` that waits for the cancel resumes when the answer arrives instead of at the next step. **Open:** a bound on held requests, and the two other early answers (a session being fenced, a second "unregistered"), which are not traced to any event.

### The loaded 3.15 s rounds after a `partial` receipt

They belong to **K208**, not to commit 5: on devel every stale round already waits 2.4 to 3.2 s, so this residue is visible only with K208's change, and a client fix would sit in `stale_repull_replay`, which the held branch rewrites. 6 of 7 long rounds followed a finisher abort, which is server code. Measured again after K204's fix: all 26 slow rounds of the [rerun](#rerun-on-devel-442c86344-results-and-recommendation) followed a finisher abort and a `partial` receipt, and the client's path in such rounds is in [the path of the slow rounds](#the-path-of-the-slow-rounds-and-two-corrections-nov-30-after-the-merge-verdict). The change is merged (wave 169).

### Piece C, not built

The 30 s cap and the list gathered on this page. Outside this task's files: the "write path's reads" row, which has to come first and runs through `src/client/read.c`, and the S3 option and K205's server path, which are server code.

### Reproduce

On a Linux host with FUSE, from a copy of the commit:

```bash
make -j16 && make -j16 efsd efs-mgmt tests/faults/efsd tests/faults/fullwait-client tests/faults/symlink-replay-client tests/faults/flock-client libefs.a
```

```bash
gcc -O2 -o /tmp/nonet scripts/evidence/k171/nonet.c && /tmp/nonet python3 scripts/evidence/k171/sliced_run.py /tmp/efs-k171-units 12 120
```

```bash
python3 scripts/evidence/k171/lost_take.py
```

```bash
python3 scripts/evidence/k171/lost_report.py
```

```bash
python3 scripts/evidence/k171/stream_cpu.py
```

```bash
python3 scripts/evidence/k171/pool_mutants.py 'K171: drain:' 'K171: claim' 'K171: failed report' && python3 scripts/evidence/k171/reclaim_mutants.py
```

Sanitizers: each harness as `CC="gcc -fsanitize=thread -g" EFS_TEST_TSAN=1 TSAN_OPTIONS="detect_deadlocks=0 exitcode=66" python3 tests/<name>.py`, with `EXTRA_CFLAGS=-Wno-tsan` added for the three named above (ASan: `CC="gcc -fsanitize=address,undefined -g" EFS_TEST_SANITIZE=1`; `test_client_memory.py` runs as `CC=gcc python3 tests/test_client_memory.py --sanitize`). The mounted tests are section 42's 19 and `test_k171_idle_kick.py`, run as `python3 tests/test_<name>.py` (`k188_held_append` with `open closed stale-cut lost relen held`). Cleanup: remove the copy and `/tmp/efs-k171-units`.

Binaries (`sha256`, first 16 digits): head `efs-fuse` `867f79e6aa4591d1`, `efsd` `f105ee333d03c99b`, `tests/faults/efsd` `d5216944b05ae944`, `tests/faults/fullwait-client` `556eeabb9f0231a9`; devel `efs-fuse` `1fe32f2eb957e64a`, `tests/faults/efsd` `c7e165255815a511`, `tests/faults/fullwait-client` `d168be7fa4883cb1`. Raw logs are on the Mac in `/Users/mike/efs-artifacts/k171-commit5-20261130/` with `SHA256SUMS` (its own sha256 `6b0c7bba806bd63d221020918121158466a82b0fa36c8cb13adfdb1308cdc318`); directories named `*-4137015a5` hold the runs on the earlier head.

### Pieces B and A on devel `442c86344` (Nov 30): the criterion, written before its host runs

Head `3a1b50d71`: devel (K201 in `write.c`, K204 F2 and F3) merged; the one source conflict was in `tests/test_k171_reclaim_count.py`. Before this was written, on macOS: that harness and five neighbours PASS, mutants 42 of 42 (`pool_mutants.py`) and 8 of 8 (`reclaim_mutants.py`) killed. Host `xorinox`.

| Run | PASS means |
|---|---|
| The sliced unit list at 8 jobs, 5 times | every command passes or fails the same way on devel; `test_client_memory.py`'s longest time of the 5 is **under 4.0 s** (its row stays 5 s). At 4.0 s or more, what it waits for is fixed |
| TSan and ASan/UBSan harness lists of section 44 | no report that devel does not show |
| Section 42's mounted series and `test_k171_idle_kick.py` | 20 of 20 |
| `lost_take.py`, `lost_report.py`, 3 runs each | head PASS, devel FAIL |
| `unknown_drain.py`, 3 runs per build | head: as the table above (room: all 16 `write()`s return 1 MiB; stuck: `EIO` after 30 s; freed: the count after the release; lifted: the stated limit, `EIO` after 30 s) |

**Results on `3a1b50d71`** (superseded by the final head below). `efs-fuse` head `cd7da64f7f8d0f83`, devel `5b2c4aba2c0c20a0`. Sliced list: 190 of 194 in every run on both, the same four commands; `test_client_memory.py` 3.7 to 3.8 s in five runs (devel 2.9). Six runs were made: the third took 4.2 s and is not counted, since I had started devel's list beside it (16 jobs). TSan and ASan/UBSan: no report devel does not show. Mounted: 19 of 19 in the series; `test_k146_flock_release_retry.py` was `NOTRUN` there (`flock-client` not built) and passed when run alone after building it. `lost_take.py`, `lost_report.py`, `unknown_drain.py`: not run on this head.

### Pieces B and A on devel `003062e13`: the final head

Head `0e1473122`: `3a1b50d71`, devel with K208's client part (wave 169) and the two follow-ups of [section 43](#the-path-of-the-slow-rounds-and-two-corrections-nov-30-after-the-merge-verdict). The only source conflict was this page. Judged by the table above, unchanged. `xorinox` (Rocky 10, gcc 14.3, Python 3.12, 16 cores; three members and the mounts on one host, TCP on loopback).

**Verdict: every row of the criterion PASSes.**

| Run | Result |
|---|---|
| macOS: the 14 harnesses this branch changes against devel; mutants | all PASS; `pool_mutants.py` 42 of 42, `reclaim_mutants.py` 8 of 8, `scripts/evidence/k208/mutants.py` 13 of 13 killed |
| Sliced unit list at 8 jobs, `nonet` | 190 of 194 in each of 5 runs and in devel's one, the same four on both: `k171_halted_leader_abandon` and `k171_idle_kick` open sockets (they are in the mounted row), `resolver_deadline`, `stage3_h_correlation` |
| `test_client_memory.py` among them | 3.7, 3.8, 3.8, 3.7, 3.8 s (devel 2.9); longest 3.8, under 4.0; row unchanged. One case of it now ends at the 800 ms bound of a call without a deadline |
| TSan, 17 harnesses | 14 clean; the signals, notifications and wait-budget harnesses need `-Wno-tsan` to build; with it two are clean and notifications reports one race on a harness variable (`t.c:59`), as devel does |
| ASan/UBSan, 19 harnesses | no report; `test_client_memory.py` through its `--sanitize` form |
| Section 42's mounted series and `test_k171_idle_kick.py` | 20 of 20 PASS in one pass, 5 to 83 s each, no `NOTRUN` |
| `lost_take.py`, `lost_report.py` | head PASS 3 of 3 each, devel FAIL 3 of 3 each |
| `test_k208_shrink_beside_fsync.py`, one at a time (not a row of the criterion) | 3 of 3 PASS, longest round before a replay 19 ms |

`unknown_drain.py`, piece B mounted (three runs per build; 1 MiB `write()`s on A):

| Case | Head | Devel `003062e13` |
|---|---|---|
| `room` | PASS: 16 of 16 returned 1 MiB, slowest 0.08 to 0.13 s, 130 to 243 `REPORT`s of B lost meanwhile; `fsync()` 0 on both afterwards and the other mount reads both | FAIL: 0, 2 and 2 of 16; -1 `EIO` otherwise |
| `stuck` | PASS: -1 `EIO` after 30.001 to 30.002 s | FAIL: -1 `EIO` after 2 to 6 ms |
| `freed` | PASS: 1 MiB after 5.15 to 5.17 s | FAIL: -1 `EIO` after 2 to 9 ms |
| `lifted` (stated limit, recorded) | -1 `EIO` after 30.001 to 30.002 s | -1 `EIO` after 2 to 12 ms |
| B's own `write()`s that returned -1 `EIO` while it was filled | none; slowest 0.05 to 1.58 s | 3 to 20 in each case |

Binaries (`sha256`, first 16 digits): head `efs-fuse` `87ddc11c38dae053`, `efsd` `ebb04daa6fd9635b`, `tests/faults/efsd` `89cc97c8290d1f4c`, `tests/faults/fullwait-client` `fde9a122907a2b58`; devel `efs-fuse` `ee095658de5e5d4a`, `efsd` `683444b9b4736d6c`, `tests/faults/efsd` `465a88b3f2f6c035`, `tests/faults/fullwait-client` `5881219a250cbf61`; fault clients of `unknown_drain.py`: head `ae4c2d9242d62d38`, devel `364c672e1758eeb4`. Logs: `/Users/mike/efs-artifacts/k171c5-20261130/` with `SHA256SUMS` (its own sha256 `0bf4282ec808efee661b869c5616d1ab023d0752d754ed4bdfa3800a573bc071`). Reproduce with this section's commands under *Reproduce*; for the lost and drain scripts on devel, copy them into its `scripts/evidence/k171/` first.

**Not run:** `make test-all`, gcc 11, RDMA, cross-host, any ORCD host.

### With devel `21bcc61cf` (wave 170, tooling) merged

Head `b62dc2229`. From devel: the atomic read-hole counter in `src/client/read.c`, changes to the mounted harness (`tests/k33_daemons.py`) and one budget row; only `graphify-out/graph.json` conflicted. Judged by the same criterion, `xorinox`, same configuration. **PASS in every row.**

| Run | Result |
|---|---|
| macOS: the 14 changed harnesses, docs check, code graph tests, recipe check, fault harness self-test | PASS (recipe 1,683 of 1,750 s). Mutants not rerun: no file they read changed |
| Sliced unit list at 8 jobs | 190 of 194 in 5 runs and devel's one, the same four; `test_client_memory.py` 3.7, 3.7, 3.7, 3.7, 3.8 s (devel 2.9) |
| TSan 17, ASan/UBSan 19 harnesses | as on the head above: the one TSan report is devel's (`t.c:59` of the notifications harness) |
| Mounted series and `test_k171_idle_kick.py` | 20 of 20 in one pass, 4 to 76 s, no `NOTRUN` |
| `lost_take.py`, `lost_report.py` | head PASS 3 of 3 each, devel FAIL 3 of 3 each |
| `unknown_drain.py`, 3 runs per build, head | `room` 16 of 16, slowest 0.08 to 0.11 s, 134 to 151 `REPORT`s of B lost; `stuck` -1 `EIO` after 30.001 to 30.002 s; `freed` 1 MiB after 5.12 to 5.16 s; `lifted` (limit) `EIO` after 30.002 s; no `EIO` from B's own writes |
| the same, devel `21bcc61cf` | FAIL: `room` 0, 2 and 1 of 16; the other cases -1 `EIO` after 2 to 12 ms; 3 to 10 of B's own writes `EIO` per case |

Binaries (`sha256`, first 16 digits): head `efs-fuse` `58ed49d3f0009ea3`, `efsd` `6af27ed6df051759`, `tests/faults/efsd` `3139440af0296e8a`, `tests/faults/fullwait-client` `61150d56aa490f39`; devel `7197ca7f309a0f01`, `cc9ca6ecaf9ea5f2`, `412e140ce63a25bc`, `aad949e62554b3bb`; fault clients of `unknown_drain.py`: head `5b31811ce7babd5b`, devel `c250db032f5bdcab`. Logs: `logs-final-b62dc2229.tar.gz` in `/Users/mike/efs-artifacts/k171c5-20261130/` (`SHA256SUMS`, its own sha256 now `c3066672c85b5580aa0646a85733a8056219c488ae075968ce64e154ae071b71`). **Not run:** `make test-all`, gcc 11, RDMA, cross-host.

### Review fixes of `8cffe3af6` (Nov 30): the criterion, written before its host runs

Static review: merge after fixes, nothing blocking. **In POSIX terms:** a `write()` on file A waiting for cache room kept sending file B's flush to the members, after every other flush that worked and on every wake, for up to 30 s; with many waiting writers that is a load storm during a fault. It now sends B once and waits. Errnos and bounds are unchanged, except that a one-off failure of the only file to free is no longer retried by the waiting call (limit above). Product: `98a5dd2e8` (also: the flush threads no longer count a settled failure or a gone chunk as owed). Head `89bbebb9e` merges devel `4e655404b`. `test_client_memory.py` now waits no real time.

| Run (`xorinox`) | PASS means |
|---|---|
| Sliced unit list at 8 jobs, 3 times, and devel once | every command passes or fails the same way on devel; `test_client_memory.py` under 4.0 s |
| TSan and ASan/UBSan harness lists of this section | no report devel does not show |
| Section 42's mounted series and `test_k171_idle_kick.py` | 20 of 20 |
| `lost_take.py`, `lost_report.py`, 3 runs each | head PASS, devel FAIL |
| `unknown_drain.py`, 3 runs of the head, 1 of the reviewed head for the count | the earlier table's results, and lost `REPORT`s of B sent by a waiting `write()`: at most 16 in `room` (16 `write()`s), at most 1 in each other case |

### Results of the review fixes, `123bcee77`

**Verdict: every row of the criterion PASSes.** Head `123bcee77` (product `98a5dd2e8`; devel `4e655404b` merged). Devel `4e655404b` beside it; the reviewed head `8cffe3af6` only for the count, with the head's four scripts copied in. `xorinox`: Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; three members and the mounts on one host, TCP on loopback, buffered I/O.

**In POSIX terms.** Same errnos and times as before the review in all four mounted cases. In `stuck`, `freed` and `lifted` the waiting `write()` now sends file B's flush once instead of 8 to 17 times; in `room`, 16 `write()`s send it 14 to 16 times instead of 150.

| Run | Result |
|---|---|
| Sliced unit list at 8 jobs, `nonet` | 190 of 194 in each of 3 runs and in devel's one, the same four; `test_client_memory.py` 2.9 s in all four (3.7 to 3.8 s on the reviewed head) |
| TSan, 17 harnesses, and `test_client_memory.py` through a `gcc -fsanitize=thread` wrapper | no report devel does not show: the three named under *Reproduce* need `-Wno-tsan`; then two are clean and notifications reports devel's race (`t.c:59`) |
| ASan/UBSan, 19 harnesses | no report; `test_client_memory.py` through its `--sanitize` form (it cannot take a compiler command with options) |
| Section 42's mounted series and `test_k171_idle_kick.py` | 20 of 20 PASS, in two parts, 5 to 93 s each, no `NOTRUN` |
| `lost_take.py`, `lost_report.py` | head PASS 3 of 3 each, devel FAIL 3 of 3 each |
| `test_k176_full_store.py` took 93 s in the series (74 to 83 s on the earlier heads): head and reviewed head at the same time, 2 pairs | all 4 PASS; head 75 and 82 s, reviewed head 105 and 79 s; writer phase 50.4 and 58.6 s against 79.5 and 55.6 s, refused `PUT`s logged 478 and 644 against 1,087 and 634. The long shape occurs without the fixes; its cause was not examined |
| Mutants (macOS) | `pool_mutants.py` `K171: drain:`, `K171: claim`, `K171: failed report`, `K201: kick`, `K171: missed ask` 47 of 47 (its other groups not run), `reclaim_mutants.py` 8 of 8, `scripts/evidence/k208/mutants.py` 13 of 13 killed |
| Changed unit cases on the reviewed head's sources (macOS) | `pressure_admission`, `client_memory`, `k171_reclaim_count` (`gone`) FAIL as intended. The changed case of `pressure_wait_budget` passes on both: it does not tell them apart |

`unknown_drain.py` (A's `write()`s of 1 MiB, each one FUSE request); "lost" counts all lost `REPORT`s of B, "waiting" those a `write()` waiting for room sent:

| Case | Head, 3 runs | Reviewed head `8cffe3af6`, 1 run |
|---|---|---|
| `room`, 16 `write()`s | PASS: 16 of 16 returned 1 MiB, slowest 0.11 to 0.13 s; lost 29 to 34, waiting 14, 15, 16 | lost 167, waiting 150: FAIL on the bound |
| `stuck` | PASS: -1 `EIO` after 30.001 to 30.002 s; lost 3 to 4, waiting 1 | lost 19, waiting 17 |
| `freed` | PASS: 1 MiB after 5.16 to 5.17 s; lost 3, waiting 1 | lost 12, waiting 9 |
| `lifted` (limit, recorded) | -1 `EIO` after 30.002 s; lost 2 to 4, waiting 1 | lost 11, waiting 8 |
| B's own `write()`s that returned -1 `EIO` while it was filled | none | none |

Binaries (`sha256`, first 16 digits): head `efs-fuse` `017a43b3bb47d33b`, `efsd` `effb1c7a0c7ca322`, `tests/faults/efsd` `75cdb1bba998ebca`, `tests/faults/fullwait-client` `2ae609d9e56eb32b`; devel `a292a3383618bde6`, `7f9190b82f2615b6`, `d9c3af97f134c14c`, `6f2ad0b640962a58`; fault clients of `unknown_drain.py`: head `b1bc5d6e16ed8a95`, devel `be04b1c380a87992`, reviewed head `310848faf289895d`. Logs and the host scripts: `/Users/mike/efs-artifacts/k171c5r-20261130/logs-123bcee77.tar.gz` (`sha256` `28c63dee7a3b9818b935b759ed59b7b73b8f364ee4bcf14716d9f167bd158f1c`). Reproduce with this section's commands under *Reproduce*, plus the two `unknown_drain.py` commands under *Piece B, mounted*; the sliced list here ran at 8 jobs.

The paired runs' logs: `k176ab.tar.gz` beside that archive (`sha256` `9c0c1e62d51a6fa27459dcd5c49b0e0d8db7df3905d1196ca753a601ac8f0e24`). `test_client_memory.py` under TSan ran as `CC=<script> python3 tests/test_client_memory.py`, the script being `exec gcc -fsanitize=thread -g -Wno-tsan "$@"`.

**Not run:** `make test-all`, gcc 11, RDMA, a cluster across hosts, any ORCD host, TSan on a mounted client, `unknown_drain.py` on devel (last run on `21bcc61cf`), `stream_cpu.py`, the K208 mounted test.

### With devel `d6f4aee8e` (waves 173 and 174, K207) merged: the criterion, written before its host runs

Head `30838889b`. Client product change from devel: `efs_fuse/plock_init.c` (the mount declines atomic `O_TRUNC`, so the kernel truncates under the file lock). `xorinox`. PASS means: the sliced unit list at 8 jobs passes or fails as on devel `d6f4aee8e`; section 42's mounted series, `test_k171_idle_kick.py` and devel's new `test_k207_otrunc_writer.py` pass, 21 of 21. The sanitizer, lost-write and `unknown_drain.py` runs are not repeated: no file they compile or fault changed.

**Results: PASS.** Sliced list 190 of 194 on the head and on devel `d6f4aee8e`, the same four; `test_client_memory.py` 2.9 s on both. Mounted: 21 of 21, in two parts, 4 to 106 s, no `NOTRUN`. On the Mac: docs check, code graph tests, recipe (1,687 of 1,750 s) and the changed harnesses PASS.

`test_k176_full_store.py` took 106 s in that series, over its 100 s row (93 s in the series above). Head and devel `d6f4aee8e` at the same time, 4 pairs, all PASS: head 74, 89, 79, 78 s; devel 85, 74, 87, 91 s. No difference from devel is shown. Both vary with the length of the writer phase (47 to 66 s in these runs); its cause was not examined.

Binaries (`sha256`, first 16 digits): head `efs-fuse` `bb3452f3914546d7`, `efsd` `e61f2513e701df5f`, `tests/faults/efsd` `4e4a6f28a22c1091`, `tests/faults/fullwait-client` `db77f23889400dc6`; devel `df97a655b1a812a7`, `21cb2e2e19a8c341`, `a8e7f6421a3ed4b3`, `8cd17d2ec66e5bc3`. Logs: `logs-30838889b.tar.gz` in `/Users/mike/efs-artifacts/k171c5r-20261130/` (`sha256` `5d611b8905010995b60a7c4bc495507a85a6cef6ebb8196f72175e231072496d`). **Not run:** `make test-all`, gcc 11, RDMA, a cluster across hosts.

### A second drain for a failed file (Nov 30): the criterion, written before its host runs

Tech lead's ruling on the review fixes: a single lost reply must not cost an application 30 s and an error. **In POSIX terms:** a `write()` waiting for cache room, with nothing else to free, whose flush of file B gets no reply once, sent it never again and returned -1 `EIO` after 30 s; it now sends it once more at once and returns its count. A fault that lasts still ends -1 `EIO` after 30 s, with two sends of B per waiting `write()`. Product `974074c8d` on devel `d6f4aee8e`. New unit cases (macOS, before this was written): they fail on the product of `7e9d70193`; mutants 53 of 53 (`K171: drain:`, `K171: claim`, `K171: failed report`, `K201: kick`, `K171: missed ask`), 8 of 8 (`reclaim_mutants.py`), 13 of 13 (K208). `unknown_drain.py` has a new case `once`: as `stuck`, but of the `REPORT`s of B a waiting `write()` sends only the first is lost; every other one stays lost.

| Run (`xorinox`) | PASS means |
|---|---|
| Sliced unit list at 8 jobs, 3 times, and devel once | every command passes or fails the same way on devel; `test_client_memory.py` under 4.0 s |
| TSan and ASan/UBSan harness lists of this section | no report devel does not show |
| Section 42's mounted series, `test_k171_idle_kick.py`, `test_k207_otrunc_writer.py` | 21 of 21 |
| `lost_take.py`, `lost_report.py`, 3 runs each | head PASS, devel FAIL |
| `unknown_drain.py`, 3 runs of the head | `room`, `stuck`, `freed`, `lifted` as before with at most 32 lost `REPORT`s of B from waiting `write()`s in `room` and 2 in each other case; `once`: 1 MiB within 5 s |
| `once` on `7e9d70193`, as the control | FAIL: -1 `EIO` after about 30 s |
| `test_k176_full_store.py` alone, head and devel in turn, 4 runs each | every run passes. Times are recorded against its 100 s row; a head slower than devel in all 4 pairs counts as a difference |

### Results of the second drain, `aedf50cf9`

`xorinox`: Rocky 10, gcc 14.3.1, Python 3.12, 16 CPUs; three members and the mounts on one host, TCP on loopback, buffered I/O. Head `aedf50cf9` (product `974074c8d`), devel `d6f4aee8e`.

| Run | Result |
|---|---|
| Sliced unit list at 8 jobs | PASS: 190 of 194 in 3 runs and devel's one, the same four; `test_client_memory.py` 2.8 to 2.9 s |
| TSan 17 harnesses and `test_client_memory.py`; ASan/UBSan 19 | PASS: no report devel does not show (the same three need `-Wno-tsan`, the one report is the notifications harness's own) |
| Mounted: the 21 tests | PASS: 21 of 21 in two parts, 5 to 67 s, no `NOTRUN` |
| `lost_take.py`, `lost_report.py` | PASS: head 3 of 3 each, devel FAIL 3 of 3 each |

`unknown_drain.py`; "waiting" counts the lost `REPORT`s of B sent by a waiting `write()`:

| Case | Head, 3 runs | Control `7e9d70193` |
|---|---|---|
| `room`, 16 `write()`s | PASS: 16 of 16, slowest 0.08 to 0.14 s; waiting 15, 16, 17 (lost in all 29 to 32) | not run (earlier head `123bcee77`: 14 to 16) |
| `stuck` | PASS: -1 `EIO` after 30.002 s; waiting 2 | |
| `freed` | PASS: 1 MiB after 5.12 to 5.17 s; waiting 2 | |
| `lifted` (limit, recorded) | -1 `EIO` after 30.002 s; waiting 2 | |
| `once`: one lost reply, nothing else going on | PASS: 1 MiB after 0.15 to 0.22 s (4 runs); waiting 1 | FAIL: -1 `EIO` after 30.002 s; waiting 1 |

`test_k176_full_store.py`, one run at a time, seconds; every run passed:

| Series | Head | Devel | Pre-fix head `8cffe3af6` |
|---|---|---|---|
| The criterion's 4 pairs, order alternating | 80, 83, 86, 87 | 76, 79, 81, 78 | |
| Added after it: 4 rounds of three, order rotating | 85, 83, 79, 83 | 104, 67, 82, 87 | 87, 81, 82, 86 |

- **By the criterion's rule the first series is a difference:** the head was slower in all 4 pairs, by 4 to 9 s.
- **The second series does not repeat it:** the head was slower than devel in 1 of 4 rounds, and devel took 104 s once, over the 100 s row. Over the 8 solo runs of each: head 79 to 87 s (mean 83), devel 67 to 104 s (mean 82). The pre-fix head, 81 to 87 s, sits with the head. So no cost of the two fixes, or of pieces B and A, is shown here; a cost of a few seconds is not excluded.
- The time follows the writer phase (45 to 79 s) and the refused `PUT`s logged (382 to 1,137). Why those vary was not examined. No gate-host timing was taken; the row's own figures are 59 to 78 s on `fstor007` (Nov 28).

Binaries (`sha256`, first 16 digits): head `efs-fuse` `8b5dfdafb04e884e`, `efsd` `20288a5dcf167a99`, `tests/faults/efsd` `97b7bb43d3b60232`, `tests/faults/fullwait-client` `407830f9982d7741`; devel `4669eac0ca87ee7b`, `be4460da2a834c8e`, `a5516694682c9513`, `cded46f6a198ff09`; pre-fix `efs-fuse` `a695b0a59dee3c3c`; fault clients of `unknown_drain.py`: head `a82cfdd2144c8e30`, control `6c474632c8344281`. Logs and host scripts: `logs-aedf50cf9.tar.gz` in `/Users/mike/efs-artifacts/k171c5r-20261130/` (`sha256` `c0c244f9919c0215a36e231a7fd31aa8fd0b8f388b4f328c37156ad2f1a93158`). Reproduce with this section's commands under *Reproduce*, the two under *Piece B, mounted* (`unknown_drain.py` now runs `once` too), and `python3 tests/test_k176_full_store.py` in each tree in turn.

**Not run:** `make test-all`, gcc 11, RDMA, a cluster across hosts, any ORCD host, TSan on a mounted client, `stream_cpu.py`.

### With devel `e0d74a62a` (wave 175) merged: the criterion, written before its host runs

Head `8e2b57d45`. From devel: server changes for K205 and K211 (pin format 3), two shared headers (`meta_apply.h`, `settings.h`), nothing under `src/client/`. `xorinox`. PASS means: the sliced unit list at 8 jobs passes or fails as on devel `e0d74a62a`; the 21 mounted tests above and devel's new `test_k205_prepare_stopped.py` and `test_k211_append_beside.py` pass, 23 of 23. The sanitizer, lost-write and `unknown_drain.py` runs are not repeated: nothing under `src/client/` changed.

**Results: PASS.** The built tree was `4de00790f` (`8e2b57d45` and this criterion's two page commits). Sliced list 190 of 194 on the head and on devel `e0d74a62a`, the same four; `test_client_memory.py` 2.9 s on both. Mounted: 23 of 23 in three parts, 5 to 77 s, no `NOTRUN` (`test_k176_full_store.py` 77 s). A first start of part 1 ran no test (a syntax error in the host script). On the Mac, on `8e2b57d45`: docs check, code graph tests, recipe (1,691 of 1,750 s), six changed or touched harnesses PASS.

Binaries (`sha256`, first 16 digits): head `efs-fuse` `84bfdb536a13eb41`, `efsd` `561f59b9b088077d`, `tests/faults/efsd` `9275bebbb461bb13`, `tests/faults/fullwait-client` `7fa84f9dd868d091`; devel `a498743770967cc9`, `72d4de4c33884537`, `347aad07e3144f35`, `300e58384acdda6c`. Logs: `logs-8e2b57d45.tar.gz` in `/Users/mike/efs-artifacts/k171c5r-20261130/` (`sha256` `6d440018d9c58ca148ccb08d5fdd7f107ea678d4d66ed756e9b644e154440f25`). **Not run:** `make test-all`, gcc 11, RDMA, a cluster across hosts.

## 45. Piece C step 1: the waits only the call's 30 s ended (Nov 30)

Purpose: K171/K172, D64. Piece C removes the 30 s cap of `write()`, `close()` and the flush of `fsync()`. Step 1 changes, **with the cap still on**, the waits that only the cap ends today or that go wrong without it. Step 2 is the interrupt (`SIGKILL`), step 3 removes the cap. The plan and rulings are a session note; what is built is here.

### What an application sees now

| Change | Commit | POSIX effect with the 30 s still on |
|---|---|---|
| 6, `fsync()` proof | `f047594e7` | A plain `fsync()` whose proof calls keep succeeding after the COMMITs is no longer cut with `-1 EIO` at 60 s in all: the proof ends 30 s after its last successful answer. Each COMMIT keeps its 60 s attempt, so no member is marked for repair earlier than before. `O_SYNC` `write()` and the full-table sweep are unchanged |
| 1, 3, admission drains and `PUT` hard failures | `1ad068e81` | None expected: both ends are the caller's own 30 s of no progress, never before its deadline today |
| 2, over-quota resend | `daf5ece7c` | A `PUT` that members keep refusing as over quota while they report reclaimed room ends 30 s after its own last fragment acknowledgement (or its start): `ENOSPC`, as today. None expected with the cap on devel, whose `PUT`s all have a deadline no later than start + 30 s; the background pressure drain keeps its 30 s total (below). For step 3: this ends one of its `PUT`s, not the drain around it (review finding 1) |
| 4, unit gate | `39cb32430` | A waiting `write()` is held only by the `fsync()` gates raised by its first wait; a stream of later `fsync()`s no longer holds it until its deadline |
| 5, append publication | `820569f4f` | None with the cap: failed publications of the file no longer restart a waiting `O_APPEND` `write()`'s 30 s |
| 7, read of an old chunk | `442d873c0` | None with the cap: a writer with no deadline runs each such read as one step ending 30 s from its start, instead of `read.c`'s `ENOMEM` at 30 s or an untimed wait |
| 8, `STALE` replay threads | `a8a660e48`, `9c090f049` | They work in the caller's wait scope, and claim no further chunk after 30 s without a replay done (until `9c090f049`: without progress of the operation) |
| Review finding 1 | `9c090f049`, `31662a9a6` | None with the cap. In a wait scope with no deadline the replay threads claim nothing after a failed replay; by reading, every scoped caller that reaches them has a deadline today |
| Inner totals | `861550b1b`, `203f0c4c0` | None with the cap: a write-back job whose submitter has a scope and no deadline gets none (every submitter has one today). The pressure drain's 30 s total was removed and, by ruling, restored (`fuse_pressure_flush` is devel's); step 3 removes it |

Change 2 followed once the K176 session agreed in writing (below).

### Limits

- Change 2: no mounted case reaches the new end (a store that others refill as fast as it is freed); the mounted full-store tests end on the members' verdict or the call. It bounds one `PUT`: a call whose later `PUT`s keep being acknowledged goes on. The test is at every pass of both resend loops, also passes the full member leaves unanswered (K176's condition). The `PUT` harness builds with plain `cc`, so the sanitizer lists do not run it.
- Devel's `ll_run.c` (merged with `93154ed25`) puts its own 30 s deadline around `write()` and `write_buf()`, for the privilege removal before the write: step 3 has to remove it too. `test_k171_halted_leader_abandon.py` requires a quorum-less `O_APPEND` `write()` to end within 35 s, so step 3 must keep the abandon and holder query inside the write's wait.
- By reading, not measured: with all members hung (probes answered, requests never finished) after a good flush, `fsync()` returns `-1 EIO` after about 90 s. The ruling for step 3 asked for 60 s in that shape; ruled after the review: 90 s is accepted if the mounted case measures it (three bounded waits with nothing progressing, no unbounded call). One hung member: 0 after about 60 s plus the marks.
- No new mounted case. The figures of the design note's "never answers" table are unmeasured; step 3 needs them first.
- Change 5: progress made while waiting for the append lock between two publications is not counted, only a publication's hand-off and what is seen while following one.
- Change 7: one site (`dcache_fetch_merge_base`) has a behavioural case; the other reads are checked by source (every call stands in `BASE_STEP`). Its step ends without progress, so repeated replay reads renew nothing.
- Change 6, read by the review and accepted (D64): a single proof step that takes 30 to 60 s (one degraded-mark RPC, or close-for-absence with the object-live check) now gives `fsync()` `-1 EIO` where the old 60 s total gave 0; the stripe stays owed and no data is lost. `fsync()` can also last past 60 s while stripes keep settling.
- Change 6's code was written before its cases; they were then shown to fail on the devel code.
- On macOS, `test_k170_open_flush.py` under TSan reports 6 races on the unit tracker, on devel too: the harness declares `g_unit_mu` without an initializer. Linux passes.

### Cases

Each behaviour change has a case that failed on the code before it: `test_k171_commit_wait.py`, `test_data_commit.c` (`progress`), `test_k171_buffer_admission.py`, `test_pressure_admission.py`, `test_put_retry_budget.py`, `test_k171_unit_gate.py`, `test_k171_append_handoff.py`, `test_replay_fan_budget.py`, `test_pressure_cohort.py`, `test_write_queue.py`. Source mutants by hand, all killed: change 6, 7; change 4, 5; change 5, 2; change 7, 7; change 8, 3; changes 1 and 3, all but one that is equivalent (`any_scope`). The inner totals have no mutant run. Change 2: `test_put_retry_budget.py`, which failed on the code before it, with cases that a `PUT` succeeding under a 30 s call still succeeds (with that deadline and with none) and that one past 30 s from its start but not from its last acknowledgement succeeds; 6 of 6 source mutants killed (no end at either loop, the operation's wait, a total from the start, at once, only on passes that heard a refusal; and the old code).

### Runs (`xorinox`, Rocky 10.2, gcc 14.3.1, Python 3.12.15, 16 CPUs, loopback TCP, buffered)

Tree: `git archive` of `517085596` with four test files as of `a4c11e188`; `src/` and `include/` equal those of the branch head `f6d91d034`, which also holds later devel test and `Makefile` changes (run below on the merged head). `efsd` `20ffc5f0085f3bd6`, `efs-fuse` `a3e8b9641ded6158`, `tests/faults/efsd` `ff69ba5581ea0863` (`sha256`, first 16 digits).

| What | Command | Result |
|---|---|---|
| Build | `make -j16` | exit 0 |
| Units | the commands of `make -n test`, 8 at a time | 975 of 977 exit 0; `test_put_phase.py` and `test_wb_interface` failed on stubs this change had outdated, fixed in `6bed428a3`, rerun exit 0 |
| Selected `test-long` | 48 commands: K38, K106, K114, K122, K129, K130, K137, K149, K152, K171, K176, K184, K188, K191, K201, K211, K35, append sequence, quota reclaim, retry budget; 3 or 4 at a time | 48 of 48 exit 0 |
| Slow member, mounted | `EFS_B6_MODES=slow python3 tests/test_b6_unavailable.py` | PASS in 214 s: `fsync()` ok with 3 chunks marked, 22 acknowledged files exact, also after a restart |
| TSan | `EFS_SAN_ONLY=... bash tests/sanitizer_check.sh tsan` | PASS, 14 entries (`append_cohort` is not in this list) |
| ASan/UBSan | the same with `asan` | PASS, 15 entries |

`EFS_SAN_ONLY` was `k171_append_handoff k171_unit_gate replay_fan_budget k171_commit_wait k171_buffer_admission k171_progress k171_append_identity k170_replay_refusal k170_open_flush k170_drain_scratch wb_interface data_commit k122_flush_direct k122_report_loop append_cohort`. The unit and selected lists were run in slices under 300 s. Logs and lists: `/Users/mike/efs-artifacts/k171-piece-c-step1-20261130/` (`SHA256SUMS` `e4322097983dd77a`). The tree on `xorinox` was deleted.

### Merged head `eb819ee2e` (same host)

`git archive` of the head (devel `a102e2b78` merged; `src/`, `include/`, `tests/`, `Makefile` equal `f6d91d034`), `make -j16`; baseline devel `a102e2b78` built the same way. `efsd` `4104300dbb404e8e`, `efs-fuse` `fdd45095f7fc2aab`; baseline `35f1ddff344bc318`, `ddaf20bd615f0bde`.

| What | Command | Result |
|---|---|---|
| Write, close, unmount, member-down tests not in the runs above | 28 `test-long` commands, 6 at a time: K207, K177, K157, K34, K42, K54 (2), K168, K185, K187, K195, K128, K121 late truncate (4), K142, K136 utimens, B6 `down` and `refuse`, three stop/shutdown tests, `test_stop_progress`, `test_read_own_bytes`, `test_d4_progress`, client processes and memory | 26 pass. `test_k54_member_down_fence.py` (assert: returned member did not seal the epoch) and `test_stop_progress.py` (cut at 120 s) fail; **devel fails the same two under the same load**; alone both pass, head twice (27 s, 55 s) and devel once |
| Long mounted | `test_k109_stalled_member_unmount.py`, `test_mount_silent_member.py`, `EFS_B6_MODES=full test_b6_unavailable.py`, together | pass: 128 s, 157 s, 123 s |
| `write()` waiting for cache room held by a file whose `REPORT` is never answered | `scripts/evidence/k171/report_lost_patch.py` on a copy, then `unknown_drain.py` | `room` 16 of 16 full; `stuck` -1 `EIO` at 30.001 s; `freed` 1 MiB after 5.171 s; `once` after 0.218 s; `lifted` (recorded) -1 `EIO` at 30.002 s |
| Devel's later tests and the changed harnesses | 11 commands, and `test_node_waiter_cut.py` with 8 of its cases | pass (run without a case argument, `test_node_waiter_cut.py` exits 1) |

The two stale mounts left by the cut `test_stop_progress.py` runs were unmounted and the tree deleted. Logs: `merged-head/` beside the logs above (`SHA256SUMS` `7a23d5173ec9f727`).

### Change 2 (`daf5ece7c`, same host)

`git archive` of `daf5ece7c`, `make -j16`; `efsd` `e176211d9afa0ecb`, `efs-fuse` `8263c32d3be06992`, `tests/faults/efsd` `6615afed1081ddef`.

| What | Command | Result |
|---|---|---|
| Units | the commands of `make -n test`, 8 at a time | 985 of 985 exit 0, 142 s |
| Mounted, full store | `test_put_quota_reclaim.py`, `test_k176_full_store.py`, `EFS_B_PHASES=full test_b_geometry.py`, `EFS_B6_MODES=full test_b6_unavailable.py`, 2 at a time | pass: 13 s, 84 s, 46 s, 94 s |
| The `PUT` harnesses (`test_put_retry_budget.py` is a `test-long` command, not in `make test`), on `3f83e79cd`, alone, 3 times each | `time python3 tests/<name>.py` | pass: `test_put_retry_budget.py` 3.55 to 3.57 s (row 5 s; the file and `write.c` of `8aa1305bf` 3.55 s), `test_put_phase.py` 1.65 to 1.68 s (row 30 s); logs `change2-timing/` (`SHA256SUMS` `ccba7e1b6c99a029`) |
| ASan/UBSan | a copy of `test_put_retry_budget.py` with `-fsanitize=address,undefined -fno-sanitize-recover=all` and a 60 s run limit | PASS |

The other `test-long` commands above ran before this change, not after. The tree was deleted. Logs: `change2/` beside the logs above (`SHA256SUMS` `c0aa7fb4af8fcf22`).


### Review of `aaed9705e`, finding 1: the end of the background drain (Nov 30)

**What an application saw (by reading).** On devel the background pressure thread stops a file's drain 30 s after it started. On `aaed9705e` the drain had no end of its own while it holds the file's append stripe, so on a store that is freed and refilled it could hold it for about (chunks / 16) x 30 s or longer: `write()` on that file `-1 EAGAIN`, `fsync()` and `close()` `-1 EIO` at their own 30 s. Change 2 ends each single `PUT`, not the loop of replays around it.

**The drain reaches that loop** (lines of `31662a9a6`): `append.c:229` → `efs_client_report_pressure_ino` (`write.c:3865`, `:3869`) → `report_dirty_ino_complete` (`:3770`) → `report_dirty_ino_run` (`:3506`) → `report_replay_snapshot` (`:2848`) → `stale_repull_replay` (`:2455`) → `replay_fan_run`. The fan asked the operation's record, which every `PUT` acknowledgement and the reclaimed-room stamp of K176 renew, and went on claiming chunks after an error.

**Now** (`replay_fan_thread`): the fan's own wait is renewed only by a replay that returned success, one of a set fixed when it began; nothing on the operation's record renews it. In a wait scope with no deadline, a replay that ends in anything but `BUSY`, a scratch budget cut or `STALE` (so: over quota, `EIO`, `ENOMEM`, network, quorum, fence) ends the claims. A caller with a deadline claims after a failure as before, and so does one outside any wait scope (an asynchronous `REPORT`). No new constant.

**Where each loop of a background drain without a total ends** (step 3; today its 30 s ends it first):

| Loop | End |
|---|---|
| `fuse_pressure_main` (`append.c:289`) | at most 16 drains a wakeup, none after a failed one |
| Dirty flush (`dcache_flush_ino_pass`, `write.c:9137`) | one cohort of at most 32 chunks in one pool batch, taken no further after a chunk it cannot take; each job is one `PUT` with its own end, and a queued job waits for the jobs ahead of it |
| `REPORT` attempts (`write.c:3424`) | 30 s after the last records of a fixed snapshot that were found applied; a failed replay leaves the loop |
| Recovery rounds (`write.c:3786`) | at most 16, only after a `PARTIAL` receipt, sharing that wait |
| Replay fan | as above; after the last claim, the replays in flight end on their own |
| One replay (`dcache_replay_stale_ex_budgeted`) | no retry loop: at most two reads of old objects (each 30 s from its start), then one `PUT` (30 s after its last acknowledgement), submitted once more at most as a full image |

So such a drain ends after a finite number of steps, not after 30 s. A stopped drain loses nothing: the `REPORT` merges its snapshot back and the bodies stay held.

**Cases** (`test_replay_fan_budget.py`): over quota, `EIO` and `ENOMEM` stop the claims, alone and with 16 threads; `BUSY`, a budget cut and `STALE` do not; a replay that stamps the operation's record and fails `BUSY` after 30 s is the last claimed; replays that succeed after 30 s each keep it claiming; a caller with a deadline claims on, as does one outside a wait scope. On `aaed9705e` (its fan is byte-identical on `7a1523885`) the first of these, the threaded one, the stamp one and the succeeding one fail; the others are behaviour it already had. 11 of 11 source mutants killed. `test_k170_replay_refusal.py` takes the moved helper.

**Runs.** Tree: merged head `92ed6be67` (`31662a9a6` with devel `fd1841340`, which adds documents and scripts only since the last merge with source). `xorinox`, as above; `efsd` `4b565df963a6af56`, `efs-fuse` `af28a8d3d6b68d25`. An earlier pass on `5f2a7e928`, before the stop was limited to wait scopes, gave the same results.

| What | Command | Result |
|---|---|---|
| Build | `make -j16` | exit 0, no warning in `write.c` |
| Units | the commands of `make -n test`, 8 at a time | 985 of 985 exit 0, 141 s |
| TSan, ASan/UBSan | `EFS_SAN_ONLY="replay_fan_budget k170_replay_refusal" bash tests/sanitizer_check.sh tsan` and `asan` | PASS |
| Mounted and long | `test_put_retry_budget.py`, `test_put_quota_reclaim.py`, `test_k176_full_store.py`, `test_k38_shared_chunk_pressure.py`, `test_k152_double_stale.py`, `test_k149_rename_stale_victim.py`, `test_k184_create_stale.py`, `test_client_memory.py`, `EFS_B_PHASES=full test_b_geometry.py`, one at a time | 9 of 9 PASS |
| Tests that read `write.c` (Mac) | 63 files | 60 pass; `test_meta_flush_batch.py`, `test_node_waiter_cut.py` and `test_u1_flush_direct_mounted.py` need Linux or arguments |
| `make docs-check` (Mac) | | exit 0 on the head that holds this section |

No mounted case reaches the new end: it needs a store refilled as fast as it is freed. Logs: `finding1/` beside the logs above, the final runs in its `final/` (`SHA256SUMS` `e3d0d3b35f3a08bf`). The tree on `xorinox` was deleted.

### The drain's total restored (`203f0c4c0`)

Ruling after `c40c44132`: with the cap on, a background drain must not hold a file's append stripe longer than devel does. `203f0c4c0` gives `fuse_pressure_flush` devel's lines again; the replay fan's commits stay for step 3. `test_pressure_cohort.py` (a drain with no deadline, or a later one, ends 30 s from its start) and `test_write_budget.py` failed on `c40c44132`'s source and pass.

Why finding 1's stop is not reached with the cap on (read on this head): wait scopes are entered at `efs_fuse/append.c:202`, `:244` and `:1141` (1 s) and at `efs_fuse/write.c:559` and `:880`, each ending at a deadline it has just set; `efs_fuse/write.c:910` may have none but holds only `efs_client_data_commit` (`data_commit.c` sends no `REPORT`); `put_ticket_owner.c:498` (follow-only) may have none but holds one ticket admission RPC. Write-back and pool jobs join their submitter's scope, and every submitter that has one is one of these. So no thread runs the replay threads in a scope without a deadline, or in the follow-only scope.

Tree: merged head `a2c036323` (devel `c87f9eeff`, wave 182, no client file changed). `xorinox`, as above; `efsd` `4f5f21601eaab58c`, `efs-fuse` `b1fb0b2a9c969fb2`.

| What | Command | Result |
|---|---|---|
| Build | `make -j16` | exit 0, no warning in `write.c` or `append.c` |
| Units | the commands of `make -n test`, 8 at a time | 985 of 985 exit 0, 141 s |
| Mounted and long | the nine of the table above, one at a time | 9 of 9 PASS |
| TSan, ASan/UBSan | the two replay fan entries | PASS |
| Tests that read the append sources (Mac) | 8 files | 8 pass |
| `make docs-check` (Mac) | | exit 0 on the head that holds this section |

Logs: `finding1/drain-total/` (`SHA256SUMS` `97212d02bafc8c6f`). The tree on `xorinox` was deleted.

### Owed by the later steps (from the review)

- Step 3: with deadline 0 these waits have no end, and each needs one in the step that removes the cap: `wb_wait_idle_budget` (`writeback.c:237`, untimed condition wait; the job's deadline is 0 in a scope), `wb_lock_budget` (`open.c:618`), `get_wait_budget` (`read.c:1632`, K176's file: ask first).
- Step 3: remove the 30 s total of `fuse_pressure_flush` (devel's lines, restored in `203f0c4c0`, with the asserts in `test_pressure_cohort.py` and `test_write_budget.py`). A drain that keeps finishing replays then holds the file's append stripe past 30 s; what a `write()`, `fsync()` or `close()` waiting for that stripe returns must be settled with the call's own end. A controlled unmount waits at most 60 s.
- Step 3, to solve (it contradicts D64, wait while data is being acknowledged): a replay counts only when it is done, so if each replay in flight takes over 30 s while its fragments are still acknowledged, the fan claims no more (`BUSY`).
- Step 2: with no end, a cancel makes `commit_group_wait` (`data_commit.c:383`) return before every `COMMIT` has ended; the proof could then mark degraded a fragment whose `COMMIT` is still running. Handle it there.

**Not run:** `make test-all` and the other `test-long` commands, gcc 11, RDMA, a cluster across hosts, any ORCD host, TSan on a mounted client.

## 46. Piece C step 2: a pending SIGKILL ends the waits of `write()` and `fsync()` (Nov 30)

Purpose: K171/K172, D64, step 2 of piece C: the interrupt, **with the 30 s cap still on**. Ruling: an interrupt acts only on a pending `SIGKILL`; an ordinary signal must not turn a write into an error. Branch `claude/k171-step2`.

**Verdict** (`xorinox` only): head C's build, units, TSan, ASan/UBSan, source mutants and 82 mounted `test-long` commands PASS; head D (C and the lookup line) build, units, 7 mounted commands and its mounted kill and control runs PASS, its sanitizers and mutants of other files not repeated; head E (D and the write-back fix the review asked for) build, units, the new case under TSan and ASan/UBSan, its mutants, the mounted two-writer case (fails before 3 of 3, passes 3 of 3) and the mounted kill and control runs PASS; head F (E with devel `eadae2e3b` merged) build, units, the two-writer case and a `down` kill run PASS; `make test-all` and the release gate NOTRUN.

### What the kernel tells the mount (probe)

`python3 scripts/evidence/k171/interrupt_probe.py <empty directory>`, which builds `scripts/evidence/k171/interrupt_probe.c` (a one-file filesystem that holds `write()` and logs interrupts). `xorinox`, Linux 6.12.0-211.67.1.el10_2, libfuse 3.16.2. Log `interrupt-probe-xorinox.log` in the evidence directory below.

| Signal to a process blocked in `write()` | Interrupt for the request | `SigPnd` of the writing thread then |
|---|---|---|
| `SIGKILL` | at once | has `SIGKILL` |
| `SIGTERM`, default action | at once | has `SIGKILL` (the kernel sets it for a fatal signal; `ShdPnd` has `SIGTERM`) |
| handled signal to the writing thread | at once | that signal only |
| the same, then `SIGKILL` 2 s later | only the first one | as above |
| handled signal to the process (another thread takes it), then `SIGKILL` | only at the `SIGKILL` | has `SIGKILL` |
| `SIGKILL` while the server's only thread holds the request | none | |

The writing thread stays in uninterruptible sleep until the reply. The `flush` at exit is interrupted too, but its thread then shows `SIGKILL` in `ShdPnd` only.

### What an application sees now

| Situation | Before | Now |
|---|---|---|
| A thread with a pending `SIGKILL` (which signals give one: below) blocked in `write()` (with its `O_SYNC` proof) or `fsync()` | the call runs to its own end, up to its 30 s caps | the operation's waits end at the next look: no further request, retry round or `PUT` pool job starts, and the call answers `EINTR` to a thread that is exiting (no program receives it) |
| `SIGKILL` where the kernel sends one `write()` as more than one request (measured: a 1 MiB `O_APPEND` `write()` from a buffer that begins inside a page, sent as 1,048,528 and 48 bytes) | the second request, waiting in the mount when the `SIGKILL` came, went on, returned its count about 18 s later, and the exit's `close()` published it: the file got all 1,048,576 bytes | the waiting request ends as `EINTR` and none of it is written: the file ends after the first request, with 1,048,528 of the 1,048,576 bytes (size measured; the middle of the file was not read back). The dead process was given no byte count |
| Any other signal | the call goes on | unchanged: nothing is cancelled and the call returns as before |
| Process B's `fsync()` or `close()` of a file whose other writer, A, is killed in a `write()` that went through the write-back pool, with uploads of that write not yet started | B could get `-1 EIO` for A's kill (`fsync()` in 3 of 3 mounted rounds on step 2 without the fix; devel by reading, after a `write()` that ran out of its 30 s) | B's call returns 0 ([below](#another-processs-fsync-after-a-kill-added-after-the-review-nov-30)) |
| A handled signal, then `SIGKILL` | the call runs to its own end | the kill is read at the operation's next look (below); how long that takes depends on what wakes the call |

**Which kills this covers.** The mount reads one bit: `SIGKILL` (bit 9 of `SigPnd`) in `/proc/<tid>/status`, the blocked thread's own pending set (`status_sigkill_pending`, `sigkill_pending`, `efs_fuse/write.c`). It is there after `SIGKILL` itself, and after a fatal signal the kernel turns into `SIGKILL` for each thread (probed: `SIGTERM` with its default action). A signal whose default action dumps core (`SIGQUIT`, `SIGABRT`), and any fatal signal other than `SIGKILL` to a traced process, is not turned into `SIGKILL` (the review's reading of the kernel, not probed): such a call runs to its cap, as on devel.

How much sooner the process goes depends on where the call waits (figures below), with or without a handled signal before the kill. Against devel's 28 s: `fsync()` ended 0.36 to 0.71 s after the kill with two members down and about 4 to 14 s with all three silent; an `O_SYNC` `write()` behind fragment `PUT`s answered after 20 s ended 18.02 to 18.78 s after it (one earlier devel run, with an older script and an older devel, ended at 18.85 s); `fsync()` behind the same slow `PUT`s ended at 18.1 s in 3 of 9 runs and at 28.0 s in 6; a `write()` against unreachable metadata gained nothing, because it sits before the interrupt is registered (limits).

What is left behind: no new kind of state (by reading). The one difference from devel the runs showed after a kill is the shorter append in the table above (accepted, lead: a `write()` ended by a fatal signal may be partial, and this call never returned to a program). The bytes of a killed call are as after a call that ran out of time: not acknowledged, possibly published later by the mount, whole or in part. A cancelled proof marks no fragment degraded and closes nothing, so the stripes stay owed. An `O_APPEND` reservation that cannot be abandoned within the cancelled call goes to the background worker.

### How

`efs_fuse/write.c`: `efs_fuse_write`, `efs_fuse_write_buf` and `efs_fuse_fsync_ino` register a libfuse interrupt callback inside their wait scope. It reads `/proc/<tid>/status` and cancels the operation's record only if `SigPnd` holds `SIGKILL`; an unreadable file leaves the call alone. It is unregistered before the scope is left (libfuse then waits out a running callback). `fsync()` now has one scope around its flush and its proof, ending at the thread's own deadline (the one the proof's scope already took), so one cancel ends both; the flush and the proof keep their inner scopes. A new record starts uncancelled.

**A `SIGKILL` after a handled signal** (ruling, Nov 30). The kernel interrupts a request once, so no second callback announces the kill. The callback therefore leaves the read on the operation's record (`efs_wait_cancel_ask`) and looks once itself; while the record is not cancelled, every `efs_progress_cancelled` (each look at a wait, and each loop's own check, on whichever thread) opens `/proc/<tid>/status` again and cancels on a pending `SIGKILL` (the probe: the second read shows `SigPnd` `0x300`, both signals). No timer, no sleep and no extra wake: a sleeping wait reads at its next wake, at latest at the expiry it went to sleep with, `B` after what it had then seen (the cap ends it first today). A request never interrupted reads nothing and costs one atomic load per check. The read runs with whatever mutex the looking thread holds, never under `progress.c`'s own lock.

`progress.c`: a cancelled operation's look answers "over". Every wait site of `inode_rpc.c` is a loop head before a send, or a log, so no exchange in flight is cut and no reply that arrived is dropped; `efs_client_rpc_too_late` is unchanged. Loops that do not look there check `efs_wait_cancelled()` themselves: the retry pause of the `REPORT` and `PUT` loops (`report_retry_pause`), the `PUT` pool (inline, enqueue, and a queued job when a worker takes it), the replay fan, the write-back enqueue, the `O_APPEND` reservation loop, the ticket owner's retry.

The step 1 item about `commit_group_wait` (`data_commit.c`): with a cancel it returns before every `COMMIT` has ended. `stripe_prove` then joins the threads it started (each `COMMIT` runs to its own end), frees its state and returns `BUSY` before any result is folded, so nothing is marked degraded or closed on a `COMMIT` that is still running.

**The report-receipt lookup** (added after the hand-over, lead's ruling, Nov 30; commit `19e73ff17`): `efs_client_rpc_report_resolve` (`inode_rpc.c`) computed its end once, so it asked, re-sent and paused until then, up to 30 s after a kill. With the operation cancelled it now takes the path it takes past its end: a query still unanswered is looked at without waiting (an answer that has arrived counts), nothing new is asked or re-sent, and the outcome stays unknown. So **a lookup entered after the kill asks no member**, where before it could still find the `REPORT` applied. The records stay marked dirty, as after any lookup that ends unknown, and are published again by the exit's `close()` or the mount (by reading). Its log line reads `outcome unknown after the bound` for a kill too; `ms=` shows the time.

Not changed: `read.c`, `ll_run.c`, `namespace.c`, every server file, and `inode_rpc.c` apart from that line. No new constant.

### Another process's `fsync()` after a kill (added after the review, Nov 30)

In POSIX terms: A and B hold one file open. A is killed in `write()`. B, which was not signalled, calls `fsync()`: it returned `-1 EIO`, where POSIX allows `EIO` only for an I/O error of the file's data, and none had happened. B's own bytes were intact (read back on another mount).

Cause: a `write()` the cache refuses goes to the write-back pool. Its worker joins A's record, the upload threads end A's jobs not yet started as `BUSY` after the cancel, and the worker recorded that as the sticky write-back error of the inode (`g_wb.err`), which the next `fsync()` or `close()` of the inode takes. A's exit `close()` usually takes it, but B's `fsync()` already waiting for the job is woken first. The finding is the review's; devel records the same error after a `write()` that ran out of its 30 s (K122's owed "sticky `g_wb.err` still reaches unrelated syncs"), and the cancel made it reachable with `kill -9`.

Fix (`efs_wb_thread`, commit `d7860695a`): a job that ends `BUSY` with its own record cancelled (asked with `efs_progress_cancelled(job.rec)`, so an unread pending `SIGKILL` counts) answers its call and sets no sticky error; the mount logs `writeback: cancelled ino=... its call was killed, no sticky error`. `BUSY` without a cancel, and any other result of a cancelled job, stay sticky.

What happens to A's bytes: an upload the pool ended before it started never reached the cache, so **those bytes are not written** (they go with the job's buffer; A's call never returned to a program). An upload that had started runs to its end; if it fails its chunk is dirty again and the next flush sends it and reports its own failure. If a job has both, and the lower chunk is the cut one, the job answers `BUSY` and the failure is reported by that later flush, not at once. A cache refusal inside a job is recorded per inode as before (D27). By reading, a kill cannot itself cause that record: on a write-back job's way only the upload threads' job check asks the job's record (the other such reader, the replay fan, is on the report path, which a job does not take, and ends as `BUSY`, which records nothing); every other check reads the calling thread's own record, and a thread that has joined a job has none. **One consequence, by reading and not measured:** where no other call was waiting, the killed process's own exit `close()` took this error and ended at once; now it goes on to flush and report the inode, up to its own 30 s when members are slow. That is within the accepted limit of the exit's `close()` (limits), and the mounted rounds do not show it, because B took the error there.

**The related gap** (a one-chunk batch on a write-back worker's thread does not see the cancel, because `efs_wait_cancelled()` reads only the calling thread's own record): it does not matter for this fix. The worker asks the job's record, and an upload run inline cannot end `BUSY` because of the cancel; it ends with its real result. The cost is that such a job is still started and runs after a kill (limits).

### Limits: what a kill does not cut

| Wait | How long it can still run |
|---|---|
| The privilege removal before a non-root `write()` (`ll_write_run` calls it before `efs_fuse_write`, outside the scope and the callback): its `GETATTR` | its 30 s. This is what holds `write()` when metadata cannot be reached. Step 3 moves the scope around it and must move the callback with it |
| The exit's `close()` (accepted as designed, lead, Nov 30) | up to its own 30 s; it is not registered, and `SigPnd` does not show the kill there (`ShdPnd` does). Probe: with the exit's flush held 3 s, a killed process was reaped 3 s after its `write()` was answered (8.54 s, `write()` at 5.50 s) |
| The report-receipt lookup: the pass it is in when the kill arrives (from `19e73ff17`) | each query not yet sent or just sent keeps its turn of up to 2 s per member, and a re-send in flight runs to its own end (by reading) |
| A `PUT` job a worker has started | to its own deadline |
| A write-back job still queued, or of one chunk: it is started after the cancel (the worker's threads do not see it). Only the uploads of a larger job that no upload thread has taken end at once. Ending the others no longer needs the sticky error: step 3 | to its own deadline |
| A request already sent, `COMMIT`s already running, the identity wait, the untimed ticket batch wait, short sleeps | their own ends |
| Reads for a read-modify-write (`read.c`, K176) | their own ends |

- After a handled signal, a `SIGKILL` is seen only at a look (above). A request already sent, and a sleep nothing wakes, hold the process until they end (figures below).
- **For step 3:** with the cap gone a killed process is reaped when the flush of its exit ends, which is bounded by `B` without progress (D64), not by a total.
- A signal to the process that another thread takes gives no interrupt (probe); the `SIGKILL` after it does.
- With every server thread held no interrupt is read.
- Where `/proc/<tid>/status` cannot be read (`hidepid`) the interrupt is ignored.
- A killed call can log `retry-stop ... reason=no-progress`.
- Read by the review, nothing changed in step 2: the `/proc` read runs under `g_wb.mu`, an upload shard's mutex, the replay fan's mutex, per-inode locks and libfuse's request lock; after any handled signal every later look of that request repeats it. Two waits never look: `wb_wait_idle_budget` (`writeback.c`) and the join of `COMMIT`s after a cancel (`data_commit.c`).

**For step 3: pid namespaces.** The kernel numbers the caller (`fuse_req_ctx(req)->pid`) in the pid namespace of the mount (the mounter's; the review's reading), and the mount opens `/proc/<that number>/status`. If the `/proc` it sees belongs to another pid namespace (a daemon started in a new pid namespace without a new `/proc`, or given another's `/proc`), the number can name an unrelated task, and if that task has a pending `SIGKILL` **a live call gets `EINTR`**. Step 2 does not check this. By reading of proc(5), not built and not tested:

- The `NSpid:` line of `/proc/self/status` lists the daemon's number in each namespace from the one that `/proc` belongs to down to its own. Exactly one number means `/proc` is of the daemon's own namespace. A `/proc` in which the daemon is not visible has no `/proc/self`.
- The daemon cannot ask which namespace the mount numbers callers in. It is the daemon's own when the daemon, or the `fusermount3` it starts, made the mount. For a mount made by another process and handed over as a descriptor, the daemon could send itself one request on the mount and compare the number the kernel gives with its `gettid()`.
- Requirement to set: `efs-fuse`, the mounter and the `/proc` the daemon reads are of one pid namespace; where a start check cannot show that, the mount registers no interrupt callback and logs it, so calls behave as before step 2.

### Cases

Cases that failed on `b9bf322b7` (step 1's head) and pass: `test_write_budget.py` (the status parser, the callback, the three entries), `test_report_retry_budget.py`, `test_put_pool_budget.py` (cancelled inline and queued submit; a queued job after the cancel, added with `02f51f333`), `test_write_queue.py`, `test_append_reserve_budget.py`, `test_put_ticket_owner.py`, `test_replay_fan_budget.py`, `test_k171_progress.py`, `test_data_commit.c` (the cancelled proof, built by `test_k171_commit_wait.py`). 22 of 22 source mutants killed on `02f51f333`. Added afterwards: a scope entered after a cancelled one, in the same storage, is not cancelled. It guards behaviour that holds by construction (the record is cleared at entry), so it passes on the earlier source too; a mutant that keeps the flag fails it. Stubs added to `test_k170_open_flush.py` and `test_k171_append_identity.py`.

The `SIGKILL` after a handled signal: `test_k171_progress.py` (`cancel_ask`, on the stepped clock: registering asks nothing; each look asks; a sleep on the operation's own record that an event does not wake learns at the expiry it went to sleep with; a broadcast of its condition makes it learn there; a job's check cancels and wakes the owner; nothing is asked after the cancel or in the next operation) and `test_write_budget.py` (at the three entries: the ordinary signal alone changes nothing; the same followed by `SIGKILL` with no second interrupt ends the waits and answers `EINTR`). Both fail on `388975263`'s source; 10 of 10 mutants of the change are killed.

The lookup: `test_w155_report_resolve.py` cases O (cancelled 5 s into a lookup that nobody answers: ends unknown between 5 and 6 s; before, 30 s) and Q (cancelled before it begins: ends at once, no member asked; before, member 1 was asked and the `REPORT` found applied). Both fail on the earlier line; mutants that drop the cancel, require both, ask past the end, or break only on the time bound are killed.

The write-back job (`test_wb_worker_budget.py`, fails on `4c6a1e56d`'s `writeback.c`): a job cancelled during its work, and one with a pending kill not yet read, leave no sticky error; `BUSY` without a cancel and an I/O error of a cancelled job stay sticky. 4 of 4 mutants killed (never suppress; suppress any failure of a cancelled job; suppress any `BUSY`; ask the worker thread's record).

The race found in a new case: the queued-job case cancelled before the first job had passed the worker's own check and hung under TSan; `e376a7d39` waits for that job to be in its work (60 of 60 TSan runs pass).

### Reproduce the mounted figures

`python3 scripts/evidence/k171/interrupt_mounted.py <built tree> <down|silent|slow>[-usr1]|signal <op>...` (`op`: `osync`, `fsync`, `append`; `-usr1`: a handled `SIGUSR1` at 1 s, then the `SIGKILL` at 2 s), in a tree built with `make` and `make tests/faults/efsd`. Three loopback daemons and one mount; each invocation under 300 s.

`python3 scripts/evidence/k171/two_writers_mounted.py <tree> 3`: two writers of one file, one killed in a `write()` forced into the write-back pool, in a tree built with `make EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd` (about 20 s a round; the script's text says how the uploads are queued). It is an evidence script, not a `make` test: no budget row.

### Runs (`xorinox`, Rocky 10.2, gcc 14.3.1, Python 3.12, 16 CPUs, loopback TCP, buffered)

| Head | Source | `efs-fuse`, `tests/faults/efsd` (sha256, first 16) |
|---|---|---|
| A | `388975263`: step 2 without the re-read, devel `59788ec39` (wave 185) merged; the later commits up to `f783005e8` change only the evidence script and this page | `daa5b3e8eb265f4c`, `5a8bf087fb3e88ca` |
| B | `56073eae9`: the re-read (`05d3538c4`), devel `d60ecf587` (documents and scripts) merged | `486f1a75fe3e5132`, `3a4e7c177f512a80` |
| C | `75e7028e5`: devel `042fdb605` (wave 186: `read.c`, `write.c`, `raft_host.c`) merged; documents only up to `f9590b27a` | `66a8f23bc8751a08`, `470dbecfad89c725` |
| D | `19e73ff17`: C and the line in the report-receipt lookup with its cases; the later commits change only this page | `b09ba7c2c8bdd906`, `5f592ebabcc72361` |
| E | `821fe19bf`: D, the write-back fix (`d7860695a`) and the two-writer script; the later commits change only this page | `075fed666196998a`, `7e25a9d1d3c469af`; `EFS_FAULTS=1` trees: E `1bc240ce9be2257e`, `a8aa995d55bf29de`, and `4c6a1e56d` (without the fix) `1c38b6e2ac36883b`, `852600b3b9788b92` |
| F | `b05e1bfb9`: E and devel `eadae2e3b` (wave 188: server, `txn.h`, tests; nothing under `src/client`); the later commits change only this page | `c69efb8ca335228f`, `3d4ba105e70fd19d`; `EFS_FAULTS=1`: `dfd6309e60fced39`, `444c35b7ac345ade` |
| devel | `59788ec39`, the baseline of every mounted figure | `9574f602e5cdff8e`, `c1c7bd1de65c82b2` |

Tree by `git archive` or a diff applied to it with checksums compared; `make -j16` and `make tests/faults/efsd`.

| Head | What | Command | Result |
|---|---|---|---|
| A | Build, units | `make -j16`; the commands of `make -n test`, 8 at a time | no warning in `src/client`; every command exit 0 (1000 results with the build lines, 187 s) |
| B | Build, units | the same after `make clean` | no warning in `src/client`; all 805 commands of `make -n test` exit 0 (776 tests, the rest build lines) |
| A, B | TSan, then ASan/UBSan | `tests/sanitizer_check.sh` for `k171_progress`, `k171_commit_wait`, `replay_fan_budget`; the same script with a list for `put_pool_budget`, `put_ticket_owner`, `write_queue` | 6 of 6 pass in each on both heads, no report |
| C | Build, units | the same as B | no warning in `src/client`; all 805 commands exit 0 (134 s) |
| C | TSan, then ASan/UBSan | the same six entries | 6 of 6 pass in each, no report |
| C | Source mutants, on the Mac (scripts with the logs) | one changed line each, the named harness | step 2: 22 of 22 killed; the re-read: 10 of 10 killed |
| C | 82 of the 222 `test-long` commands (mounted; the two lists are with the logs), 4 at a time, binds confined to ports 19000 to 19199 by a preload | the commands as in the `Makefile` | 82 of 82 pass; two only in a second run, one at a time: `test_k168_hint_down.py` found no consecutive free ports at the end of the range, `test_shutdown_stuck_worker.py` had a daemon's port in use |
| D | Build, units | `make -j16` in a fresh tree; the commands of `make -n test` | no warning in `src/client`; all 806 commands exit 0 (the same 776 tests; 134 s) |
| D | `test_w155_report_resolve.py`, on the Mac, plain and `EFS_SANITIZE=1`; its negative control `W155_RESOLVE_MS=0` | | PASS, PASS; the control fails. Four mutants of the line killed |
| D | The 67 Mac harnesses that read `inode_rpc.c` | | 60 pass, 1 mounted not run there, 6 fail with and without the line (the two looked at need the library, not built on the Mac) |
| D | Mounted | `test_k122_late_report.py` (plain, `two`), `test_k188_held_append.py` (`rewrite`, `cut`, the six modes), `test_k38_shared_chunk_pressure.py`, `test_k152_double_stale.py` | 7 of 7 pass |
| D | Mounted kill and control | `interrupt_mounted.py` `down fsync osync`, `signal fsync osync` | kill: 0.36 / 30.36 and 28.00 / 28.01; control calls return in full (`fsync()` 6.83 s once, see below) |

| E | Build, units | `make -j16`; the commands of `make -n test` | no warning in `src/client`; all 806 commands exit 0 (136 s) |
| E | `test_wb_worker_budget.py` under TSan and ASan/UBSan (a `cc` wrapper that adds the flag, seen to be called) | 3 runs each and one wrapped check | pass, no report |
| E | Source mutants of the fix, on the Mac | | 4 of 4 killed |
| `4c6a1e56d`, E | Mounted, two writers of one file (`EFS_FAULTS=1` trees) | `two_writers_mounted.py <tree> 3` | **without the fix 3 of 3 rounds fail**: B's `fsync()` `-1 EIO` 18.5 to 19.3 s after it began, with the mount's `writeback: resource busy ... ino=<file>` and `flush-prepare-fail ... stage=writeback`. **E 3 of 3 pass**: B's `fsync()`, next `pwrite()`, `fsync()` and `close()` succeed, its bytes read back on another mount, one `writeback: cancelled` line a round. B's `fsync()` took 18.6 s (it waits for A's job), A was reaped 17.6 s after the kill |
| E | Mounted kill and control | `interrupt_mounted.py` `down fsync osync`, `slow osync fsync`, `signal fsync osync` | kill: `down` 0.36 / 30.36 and 28.01 / 28.01; `slow` 18.02 / 48.03 and 18.08 / 48.07; control calls return in full (5.29, 5.25 s) |
| F | Build, units, mounted | `make -j16`; the commands of `make -n test`; `two_writers_mounted.py <tree> 3`; `interrupt_mounted.py <tree> down fsync osync` | no warning in `src/client`; all 806 commands exit 0 (135 s); 3 of 3 rounds pass (B's `fsync()` 18.5 to 18.6 s); kill 0.36 / 30.36 and 28.01 / 28.01 |

The one slow control (`fsync()` 6.83 s; 5.2 to 5.3 s on earlier heads) did not follow the line: five more runs took 5.21 to 5.98 s, and ten each of D and of D without the line, one after the other, 5.17 to 5.30 and 5.21 to 5.38 s. **No mounted run is known to have had a kill arrive during the lookup**: that rests on cases O and Q.

#### Mounted kill (`scripts/evidence/k171/interrupt_mounted.py`)

Seconds from the `SIGKILL`, sent 2 s into the call: `call ended` (the writing thread left the kernel's wait) / `reaped` (which also holds the exit's `close()`). The two builds ran side by side, ports apart. `down`: members 2 and 3 killed; `silent`: all three stopped; `slow`: every fragment `PUT` answered after 20 s.

**Kill alone.** Heads A and B pooled: with no signal before the kill both cancel from the interrupt callback (by reading).

| Mode, call | Step 2 | Devel | Runs, step 2 / devel |
|---|---|---|---|
| `down`, `O_SYNC` `write()` | 28.00 / 28.00 to 28.01 | 28.00 / 28.00 to 28.01 | 2 / 2 |
| `down`, `fsync()` | **0.36 to 0.71** / 30.36 to 30.72 | 28.00 to 28.01 / 58.01 | 6 / 6 |
| `down`, `O_APPEND` `write()` | 28.00 to 28.01 / 58.01 | 28.01 / 58.00 to 58.01 | 2 / 2 |
| `silent`, `O_SYNC` `write()` | 28.01 / 28.01 | 28.01 / 28.01 | 1 / 1 |
| `silent`, `fsync()` | **4.05 to 14.11** (4.05, 4.06, 4.06, 9.07, 9.11, 14.11) / 34.06 to 44.11 | 28.00 to 28.01 / 58.00 to 58.01 | 6 / 6 |
| `silent`, `O_APPEND` `write()` | 28.00 / 58.01 | 28.01 / 58.01 | 1 / 1 |
| `slow`, `O_SYNC` `write()` | **18.02 to 18.78** / 18.08, 48.03, 48.06, 48.11 | 28.00 to 28.01 / 48.05 to 48.06 | 4 / 4 |
| `slow`, `fsync()` | **18.09** once, 28.00 to 28.01 five times / 48.09 once, 58.01 | 28.00 to 28.01 / 48.15, 48.20, 58.01 to 58.02 | 6 / 6 |
| `slow`, `O_APPEND` `write()` | 18.02 to 18.07 / **18.09 to 18.15** | 18.12 to 18.18 / 38.23 to 38.29 | 4 / 4 |

**A handled `SIGUSR1` at 1 s, then the kill at 2 s** (head B). `Reads` is how often the mount read the writing thread's status for the call.

| Mode, call | Step 2 | Devel | Runs each | Reads |
|---|---|---|---|---|
| `down`, `O_SYNC` `write()` | 28.01 / 28.01 | 28.00 / 28.01 | 1 | 0 |
| `down`, `fsync()` | **0.36** / 30.36 | 28.00 to 28.01 / 58.01 | 3 | 3 |
| `down`, `O_APPEND` `write()` | 28.01 / 58.00 | 28.01 / 58.01 | 1 | 0 |
| `silent`, `O_SYNC` `write()` | 28.00 / 28.00 | 28.00 / 28.00 | 1 | 0 |
| `silent`, `fsync()` | **4.05 to 4.06** / 34.06 | 28.01 / 58.00 to 58.01 | 3 | 2 |
| `silent`, `O_APPEND` `write()` | 28.01 / 58.00 | 28.01 / 58.01 | 1 | 0 |
| `slow`, `O_SYNC` `write()` | **18.02** / 48.02 | 28.01 / 58.00 | 1 | 2 |
| `slow`, `fsync()` | **18.07** twice, 28.00 once / 48.07, 48.08, 58.01 | 28.00 to 28.01 / 58.00 to 58.01 | 3 | 2 |
| `slow`, `O_APPEND` `write()` | 18.07 / 18.15 | 18.16 / 38.22 | 1 | 2 |

- The longest in these runs: the call ended 28.01 s and the process was reaped 58.01 s after the kill. The script asserts 30 and 60 s (the call and the exit's `close()` each end by their own cap).
- The non-root `write()` rows against unreachable metadata (`down`, `silent`) show no gain in either table: the mount log has the privilege removal's `GETATTR` (`retry-stop type=47 ... elapsed_ms=30000`), and the status is not read because the interrupt is not registered yet.
- **When nothing wakes the wait.** A sleeping wait reads at its next wake: a broadcast of its condition, or the expiry it went to sleep with, `B` = 30 s after what it had then seen. A progress event alone need not wake it (stepped clock, `cancel_ask`: an event at `B`/2 did not, and the read was at `B`). Today the call's own cap comes first, so that is the bound on a mounted client. No mounted run isolated a registered wait that slept to its expiry unwoken: the registered calls that reached 28 s after a handled signal (slow `fsync()`, 1 of 3) did so without one too (5 of 6 kill-only runs).
- **Cost of a read.** 13.7 us each for 100,000 reads of a sleeping thread's status (`scripts/evidence/k171/sigpnd_read_cost.c`, five rounds, 13.64 to 13.69). Inside the mount (`scripts/evidence/k171/sigpnd_reads_shim.c`, `fopen` to `fclose`): the three calls of the control below each stayed interrupted about 4 s and made 32, 40 and 38 reads, median 34 to 41 us, longest 336 us; the one to three reads of a killed call took 42 to 221 us. A request never interrupted makes none. Whatever mutex the looking thread holds stays held for that long.
- **Control** (`signal`: `SIGUSR1` at 1 s, members resumed at 5 s, no kill): on both builds the `O_SYNC` `write()` returned 1048576 (5.16 s after it began; devel 5.32), `fsync()` returned 0 (5.31; 5.34) and the `O_APPEND` `write()` returned 1048576 (5.40; 5.30), and its file held the whole write.
- In the `down` and `silent` rows, `reaped` is about 30 s after `call ended` wherever the exit's `close()` has data it cannot publish.
- Not examined: why the `silent` `fsync()` ends in steps about 5 s apart, and why the `slow` `fsync()` ends at 18 s in some runs and at 28 s in others; a request already sent and a `PUT` job already started are not cut.
- The shorter append: 5 of 5 `slow` `O_APPEND` kills on step 2 left 1,048,533 bytes (5 of them written before the killed call) and 5 of 5 on devel 1,048,581; a trace under libfuse `-d` (head A, two rounds) shows the second request already waiting when the interrupt arrives, answered `-4` on step 2 and with its count on devel.
- **No mounted case of a `write()` cut by the interrupt while it waits for cache room or in a line** (not run).

**Head C**, one run each beside devel. The baseline is still `59788ec39`, from before wave 186, so a difference here would not be step 2's alone. Same shapes as above:

| Mode, call | Step 2 | Devel |
|---|---|---|
| `SIGUSR1` and kill, `down` `fsync()` | 0.36 / 30.36 | 28.01 / 58.00 |
| kill, `silent` `fsync()` | 14.12 / 44.12 | 28.01 / 58.00 |
| kill, `slow` `O_SYNC` `write()` | 18.02 / 48.02 | 28.01 / 58.00 |
| kill, `slow` `O_APPEND` `write()`; its file | 18.09 / 18.18; 1,052,629 | 18.19 / 38.26; 1,052,677 |
| `SIGUSR1` and kill, `slow` `O_APPEND` `write()`; its file | 18.08 / 18.17; 1,052,629 | 18.17 / 38.23; 1,052,677 |
| control: `O_SYNC` `write()`, `fsync()`, `O_APPEND` `write()` returned after | 5.19, 5.22, 5.45 s, full counts | 5.56, 5.32, 5.34 s, full counts |

Step 2's control calls made 31, 36 and 38 reads (medians 35 to 42 us, longest 131); each killed call 1 to 3 (44 to 146 us). The counts under the next heading are of heads A and B.

#### After each kill, the members back

Another process then wrote, synced and read a new file, and did the same on the killed writer's own file (what its returned calls had written must read back). In the `slow` `fsync()` cases such a check took 10 to 20 s in 4 of 9 on step 2 and 2 of 9 on devel (by reading, a `PUT` still held by a delaying member). Two kinds of `fsync()` `-1 EIO` appeared, on both builds, only after members had been killed and restarted (`down`). Counted over the `down` `fsync()` cases:

| | New file | The writer's own file (runs with 5 tries) |
|---|---|---|
| Mount's reason | `only 1/3 peers live`, `1 of 3 durable; need 2` | `a member of another incarnation lost a fragment` |
| Rule | none: all three members run. Candidate recurrence of K34 / K39 | fail closed: data not proven durable when two members died (K110, K125) |
| Step 2 | first try failed in 2 of 9; the second passed | 7: passed on try 1 in three, 2 in three, 3 in one |
| Devel | first try failed in 1 of 9; the second passed | 7: passed on try 1 in one, 2 in three, **not within 5 tries** (8 s) in three |

On step 2 the killed `fsync()` is reaped 28 s sooner, so the members are restarted 28 s sooner too; whether that makes the second column differ was not examined.

**Both `EIO`s as seen** (lines the script printed from the mount's log; `P` stored, `D`, `L`, `M` not):

New file, step 2 (head B), 0.75 s after the check began; the next try passed:

```
fsync ino=8193 chunk=4 gen=86535a55f47bf6db nodes=2,3,1 fragments=PPD: 1 of 3 durable; need 2 (rc=-1)
fsync ino=8193 chunk=0 gen=901d3d51855375f5 nodes=1,2,3 fragments=DPP: 1 of 3 durable; need 2 (rc=-1)
```

New file, devel; the one saved run whose printed lines reach back to the `PUT` (the script prints only the last few matching lines):

```
put_fragments ino=8193 chunk=3: only 1/3 peers live, clearing down-marks and re-probing
fsync ino=8193 chunk=1 gen=d9786c0777bb4cca nodes=2,3,1 fragments=PPD: 1 of 3 durable; need 2 (rc=-1)
```

The writer's own file, step 2 (head B):

```
fsync ino=12289 chunk=4 gen=d415654b1f5c7eba nodes=2,3,1 fragments=MLD: 1 of 3 durable; need 2 (a member of another incarnation lost a fragment) (rc=-1)
efs-fuse fsync: I/O error (efs_rc=-1) ino=12289 off=0 len=0
```

The first goes to a separate session to reproduce and time before K34 or K39 is reopened (lead); the second is the rule of K110 and K125 and needs nothing.

On the Mac at head C the changed tests pass, run through their eleven Python harnesses (`test_k171_commit_wait.py` builds `test_data_commit.c`), and the changed Python compiles under 3.9.6. Five tests that read the changed sources fail on the Mac with and without the re-read (`create_retry_ack`, `k114_read_sites`, `k150_collector`, `k32_entry_count`, `node_waiter_cut`) and pass on `xorinox` with the units.

**Earlier heads** (same host, before devel `59788ec39` was merged): three `silent` `fsync()` kills ended at 4.04 to 4.06 s, with `efs-fuse` `de18c3c7b824bfe7` and a `tests/faults/efsd` `a09c888b57a463a1` (rebuilt later as `9c3b6a5addc832ed`, which served only diagnostic `O_SYNC` runs); they are not in the table. Units 996 of 996 on `57f106dec` and `02f51f333`; TSan and ASan/UBSan of the six entries on `57f106dec`; 20 plain repeats of those six. On the Mac, the tests that slice the changed sources (380, on `c3f338b28`) failed only where `b9bf322b7` also fails, after the two stub fixes.

**Not run:** `make test-all`, the other 140 `test-long` commands, gcc 11, RDMA, a cluster across hosts, any ORCD host, TSan on a mounted client, a mounted case of a `write()` cut while it waits for cache room or in a line. No budget row was written.

Logs: `/Users/mike/efs-artifacts/k171-piece-c-step2-20261130/` (`xorinox/` the earlier heads, `xorinox-merged/` heads A to C, A's in `old-3889/`; `SHA256SUMS` sha256 `04c453ee10dc842e`; `mac/` holds the mutant scripts and their output). Head D: its subdirectory `xorinox-line/`, with its own `SHA256SUMS`, sha256 `af1133a4610c8807`. Head E: `xorinox-wbcut/` (sha256 of its `SHA256SUMS` `3aa7604d177be38d`) and `mac-wbcut/`, the mutants and the case failing without the fix (`0ec5af55082d28f7`). Head F: `xorinox-merged-b05e/` (`96147d91558f88bc`).

## 47. Piece C step 3: removing the 30 s of `write()`, `close()` and the flush (design, Nov 30)

**Built Dec 1: [section 48](#48-piece-c-step-3-as-built-dec-1) says what differs from this design.** The text below is the design as proposed.

Purpose: K171/K172, D64. Verdict: **NOTRUN** (no production code, no mounted run). Base: devel `448c7ee80`, branch `claude/k171-step3`. The code and its mounted cases wait for gate room. `B` = `EFS_WAIT_B_MS` = 30 s; no new constant. Statements below are by reading unless a test is named.

### What an application will see

| Call | Today | After |
|---|---|---|
| blocking `write()` | count, or `-1 EAGAIN` / `EIO` when 30 s have passed | count, however long, while its data advances; `-1 EIO` `B` after the last progress (a short count first if a prefix was accepted, the error on the next call); `ENOSPC` as K176; never `EAGAIN` |
| `write()` with `O_NONBLOCK` | as above | `EAGAIN` where it was `EAGAIN` |
| `close()`, `fsync()`, `fdatasync()`, `O_SYNC` `write()` | `-1 EIO` when the flush has run 30 s | 0 once stored and published; `-1 EIO` `B` after the last progress |
| `fallocate()`, `utimensat()` | their flush ends at 30 s (`EAGAIN` when that was a wait for cache room) | the flush follows progress; `EIO` in place of that `EAGAIN` (a flush that ends `BUSY` answers `EBUSY`, as today) |
| `ftruncate()`, `truncate()`, `open(O_TRUNC)`, `read()` | 8 s | unchanged |

### One row per total removed

| Total | What ends the call after | Unit case on `448c7ee80` |
|---|---|---|
| `efs_fuse_write`, `efs_fuse_write_buf`: `now + 30000` | each wait's own progress end (step 1) and the loops below | `test_write_budget.py`: red |
| `ll_run.c:337`, `:362`: `now + 30000` around the privilege removal | the entry's wait scope, with the removal inside it (below) | none; `test_write_privileges.py` flips |
| `efs_append_flush_report`: `now + 30000` | the flush's own progress ends. Truncate keeps its 8 s (the caller's deadline); `fallocate()` and `utimensat()` set none, so progress is their only end | `test_write_budget.py`: red |
| `fuse_pressure_flush`: `now + 30000` | the finite loops of section 45; a call waiting for the file's append stripe follows the drain's progress | `test_pressure_cohort.py`: red |

`efs_wb_enqueue_owned` already gives a job of a wait scope no deadline (step 1).

**Errno.** Convert `-EAGAIN` to `-EIO` once, in the two write entries, after `efs_fuse_sync_write_result` and before `fuse_interrupt_end`, unless `fi->flags & O_NONBLOCK`. Inner sites keep `-EAGAIN`: K176's `ENOSPC` and quota mappings read it. `fallocate()` and `utimensat()` map the flush's `EFS_ERR_AGAIN` to `EIO` at their call sites. Case: `test_write_budget.py`, red (its second assertion seen red with only the totals removed).

### Ends that must come in the same change

1. **Append reservation loop** (`append_reserve_offset`). Without a deadline only the count of 400 rounds ends it, and one round can take `B` (a reservation answered `BUSY` is resent inside the request until `B` has passed without progress): up to 400 x `B`. End: a wait of the loop, renewed by progress (a publication, an identity turn), not by a refusal. The same wait must clip the abandon that follows, else the halted-leader `write()` takes about 41 s (30 + the abandon's 10 + the holder query's 1) against the test's 35; clipped, the abandon goes to the background worker and the query keeps its 1 s. K191's rule (send no reservation with less than one answer time left) reads the thread deadline, so it must read this wait's end instead. Case: `test_append_reserve_budget.py`, red.
2. **`REPORT` wait for applied records.** It ends a `fsync()` while one replay round that takes over `B` is progressing. **Proposed, needs a ruling:** after a replay round that succeeded and lasted `B` or more, one more `REPORT` goes out, once per applied record's renewal; the same before the recovery round after a `PARTIAL` (`write.c:3793`). Cost bound: one more send and one more replay round. Renewing for every successful replay, or not counting replay time, has no end beside a writer that always wins. Case: `test_k122_report_loop.py`, red.
3. **Replay fan.** Its own wait is renewed only by a finished replay. Renew it also by the progress of its own replays (their `PUT`'s acknowledgements and finished old-object reads), never by the operation's record (the case that a stamped record renews nothing stays). No case yet: it needs the signal the change adds. The two cases the step 1 review named are in `test_replay_fan_budget.py` and pass today (they pin behaviour): in a scope with a far end, `B` of silence stops the claims; with no scope and no deadline every pair is claimed.
4. **Write-back worker's overlap wait** (`writeback.c:313`): job deadline 0, before the scope join, so an untimed `pthread_cond_wait`. It ends when the job ahead ends, and every job ahead has a progress end. Proposed: follow the overlapping jobs' records, as `efs_wb_sync_ino` does, and end the waiting job `BUSY` `B` after their last progress. No case yet. `efs_wb_sync_ino` already waits this way (step 1); `efs_wb_sync` at unmount has no deadline today and does not change.
5. **`wb_lock_budget`**: its callers are the lock and flock requests, the lease worker's release drain, open, adopt and pending create. No `write()`, `fsync()` or `FLUSH` path was found to reach it, and step 3 changes none of their deadlines. No new end.
6. **`get_wait_budget`** (`read.c`, K176's): a writer's reads of old chunks run as one step with a thread deadline (step 1, change 7); another waiter ends with the fetching batch's own 30 s. No change proposed; needs the K176 session's agreement.
7. **Pressure thread at unmount.** `fuse_pressure_stop` joins a drain that no longer ends at 30 s, and a controlled unmount waits at most 60 s. Proposed: the stop cancels the drain's record (step 2's cancel); a stopped drain loses nothing.

### Privilege removal inside the wait (`ll_run.c` beyond `:337`/`:362`; needs a ruling)

With the 30 s gone and nothing in its place, the attribute read before a non-root `write()` runs with no scope and no deadline (the RPC's 16 attempts). Proposed: the two entries take the request's inode in place of their unused `path` and remove the privileges after the interrupt registration, which also closes section 46's first limit.

```
 ll_write_run, ll_write_buf_run
-    previous / deadline / efs_client_rpc_set_deadline_ms(...)
-    n = past_deadline ? -EAGAIN : fuse_kill_write_privileges(ino, fi, size, off);
-    if (n == 0)
-        n = efs_fuse_write(NULL, buf, size, off, fi);
+    n = efs_fuse_write(ino, buf, size, off, fi);
-    efs_client_rpc_set_deadline_ms(previous);

 efs_fuse_write, efs_fuse_write_buf, inside the scope, after fuse_interrupt_watch()
+    rc = fuse_kill_write_privileges(ino, fi, size, off);
+    if (rc == 0) rc = ...run...
```

The attribute read and the mode change then end `B` after they start.

### Left over from section 46

A queued or one-chunk write-back job is still started after a cancel: the worker looks at the job's record before it starts and ends it as cancelled (no sticky error, as wave 191). The pid-namespace check is a separate small change. The exit's `close()` is bounded by `B` without progress instead of 30 s in all.

### Limits and open points

- A mount's `O_APPEND` hold that another mount keeps open still ends the waiter at the 400 rounds (about 26 s), `EIO` where it was `EIO`: a count, not progress.
- A `write()` whose publication units still need publishing after 8 flushes gets `-1 EBUSY`, as today.
- Every foreground caller becomes "a scope with no deadline", so the replay fan stops claiming after a hard failure for them too; a failed round leaves the `REPORT` loop either way.
- A lost exchange can no longer be "cut by the call's deadline", so on a full store a drain's network error stays `EIO` (K176 mapped the cut one to `ENOSPC`).
- `ftruncate()` keeps its 8 s and can answer `EAGAIN`, which D64 reserves for `O_NONBLOCK`; not changed without a ruling.
- Not in this plan (design note): the member pool's 5 s, the errno of an unsent sync `REPORT` on a full store, `usleep` in the abandon, cache and report room waits that do not follow the `PUT`, a drain that applied nothing counting as one.

### Tests the code change flips

- `test_write_privileges.py`: `EAGAIN` for a `write()` past its deadline, and two mutant strings quoting the `ll_run.c` lines.
- `test_k191_late_reserve.py` (mounted): it forces a reservation with under 1 s of the 30 s left and wants `EAGAIN`; that state needs the new wait's end.
- `test_k171_halted_leader_abandon.py` (35 s) and `unknown_drain.py` `stuck` (`EIO`, 29 to 32 s) should hold; not run.
- `scripts/evidence/k170-linux/mounted_fault.py` expects `EAGAIN` at the deadline.
- The inner `-EAGAIN` cases (`test_pressure_admission.py`, `test_pressure_wait_budget.py`, `test_append_reserve_budget.py`) keep their errnos.

### Mounted cases owed (not written) and gate time

| Case | Wanted (today) | Where |
|---|---|---|
| Slow store: `write()`, `fsync()`, `close()` that need over 30 s and keep progressing | count, 0, 0 (`-1 EIO` at 30 s) | gate row |
| Members stopped: blocked `write()`, `fsync()`, `close()`; `kill -9` of the blocked writer | `-1 EIO` `B` after the last progress; the process ends | gate row |
| All members answer probes and finish nothing, after a good flush | `fsync()` `-1 EIO` in about 90 s (accepted if measured) | evidence script only |

The `O_NONBLOCK` unit case sets the flag by hand: one mounted row also has to check that a real `O_NONBLOCK` descriptor's `write()` reaches the entry with it in `fi->flags` under this mount's options (not checked).

**Gate time.** Unit cases add no gate command. Method: placeholder rows appended to a copy of `Makefile` and `tests/budgets.tsv`, then `tests/test_make_test_recipe.py` (head and devel `928afd40d`: 1,721 of 1,750 s). A row's budget is not its added gate time: a pooled row adds about budget x slots / 8.

| Rows (budget s : slots) | Model | Holds if |
|---|---|---|
| 45:1, 45:1 | 1,732 | |
| 60:1, 60:1 | 1,736 | as the next, and measured load allows 1 slot |
| 60:2, 60:2 (the estimate) | 1,751 | each row's blocked calls run side by side (one wait of about `B`, not three in series), and the members are stopped (`SIGSTOP`: waits end within 30 s) |
| 60:2, 95:2 | 1,759 | the silent case uses members that answer probes and finish nothing (30 to 60 s) |
| 95:2, 95:2 | 1,768 | both cases need that long |
| 60:2, 60:2, 130:2 | 1,783 | the 90 s all-hung `fsync()` is a gate row too |

The estimate's rows add **30 s** to the model; keeping 30 s of the 1,750 free needs **31 s** more room, because today's 29 s are already 1 s short. At 1 slot the need is 16 s. The 60 s comes from the halted-leader row (45 s measured for one 30 s wait); no new row was measured, nor was the change's effect on existing rows. Taking the all-hung `fsync()` as an evidence script is this session's reading of "accepted if the mounted case measures it". This replaces the earlier "about 33 s".

### Owed with the code, with no case yet

Items 3 (the fan's renewal), 4 (the worker's overlap wait) and 7 (the pressure thread at unmount); the privilege removal inside the wait; the section 46 leftovers; `EIO` from `fallocate()` and `utimensat()`.

### Unit cases and runs

The red cases are commit `d3700accc` of this branch; **it must not reach devel before the code** (four commands fail `make test`; the `k122_report_loop` entry of both sanitizer lists fails with it). Commands: `PYTHONDONTWRITEBYTECODE=1 python3 tests/<name>.py` on the Mac (Apple clang) and on `xorinox` (Rocky 10.2, gcc 14.3.1, Python 3.12.15), the same results and failing assertions on both. To reproduce the last column:

The script went with the build of step 3; `git show c9833dc3b:scripts/evidence/k171/step3_cases_can_pass.py` prints it.

```
mkdir <copy> && git archive d3700accc src include tests | tar -x -C <copy>
python3 scripts/evidence/k171/step3_cases_can_pass.py <copy> totals
python3 scripts/evidence/k171/step3_cases_can_pass.py <copy> rest
```

| Test | On `448c7ee80`'s sources | With the throwaway patch of that script |
|---|---|---|
| `test_write_budget.py` | fails: an entry sets 30 s; after `totals`, fails: blocking `write()` answers `EAGAIN` | passes |
| `test_pressure_cohort.py` | fails: the drain has a 30 s end | passes |
| `test_k122_report_loop.py` | fails: no `REPORT` after a replay round longer than `B` | passes (the proposed rule of item 2) |
| `test_append_reserve_budget.py` | fails: the loop goes on after a reservation that took `B` | passes |
| `test_replay_fan_budget.py`, two new cases | pass | not needed |

The patch only shows that the cases can pass; it is not the design.

The two passing cases, at `1ddb828d3` on `xorinox`: the test passes, and `EFS_SAN_ONLY=replay_fan_budget bash tests/sanitizer_check.sh tsan` and `asan` pass. Each fails with one source mutant, made on a copy that held the patch (Mac): `own_wait_expired` returning the thread deadline when there is one (a far deadline holds the claims), and `progress.c`'s `look()` ending a wait outside a scope at start + `B`. Not run: the other tests under sanitizers, any mounted test. Logs: `/Users/mike/efs-artifacts/k171-piece-c-step3-20261130/` (`SHA256SUMS` `9dce1738443a8971`); the tree on `xorinox` was deleted.

## 48. Piece C step 3 as built (Dec 1)

Purpose: K171/K172, D64: `write()`, `close()` and the flush have no total; they end for lack of progress. Branch `claude/k171-step3`, head `e79404e9d` with devel `09c8e12f6` merged (wave 203: server and harness; the client sources are those of `6771496bc`). [Runs](#runs-of-section-48) names the source of each run. `B` = `EFS_WAIT_B_MS` = 30 s; no new constant, timeout or sleep. Verdict: **PASS for what ran** on `xorinox`; four points are open for a ruling; NOTRUN: `make test-all`, gcc 11, RDMA, a cluster across hosts.

### What an application sees (measured, three members on one host)

Before is devel (`b781e3508`; the silent cluster also `09c8e12f6`, the same figures), built clean on the same host, where a row names no other commit. Times are of the call.

| Condition | Call | Before | After |
|---|---|---|---|
| (a) all members `SIGSTOP`ped | `write()` with `O_NONBLOCK`, cache full | `-1 EAGAIN` 30.0 s | `-1 EAGAIN` 30.0 s |
| | `fsync()`, `close()` with nothing in their way | `-1 EIO` 30.0 s | `-1 EIO` 30.15 s |
| | blocking `write()` waiting for cache room, nothing queued ahead | `-1 EAGAIN` 30.0 s (devel `723869c89`) | `-1 EIO` 30.0 s (sources before `b037ff4b0`) |
| | blocking `write()` waiting for cache room behind another writer | `-1 EIO` 30.0 s (two runs); one run of an earlier order on `723869c89`: `-1 EAGAIN` 58.0 s | `-1 EIO` **58.4 s** (two runs) |
| | `close()` of a file the pressure drain holds | `-1 EIO` 30.0 s (every run) | `-1 EIO` **56.5 s** (every run) |
| | `kill -9` of a writer blocked for cache room | gone after 28.0 to 58.1 s | gone after **54.5 to 86.4 s** (84.7 s in the two runs of the committed order) |
| | `kill -9` of a writer in a lone `fsync()`, `O_SYNC` or `O_APPEND` `write()` | call left 4.1 to 14.1 s, process gone 34.1 to 44.1 s (devel `723869c89`) | the same (4.1 to 14.1 s, 34.4 to 44.5 s) |
| (b) one member of three killed | 4 MiB `write()`, `fsync()`, `close()`, `O_SYNC` `write()` | succeed, at most 1.2 s | succeed, at most 0.4 s |
| (c) every `PUT` answered after 20 s | `fsync()`, `O_SYNC` `write()`, `close()` that need two uploads in turn | `-1 EIO` 30.0 s | 0 (the `write()`: its count) after 40.1 s |
| | second `O_APPEND` and `O_SYNC` `write()` behind another descriptor's | count, 40.1 s | count, 40.1 s |
| (c) every `PUT` after 8 s, 32 MiB cache | blocking `write()` waiting for room | `-1 EAGAIN` 30.0 s | count; the longest of 232 calls 38.1 and 54.3 s (two runs) |
| (c) every `PUT` after 20 s, 4 MiB unflushed | `kill -9` in `fsync()` after a handled signal | process gone after 58 s (devel `723869c89`) | gone after 68, 88, 88 and 88 s, once over 100 s: the exit's `close()` has no total |

The errno an application can no longer get: `EAGAIN` from a blocking `write()`.

### What was built, and where it differs from section 47

| Commit | Change |
|---|---|
| `1e095e2bc` | The flush and the pressure drain set no total. The `O_APPEND` reservation loop ends for lack of progress; its end clips the abandon |
| `8766a9381` | A write-back job behind another waits for that job's progress; a killed call's queued job is not started |
| `75e905167` | A stop cancels the pressure thread's drain, then joins it |
| `441f18b71` | The write entries set no total; a blocking `write()` answers `EIO` where an inner step said `EAGAIN` |
| `662685897` | One more `REPORT` after a replay that succeeded and took `B` or more |
| `b037ff4b0` | Every acknowledged `PUT` of cached bytes is progress for the head of the cache-room wait and those queued behind it (not in section 47; below) |

- **Cache room (new).** The head's mark ("a new low of what it is short of") can be taken before its own drain's copies raise the use. Trace with logging added to `pressure_head_near_locked`, 8 s `PUT`s, 32 MiB cache: mark at 4 MiB short, then 23, 19, 15 MiB short, 4 MiB freed every 8 s, refused at 30.00 s. A renewal needs a `PUT` the members acknowledged; while a head is queued nobody else is given room, so these end with the cached bytes (by reading). A request that never fits is renewed only while a head queued before it exists.
- **Replay fan** (item 3): not changed. A finished replay renews its wait before the next claim, so a fan whose replays succeed goes on. What is left, by reading: a worker whose own replay ended `BUSY` and that looks `B` after the last finished one marks the round `BUSY` beside replays that progress.
- **`fallocate()`, `utimensat()`** keep `EAGAIN` (section 47 proposed `EIO`). **`ftruncate()`** keeps 8 s and `EAGAIN`.
- **Privilege removal** is not moved into the write entries: `ll_run.c` installs the wait scope where it set the 30 s. A kill does not cut it (section 46's first limit stays).
- `scripts/evidence/k170-linux/mounted_fault.py` `deadline` expects a state a mount no longer has.
- `test_k191_late_reserve.py` can no longer force a reservation with under 1 s left. It now loses that reply: `-1 EIO`, and another mount reads the file unchanged. K191's floor is held by `test_append_reserve_budget.py` alone. Its row in `tests/budgets.tsv` still describes the old assertion.

### Open for a ruling

Items 1, 2 and 4 were ruled and item 3 answered by a review; [section 49](#49-piece-c-step-3-after-the-rulings-and-the-review-dec-1) says what changed.

1. Moving the privilege removal into the write entries (kept out; above).
2. The `REPORT` rule of `662685897` (built as section 47 proposed). Reverting it with its tests and mutants gives the old end. It does not cover a successful replay that took just under `B` after a slow send.
3. **Silent cluster, waits in series.** A call that waits behind another thread's drain starts its own `B` when that drain fails: `close()` 56.5 s against devel's 30.0 s in every run. A blocking `write()` behind another writer (58.4 s) and a killed blocked writer (54.5 to 86.4 s) are longer too, but devel's own runs reach 58.0 and 58.1 s, so only `close()` is a clean difference. So "`EIO` `B` after the last progress" holds for a call with nothing in its way only. Ending a waiter with its holder's failure changes `progress.c`'s rule that only events and steps move a wait; not designed.
4. The cache-room rule of `b037ff4b0` (built; it changes the rule of `d3296d7ad`).

### Limits

- With uploads progressing, a killed process is reaped when its exit's `close()` has flushed: no total.
- The cache-room wait is not renewed by a replay's `PUT` or a committed record, and one `PUT` slower than `B` with no other acknowledgement still ends it.
- The `REPORT` record room keeps its "new low" rule; whether slow progress can end it as the cache room did was not looked for.
- An `O_APPEND` hold another mount keeps open ends the waiter at the 400 reservation rounds (a count), as before. (Changed in section 49.)
- No mounted case of a cancel during a line wait; a pid-namespace check for the interrupt (section 46) is not built.

### Gate time

One row added: `test_k171_cap_removed.py slow` (60 s, 2 slots; four solo runs 45 to 46 s). `tests/test_make_test_recipe.py`: **1,690 of 1,750 s** (devel `09c8e12f6`: 1,676), 60 s free.

### Runs of section 48

`xorinox`: Rocky 10.2, gcc 14.3.1, Python 3.12.15, 16 CPUs, three members and the mounts on one host, TCP over loopback, buffered, member quota 1 GiB; source copied with `git archive`. Mac: Apple clang.

| What | Source | Result |
|---|---|---|
| `make test` through `scripts/make_test_summary.sh`, 8 jobs | `6771496bc` | 768 commands: 1 FAIL (`test_txn_stack_frames.py`, `raft_host.c` `save_desired` 8,256 bytes; fails on devel `b781e3508` too), 11 NOTRUN (no RDMA, no cluster scripts), `test_snap_import_pump` 6.0 s of 5 |
| 45 `test-long` rows whose components are the client's write path, in three groups, 8 jobs | `e6c33374f` | 42 PASS; `test_k122_same_chunk.py` (no argument and `4k-disjoint`) over their 1.00 s latency bound in the pool (not attributed: devel was not run pooled), `test_stop_progress.py` cut by the run's limit; all three PASS alone (the first two also on devel `723869c89`); 3 rows over budget in the two groups that finished |
| `test_k171_cap_removed.py slow`, `slowroom`, `stopped`, `onedown` | `6771496bc` | PASS (`slow`, `slowroom` and `onedown` again after a clean rebuild); devel `b781e3508` fails `slow` and `slowroom`, passes `onedown`, and ends `stopped` with the figures above |
| `test_k191_late_reserve.py`, three runs | `b037ff4b0` sources | PASS, `EIO` after 5.71 s |
| `interrupt_mounted.py` `silent`, `silent-usr1`, the script before this branch changed its limit | `b037ff4b0` sources | PASS (figures above) |
| The same, `slow`, `slow-usr1` `fsync osync append` (the long `fsync` with a copy at a 220 s limit, the 60 s assertion still on) | `b037ff4b0` sources | `slow`: gone 18.2 to 78.1 s. `slow-usr1 fsync`: over the 60 s bound, which the committed script no longer asserts for `slow` |
| The committed script: `silent-usr1` `fsync osync append`, `slow-usr1` `fsync osync` | `e79404e9d` | PASS; `silent-usr1`: call left 4.1 to 9.1 s, gone 34.8 to 39.4 s; `slow-usr1`: gone 88.2 s (`fsync`), 18.4 s (`osync`) |
| `test_k171_cap_removed.py stopped` (both) and `slow` (branch); `make test`; the buffer admission test under TSan, 10 runs | `e79404e9d`, devel `09c8e12f6` | the silent figures above; `slow` PASS; 768 commands, the same single FAIL (devel `09c8e12f6` fails it too); TSan 10 of 10 |
| `test_k171_buffer_admission.py` under TSan, 20 runs | `e6c33374f` | PASS (the plain read of `end` in the harness, found by a gate, is atomic now) |
| That test, `test_u1_owned_write.py`, `test_put_window_callers.py`, three pressure and drain tests: plain, TSan, ASan/UBSan switches | `b037ff4b0` | PASS |
| 36 TSan and 42 ASan/UBSan entries of the client (`EFS_SAN_ONLY`, `tests/sanitizer_check.sh`) | `6771496bc` | PASS |
| `pool_mutants.py "K171: step 3" "identity:" "REPORT:" "step 3:"` | `e6c33374f` | 77 of 77 killed |
| Mac: the 21 admission mutants, and the five of `b037ff4b0` | `b037ff4b0` | killed |

Six mutant patterns of `pool_mutants.py` and one of `held_unit_mutants.py` did not match their sources at the merge base already (not run). Not run: the other TSan and ASan entries.

Reproduce, in a built tree (`make -j16`, `make tests/faults/efsd tests/faults/symlink-replay-client efs-mgmt`):

```
python3 tests/test_k171_cap_removed.py slow            # also stopped, slowroom, onedown
python3 scripts/evidence/k171/interrupt_mounted.py $PWD silent fsync osync append
python3 scripts/evidence/k171/pool_mutants.py "K171: step 3" "identity:" "REPORT:" "step 3:"
EFS_TEST_TARGET=test EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh
```

Each mounted script removes its work directory when it passes (`K171_KEEP=1` keeps it) and keeps it when it fails. Logs and the room trace: `/Users/mike/efs-artifacts/k171-step3-20261201/` (`SHA256SUMS` `524336307786e41f`).

## 49. Piece C step 3 after the rulings and the review (Dec 1)

Purpose: K171/K172, D64. Rulings and a review of section 48's head. Branch `claude/k171-step3`, tested head `b43c11b26` (devel `4002430fe`, wave 206, merged). Verdict: **PASS for what ran** on `xorinox`; the killed process's exit `close()` is not built; two limits are longer than devel; NOTRUN: `make test-all` as one run, the TSan and ASan entries outside the client's, gcc 11, RDMA, a cluster across hosts. [Runs of section 49](#runs-of-section-49). Where this section differs from section 48, this one holds.

### What changed

| Commit | Change | What a caller sees |
|---|---|---|
| `a76a3f4ca`, `1d17cbd04` | Waits in series: the time an operation spends stalled in a queue (a file's lock, the cache-room line) counts against the wait it begins next; a drain a queued writer runs shares that writer's wait | On a silent cluster a blocking `write()` behind another writer and a `close()` behind the pressure drain fail after about 30 s again (58.4 and 57.1 s before) |
| `de33cd031` | A drain's exchange cut because the writer's own wait is over is that wait's refusal | `O_NONBLOCK` `write()` answers `EAGAIN` there, not `EIO` |
| `980a7c1c2` | The cache-room wait is renewed when a committed record's body comes back, not when a `PUT` is acknowledged | A blocked `write()` whose `REPORT`s all fail ends 30 s after the last room actually freed. Limit below |
| `af1ffc06b` | The two write entries remove set-user-ID and set-group-ID themselves, inside the wait scope, after the interrupt registration | `kill -9` ends the attribute read (mounted: the process is gone after 4.1 s, devel 28.0 s); a blocking `write()` no longer answers `EBUSY` or `EAGAIN` from it. The removal is still before any byte of that `write()` is taken |
| `73a79a712` | No extra `REPORT` after a long replay round (`662685897`'s source change taken back) | A `fsync()`, `close()` or `O_SYNC` `write()` whose replay round takes 30 s or more and applies none of its records returns `-1 EIO` there, although its uploads were acknowledged; the bytes stay with write-back. A round that applies a record gives 30 s more from its end. The same before the recovery after a lost reply |
| `4aebc428b` | In a wait scope the `O_APPEND` reservation loop has no count of rounds | `write()` beside another mount's open `O_APPEND` reservation: `-1 EIO` about 29 to 30 s after the call last moved (about 26 s before); no reservation is sent with under 1 s left |

`ftruncate()` and the rest of section 48 are unchanged.

### Limits

- `ftruncate()` keeps its 8 s and can return `-1 EAGAIN`, from a blocking call: against D64. POSIX names no `EAGAIN` for it.
- Cache room: a `write()` queued for room behind another thread's drain is refused if no body comes back for 30 s, although uploads are being acknowledged. With every `PUT` after 8 s and a 32 MiB cache one run of a build with temporary logging added had 38.1 s between returns.
- **Longer than devel (30 s).** A non-root `write()` to a file with a set-ID bit, where the attribute read is answered and the mode change gets no answer: by reading, up to 8 resends of 30 s each (`efs_client_rpc_setattr`, `t < 8`; devel ended it at 30 s). Not measured, not changed (`inode_rpc.c` needs a ruling).
- **Longer than devel (400 rounds).** `O_APPEND` `write()` while other descriptors keep taking the file's publication units: each round publishes, so each is progress, and the 400 rounds no longer end it. It ends when nothing advances or at a caller's deadline. By reading; no run.
- `test_append_lock_attribution.py`, no caller deadline: a flush whose write-back wait took 100 s returned busy at 30.1 s and now succeeds at 100.1 s. `write()` had accepted those bytes; `close()` and `fsync()` have no time limit in POSIX, and 0 once the bytes are published is the true answer. A failure at 30 s reported an error for I/O that was succeeding.
- Sleeps left in the append path, each a pace between resends:
  - `append.c:806` (`append_abandon_identity`, 2 ms doubling to 100 ms): between resends of a fence or abandon that got no verdict. A refusal is answered at once and nothing tells the client when asking again can succeed. The event to wait on is the member's: a reply held until the identity's state allows a verdict (server code).
  - `append.c:414` (`append_retry_wait`, 2 ms doubling to 50 ms): between refusals while another mount holds the file. The event is that reservation's release, which only the member knows.

### Not built: a killed process still waits in its exit's `close()`

The review asks that a process whose blocked call its pending `SIGKILL` ended does not wait in the exit's `FLUSH`. The design is with the lead; nothing of it is in this head. As measured before: on a silent cluster the process is gone after about 28 s (sources of `1d17cbd04`); with every `PUT` answered after 20 s and 4 MiB unflushed, a process killed in `fsync()` after a handled signal was gone after 68 to over 100 s on the heads of section 48 (devel 58 s), and after 48.2 s in the one run at `b43c11b26`.

### Runs of section 49

`xorinox`: Rocky 10.2, gcc 14.3.1, Python 3.12.15, 16 CPUs, three members and the mounts on one host, TCP over loopback, buffered; source copied with `git archive`. Two trees: A = `fc7d06077` plus the test and script edits later committed as `5b9274d09` and `86101bc62` (product source of `4aebc428b`); B = `b43c11b26`, which adds devel's one server change (`raft_host.c`). Devel for comparison: `09c8e12f6`.

| What | Tree | Result |
|---|---|---|
| `test_k171_cap_removed.py slow`, `slowroom`, `stopped`, `onedown` | A | PASS. `slow`: the calls that need two 20 s uploads in turn succeed after 40.0 s. `slowroom`: longest of 232 `write()`s 38.1 s |
| `slow`, `stopped` | B | PASS. Silent cluster: `O_NONBLOCK` `write()` `EAGAIN` 30.0 s; blocking `write()` `EIO` 30.8 s; `fsync()`, `close()`, `close()` behind a drain `EIO` 30.1 to 30.3 s; killed writer gone after 28.3 s |
| `interrupt_mounted.py silent setid` (non-root writer, set-user-ID file, all members stopped, `SIGKILL` 2 s into the `write()`) | A, devel | Gone after **4.1 s**; devel **28.0 s** |
| `interrupt_mounted.py signal setid`; `silent-usr1 setid fsync osync append` | A | A handled signal: the `write()` returns 1,048,576 once the members resume. Killed: call left 4.1 to 9.1 s, process gone 4.1 s (`setid`), 34.4 to 39.6 s (the other three) |
| Mounted append tests: `test_k129_dead_appender` (`EIO` after 30.0 s; 34.3 s of 40), `k129_idle_appender` (20.5 of 30), `k137_foreign_hold` (23.2 of 35; one abandon per waiter, then probes only), `k137_shared_append`, `k188_held_append` (3 rows), `k191_late_reserve`, `k191_failed_append`, `k171_halted_leader_abandon`, `k42_peer_stop_open` | A | PASS, each within its row |
| `make test` through `scripts/make_test_summary.sh`, 8 jobs | A, then B | First on A: 3 FAIL, two of them this branch's (`test_wb_runtime.py` lacked a stub, `test_stage3_h_correlation.py` named the old write-entry parameter; fixed in `86101bc62`). Then on A and on B: 768 commands, 1 FAIL (`test_txn_stack_frames.py`, devel's too), 11 NOTRUN (RDMA, cluster scripts), `test_snap_import_pump` 5.8 s of 5 |
| The 52 Python harnesses that name a function this follow-up touches | A | PASS |
| The 45 `test-long` rows whose components are the client's write path, 8 slots | A | 41 PASS in the pool; `test_b6_unavailable.py` full and three of `test_k122_same_chunk.py` (1 s latency bound) FAIL in the pool, all PASS alone. Alone over their rows: `test_k131_rename_open.py` 154 s of 30 (devel 152 s), `test_stop_progress.py` 53 s of 20 (devel 54 s). Over their rows in the pool and not rerun alone: `test_k192_mknod_burst.py`, `test_k142_ordered_wait.py`, `test_k122_same_chunk.py` `multi2` and `multi8`, `test_k201_mounted.py dropped`. One pass cut at the 300 s limit left two dead mounts, unmounted by hand |
| TSan 37 and ASan/UBSan 42 client entries (`EFS_SAN_ONLY`) | A | PASS |
| `test_k171_buffer_admission.py`: TSan 20 runs, ASan/UBSan | B | PASS (the harness holds devel's race fix and this branch's cases) |
| `pool_mutants.py "identity:" "REPORT:"`, then `"step 3:" "entry:"`, then the `admission:` ones changed here | A | 58 of 58, 44 of 44 and 6 of 6 killed (the sets overlap) |
| `interrupt_mounted.py slow-usr1 fsync`, one run | B | The call left after 28.0 s, the process was gone after 48.2 s |
| `test_b6_unavailable.py` full beside 16 busy loops and a disk writer, one run each | B, devel | PASS 120 s, PASS 147 s. Its one FAIL above (in the pool, tree A: an unlink on the full member freed 69,632 bytes, not 65,536) is not attributed |
| Mac: `make docs-check`; code graph rebuild and `test_code_graph.py`; changed Python files under 3.9.6 | B | PASS |

Gate time: `tests/test_make_test_recipe.py` 1,690 of 1,750 s, 60 s free. Logs: `/Users/mike/efs-artifacts/k171-step3-20261201/rulings/` (`SHA256SUMS` `5a85b1ca2278a6b8`). Six patterns of `pool_mutants.py` and one of `held_unit_mutants.py` do not match their sources on devel either (not run).

Reproduce, in a built tree (`make -j16`, `make tests/faults/efsd tests/faults/symlink-replay-client efs-mgmt`), the last mounted row as a non-root user:

```
python3 tests/test_k171_cap_removed.py stopped         # also slow, slowroom, onedown
python3 scripts/evidence/k171/interrupt_mounted.py $PWD silent setid
python3 scripts/evidence/k171/pool_mutants.py "step 3:" "entry:"
EFS_TEST_TARGET=test EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh
```


## 50. Step 3: slow report cases, chmod resends, first uploads, a killed process (Dec 1)

Purpose: K171/K172, D64: wave 204's gate result and the rulings on section 49. Branch `claude/k171-step3`. Where this section differs from sections 48 and 49, this one holds. Head `cc2ed0598` (devel `f6776ed5b` merged); client sources unchanged from `008a96ae3`. Verdict: **PASS for what ran on the cases of the rulings, with three exceptions: the record-lock condition of the killed process is NOT MET (K226); the bytes a killed process had written do not reach the store by themselves after a silence longer than 30 s (FAIL on devel and on the head); and on such a cluster the head leaves more files in that state than devel (11 of 40 against 2).** NOTRUN: `make test-all` as one run on the final head, the gate hosts, gcc 11, RDMA, a cluster across hosts, a mount run by root. [Runs of section 50](#runs-of-section-50).

**Corrects section 49:** its "killed writer gone after 28.3 s" (silent cluster) timed a writer that had no bytes of a returned `write()`, so it measured that `write()` alone and no exit flush; the case was changed (`e4af2ae20`) and the figures below replace it.

### What changed

| Commit | Change | What a caller sees |
|---|---|---|
| `5f7fe710e` | The receipt lookup after an unanswered `REPORT` ends where that `REPORT`'s wait does | A `close()` whose `REPORT` gets no answer fails after 30 s, not 60 s: the cause of the five `test_k122_late_report.py` cases at 76 s (a wait in series from section 48, not the extra `REPORT`) |
| `7806827dd` | One wait over the resends of one `SETATTR` | Only a call inside a wait scope: the set-ID removal of a non-root `write()`. It ends 30 s after the last progress, not up to 8 x 30 s. `chmod()`, `chown()`, `utimens()`, `truncate()` are unchanged |
| `d4251e96f` | A cached body's first acknowledged `PUT` renews the cache-room wait, once until that body commits | A `write()` queued for room behind another thread's drain is no longer refused while first uploads keep arriving |
| `e47a7704e` | A `SIGKILL`ed process's exit `FLUSH` is answered before the flush | Below |

### A killed process (what changes, in POSIX terms)

- **Which calls.** None that a process can observe: only the `close()` the kernel makes for a process that exits because of `SIGKILL` (`kill -9` and the out-of-memory killer). The mount reads `/proc/<caller>/stat` and answers first only when the task is exiting (`PF_EXITING`) and its exit code is the bare signal 9.
- **Unchanged.** A normal exit, `exit(9)`, `SIGTERM`, every signal that dumps core (`SIGSEGV`, `SIGABRT`, ...: exit code has the core bit, or, with core dumps off, is that signal's number), and every explicit `close()`, one that a `SIGKILL` lands in included (it waits as before). When a normal `close()` or exit has returned, another mount reads the bytes, as before.
- **A second process, another mount.** `waitpid()` returns the killed process at once; its bytes may become visible later than that, and a later `write()` by another mount to the same bytes, made in that gap, can be overwritten when the killed writer's bytes are published. Before, the same order needed a failed `close()`.
- **Not lost by this change.** The flush that ran before the reply runs after it, on the same worker, without the file handle. If it fails (no answer for 30 s) it logs `flush-meta stage=behind ino=...`; the bytes stay dirty in the mount and the inode's error state is as after a failed `close()`. **Nothing retries them on its own**: they are published by a later `fsync()` or `close()` of that file on this mount, by memory pressure or by the unmount (below; devel behaves the same after its failed exit `close()`). If the file was unlinked and removed meanwhile, its unpublished bytes are dropped: nothing can read them.
- **One difference in errors.** A descriptor that shares the killed process's open file description (inherited over `fork()`) can be told a write-back error that the killed process's `close()` would have taken. Other `open()`s of the file report what they reported before.
- **Bounds.** One flush per file; a second exit `FLUSH` of the file (several descriptors, `dup()`, `fork()`) is answered at once and gets one more pass. At most a quarter of the mount's workers run such flushes at once, never more than 8, and none with fewer than 4 workers (8 with the default 32); further exit `FLUSH`es wait as before, so a process killed with many dirty files on a silent cluster still waits.
- **Where it stays as before.** The caller is not visible in the mount's pid namespace (pid 0), its `stat` cannot be read, or the mount may not `ptrace`-read it (the kernel then shows exit code 0: a mount running as an ordinary user and another user's process). Measured with one user for mount and writer; a root mount was not run.

### Condition not met: record locks

The ruling's condition (a killed process's record locks are released before or with the early reply) **is not met: the reason is K226**: on this branch, as on devel, no `close()`, exit or `kill -9` releases a `fcntl()` record lock, so this change moves no lock release (drivers: `scripts/evidence/k171/lockwait.py`, `scripts/evidence/k171/lockprobe.py`). K226's release at `FLUSH` is on another branch; where both are present, the early reply's path has to run it before it answers, and a lock holder killed on a silent cluster then waits for that release's own bound. **Met since the merge with K226's first piece: [section 51](#51-step-3-on-wave-213-the-early-reply-releases-record-locks-the-replay-trace-dec-1).**

### Cache room: the bound

At most one renewal per cached body (its first acknowledged `PUT`) plus one per commit that returns a body's room. A body that failed its `REPORT`, is dirtied again and uploaded again renews nothing. Calls admitted before a head waits, and write-back jobs they queued, can still add bodies while it waits (they allocate without a reservation); no new reservation is granted then, so that set is finite. The ruling asked to close this if it could be; it is not closed. The replay after a refused `REPORT`, not traced here, is traced in [section 51](#51-step-3-on-wave-213-the-early-reply-releases-record-locks-the-replay-trace-dec-1): it cannot renew again. Unit cases show each claim with a mutant of the code; they were not run against `980a7c1c2` or `b037ff4b0` themselves.

### `chmod()` and `utimens()` on a silent cluster

`scripts/evidence/k171/setattr_silent.py <tree>`, `xorinox`, one run per build (devel `e7c7a374f`, head), all members stopped: `chmod()` returned `-1 EIO` after **35.09 s** and `utimens()` `-1 EIO` after **44.64 s**, the same to 0.01 s on both. Neither call takes a wait scope, so this change does not reach them. The one scoped caller is the set-ID removal inside a `write()`: its resends now share one wait. A resend answered `EBUSY` records no progress; by reading, the last send can begin just before that wait ends and gets its own `B`, so the bound there is about 60 s at most (`tests/test_k171_setattr_wait.py` holds the cases; this corner was not run mounted).

### Measured, killed processes

`xorinox`, devel `e7c7a374f` against the head's product code (client sources of `008a96ae3`); `gone` is from the signal until the process can be waited for, `visible` until the second mount reads exactly the bytes written (looked for only while the members answer).

**The two series the ruling asked for, 5 runs each, seconds:**

| Case | devel | head |
|---|---|---|
| Silent cluster, `kill -9` of a writer blocked in `write()` for cache room, with bytes of a returned `write()` (`test_k171_cap_removed.py stopped`): gone | 56.03, 58.04, 56.03, 56.02, 58.05 | 26.59, 26.59, 28.15, 26.59, 26.59 |
| `PUT`s answered after 20 s, `kill -9` in `fsync()` after a handled signal (`interrupt_mounted.py <tree> slow-usr1 fsync`): the call left the kernel | 18.09, 28.01, 18.08, 28.00, 28.00 | 19.60, 28.01, 28.00, 28.01, 28.01 |
| Same runs: gone | 48.09, 58.01, 48.08, 58.01, 58.01 | 19.60, 28.01, 28.00, 28.01, 28.01 |

- In the first row the killed writer on the head is still running a drain for cache room; it goes when that drain's request in flight ends.
- In each run of the second series, both builds, a new file and then the killed writer's own file were written, synced and read back afterwards.
- The other calls of the `stopped` runs (all `PASS`): blocking `write()` `EIO` after 30.00 to 30.01 s on devel and **30.55 to 30.56 s** on the head, `fsync()` and `close()` 30.00 s against **30.09 to 30.35 s**. The head's calls end `B` after the last advance, not after their start; which advance falls in their first 0.6 s was not isolated.

**Each other case once per build** (`killed_mounted.py`; every run ended 0, both mounts unmounted with exit 0):

| Case | Gone, devel / head | The bytes on the second mount, devel / head |
|---|---|---|
| All members silent, `kill -9`, members back after 5 s | 5.03 / **0.01** | visible 5.25 / 5.63 |
| 20 s `PUT`s, `kill -9` | 20.01 / **0.01** | when gone: the bytes / **an empty file**; visible 20.24 / 20.37 |
| same, three descriptors and a forked child, group killed | 20.02 / **0.01** | when gone: the bytes / **empty**; visible 20.24 / 20.35 |
| same, `O_APPEND`, `kill -9` | 20.02 / **0.01** | when gone: the bytes / **empty**; visible 20.26 / 20.41 |
| same, `kill -9` inside an explicit `close()` | 18.02 / 18.01 | when gone: the bytes, both |
| same, `SIGTERM`; `SIGABRT`; normal exit (two runs) | 20.02 / 20.02; 20.35 / 20.29; 20.02, 20.02 / 20.01, 20.02 | when gone: the bytes, both |
| same, file unlinked before 24 MiB of writes, `kill -9` | 30.01 / 0.01 | stores 6 MiB before the writes, 7 MiB 45 s after the kill, both |
| Silent, `kill -9`, **members back after 45 s** | 30.01 / 0.01 | **not visible after 170 s, both**; visible after `fsync()` on the first mount |
| same, then the first mount unmounted (70 s later) | 30.01 / 0.01 | not visible after 70 s, both; the unmount ends 0 (0.27 / 0.22 s) and the second mount reads the bytes |

**40 dirty files, silent cluster, `kill -9`, members back after 70 s** (case `many`, two runs per build):

| | devel | head |
|---|---|---|
| Gone | 71.06, 71.03 s | 70.84, 70.88 s |
| Files not visible 130 s after the kill | **2 of 40, both runs** | **11 of 40, both runs** |

In the head's second run (files 0 to 10 left) the mount log shows why: about 30 s after the kill the eight flushes behind early replies (files 0 to 7) and the ninth file's waiting `FLUSH` fail together; the exit goes on, one more file goes behind and the next waits, and both fail about 60 s after the kill; the rest succeed once the members answer. Only two failed then because, by the order of the log lines, one place behind was free when the ninth file's wait ended and the other seven freed about 0.1 s later. So **on a silent cluster each 30 s fails up to nine files where devel fails one**: nine in the first 30 s here and one to nine in the second, by which flush ends first (10 to 18 files for this silence; 11 measured, both runs) (devel's second run: file 0 fails about 30 s after the kill, file 1 about 60 s after it). The failed files' bytes stay dirty on the mount, and `fsync()` on it published each file that was tried (the first four).

**So the ruling's check, that bytes written before the kill reach the store once the cluster answers, holds for a silence shorter than the flush's 30 s and not for a longer one, on devel and on this head: past it nothing on the mount retries by itself.**

### Limits

- Record locks (K226), above.
- `O_APPEND` rounds (ruled Dec 1: no count). A `write()` waits while other descriptors keep taking the file's publication units; nothing orders the descriptors, so one can be passed over for as long as the others advance (the gap [K211](../k/K211.md) has between a writer and an appender). It ends `B` after the last advance of anything it waits on (`tests/test_append_reserve_budget.py`: refused rounds go on past 400 while their flushes advance, then end `B` after the last advance, or `B` after the start when none does).
- Nothing retries a failed flush behind an early reply, and on a silent cluster each 30 s fails up to nine of a killed process's files (above).
- `fsync()`, `close()` and the blocking `write()` of the silent-cluster case end up to 0.56 s later than on devel (above).
- A killed writer that is running a drain for cache room stays until that drain's request in flight ends (below).
- The out-of-memory killer's signal is `SIGKILL`, so by reading it is covered; not run. A core-dumping signal waits as before (`SIGABRT` run below).
- NOTRUN: a mount run by root, a writer of another user, gcc 11, `make test-all` as one run, RDMA, a cluster across hosts.

### Runs of section 50

`xorinox` and `intel2`: Rocky 10.2, gcc 14.3.1, x86_64, `xorinox` with Python 3.12.15 and 16 CPUs; three members and the mounts on one host, TCP over loopback, buffered; source copied with `git archive`. Binaries (`sha256`, first 16): series on `xorinox`, head `efs-fuse` `c6361423e56d123f`, `efsd` `18951bc24bd8afa8`; devel `e7c7a374f` `bfdeeb22ef2cd585`, `f6ba4606bd70e0eb`; control without the first-`PUT` renewal `efs-fuse` `cd31ba0040eaafe2`; final head `efs-fuse` `c26c11b3a8b10ea2`, `efsd` `6912ded399c4b447`.

| What | Tree | Result |
|---|---|---|
| `test_k171_cap_removed.py slowqueue`, 5 runs: two writers, the second queued behind the first's drain (8 s `PUT`s) | head | PASS 5 of 5, every `write()` returns its count: first writer done after 54.20 to 70.26 s, second 76.42 to 136.23 s; longest `write()` 54.18 s |
| the same with the first-`PUT` renewal taken out of the source | control | FAIL, as required: the first writer `EIO` after 38.13 s, 1 run |
| `test_k171_cap_removed.py stopped`, 5 runs; `interrupt_mounted.py slow-usr1 fsync`, 5 runs; `killed_mounted.py` groups; `setattr_silent.py` | head, devel | above |
| Unit and harness tests of every test file this branch changes, `test_k171_*`, `test_append_*`, 8 at a time | `4bf82639b` | 59 of 59 PASS |
| Mounted: `test_k129_dead_appender`, `test_k137_foreign_hold`, `test_k171_halted_leader_abandon`, `test_k191_late_reserve`, `test_k171_idle_kick`, `test_k171_cap_removed.py` `stopped` and `slow` | `4bf82639b` | PASS (`idle_kick` first ended 1 at setup, its fault client not built; PASS once built) |
| Mutants: `pool_mutants.py` `step 3:`, `entry:`; then `identity:`, `REPORT:`, `writeback:`, `admission:`, `lookup:`, `K171: drain:` | `4bf82639b`, second set with `d98ecab42` | 63 of 63 and 112 of 112 killed. Two patterns this branch had outdated are fixed in `d98ecab42`; six whose pattern does not occur exactly once, on devel either, were left out |
| `held_unit_mutants.py` and the gate test `test_k171_unit_gate.py`, both in the versions of branch `claude/k171-unit-gate-wake` (`c0be68143`, not on this branch) | `4bf82639b` | 33 of 33 killed; the test's binary 112,000 runs, 32 at a time: 0 failed |
| TSan 22 entries; ASan/UBSan 24 entries (`EFS_SAN_ONLY`: those whose test this branch changes, and `k171_*`) | `4bf82639b` | PASS |
| `make test-all` through `scripts/make_test_summary.sh`, 8 jobs, devel's rows of `e7c7a374f` | `008a96ae3`, devel `e7c7a374f`; `intel2` | head 995 commands, 3 FAIL, 11 NOTRUN, 17 over their rows, 1,149 s; devel 992, 2, 11, 15, 1,133 s. FAIL on both: `test_txn_stack_frames.py` (gcc 14), `test_u4_wait_queue.py` (this run put `TMPDIR` inside the tree). Head only: `test_append_stage_order.py`, stale substitutions of this branch, fixed `a543e31aa`, PASS |
| `test_b6_unavailable.py` full, in a pool of the long rows, 10 runs per build | same, `intel2` | PASS 20 of 20. The one failure of section 49 (an unlink freed 69,632 bytes, not 65,536) did not recur under this load, which is lighter than the full gate; not attributed |
| `tests/test_make_test_recipe.py`, `test_sanitizer_run.py`, `scripts/gen_settings.py --check` | `4bf82639b` | PASS; budgeted gate 1,614 of 1,750 s |

**Gate times.** The five `test_k122_late_report.py` rows (70 s), `intel2` pool, head: 43.9 to 46.3 s (devel 43.8 to 45.0): the 76 s of wave 204 was the receipt lookup's wait in series (`5f7fe710e`). `test_k129_dead_appender.py` (40 s) takes about 4.6 s longer than devel, and `4aebc428b` is the commit: at its parent the second mount's `write()` is refused after 25.9 to 26.1 s (test 29.1 to 30.1 s), at it after 30.0 s (33.2 to 34.1 s), 3 runs each.

**Over devel's present rows** (wave 212), head only, in the pool run above: `test_k128_utimens_writer.py` 22.1 of 20 (alone, 3 runs: 13.3 to 14.5, devel 13.6 to 14.2), `test_k22_snapshot_import.py` 161.8 of 153.5 (alone 108.3 to 137.5, devel 109.0 to 110.5), `test_pub_unit_forward_abort.py` 8.8 of 7.75 (alone 4.0 to 5.6, devel 4.3 to 5.2). Over their rows on both builds there: `test_b_geometry.py` `grow-a`, `grow-b`, `test_k131_rename_open.py`, `test_stop_progress.py`, `test_k22_leader_admission.py`, `test_k96_status_slots_live.py`, `test_ao_readdir_live.py`, two `test_k122_same_chunk.py`, `test_query_delta`, `test_query_disk_io`, `test_query_dirty_fallback_negative.py`, `test_kv_lsm`, `test_append_transaction`, `test_raft_store`, `test_storage_principles.py`.

Reproduce, in a built tree (`make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client`):

```
python3 tests/test_k171_cap_removed.py slowqueue          # and: stopped, slow
python3 scripts/evidence/k171/interrupt_mounted.py $PWD slow-usr1 fsync fsync fsync
python3 scripts/evidence/k171/killed_mounted.py $PWD silent5 kill term      # then: silent45 abrt exit;
                                                          # exit close dup; append unlinked; many; silent45u
python3 scripts/evidence/k171/setattr_silent.py $PWD
python3 scripts/evidence/k171/pool_mutants.py 'step 3:' 'entry:'
```

The control build takes `efs_buf_pressure_renew(); /* K171/D64` in `src/client/write.c` as `(void)0;`. Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/step3-outcome2/` (`SHA256SUMS` `ea33c5fdc02aba49`, regenerated Dec 1 to include the trial-merge archive `trial-k226.tar.gz`).

## 51. Step 3 on wave 213: the early reply releases record locks; the replay trace (Dec 1)

Purpose: K171/K172 and K226: the rulings on section 50. Branch `claude/k171-step3`. Two sources: the mounted runs below on `0555e1676` (devel `878f6c814`, wave 213, merged); then wave 214 landed, and `d818f305d` (devel `820c8f033` merged, one harness line) is the source of the gate, the mutants, the sanitizer runs and a repeat of the mounted runs. Where this section differs from section 50, this one holds. Verdict: **PASS for what ran: a `SIGKILL`ed process's record locks are released before its early reply (section 50's NOT MET is met, for K226's first piece), and the killed-process cases give section 50's results. Section 50's other two exceptions stand: after a silence longer than 30 s the bytes a killed process had written wait for a later call (FAIL, devel too), and this step then leaves 11 of 40 files in that state against devel's 2.** `make test-all` on `d818f305d` (`intel2`): 999 commands, 0 FAIL, 11 NOTRUN (RDMA, one valgrind header), 24 over their time budget. NOTRUN besides: gate hosts, gcc 11, RDMA, a cluster across hosts, a mount run by root, and section 50's other mutant sets (`identity:` to `K171: drain:`) on either source; the control without the release line ran on `0555e1676` only. [Runs of section 51](#runs-of-section-51).

### Record locks at the early reply

- `ll_flush_run` runs K226's release (`efs_fuse_plock_flush`) before the early reply, while the file handle is still the request's. `tests/test_k171_exit_flush.py` and `tests/test_k226_record_lock_release.py` hold the case, the second with a mutant that drops the release.
- **The order this gives, accepted (Dec 1):** the locks are released with the early reply, before the killed process's bytes are published, so a process on another mount that was waiting for the lock can take it and read older bytes; the holder was killed and its unsynced bytes carry no promise.
- **On a silent cluster** the killed holder now waits for the release's own 30 s before it is gone; the early reply does not shorten that. The release is then given up (`flush-lock ... rc=-13`) and K226's remaining limit applies (in the runs below the request was applied when the members resumed, and the waiter got the lock).

### Cache room: the replay trace

**A replay after a refused `REPORT` cannot renew the wait again**, so the set of renewals under a waiting head is the finite one, accepted with this count (Dec 1): at most one renewal for each body cached when the head's wait began or stored afterwards by a call admitted before it, plus one for each commit of a record.

By reading, with a name-level call graph over `src/client` on `0555e1676` merged with `claude/k225-patched-image` `353a02897` (no conflict), and again on `d818f305d` ([`reach.py`](../../../scripts/evidence/k171/reach.py) `d818f305d`: no root reaches `dcache_take`):

- A body renews at its first acknowledged `PUT` (`dcache_body_first_put`). Only `dcache_take` clears that mark, and only when the entry holds no body.
- `dcache_take` is reached from `write()`, from the write-back and `PUT`-pool jobs a `write()` queued, and from the append commit inside a `write()`; every `write()` takes its reservation (`fuse_write_admit`) before it stores. The flush pipe shares the `PUT` pool, but its jobs are marked `flush_put` and return after the `PUT`, without storing.
- No path leads to it from `stale_repull_replay`, `dcache_replay_stale_ex` or `replay_span_without_body`. A replay uploads through `dcache_put_now`: a marked body renews nothing; an entry whose body went before any `PUT` of it was acknowledged can spend that body's one renewal, not a second.
- The two places that put a body back after a failed flush `PUT` assign it without clearing the mark.
- K225's change (the whole-image base chain and `dcache_cycle_sent`) adds no way to store a body.

No mounted case drives a replay under a waiting head.

### Files behind a killed process (not changed here)

After 70 s of silence and `kill -9`, files not visible on a second mount 130 s later: devel **2 of 40**, this step **11 of 40** (again on `0555e1676` and `d818f305d`: files 0 to 10). Their bytes stay on the mount, and an `fsync()`, `close()`, memory pressure or the unmount publishes them (measured: `fsync()` on each of the four tried, the unmount in the one-file case; `close()` and pressure by reading). Ruled Dec 1: a retry of a failed flush behind, hung on the next answered metadata exchange, is its own piece after this one and no condition of it.

### Wave 214 merged

K225 merged without a conflict, and `tests/test_k38_stale_span_replay.py` then failed to link (`efs_buf_pressure_renew`): K225's version of that harness takes the real `dcache_note_committed`, which on this branch renews the cache-room wait. `d818f305d` adds the substitution that drops the call. The replay trace above holds on `d818f305d` (same graph, same result).

### Runs of section 51

`xorinox` (Rocky 10.2, gcc 14.3.1, x86_64, 16 CPUs, Python 3.12.15), three members and the mounts on one host, TCP over loopback, buffered; source copied with `git archive`. `0555e1676`: `efs-fuse` `dcefd7c7f84bfcdf`, `efsd` `8db6225cc3b2bf31`; control, the same tree without the release line before the early reply: `efs-fuse` `cb2e3be8160bd4f7`.

| What | Result |
|---|---|
| `test_k226_lock_release_mounted.py`, 20 rounds, on one mount and across two | PASS: 200 of 200 granted (close, second descriptor, `dup()`, exit, `kill -9`), at most 11 ms |
| the same, control, 3 rounds, 5 s wait, report mode | `kill -9`: 0 of 3 granted on each mount (6 of 30 blocked), as required; the other 24 granted |
| `killed_holder.py <tree> 5 45`, then `45 45`: lock holder with 98,304 unflushed bytes, `kill -9`, all members silent | members back after 5 s (1 run): gone 5.07 s, second mount has the lock at 5.09 s and reads the 98,304 bytes. Back after 45 s (3 runs): gone 30.00 to 30.01 s, lock at 45.12 to 45.13 s, **reads 0 bytes** |
| `test_k171_cap_removed.py stopped`, 5 runs (section 50's head in brackets) | PASS 5 of 5; the killed writer gone after 26.39, 26.54, 26.59, 26.59, 28.76 s (26.59 x 4, 28.15); blocking `write()` `EIO` after 30.36 to 30.56 s (30.55 to 30.56); `fsync()` and `close()` 30.09 to 30.75 s (30.09 to 30.35; 30.75 also occurs in `log/stopped-h-1.log` among section 50's logs, an earlier head of this branch) |
| `interrupt_mounted.py slow-usr1 fsync fsync fsync`, twice | the call left the kernel and the process was gone together after 18.06, 18.03, 18.04, 28.01, 28.01, 18.03 s (section 50's head 19.60, 28.01 x 4; one `PUT` round or two, as on devel there); each run's later files written, synced and read |
| `d818f305d`: `test_k226_lock_release_mounted.py`, 20 rounds; `killed_holder.py <tree> 5 45` (1 run) | PASS, 200 of 200 granted, at most 15 ms; back after 5 s: gone 5.08 s, lock 5.10 s, reads 98,304 bytes; after 45 s: gone 30.00 s, lock 45.12 s, reads 0 bytes. `efs-fuse` `7d285eb901340ffe`, `efsd` `183600ec82360a3d` |
| `d818f305d`: `stopped`, 5 runs | PASS 5 of 5; gone 26.38, 26.59, 28.15, 28.75, 28.76 s; blocking `write()` `EIO` 30.36 to 30.56 s; `fsync()` and `close()` 30.09 to 30.77 s |
| `d818f305d`: `interrupt_mounted.py slow-usr1 fsync fsync fsync`, twice | call left and process gone together after 28.01, 18.04, 18.08, 28.00, 28.00, 28.01 s; each run's later files written, synced and read |
| `test_k226_record_lock_release.py --mutants`; it and `test_k171_exit_flush.py` under TSan and under ASan/UBSan (Mac) | 21 of 21 killed; PASS |
| `d818f305d`: `pool_mutants.py 'step 3:' 'entry:'`; `held_unit_mutants.py` | 63 of 63 and 33 of 33 killed. Of the script's 423 patterns 6 do not occur exactly once (section 50's six) |
| `d818f305d`: `tests/sanitizer_check.sh` with `EFS_SAN_ONLY`: the entries whose test this branch changes, `k171_*`, `k226_*` | TSan 23 of 23, ASan/UBSan 25 of 25 PASS |
| `d818f305d`: `make test-all` by `scripts/make_test_summary.sh`, `intel2` (Rocky 10.2, gcc 14.3.1, 8 CPUs), `EFS_TEST_JOBS=8` | 999 commands, 0 FAIL, 11 NOTRUN (10 want an RDMA device, 1 the valgrind header; so `STATUS INCOMPLETE`), 24 over budget, 2 host limits, 1126 s. On `0555e1676`: 997, 0, 11, 23, 2, 1133 s |
| five of that gate's rows over budget, alone, 3 runs each, alternating with devel `820c8f033` on the same host (seconds, head / devel, row) | `k122_same_chunk` 11.1 to 11.8 / 11.8 to 12.0, 13.5; its `4k-same` 8.2 to 8.4 / 8.3 to 9.0, 9; `k138_split_admission` 7.2 to 7.6 / 7.2 to 8.5, 8.75; `k128_utimens_writer` 13.6 to 13.9 / 13.2 to 13.7, 20; `k225_patched_image` 8.5 to 8.7 / 8.7 to 8.8, 8.25 (**over alone on both**; the row was measured on `fcstor004`) |
| the same, `test_w166_authority.py` | first 3 runs each 10.9 to 11.0 / 10.1 to 10.2 (devel's after the head's, once its `efs-bench` was built); then 8 alternating runs each 9.7 to 11.1, median 10.6 / 9.7 to 11.4, median 10.8: no difference; row 10, over alone on both |
| the other rows over budget in that gate, not timed alone | `b_geometry` `grow-a` and `grow-b`, `k131_rename_open`, `stop_progress`, `k22_leader_admission`, `ao_readdir_live`, `k96_status_slots_live`, `kv_lsm`, `append_transaction`, `query_delta`, `query_dirty_fallback_negative`, `query_disk_io` `dirty-*` were over in devel pools on this host too; `query_disk_io`, `raft_store` and `storage_principles` are over rows wave 213 lowered. `query_disk_io dirty-deep` (1.1 s, row 1) was new in this pool; no server source differs from devel |
| `test_b6_unavailable.py` full with a second 128 KiB file unlinked just before the room case reads `used0` (the forced window), devel `878f6c814` test and the test of `claude/k171-b6-settle` (`5f3045621`, test only, not on this branch), binaries of `878f6c814` | old test FAIL 3 of 3 (`unlink freed 131072 B`); new test passes that check and the mode 3 of 3 (the forced copy leaves out the case's two later writes); new test unforced PASS 3 of 3, 93 to 98 s against a 235 s row |

Killed-process cases (`killed_mounted.py` on `d818f305d`, one run each, as also on `0555e1676`; every run ended 0 and both mounts unmounted with exit 0), seconds, section 50's head in brackets:

| Case | Gone | The bytes on the second mount |
|---|---|---|
| All members silent, `kill -9`, back after 5 s | 0.01 (0.01) | visible 5.49 (5.63) |
| 20 s `PUT`s: `kill -9`; with `dup()` and a forked child; `O_APPEND` | 0.01, 0.01, 0.01 | empty when gone; visible 20.35, 20.34, 20.41 (20.37, 20.35, 20.41) |
| same: `kill -9` inside `close()`; `SIGTERM`; `SIGABRT`; two normal exits | 18.02; 20.01; 20.30; 20.02, 20.02 | the bytes when gone |
| same, file unlinked first | 0.01 | stores 6 MiB before, 7 MiB 45 s after the kill |
| Silent, back after 45 s | 0.01 | not visible after 170.1 s; visible after `fsync()` |
| same, then the first mount unmounted | 0.01 | the unmount ends 0 (0.22 s) and the second mount reads the bytes |
| 40 dirty files, back after 70 s | 70.83 | 11 of 40 not visible after 130 s: files 0 to 10 |

Reproduce, in a tree built as in section 50:

```
EFS_K226_ROUNDS=20 python3 tests/test_k226_lock_release_mounted.py
EFS_K226_REPORT=1 EFS_K226_ROUNDS=3 EFS_K226_WAIT_S=5 python3 tests/test_k226_lock_release_mounted.py   # control
python3 scripts/evidence/k171/killed_holder.py $PWD 5 45                                                  # then: 45 45
```

The control removes the line `efs_fuse_plock_flush(ino, fi); /* K226: a killed ...` from `src/client/efs_fuse/ll_run.c`. The other commands are section 50's.

Logs, outside Git, on the coordinator's Mac: `/Users/mike/efs-artifacts/k171-change1-20261127/step3-merged/` (`SHA256SUMS` `5af0c2121e6cba50`): the `xorinox` run logs, the gate summaries and timings and the solo runs of `intel2`, the Mac checks, and the scripts that drove them. My trees on both hosts are deleted (`PRUNED.txt` lists what went).

## 52. Step 3: a killed holder's flush behind no longer lets the flock go; 64 waiting writers (Dec 1)

**Verdict: item 1 PASS for `flock()` (red to green, mounted); the plain `open()` window stays OPEN. Item 2 FAIL against devel in one cell (NOT fixed here).**
Tested source: `eded1ef5e` code (`efs-fuse` sha256 prefix `7dabfd0dc13a647e`; head before the fix `2b254ce1553041c1`; devel `e6d3a2457` `85f33ffe0da06cd1`), host `xorinox`, 3 daemons, two mounts, TCP, buffered.

### Item 1: POSIX terms
A writes 98,304 bytes with `write()` (all returned), holds `flock(LOCK_EX)`, gets `SIGKILL`; `waitpid()` returns. B on the other mount takes the flock, `pwrite()`s `B`, `close()` returns 0. Before the fix the early reply to A's `FLUSH` let the kernel send `RELEASE`, which released the flock and the lease `CLOSE` while A's flush behind was still running; A's older bytes were then published over B's: both mounts read A's bytes (B bytes 0 of 98,304; no errno). POSIX: B's writes come after A's, B wins. The members' ordering does **not** refuse A's late store (shown by that red run).
Fix: `efs_fuse_flush_behind_ino()` (`write.c`); `efs_open_release_pending_run` answers `EFS_ERR_BUSY` while the inode is in `g_behind`, the owed flock `UN` waits behind the same test (`open_wait_barrier`), the existing 100 ms retained-release worker closes the lease and releases the flock when the flush has ended. No new timer.

| Case (xorinox) | A gone | B gets flock | B bytes read, both mounts |
|---|---|---|---|
| devel, flock / open | 20.01 to 20.07 s | 20.02 to 20.04 s | 98,304 / 98,304 |
| head before fix, flock / open | 0.00 s | 0.02 s | **0** |
| fixed head, flock | 0.00 s | 20.07 to 20.11 s | 98,304 |
| fixed head, plain `open()` (no lock) | 0.00 s | none needed | **0 (still red)** |
| `tests/test_k171_exit_overwrite.py` 3 rounds x 8 files, unfixed / fixed | | 0.02 to 0.04 / 20.07 to 20.21 s | 48 of 48 wrong / 0 of 48 |

**Limit (open):** a second mount that only `open()`s and writes is not gated by A's lease or flock, so nothing on the client of A can hold it. Closing it needs the early reply given up for dirty data, or a server hold of a foreign `OPEN`/write while another session's lease has a flush behind. Same-mount reopen of the file waits (retried until its deadline) while the flush behind runs. Dirty bytes of a dead process whose flush behind failed also stay dirty and may be published later over newer data (pre-existing; the retry piece).

### Item 2: 64 writers waiting for cache room, one process calling `stat()` and `open()`+`read()` on another file
64 writers, PUT 8 s, 32 MiB cache, 32 FUSE workers (idle 8).

| Build | Longest `stat()` | Longest `open()`+`read()` | Writers |
|---|---|---|---|
| devel, 60 s window | 60.00 s | (1 probe) | 5 of 64 finished, rest `EAGAIN`; longest write 68.1 s |
| devel, 30 s window | 59.96 s | | same |
| head, 60 s window | 0.00 s | **106.51 s** | 64 of 64 completed; longest write 98.4 s |

The head is worse than devel here (106.5 s against about 60 s; one probe each, not a series). Cause: waiting `write()` calls hold their FUSE worker as long as the cluster progresses; only the flush behind is capped.
Fix directions, sized: a fixed share of workers kept out of the pool does **not** work alone: an over-limit writer is already on a worker and must wait somewhere, so it either fails (a new `EAGAIN`) or still holds a worker. Parking the request (`ll_write*` returns without replying, copies the up to 128 KiB payload, an executor outside the worker pool retries admission in order and replies; `fi`/handle lifetime and the buffer accounting move with it) is the only one that frees workers, and is the larger change (write path, `ll_run.c`, unit and mounted tests). Not built.

### Not changed, to name
- A waiter renewed by replay PUT acknowledgements is bounded (one renewal per cached body plus one per commit; section 51).
- The lookup memo stays off mount-wide for the whole of a flush behind or a long `write()`; scoping it to the inode is a follow-up.
- Foreign pid namespace: the early path trusts `/proc/<pid>` for the FUSE request pid; the mount can compare `readlink /proc/self/ns/pid` with the namespace of the mount process and, when `/proc/<pid>` is absent or `NSpid` shows nested pids, refuse the early path. Not built.

Reproduce: `python3 tests/test_k171_exit_overwrite.py` (needs `make efsd efs-fuse tests/faults/efsd`); `scripts/evidence/k171/killed_overwrite.py <tree> flock|open`, `scripts/evidence/k171/parked_workers.py <tree>`. Raw logs stay on xorinox `~/efs-k171/log` until collected; NOTRUN: gate hosts, sanitizers on the new code, `make test` on this head.

## 53. Step 3: the plain-`open()` window is step 3's; `max_threads` ends the stall (Dec 1)

**Verdict: the open window is a REGRESSION of step 3 (devel is right, 2 of 2 on xorinox); the worker stall is gone at `max_threads` 128 and 256 (one run each).**
Logs (text, outside Git): `/Users/mike/efs-artifacts/k171-change1-20261127/step3-release-gate/` (`SHA256SUMS` sha256 prefix `9ccb765bd80163b1`). The `xorinox` tree and binaries were removed after the runs (`edelete`); every binary is rebuilt from the commit.

### Plain `open()` after a `SIGKILL`: devel against step 3
Same driver as section 52, mode `open` (`scripts/evidence/k171/killed_overwrite.py <tree> 1 open`), A holds 98,304 dirty bytes, PUTs delayed 20 s, `SIGKILL`; B on the other mount `open()`s with no lock, `pwrite()`s `B`, `close()`s; both mounts read 30 s after the kill.

| Build | A's `waitpid()` returns | B bytes read, both mounts |
|---|---|---|
| devel `e6d3a2457` (2 rounds) | 20.06, 20.07 s | 98,304 of 98,304, both |
| step 3 before the release gate (2 rounds) | 0.00 s | 0 of 98,304, both |
| step 3 with the release gate (`eded1ef5e`, 2 rounds) | 0.00 s | 0 of 98,304, both |

On this kernel the exiting task waits for the reply to its `FLUSH` even with `SIGKILL` pending, so on devel B cannot start before A's flush has ended (its bytes then are older and B's later write wins). The early reply is the cause: A is gone at once and B can store before A's flush behind publishes. So this is not a devel defect, and step 3 may not give the early reply while a foreign `open()` can follow.
What a member could hold, by reading (not built): (a) an `OPEN` for write by another mount waits while another session's lease has a flush behind (the lease `CLOSE` already waits for it since section 52), which needs the member to know the flush is running (a new row or flag set at the early reply) and a hold in the `OPEN` path; (b) A's late store conditional on the generation A last saw, so it is refused once B has stored: the members do not refuse it today (the red runs), and a conditional whole-chunk REPORT is a member change. Either is a server piece; without one, the choice is devel's order (reply after the flush) for a progressing cluster, at the price of a `SIGKILL`ed process staying until its flush ends or gives up.

### Worker threads (item 2)
The mount runs 32 libfuse workers (idle 8, `main.c`); a worker costs a stack mapping and one receive buffer (the mount's `max_read` is 512 KiB, so about 1 MiB or less per busy worker, by reading, not measured) and exits when idle beyond 8. Same cell as section 52 (64 writers waiting for room, PUT 8 s, 32 MiB cache, one prober), head `7dabfd0dc13a647e`, `-o max_threads=N` after the mount's own options (`EFS_K171_MAX_THREADS`):

| `max_threads` | probes in 60 s | longest `stat()` | longest `open()`+`read()` | writers | longest `write()` |
|---|---|---|---|---|---|
| 32 (section 52) | 1 | 0.00 s | 106.51 s | 64 of 64 | 98.4 s |
| 128 | 347 | 0.00 s | 0.03 s | 64 of 64 | 66.5 s |
| 256 | 346 | 0.00 s | 0.02 s | 64 of 64 | 66.5 s |

It holds in this cell, so parking the request is not needed for it. Limit: the workers are not freed, only more of them exist; with more waiting writers than `max_threads` minus a few the stall returns (192 writers at 128 was not run). The bound is the processes and threads that write at the same time, not a time. No kernel limit was in the way (background-request limits apply to async requests; the writes are synchronous). Proposal, not built: default `max_threads` 128 (`main.c`, both places), the flush-behind slots (workers/4, at most 8) unchanged.

## 54. Step 3: the early reply to a killed process's FLUSH is removed; `max_threads` 128 (Dec 1)

**Verdict: PASS for what ran (`xorinox` mounted series, `intel2` `make test` and sanitizer runs below); supersedes the early reply of sections 48 to 53 (their numbers stay as the record of what it did).**
Source `cb2a8c229` (devel `0b52686da`, wave 219, merged after the runs: documents, server and test changes outside the client files; the unit counts were rechecked on the merge). `efs-fuse` built on both hosts from the commit.

### What is deleted
`efs_fuse_flush_early`, `efs_fuse_flush_behind`, `efs_fuse_flush_behind_ino`, the `g_behind` slots and their cap (workers/4, at most 8), `efs_fuse_flush_workers`, the `/proc/<pid>/stat` exit check (`stat_killed_exiting`, `caller_killed_exiting`; the foreign pid-namespace question goes with it), the release gate for the flock and the lease CLOSE in `open.c` (the file is `e6d3a2457`'s again), the early branch of `ll_flush_run` (and with it the lookup-memo hold that belonged to it; the memo is held across `FLUSH` as on devel), `tests/test_k171_exit_flush.py` and its two sanitizer entries (catalogue 116 ASan, 102 TSan), 11 mutants of `pool_mutants.py`, the early-reply case of `test_k226_record_lock_release.py` (the file is devel's again). Source: `write.c` -113, `write.h` -9, `ll_run.c` -10, `open.c` -18 lines. The record locks are released at `FLUSH` after the data, as K226's piece does on devel. Kept from step 3: the cache-room renewal, `SETATTR` waits, stage rounds, and step 2's rule for `write()` and `fsync()`.
`tests/test_k171_exit_overwrite.py` stays as the guard (half the files with `flock()`, half plain `open()`).

### Why
On this kernel the exiting task waits for the reply to its `FLUSH` even with `SIGKILL` pending (section 53: devel `waitpid()` after 20.06 s, second mount reads all of B's bytes; early reply: gone at once, 0 of B's bytes). Stored-data order comes before a prompt kill.

### Results (`xorinox`, 3 daemons, two mounts, TCP, PUTs 20 s unless said)
| Case | Result |
|---|---|
| `test_k171_exit_overwrite.py`, 8 files (4 `flock()`, 4 plain `open()`), `xorinox` and `intel2` | PASS: 0 of 16 reads other than B's bytes; second mount in after 40.1 s (8 exit flushes of 20 s PUTs, two rounds); `close()` at most 0.05 s |
| `killed_mounted.py many` (40 files, members stopped, `SIGKILL`, resume after 70 s), 2 runs | **2 of 40** files not on the second mount after 130 s, both runs (step 3 with the early reply: 11 of 40; devel 2 of 40) |
| `kill`: gone / reach | 20.02 s / 20.24 s; the second mount read the bytes when it was gone |
| `close` (`SIGKILL` 2 s into an explicit `close()`) | gone 18.01 s, reach 18.23 s |
| `dup` (three descriptors and a forked child, both killed) | gone 20.02 s, reach 20.24 s |
| `silent5` (members stopped, back after 5 s) | gone 5.02 s, bytes reach 5.24 s |
| `silent45` (back after 45 s) | gone **30.39 s**, status -9; the bytes were **not** on the second mount 170 s later; `fsync()` on the first mount published them |

### What it costs (the limit, for the row)
A process killed with unflushed data is gone only when its flush ends: 20 s in the 20 s-PUT case, at most B (30 s) after the cluster's last progress on a silent one (measured 30.39 s), and as long as a slow cluster keeps progressing (no total of its own). Step 2's rule (a pending `SIGKILL` ends the waits of `write()` and `fsync()`) does **not** reach the exit `FLUSH`: it has no interrupt watch, on devel either, so only the lack of progress ends it; its error (`EIO`) goes nowhere and the bytes stay dirty until a later `fsync()`, `close()`, memory pressure or unmount (the retry piece). A prompt kill with ordering kept needs a member to hold a foreign write `OPEN` while another session's flush is owed, or the late store made conditional on the generation the writer last saw (section 53): a later piece, not step 3.

### Workers (`max_threads` default 128, idle 8 unchanged)
`main.c`, both places (`efs_fuse_worker_config`, the option string); `test_fuse_workers.py` and `test_fuse_worker_options.py` say 128. Cost measured, 100 writers waiting for room on the first mount (PUT 8 s, 32 MiB cache): threads 14 before, 164 at the end of the 60 s window; resident memory 19 MiB before, 90 MiB at the end, so about 0.7 MiB per parked worker (the writers' own buffers included); the prober's longest `stat()` 0.00 s, `open()`+`read()` 0.02 s over 347 probes; 100 of 100 writers finished, longest `write()` 66.4 s. **Past the limit:** with 192 writers waiting the prober got no answer in the 290 s the run was allowed (the run was killed by its timeout; the leftover `efs-fuse` process was stopped by its pid): the stall of section 52 returns once the waiting writers outnumber the workers, as the limit of a thread count.

### Gate (`intel2`, Rocky Linux 10, 8 CPUs, `EFS_TEST_JOBS=8`, source `cb2a8c229`)
`make test`: 1000 commands, FAIL 2 (1207 s): `test_u4_wait_queue.py` (PASS alone, rerun; it needs the default `TMPDIR`) and `test_k201_mounted.py window tail` (`the hold ended before the look`: PASS 1 of 2 alone on the head; 6 of 6 PASS on the head in a later series against 6 of 6 FAIL on devel `0b52686da` built on the same host, so not caused by this change; cause not looked into). NOTRUN 11 (RDMA, valgrind: host limits). `test_k226_record_lock_release.py` plain, under TSan and under ASan/UBSan PASS; `test_k226_lock_release_mounted.py` PASS (5 s). Sanitizer gate on `cb2a8c229`: TSan PASS (102 run, 0 failed, 812 s), ASan/UBSan PASS (116 run, 0 failed, 620 s). Not run: `make test-all`, gcc 11, RDMA, other hosts.

Reproduce: `scripts/evidence/k171/killed_mounted.py <tree> many | kill close dup | silent5 silent45`; `scripts/evidence/k171/parked_workers.py <tree> <writers> 60` (`EFS_K171_MAX_THREADS=N` for another limit). Logs: `/Users/mike/efs-artifacts/k171-change1-20261127/step3-release-gate/` (sections 52 and 53) and `.../step3-simplified/` (this section; `SHA256SUMS` sha256 prefix `fe3d07c59c1890cf`). The `xorinox` and `intel2` trees are removed after the runs.

## 55. Step 3 review round: `write()` errno and D53, fail times, 192 waiting writers (Dec 1)

**Verdict: PASS for what ran (`xorinox` mounted cases, `intel2` gate).** Source `c2905c544` and its commits `c4d3005b1`, `5aaff851b` on devel `05aab9b0c`. Logs (text, outside Git): `/Users/mike/efs-artifacts/k171-change1-20261127/step3-review3/` (`SHA256SUMS`, prefix below); the host trees are removed.

### 1. `write()` and `EBUSY`; the call's bytes
`write()` has no `EBUSY`. Three sources, and whether the call's bytes are in the cache when the error is returned:

| Source | Bytes in the cache? |
|---|---|
| `efs_client_report_admit` `BUSY` (`efs_fuse_write_pass`, top) | no: it runs before any store |
| `fuse_unit_begin` `-EBUSY` after 8 rounds | no: it runs before the store |
| `efs_wb_enqueue_owned` `BUSY` (room wait) in `efs_fuse_write_buf_store` | **yes for the pieces before it**: a multi-chunk request stores its whole-chunk pieces in the cache first, a later piece's failure returned the error (D53: a later flush stores bytes of a `write()` that returned -1) |

Fix: the failed request reports the exact prefix of the pieces stored (`left < size`: a short count, as for a refused gate before); a piece is one chunk at most, so a refused piece took none of its bytes. The fallback that bounced the rest of a request after a failed full-chunk store (it could store a multi-chunk run in part) is removed: the loop takes the rest piece by piece. Then `fuse_write_errno` maps `EBUSY` to `EAGAIN` and so, on a blocking descriptor, to `EIO` (`EAGAIN` stays for `O_NONBLOCK`). `test_write_gate_refusal.py` models it (case 12: two pieces stored, the third refused: 32 of 37 bytes, `rc == 32`; before the change `rc == -EIO` with 21 bytes stored, the case the old test pinned); the appending modes expect the prefix too (they returned `EIO` with 16 bytes cached). `test_write_privileges.py`'s `EBUSY` mutant also drops the new mapping. Mounted (`stopped`): the failed blocking write's piece is not on the second mount after the cluster is back (74 calls returned, 9,699,328 bytes read, none of the failed call; every piece a hole or its own marker). The prefix branch itself has no mounted case (a mounted case needs a refused enqueue after a stored piece); the unit harness is its test.

### 2. Fail time on a silent cluster, measured (`stopped`, members `SIGSTOP`ped, 32 MiB cache)
| Call | Result |
|---|---|
| `O_NONBLOCK` write() | `EAGAIN` after 30.01 s |
| blocking write() | `EIO` after 30.56 s |
| `O_APPEND` write() (fresh file, default cache) | `EIO` after 30.00 s |
| `fsync()` | `EIO` after 30.15 s |
| `close()` | `EIO` after 30.15 s |
| `close()` behind a drain | `EIO` after 30.10 s (30.09 s in the run before) |
| writer in a write() killed 2 s into it | gone after 57.13 s (56.56 s before): its exit `FLUSH` waits its own B after the write's wait ended, as devel does |

None is near 60 s; the test now asserts 28 to 34 s for every call but the kill. Not measured: an `O_APPEND` write behind an identity or owed-abandon wait, a wait after the write-back admission line or a publication slot on a file with other work in flight (the by-reading cases of the review).

### 3. 192 waiting writers, devel against the head (same host, PUT 8 s, 32 MiB cache, 100 s)
| | devel `0b52686da`, `max_threads` 32 | head, `max_threads` 128 |
|---|---|---|
| prober's `stat()` in flight | 107.0 s (no answer through the window) | 105.8 s (no answer through the window) |
| writers | 70 failed `EAGAIN` (first at 30.0 s, last at 90.0 s), 122 of 192 wrote everything | none failed, 192 of 192 wrote everything, longest `write()` 105.8 s |
| mount threads / resident | 13 to 93 / 19 to 91 MiB | 13 to 189 / 16 to 101 MiB |

The store was not silent: every fragment `PUT` was answered after 8 s, so uploads and room kept coming (no writer of the head left at 30 s; in the `stopped` case, on a silent cluster, the same kind of writer leaves at 30 s). Past the limit the head is no worse than devel and its writers complete; the limit is: waiting writers beyond the workers hold them all, other calls on the mount wait as long as the writers wait. The next piece is "a waiting write does not hold a worker" (parking the request; design not written). The renewal on a body's first acknowledged `PUT` (`efs_buf_pressure_renew`) is the review's candidate only for a silent store; it is not what held these writers (it needs an acknowledgement). Tying the renewal to room freed was not changed.

### Reproduce
`python3 tests/test_k171_cap_removed.py stopped`; `python3 tests/test_write_gate_refusal.py`; `scripts/evidence/k171/parked_workers.py <tree> 192 100` on a head and on a devel tree. `make test`, TSan and ASan on `c2905c544` (`intel2`, 8 jobs): `make test` 1005 commands, FAIL 1 (1157 s): `test_u4_wait_queue.py` with the run's `TMPDIR` (PASS alone, default `TMPDIR`; the same as in section 54), NOTRUN 11 (RDMA and valgrind, host limits); TSan PASS (103 run, 0 failed, 777 s); ASan/UBSan PASS (117 run, 0 failed, 605 s). `SHA256SUMS` prefix is `76c5247d0446e8dd` (the sums file covers the `intel2` outputs too).

## 56. Follow-ups on devel `fde2d658a` (Dec 1)

**Verdict: PASS for what ran (Mac sliced harnesses, `xorinox` `stopped`); `make test` on `intel2` below. Not built: the mounted case that takes the prefix path.** Branch `claude/k171-followups`, source `868fe7044`.

| Item | Change |
|---|---|
| 1. `EBUSY` at a client stop | `ll_write`, `ll_write_buf`, `ll_flush`, `ll_fsync`, `ll_setattr` (ftruncate, chmod, utimensat) and `ll_fallocate` reply `EIO` when `efs_stop_mutation_enter()` fails; a `FLUSH` of a descriptor opened read-only replies 0 (nothing to flush). Still `EBUSY` at a stop, not changed: mkdir, unlink, rmdir, symlink, link, open, mknod, create, setxattr, removexattr (each has `EIO` in POSIX but `EBUSY` is listed for unlink/rmdir only). `write()` and `close()` have no `EBUSY`; `ENOTCONN` is a socket error and not listed for a regular file. Nothing was cached at that point. |
| 2. `O_SYNC`/`O_DSYNC` (rewritten for [D93](../decisions.md), [K252](../k/K252.md)) | An `O_SYNC` or `O_DSYNC` `write()` is `write()` followed by `fsync()` of the file: `efs_fuse_sync_write_result` returns the sync's errno when the sync fails (`-1 EIO`, `ENOSPC` on a full store) and never a count for bytes not proven stored. The bytes stay in the cache unstored: `read()` on that mount shows them, a later `fsync()` or `close()` retries them and returns 0 only if they are then stored; bytes the members refuse for good are discarded as D86 says. A shared-mode call is unchanged (it publishes before it returns and discards on failure). Was (Dec 1, `683301de8`): the failed sync returned the count and re-armed the descriptor's error for the next `fsync()` or `close()`, because D53 was read as forbidding stored bytes behind an error return; D93 says that reading of `write()` was the coordinator's, not the user's. Red before: `tests/test_k252_mounted.py`, `odsync-direct`, returned 4096 on devel. Unit: `test_write_budget.py`. |
| 3. U1 callback | `efs_fuse_write_store` is the ordinary write callback, selected by `main.c` only under `EFS_FAULT_U1_PATCH_REFUSE`: fault-test only; its multi-chunk failure can leave cached chunks, the production callback reports the prefix. Stated in its comment. |
| 4. `stopped` test | Asserts the failing call's own time (`last`, not the loop), that one `fsync()` succeeded, that every returned write is on the second mount (pieces 0 to done-1 equal their markers) and that nothing of the failed call is; docstring corrected. |
| 5. Clean-up | `append` parameter and its dead branches removed from both stores (`fuse_append_prepared` takes `O_APPEND` earlier); the stale bounce-the-rest comments removed; a short write is logged (`short write: the stored prefix is the count`). Harnesses `test_write_gate_refusal.py` (13 controls, no append leg), `test_k122_flush_direct.py`, `test_append_prepared.py`, `test_k170_open_flush.py` follow the new signatures. |
| K191 comment (`append.c`) | The member's `append_release` takes back an applied tail reservation (row deleted, size not grown); a hole only when a higher reservation is open or something is published past it. Comment only. |

**Measured** (`xorinox`, members `SIGSTOP`ped, 32 MiB cache, one run): `O_NONBLOCK` write `EAGAIN` 30.01 s; blocking write `EIO` 30.36 s; `fsync()` and `close()` 30.75 s; `O_APPEND` write 30.00 s; `close()` behind a drain 30.69 s; killed writer gone 57.16 s; 71 calls returned, the second mount reads 9,306,112 bytes, all returned pieces equal, none of the failed call. Log (text, outside Git): `/Users/mike/efs-artifacts/k171-change1-20261127/followups/` (`SHA256SUMS` sha256 `bac4f5d652ce9697`); the host tree is removed.

**Not built:** a mounted case where a multi-chunk `pwrite()` stores its first pieces and a later enqueue is refused. It needs room to vanish between pieces on a running mount; the unit harness (cases 2, 6, 8, 12) is the test of the prefix return. Reproduce: `python3 tests/test_k171_cap_removed.py stopped`, `python3 tests/test_write_gate_refusal.py`, `python3 tests/test_write_budget.py`.
