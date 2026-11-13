**Current state (Nov 13, UTC, K132 round): the session-row finding is now row K132. Part 1 (K132): the ATOMIC append entry no longer answers BUSY to guards standing on the session row (it rewrites the row's own bytes, so it applies under them without a version bump); utimens and the hashed-directory CREATE with a pending lease take the shared guard too. Results, design note and mutants under "K132" at the end of this page. Part 2 (K129 dead owner): design note only, options and a recommendation under "K129: the dead owner (design note)"; nothing is built for it and K129 stays OPEN.**

**Current state (Nov 12, UTC, round 3): the round 2 EBUSY (and the 8 to 11 s `write()` calls behind it) has a root cause on devel itself and it is fixed: the exclusive intent on the client session's own row serialized every append reservation and REPORT retire of that session, so a REPORT starved for seconds on a healthy cluster. It is now a shared exact-value guard. Paused workload, intel1: devel 40 runs, 39 with a call over 2 s, 11 with a call of 8 s or more, max 10.98 s, mean 47.7 records/s; fix 46 runs, 0 calls over 2 s, max 1.21 s, 0 EBUSY, 0 EIO, mean 82.1 records/s. Section "Round 3" below has the timeline, the defect under its own heading, mutants and verification; the round 2 text is kept for the record.** **Merge (wave 90, Nov 12):** merged into devel after two independent reviews (the first rejected round 1). [K129](../k/K129.md) stays OPEN for the SIGKILLed owner; the session-row finding of round 3 is the new row [K132](../k/K132.md), partly fixed here (the atomic append entry still waits on the session's own guard).

# K129: an idle O_APPEND descriptor blocks other clients' appends (fix design and fix)

**Current state (Nov 12, UTC, round 2): the owner-side fix is rebuilt after the coordinator review and verified on intel1, but one defect is NOT closed: in the paused 4-thread workload 3 of 46 branch runs (0 of 46 devel runs) had one `write()` fail with `EBUSY` after 8.0 s (section "Round 2", B2). It is a stop; the cause is partly the idle pass and partly a shared 8 s report-slot wait against a 9 to 10 s server BUSY retry, and it is not fixed.** Round 2 changed: an idle row is one whose LAST accepted write is a bound old and which has no write in flight (B1; was: burst age); the stripe is tried before the row is claimed, the burst is emptied at the claim, writes during a publication count (S1); each row is taken once per pass and the pass runs to its 1 s deadline instead of 8 rows (S3); a row is re-armed only for queued write-back jobs. Rates against devel `ac2fab04b` (6 pairs; paused 20 pairs): paused -1.5% (20 pairs, branch slower in 13), continuous -0.6%, shared +1.3%, no regression above 3%. The dead-owner case (a client SIGKILLed with OPEN rows) is still open and has no bound under the existing rules (section "Round 2", dead owner). The first-round text below describes the build before review (idle test on burst age, 8 rows per pass, `more`/`left` flags) and is kept for the record; where it disagrees with the Round 2 section, Round 2 holds.

Evidence base: [Idle appender (Nov 12)](k110-rdma-kill-20261112.md#idle-appender-nov-12) (the reproduction and the server proof), reproducer [`idle_appender.py`](../../../scripts/evidence/task-gh/idle_appender.py) (variant `k` is new), temporary server prints [`tmp_busy_debug.py`](../../../scripts/evidence/task-gh/tmp_busy_debug.py) (host copy only, not part of the fix).

## K129 fix design

### a. Owner side: what already runs while a descriptor is idle

Rule being fixed: the comment at `append.c:468` ("Bound unpublished append ownership even for an fd kept open indefinitely: every 32nd write, or the first after a second of unpublished ownership, publishes") is evaluated only by `append_publish_burst`, which only a later write of the same descriptor calls (`write.c:181`, `write.c:339`). Unpublished appended bytes of an idle owner are dirty in its dcache (not even PUT), and its reservations stay OPEN on the server.

| Path (thread) | Period or trigger | Locks it takes | Usable for idle publication? |
| --- | --- | --- | --- |
| `efs_open_retry_worker` (`open.c:663`, started by `efs_open_retry_start`, `plock_init.c:312`) | loop: `efs_open_retry_pass(now+1000)` then `usleep(100000)`: a pass every 100 ms plus its work, for the life of the mount | none held between passes; takes `g_open_mu` per call and the open-edge stripes inside the lease and create drains | **yes**: the only periodic thread that is not about something else, and it owns the open-reference table that already holds the append burst state (`append_burst`, `append_burst_ms`, `append_publishing`) |
| `fuse_pressure_main` (`append.c:158`) | condition variable, woken by `fuse_pressure_kick` from `fuse_write_admit` when the buffer budget is low | append stripe (`wb_lock_budget(append_mu(ino))`) in `fuse_pressure_flush` | no trigger while idle (nothing writes, so nothing kicks); its flush function is the right *action* |
| meta-flush pool (`meta_flush_main`, `write.c:2844`) | woken by `meta_flush_enqueue`: one inode after 8,192 landed PUTs, or the op-count threshold (4,096); 10 ms coalescing | none across the REPORT | no: count-driven, an idle appender with a few chunks never reaches either |
| dcache reclaim (`dcache_reclaim_main`, `write.c:8802`) | condition variable, runs only while `dirty_bytes` exceeds the reclaim limit | `dcache_mu` shards | no: size-driven |
| write-back workers (`efs_wb_thread`, `writeback.c:247`) | queue of accepted write jobs | the write-back mutex | no: job-driven, no job when idle |
| PUT window (`put_window.c`) | not a timer: a per-inode count of PUTs in flight; its waiters wake at least every 50 ms | `put_win_mu` (leaf) | no: it neither flushes nor publishes |
| node cache `view_thread`, staging `stage_evict_main`, PUT-ticket `settle_main` | periodic or event driven | their own tables | no: unrelated state, wrong layer |
| lease keepalive | none: no client thread exists for it (leases are taken and renewed by RPC on use) | | no |

**Recommendation:** `efs_open_retry_worker`. A new open-table function finds one row whose ownership is overdue and marks it publishing; `append.c` publishes it with `fuse_pressure_flush(ino)`; the row is released with the result. Why that action and not `efs_append_flush_report` (the call `append_publish_burst` makes): `efs_append_flush_report_run` calls `efs_wb_sync_ino`, which *returns and clears* the stored write-back error of that inode (`writeback.c:583`); done from a background thread it would swallow an error the application's next `fsync` or `close` must see. `fuse_pressure_flush` is documented for exactly this ("Background publication is not fsync [...] never consume a foreground WB error"): it locks the append stripe within the RPC deadline, flushes a fixed cohort (`efs_dcache_flush_pressure_ino`, `EFS_WRITE_PIPELINE` chunks, no wait for future PUT windows) and sends the REPORT for the completed PUTs (`efs_client_report_pressure_ino`).

Safety with a concurrent write, fsync or close on the same descriptor:
- Write: `append_reserve_offset` and the write path hold the per-inode append stripe from the reservation until the bytes are in the dcache; `fuse_pressure_flush` takes the same stripe, so it sees a write entirely or not at all. The idle pass additionally skips an inode whose stripe is held (a write is in progress) and retries next pass.
- fsync and close: they call `efs_append_flush_report`, which takes the same stripe; the two serialize on it, and a publication that finds nothing unpublished sends nothing.
- Two publications: `append_publishing` in the open row (already set by `efs_open_append_burst_note`) keeps the write-path publication and the idle pass from running together on one row.
- Lock order: no new order. The pass holds no lock when it starts; it takes `g_open_mu` briefly (released before any RPC), then the same sequence `fuse_pressure_main` already uses (append stripe, then dcache and REPORT). `g_open_mu` is never held across the stripe.

### b. Waiter side, and what happens today when A is killed

The server cannot decide without A: an OPEN row says A may still hold unflushed bytes in a reserved range; resolving it as a hole would lose bytes A's application was told it wrote (A's `write()` returned success). The only server-side resolution is the session revoke (`FENCED_HOLE`), and nothing in the cluster revokes a session whose client died.

Run once with the reproducer, variant `k` (A's `efs-fuse` SIGKILLed 2 ms after its last append, A's session never revoked; intel1, TCP, base tree `abdae6bb6`): **B's appends were refused for the whole 900 s cap, 35 calls of 25.7 to 25.8 s, all `EIO`; nothing ended it** (`phase1-k/k.json`, `b_first_ok_after_kill_s: null`). Only an operator action (`efs-mgmt` session revoke, or A's host unmounting) would end it; that was not exercised here.

Consequence for the fix: the owner-side publication removes most of this case, not all of it. A client killed more than about 1.2 s after its last append has nothing unpublished and no OPEN rows (the idle pass published them); one killed inside that window still leaves OPEN rows indefinitely. A bound for that remainder needs server-side session liveness, which is a timer on the metadata leader and a design decision outside this task; it is reported, not built.

### c. Data path after the fix

- What the bytes are before: A's appended bytes are in A's dcache only (the `write()` returned success because the reservation exists and the bytes are cached), not PUT, not published.
- What "publish" makes durable and visible: the cohort's chunks are PUT to the members (fragments acknowledged, as any PUT) and the REPORT makes the new size and chunk records visible to other clients and resolves the OPEN reservations (`catchup`). It does **not** make them fsync-durable: no COMMIT is sent; fsync and close keep that job. It acknowledges nothing new to A's application: every byte published is from a `write()` that already returned success. This is the same publication the 32-write/one-second bound makes today and the pressure path already makes in the background.
- Failure: if the PUT or REPORT fails the pass returns an error; the entries stay dirty and indexed (`dcache_flush_ino_pass` re-dirties a failed PUT, `report_dirty_ino_complete` is not reached or retains its records), nothing is marked published, the write-back error slot is untouched, and the failure is logged (`background-pressure`-style line). It reaches A's application in three ways, all unchanged: the next `write()` (its own `append_publish_burst` sees the row's burst still overdue and publishes in the foreground, returning the error), `fsync`, and `close`, which flush the same dirty data and report their own result. A failed idle publication is retried once per second (the row's age restarts), not on every 100 ms pass.
- Success is never reported for bytes whose PUT failed: `fuse_pressure_flush`-style publication returns the first failed PUT or REPORT, the row is released as published only on `EFS_OK`, and a failure keeps the burst full and restarts its age, so the next attempt is a second later and the next write on the descriptor publishes first. (As in the write-path publication, a write that arrives while a publication runs is not counted; its bytes publish with the descriptor's next write, fsync or close. The built version does not re-check the inode after the flush.)

### Stop conditions

- New thread or timer: no. The 100 ms loop and `usleep` exist; no thread, timer, sleep, timeout, bound or attempt count is added or changed (the 400-attempt reserve loop and its 50 ms backoff are untouched).
- New lock order: no (above).
- Success for bytes whose PUT failed: no (above).

### Bound after the fix

B's wait behind an idle A is at most: the owner bound (1,000 ms from the burst start) + one worker period (100 ms) + the publication itself, then B's next reserve retry (backoff at most 50 ms, within the 400-attempt loop that was 25 s): about 1.2 s plus the publication time, against 25.8 s `EIO` today. The gate test derives its limit from the same constants.

## Fix (Nov 12)

Code (branch `claude/exciting-tereshkova-2435b5`, on top of `abdae6bb6`; no merge, no push):

- `open.c`: an append-active list of rows with `append_burst > 0` (`anext`/`aprev`/`alisted`, under `g_open_mu`; pushed when a burst starts in `efs_open_append_burst_note`, unlinked lazily when the burst reads empty and with the row in `open_ref_unlink`). `efs_open_append_idle_take(now, &ino)` returns the first row that is not publishing and whose `append_burst_ms` is at least 1,000 ms old, marks it publishing and rotates it to the tail (a row that stays busy cannot starve the others). `efs_open_append_idle_done(ino, rc, more, done_ms)` ends it: `more=0` empties the burst and opens the 100 ms handoff window; `more=1` (stripe held by a write) leaves it for the next pass; a failure keeps the burst full and ages it again from `done_ms`.
- `append.c`: `append_publish_idle()`. Per pass: deadline now+1000, at most 8 rows; for each, `pthread_mutex_trylock(append_mu(ino))`; if it is held a write is in progress and the row stays; if the inode has nothing unpublished the burst ends without a flush; otherwise the dcache flush and REPORT of `fuse_pressure_flush` run under the stripe (`pressure_flush_locked`, split out of `fuse_pressure_flush`, whose behaviour is unchanged) and a failure is logged as `append-idle-publish ino=N rc=R retained`. `efs_open_retry_worker` calls it after `efs_open_retry_pass`; `efs_open_retry_pass` (source-extracted by two tests and called by `release.c`) is unchanged.
- Docs: `open.h`, `append.h`, the architecture paragraph after "Every reservation resolves".

Tests (`tests/budgets.tsv` rows added):

| Test | What it checks | Target |
| --- | --- | --- |
| `tests/test_k129_idle_appender.py` | gate: A appends 50 records and idles with the descriptor open, B appends 20; every call returns 0 and none exceeds 2.164 s (1.0 age + 0.1 worker period + 1.0 pass deadline + 0.064 reserve pause); file size 70 records. **Fails on `abdae6bb6`** (`OSError: [Errno 5]` after 41 s of the first refused call chain), passes on the fix in 6 s (budget 10 s). | test-long |
| `tests/test_append_idle_publish.py` | the real `append_publish_idle` source against stubs: a due row is published once; nothing unpublished means no flush; a stripe held by a write means no flush and `more=1`; a failed flush is reported; 8 rows per pass; the caller's deadline restored; the worker calls it | test |
| `tests/test_open_interface.c` `test_append_idle` | the real open table: not before 1,000 ms, one row at a time, no second hand-out while publishing, writes during a publication count nothing, a failure ages again, a published row is not offered again, rows gone leave the list empty | test |

Mutants, each applied alone to the fixed tree (intel1; raw output under `~/efs-artifacts/taskGH-20261112-k129/mutants/`):

| Mutant | `test_k129_idle_appender.py` (gate) | `test_append_idle_publish.py` | `test_open_interface` |
| --- | --- | --- | --- |
| idle publication removed (worker call deleted) | **FAIL** (EIO) | **FAIL** (worker must run it) | pass |
| bound ignored (a row is due at once on every pass) | pass (B faster: 0.15 s) | pass | **FAIL** (abort in `test_append_idle`) |
| in-progress-write guard removed (no trylock) | pass | **FAIL** (flush with the stripe held) | pass |

Each mutant is caught by at least one test; the gate alone catches only the first, as expected (the other two change cost and safety, not the outcome).

Variant `k` (A's `efs-fuse` SIGKILLed 2 ms after its last append), fixed tree, intel1, TCP, `--k-cap 90`: **B refused for the whole 90 s**, 3 calls of 25.98 s, `EIO` (`fixed-k/k.json`). Same as base. The owner dies before any idle pass; the OPEN rows wait for a session fence that the server does not time out. A client killed more than about 1.2 s after its last append has no OPEN rows (the idle pass published them) and does not block anyone. The dead-owner bound is open: it needs session-liveness on the metadata leader (a lease that expires an idle session and fences it), which is a server design, not a client fix.

### Healthy-path cost (phase 3, intel1, TCP, 3 loopback members, 30 s runs, base `abdae6bb6` alternating with the fix, `k129_cost.py`, `k129_cost.sh`)

| Workload | Run | base rec/s | fix rec/s | base REPORTs | fix REPORTs | errors |
| --- | --- | --- | --- | --- | --- | --- |
| 1 client, 4 threads, own files, 50 ms pause per 100 records | 1 | 48.1 | 44.0 | 1510 | 1440 | 0 / 0 |
| | 2 | 47.0 | 45.2 | 1461 | 1611 | 0 / 0 |
| | 3 | 45.4 | 45.2 | 1567 | 1369 | 0 / 0 |
| | **mean of 3** | **46.8** | **44.8 (-4.3%)** | 1513 | 1473 | |
| | 4 (extra) | 48.3 | 46.7 | 1603 | 1661 | 0 / 0 |
| | 5 (extra) | 48.1 | 44.7 | 1629 | 1560 | 0 / 0 |
| | 6 (extra) | 47.9 | 43.5 | 1488 | 1516 | 0 / 0 |
| | mean of 6 | 47.5 | 44.9 (**-5.5%**) | 1543 | 1526 | |
| 2 clients, one shared file, continuous | 1 | 45.7 | 46.2 | 435 | 428 | 0 / 0 |
| | 2 | 46.1 | 49.1 | 457 | 486 | 0 / 0 |
| | 3 | 45.8 | 49.3 | 461 | 453 | 0 / 0 |
| | **mean of 3** | **45.9** | **48.2 (+5.1%)** | 451 | 456 | |

`tests/live/append_failover.py ... --records 20000 --writers 4` (`w52-20k`, once each, port 19500): base PASS in 710 s, fix PASS in 702 s, 20,000/20,000 records visible, 0 order errors.

Reading: no errors anywhere and no extra REPORTs (the idle pass publishes what the write path would have published a moment later, it does not add publications). The paused workload is slower in 6 of 6 pairs, by 4.3% over the three prescribed pairs and 5.5% over six (spread of the base alone is 45.4 to 48.3). That is at the 5% line, so by the phase 3 rule this is reported, not tuned. Untested hypothesis: with writes arriving every few ms the one-second age is reached while writers are active, so the idle pass takes the stripe and runs a flush that the writer's own next-write publication would otherwise have run, and a writer that arrives meanwhile waits for the stripe.

### What was not verified

- The dead-owner case has no server-side bound (above).
- A write that arrives while a publication runs is not counted for the next burst (same property as the write-path publication); it publishes with the descriptor's next write, fsync or close.
- No RDMA run of the new gate or of the cost workloads; no run on any host but intel1.
- The cost workloads are loopback with three daemons on one machine, absolute rates (45 records/s) are small because every append pays a reserve and a REPORT round trip; relative numbers only.

### Verification (intel1, tree = this branch's working tree before the commit, `make -j16`; raw output `~/efs-artifacts/taskGH-20261112-k129/verify/`)

| Command | Exit |
| --- | --- |
| `make -j` | 0 |
| `make test` | 0 (first attempts failed twice and were fixed: `test_fuse_lease_retention.py`, `test_append_burst_clock.py`, `test_append_reserve_budget.py` and `test_pressure_cohort.py` extract source from `open.c` and `append.c` and needed the new mock members and `pressure_flush_locked`) |
| `python3 tests/test_make_test_recipe.py` | 0 |
| `python3 tests/test_k129_idle_appender.py` x5 | 0, 0, 0, 0, 0 |
| `./tests/test_append_transaction k114`, `./tests/test_append_transaction`, `./tests/test_append_receipt`, `./tests/test_append_cleanup` | 0, 0, 0, 0 |
| `python3 tests/test_k42_peer_stop_open.py` | 0 |
| `python3 scripts/tests_for.py client/efs_fuse --run` | 0 |
| `bash tests/sanitizer_check.sh asan` | 0 |
| `bash tests/sanitizer_check.sh tsan` | 0 |

Reproduction: `git archive` or the working tree of this branch to `~/efs-taskGH/b1/src` on intel1 (`TMPDIR=$HOME/efs-taskGH/tmp`), `make -j16`, then the commands above; the cost workloads are `scripts/evidence/task-gh/k129_cost.sh BASE_TREE FIX_TREE OUT` (base tree = `abdae6bb6` built the same way) and `tests/live/append_failover.py --root R --port 19500 --rel TREE --records 20000 --writers 4`; the reproducer `idle_appender.py --variants k --k-cap 90` for the dead-owner run. The raw outputs stay on intel1 (`SHA256SUMS` in the directory above, sha256 `2347b99a20fa577a6c283c2f55229e03c056bcaf17537619c6a4debc5ced0865`, 48 files, 2.5 MB); the committed numbers are the tables on this page.

## Round 2 (Nov 12, coordinator review of `00d27e99a`; branch merged with devel `ac2fab04b`)

Code: `open.c` rows carry `append_last_ms` (stamp of the last counted write, also stamped at the end of a write), `append_inflight` (writes between `efs_open_append_write_begin` and `_end`, bracketed in `efs_fuse_write_admitted_run` and `efs_fuse_write_buf_admitted_run`) and `apass`. `efs_open_append_burst_note` counts and stamps every write, also while a publication runs. `efs_open_append_idle_take(now, pass, &ino)` returns an unclaimed row with unpublished writes, no write in flight, `now > stamp` and `now - stamp >= 1000`, rotates it and marks its pass (none twice in a pass). `append_publish_idle` (`append.c`) then takes the stripe with trylock, and only then `efs_open_append_idle_begin` claims the row (marks it publishing, empties the burst) if it is still idle; the flush is the background pressure flush; `efs_open_append_idle_done(ino, rc, left, now)` opens the handoff window on success, and re-arms the row (a bound later) on failure or when `efs_wb_pending` (queued write-back jobs) is set. One log line per idle publication: `append-idle-publish ino=N published left=L` (`rc=R retained` on failure).

| Item | Result |
| --- | --- |
| B1 stamp, not burst age; trylock before the mark; `now >= stamp`; once per pass | done. Unit cases: a row written 150 ms ago whose burst is 1.1 s old is not taken; a write after the pass clock is not idle; no row twice in a pass; the stripe is tried before the claim. Gate phase with writes 0.9 s apart (burst over 1 s, last write under 1 s): 0 idle publications on the fix, 4 on the burst-age mutant (3 of 3 runs) |
| S1 write during a publication | done. The burst is emptied at the claim and later writes are a new burst: `test_append_idle` (late write is published by a later pass), and the gate writes once 1.02 s into the idle time. Close and reopen between take and claim: the claim re-checks the row, a new row starts empty |
| S3 rows per pass | the cap of 8 is gone; a pass runs until its 1 s deadline, each row about 10 ms, so about 95 rows per second (8 x 10.5 ms + 100 ms gave 42). Limit that remains: about 2,400 rows overdue at once would still outlast B's 25.8 s reserve loop; 1,050 (the reviewer's figure) now take about 11 s. A pass is not shared with a thread (no new thread or timer) |
| S4 tests | the four cases listed in the review exist (unit: 150 ms row, once per pass, write during publication, write in flight; stub: trylock before claim, deadline-bounded pass; gate: 50 ms and 0.9 s paced files, counted in the mount log). Gate `BOUND_S` = 1.0 last-write age + 1.0 lease retry pass + 0.1 pause + 1.0 idle pass already running + 1.0 idle pass that takes the row + 0.064 reserve pause = 4.164 s; slowest B call measured 1.1 to 1.2 s |
| Gate runtime | about 20 s (budget row 30 s) |

**Why the idle flush needs no `efs_wb_sync_ino`.** `append.c` requires it before a close or fsync REPORT because those must publish every accepted byte. The idle flush is `pressure_flush_locked`: it flushes the dcache cohort and REPORTs landed PUTs only (`efs_client_report_pressure_ino`: synchronous receipt proof, `wait_held=0`), so a size is never published for data whose chunks are not durable; bytes still in the write-back queue are not published and re-arm the row (`efs_wb_pending`), which is what `left` means. This is the path `fuse_pressure_flush` already runs concurrently with writers. Found by reading, and by the first round 2 measurement: after a pressure flush the PUT-window slots stay pinned until fsync/close, so "has unpublished data" stays true; re-arming on that (the first round 2 build did) published the same row every second for ever (`left=1` on every line), which is why `left` now means queued write-back jobs only.

**Dead owner.** Still open. A client SIGKILLed while its OPEN rows stand blocks other clients' appends for the whole test cap (90 s, variant `k`, unchanged). What ends it is a session revoke (`I23`: the fence resolves the dead session's OPEN rows, `EFS_MD_SESSION_APPEND_WAIT_OPEN`). Under the existing rules a revoke happens only when the owner unmounts cleanly, an operator runs `cmd_raft_session_fence`, or a newer session supersedes it; I found no automatic expiry of an idle or dead session in `src/server` or the docs, so the time is unbounded. A bound needs session liveness (a lease that expires and fences a silent session) on the metadata leader, a server design.

### B2 (unattributed `EBUSY`)

Continuous 4-thread workload, 20 runs on the fixed build with client and daemon logs kept: 0 errors, but single calls of 2.8 to 8.7 s. Devel has the same: 8.2 s in the continuous workload, and 5 of 20 paused runs have a call of 8.0 s or more. Paused workload, devel against branch, alternating pairs, logs kept:

| Batch (branch build) | Pairs | Branch errors | Devel errors |
| --- | --- | --- | --- |
| round 2 build 1 (first six pairs of the measurement) | 6 | 1 (`EBUSY` after 8.013 s) | 0 |
| + re-arm only for queued write-back jobs | 20 | 1 (8.013 s) | 0 |
| + no idle publication under a write in flight (final) | 20 | 1 (8.011 s) | 0 |

Diagnosis from the kept logs (`pause-br-1` of the first batch, `pause-br-1` of the second, `pause-br-7` of the third): the failing request is a synchronous REPORT of the write path (`CLOSE-PROF ... report_ms=8000 rc=-13`) that waited 8 s for the per-inode REPORT slot (`report-slot-timeout ino=N wait_ms=8000`, status `EFS_ERR_BUSY`). The slot was held by an earlier REPORT of the same inode that received `BUSY` from the server on 15 or 16 attempts (`raft-host: report resolve ... why=retire (retry)`, `report-receipt ... rc=-13 outcome=unknown`, then `retry-stop ... reason=attempt-cap` after 9.8 s, or `slow-ok attempts=15 us=8934256`). The slot wait (8 s) is shorter than the holder's retry (up to 10 s), so the waiter fails with `EBUSY` where it would otherwise have waited. In the first two cases an idle publication of that inode finished right after the holder's retry ended and no idle line was printed for any inode in between, so the holder was most likely the idle pass (1 s deadline notwithstanding, the receipt retry runs to its own attempt cap); in the third no idle publication ran in the whole run, so the holder was another REPORT of the same file (the background flush pool or a write-path publication). Devel holds the same slot for the same server BUSY (its slow calls are the same 8 s) and has had no failure in 46 runs; the branch has three in 46 (Fisher exact, one-sided p about 0.12: not significant, not zero). Not fixed: closing it needs either a slot wait that covers the holder's retry or a server answer that does not BUSY a single-owner REPORT ten times, both outside this change, or an idle pass that never starts a REPORT (which is what the pass is for). Status: stop, reported.

### Measurement (intel1, TCP, three loopback members, 30 s runs, devel `ac2fab04b` against the final branch build, alternating, records/s)

| Workload | Pairs | Devel mean | Branch mean | Change | Branch slower in | Errors |
| --- | --- | --- | --- | --- | --- | --- |
| paused (4 threads, 50 ms per 100 records) | 20 | 48.2 | 47.5 | -1.5% | 13 of 20 | branch 1 `EBUSY` (above) |
| continuous 4 threads | 6 | 46.9 | 46.6 | -0.6% | 3 of 6 | 0 |
| two clients, one shared file | 6 | 46.6 | 47.2 | +1.3% | 2 of 6 | 0 |

Also from the first round 2 build (before the last two changes; 6 pairs each): paused 48.2 against 48.0, continuous 47.3 against 47.7, shared 47.4 against 48.9. Mean REPORTs per run: paused 1675 against 1615, continuous 1606 against 1603, shared 521 against 527. No workload is more than 3% below devel with the branch slower in every pair, so the review's rate stop does not fire; the `EBUSY` stop does.

### Mutants (each alone, applied to a copy of the final tree on intel1; `k129_mutants_r2.py`)

| Mutant | Gate | `test_append_idle_publish.py` | `test_open_interface` |
| --- | --- | --- | --- |
| stamp replaced by burst age | **FAIL** (4 idle publications on a paced file, 3 of 3; the 50 ms phase alone did not catch it) | pass | FAIL |
| idle row claimed before the stripe is tried | pass | **FAIL** | pass |
| burst not emptied at the claim | pass | pass | **FAIL** (S1 case) |
| write in flight ignored | pass | pass | **FAIL** |
| once-per-pass removed | pass | pass | **FAIL** |

### Verification (intel1, final tree; `k129_verify_r2.sh`; raw output `~/efs-artifacts/taskGH-20261112-k129/r2/verify/`)

All exit 0: `make -j`, `make tests/faults/efsd`, `make test`, `python3 tests/test_make_test_recipe.py`, `python3 tests/test_k129_idle_appender.py` x5, `./tests/test_open_interface`, `python3 tests/test_append_idle_publish.py`, `./tests/test_append_transaction k114`, `./tests/test_append_transaction`, `./tests/test_append_receipt`, `./tests/test_append_cleanup`, `python3 tests/test_k42_peer_stop_open.py`, `python3 scripts/tests_for.py client/efs_fuse --run`, `bash tests/sanitizer_check.sh asan`, `bash tests/sanitizer_check.sh tsan`. Reproduction: the workloads are `scripts/evidence/task-gh/k129_cost.py` (`--workload pause|cont|shared`, `--keep DIR` keeps the logs), driven by `scripts/evidence/task-gh/k129_verify_r2.sh TREE OUT`, `k129_pause_pairs.sh DEVEL BRANCH OUT WORKLOAD N`, `k129_r2.sh`, `k129_b2.sh`, `k129_mutants_r2.py`; builds from `git archive` of this branch and of devel `ac2fab04b` (both with `make -j8 tests/faults/efsd`). Raw output stays outside Git on intel1: `~/efs-artifacts/taskGH-20261112-k129/r2/` (867 files, 1.2 GB incl. kept logs; `SHA256SUMS` sha256 `9c0410229e30e0d3b5b8a841d91c45811861cb14e716003b371fa0e57529c037`; `measure-bad/` is the first measurement whose devel side failed for a missing `tests/faults/efsd` and is not used).

### Not verified in round 2

RDMA; any host but intel1; the dead-owner bound; the `EBUSY` cause beyond the logs above (no server-side trace of who held the slot); whole-cluster behaviour with thousands of idle rows; the first round's `w52-20k` was not repeated on the final build.

## Round 3 (Nov 12, coordinator ruling: a REPORT of a single-owner file in server BUSY for seconds on a healthy cluster is a defect by itself)

Workload: `k129_cost.py --workload pause` (4 writer threads, paused appenders), 30 s runs, intel1, TCP, 3 loopback members, driven by `scripts/evidence/task-gh/k129_runs.sh TREE OUT pause N LABEL`.

### Step 1: reproduction on devel (`git archive devel` = `48edba31a`, no idle-publication code)

| Tree | Runs | Runs with a call over 2 s | Runs with a call of 8 s or more | EBUSY / EIO | Max call | Mean records/s |
| --- | --- | --- | --- | --- | --- | --- |
| devel, with temporary server prints (first batch) | 40 | 40 | 8 | 0 / 0 | 9.34 s | 47.5 |
| devel, clean sources (second batch) | 40 | 39 | 11 | 0 / 0 | 10.98 s | 47.7 |
| branch with the round 3 fix | 46 | 0 | 0 | 0 / 0 | 1.21 s | 82.1 |

So the slow call is not a product of the idle publication: devel has it in every run. The fix removes it; the rate is 72% higher, not 3% lower (the rate on devel is bounded by the 8 s starved calls). The fix batch ran with the same script on the same host.

### Step 2: timeline of a slow REPORT (devel, temporary prints in a host copy only: `TMP-RETIRE` in `append_plan.c`, `TMP-BUSY` in `txn.c`, `TMP-PREP` in `raft_host.c`)

1. The client sends a REPORT (type 67) for a single-owner file. The server runs `host_report_exec`, `host_resolve_caught_up` (stage `why=retire`), `efs_meta_retire_append_barriers`, `finish_execute` in `src/meta/append_plan.c`, which prepares each captured image.
2. The first image is the session's own `SESS_LOCAL` row (key kind 14, shard 1): `session_owner_capture` / `append_owner_prepare` prepare it as an unchanged exact image so that a fence landing first fails the CAS. It was prepared as `EFS_TXN_EXCL_VALUE`, an exclusive intent.
3. `efs_txn_prepare_excl_value` answers BUSY (`txn.c:501`, `TMP-BUSY intent-excl-value kind=14 shard=1`) when another transaction holds the intent on that row. The holder every time is a different txid: another append reservation of the same client session on another file, prepared just before (`TMP-PREP ref=0`, the reservation path) or by a sibling REPORT (`ref=1`). Run 21: 5093 such BUSY answers on kind 14 in 30 s, 106 of them ended a REPORT retire (`prepare refused rc=-13 image=0/n`, `kind=2`, `exp_len=128`).
4. `finish_execute` ends the transaction on a refused PREPARE and `host_report_exec` returns BUSY to the client.
5. The client retries type 67 after `50000u << (attempt < 4 ? attempt : 4)` microseconds (`src/client/inode_rpc.c:1772`, `rpc_writer_retry_pause`): 50, 100, 200, 400 ms, then 800 ms for every later attempt. Confirmed in the source.
6. One slow call (run 21 style, inode 4097): 13 refusals, about 0.8 s apart, 8.0 s in all; it passed when its attempt happened to find the row without an intent. With four threads preparing reservations on the same row every few milliseconds, the chance that an attempt finds it free is low, and each refused attempt costs up to 0.8 s of pause.

Holder ruling by evidence: not the 1 s finisher or 5 s decision sweeper (no sweeper txid appears among the holders), not a PUT ticket settle, not a staged publication pin, not a lane fence, and not the same file's reservation. The holder is other reservations of the same session on the same `SESS_LOCAL` row.

### Defect (for a K row): per-session owner row exclusive intent serializes the session's append and REPORT-retire transactions

Where: `host_append_prepare_ref` / `host_append_prepare_pack` in `src/server/raft_host.c` sent every captured image as `EFS_TXN_EXCL_VALUE`, including the session's `SESS_LOCAL` row, which the transaction does not change (PUT of its own bytes). Effect: every append transaction and every REPORT retire of one client session on one shard conflicts with every other, however many files it has; a retry-with-pause client then starves for seconds. Not a K128 and not an idle-publication effect (devel shows it with no idle code). Not unique to REPORT: append reservations of that session queue the same way and only look faster because they retry sooner.

### Fix

`EFS_TXN_GUARD_VALUE` (kind 13, `include/efs/txn.h`, `efs_txn_prepare_guard_value` in `src/meta/txn.c`): a shared exact-value guard. It is refused (BUSY) if another transaction holds an intent on the key, STALE if the row is absent or differs from the expected bytes, and otherwise records a guard under the transaction (the same guard record the version guards use, so resolve and the generic guard scan handle it). Every EXCL prepare on the key conflicts with a held guard (`guards_conflict`); a session fence is not an EXCL prepare but a plain log write of the row (`store_local`, `src/meta/session.c`), which is refused BUSY by `efs_txn_key_guarded` until every guard holder has resolved (decided but unresolved still counts). Two transactions of the same session no longer conflict. `host_append_image_payload` chooses the kind: an unchanged `SESS_LOCAL` PUT (expected equals new, not absent) becomes the guard, every other image stays `EXCL_VALUE`. No timer, no sleep, no new bound or retry count.

Trust model: a fence landing between capture and prepare is covered by the exact-value check at prepare (the row differs: STALE) and by the guard itself afterwards (the fence's log write is stopped by `efs_txn_key_guarded`, not by an intent conflict). `tests/test_session_fence_guard.c` pins both orders on the real session row and `efs_session_fence_local`: BUSY while holders are prepared, decided or unresolved; a PREPARE after the fence is STALE and leaves no record; the mutant that removes the `efs_txn_key_guarded` call from `store_local` fails it. Unversioned ESTABLISH log-applies follow the same model as the existing namespace-session guard (`efs_session_prepare_namespace`); this fix does not widen it.

### Tests and mutants

- `tests/test_txn.c` `test_guard_value_prepare` (guards coexist; an exclusive prepare is BUSY against a guard and vice versa; absent and changed rows are STALE; resolve removes the guard).
- `tests/test_append_owner_guard.py` (routing of `host_append_image_payload`: guard for an unchanged SESS_LOCAL PUT; exclusive for a changed row, another kind, DEL, ABSENT expectation); in the fast suite (`make test`, row in `tests/budgets.tsv`).
- Step 4: a deterministic live stage of the slow call is not possible without a test hook in the server; the unit test pins the property it depends on (two same-session transactions both prepare), and the 40/46-run tables above are the recorded measurement.
- Mutants (`scripts/evidence/task-gh/k129_mutants_r3.py`, each alone on a copy of the final tree): all five are caught. Owner image exclusive again: `test_append_owner_guard` fails. Real update routed as a guard: `test_append_owner_guard` fails. Guard ignores the exact-value check: `test_txn` fails. Guard ignores another transaction's intent: `test_txn` fails. Guard record not written: `test_txn` fails.

### Verification (intel1, final tree; `k129_verify_r3.sh`; raw output `~/efs-artifacts/taskGH-20261112-k129/r3/`)

All exit 0: `make -j8`, `make tests/faults/efsd`, `make test`, `python3 tests/test_append_owner_guard.py`, `./tests/test_txn`, `python3 tests/test_make_test_recipe.py`, `python3 tests/test_k129_idle_appender.py` x5, `./tests/test_open_interface`, `python3 tests/test_append_idle_publish.py`, `./tests/test_append_transaction k114`, `./tests/test_append_transaction`, `./tests/test_append_receipt`, `./tests/test_append_cleanup`, `python3 tests/test_k42_peer_stop_open.py`, `python3 scripts/tests_for.py client/efs_fuse --run`, `bash tests/sanitizer_check.sh asan`, `bash tests/sanitizer_check.sh tsan`. Reproduction: build the branch with `make -j8 tests/faults/efsd` (devel `48edba31a` from `git archive`, same build), then `k129_runs.sh TREE OUT pause N LABEL` (40 runs devel, 46 runs branch), `k129_verify_r3.sh TREE OUT`, `k129_mutants_r3.py TREE WORK OUT`. Raw output stays outside Git on intel1: `~/efs-artifacts/taskGH-20261112-k129/r3/` (660 files, 1.1 GB incl. kept logs; `SHA256SUMS` sha256 `d093f6bfbabaa8bc79209d8cd36f9de6905f20c5aa64a265e9e06a15c58ded0f`). `dev40/` is the first devel batch (with temporary prints), `dev40clean/` the clean one, `fix46/` the branch.

### Not verified in round 3

The dead-owner case (a client SIGKILLed with OPEN rows) and the idle-publication points of round 2 are unchanged and open. The guard changes only same-session concurrency; cross-session behaviour is unchanged by construction and covered by `test_txn` only. No multi-host run, no RDMA. Temporary prints were in a host copy and are not in any commit.

Round 2 scripts (named by full path so the doc check finds them): `scripts/evidence/task-gh/k129_r2.sh`, `scripts/evidence/task-gh/k129_b2.sh`, `scripts/evidence/task-gh/k129_pause_pairs.sh`, `scripts/evidence/task-gh/k129_mutants_r2.py`; round 3: `scripts/evidence/task-gh/k129_runs.sh`, `scripts/evidence/task-gh/k129_verify_r3.sh`, `scripts/evidence/task-gh/k129_mutants_r3.py`.

### Idle-publication log line rate

`append.c` prints one line (`append-idle-publish ino=N published left=L`, or `... retained` on an error) to stderr per idle publication. The pass is bounded at 1 s and takes each row once, so at most about 95 rows per second fall idle and can print; the line is not rate-limited. The tests assert it never fires on a file that is written.

### Still slow at high thread counts (reviewer's numbers, no fix in this commit)

Continuous append with 64 threads: the branch had 31 and 10 calls over 2 s (longest 6.6 s), devel 171. The remaining BUSY comes from the ATOMIC append entry, which still answers BUSY to the session's own guard (`src/meta/append_plan.c` near 929 to 931, `efs_txn_key_guarded`; REPORT `why=complete`). A host copy with that check skipped for the session row showed 0 slow calls and 134 against 87 records per second; that locates the cause but is not a vetted fix, because the entry bumps the row version and namespace transactions hold version guards on it. Also still exclusive on the session row: utimens and hashed-directory CREATE with a pending lease prepare it as an exclusive image. The atomic entry's BUSY on the session's own guard and the SIGKILLed owner are the next round.

### Review commit (Nov 12, after the independent review of `0f53f8bdd`; tests, comments and docs only)

`tests/test_append_transaction.c` and `tests/test_append_cleanup.c` now prepare the owner row as a guard, as the host does. New `tests/test_session_fence_guard.c` (reviewer's `q3_fence.c` on the real row): the fence is BUSY while holders are prepared, decided or unresolved, and passes once all resolved; a PREPARE after the fence is STALE with no record. Mutant "fence ignores guards" (`efs_txn_key_guarded` removed from `store_local`): fails only the new test (`test_txn` and `test_append_owner_guard.py` pass it); the five earlier mutants still fail their tests, and `test_session_fence_guard` also fails the three guard mutants. All exit 0 on intel1: `make -j8`, `make test-bins`, `make test`, `./tests/test_txn`, `./tests/test_append_transaction` and `... k114`, `./tests/test_append_cleanup`, `./tests/test_append_receipt`, `./tests/test_session`, `./tests/test_session_fence_guard`, `python3 tests/test_append_owner_guard.py`, `python3 tests/test_make_test_recipe.py` (`scripts/evidence/task-gh/k129_verify_r3b.sh`). The budget row of `test_append_owner_guard.py` now names `server/raft_host`.

## K132: the session row under the ATOMIC append entry (Nov 13)

### Design note (written before the change)

**What the atomic entry does with the session row.** `efs_meta_apply_append_atomic` runs `efs_meta_execute_append_owned`, which captures the session's `SESS_LOCAL` row (8 bytes: `established` epoch, `reject_below` floor) inside the same log entry and prepares it first as an "unchanged exact image" (`append_owner_prepare`, expected equals new bytes). The adapter `append_atomic_prepare` (`src/meta/append_plan.c`) treats every image alike: refuse BUSY on an exclusive intent (`efs_txn_key_busy`), refuse BUSY on any guard record (`efs_txn_key_guarded`), compare the current bytes with the expected ones (STALE), then queue the PUT and a PUT of the key's version sidecar, version plus one (`efs_txn_ver_get`, `efs_kv_key_ver`), into one batch applied at resolve. For the session row nothing is read or written except these 8 bytes (rewritten unchanged) and their version.

**Why the version bump exists.** A GUARD (version predicate, `efs_txn_prepare_guard`) observed the version before the entry and is prepared after it must fail; the bump is what makes it STALE. For rows an entry really changes that is required. For the session row the bytes do not change.

**Who guards the row, and how.** By VALUE: the guard of wave 90 (`EFS_TXN_GUARD_VALUE`) held by the session's own append reservations and REPORT retires, utimens and the hashed CREATE with a pending lease (below). By VERSION: namespace operations of the session (`efs_session_prepare_namespace`, `EFS_TXN_GUARD` with the observed version). A session fence (`FENCE_LOC`, a plain log write, `store_local` in `src/meta/session.c`) waits on `efs_txn_key_guarded`. The row is keyed by (shard, session uuid), so every guard on it is a predicate about this session's row; "another session's guard" is a guard on another row and never touches it.

**What goes wrong if the entry applies while a guard stands, per kind.**
- Value guard of the same session: its predicate is "the row holds these bytes". The entry rewrites the same bytes, so the predicate holds. A value guard has no later step that re-reads the row (its record is only kept until RESOLVE, which removes it); a fence that wants to change the bytes is still stopped by the standing record. No harm, provided the entry writes the SAME bytes. It does by construction: the owner image is captured at apply time in the same log entry, so expected equals current and new; nothing can change between capture and prepare (single apply thread).
- Version guard of a namespace transaction: its predicate is "the version is the one I observed". If the entry applied the usual version bump under it, the predicate would break while the guard stands; that is why the entry must not bump under a standing guard. Applying without the bump keeps the predicate true, which is the property the guard protects (the bytes are unchanged).
- Both kinds at once: the same, nothing is written.
- Exclusive intent (utimens before this change, a foreign owner image): the entry still refuses BUSY; an exclusive holder intends to change the row, and its own CAS expects these bytes.

**Candidates.** (1) The entry does not write the row when nothing changed and does not bump the version: simplest, but it also changes a verdict that exists today (a version guard observed before an unguarded entry and prepared after it: STALE today, OK then). (2) Compare the guard's bytes and proceed when the holder is the same session: the guard record does not tell a value guard from a version guard (both store txid, parts and an 8-byte version), so it would need a new record field or kind. Rejected. (3) The atomic path becomes a guard taker like the two-phase path: it is one log entry with no PREPARE/decide steps by design; no. **Chosen: (1), narrowed so that no existing verdict changes:** for the unchanged session-row image only, a standing guard (never an exclusive intent) is not refused; in that case nothing is written and the version is not bumped; when no guard stands the entry behaves exactly as before (bump included). Every verdict a namespace transaction got before this change it gets after it, except that the entry itself now applies where it answered BUSY; no new record kind, nothing a namespace transaction relies on changes (it relies on "bytes and version unchanged while my guard stands", which now also holds against the atomic entry).

**Other session-row users (answer to the two rows the reviewer listed).** utimens (`host_mtime_prepare`, owner image of `efs_meta_execute_mtime_owned`) reads the row only: it takes the guard now (the same routing as the append path, `host_owner_row_unchanged`). The hashed-directory CREATE with a pending lease (`host_hashed_create_txn`, session image of `pending`) reads the row only (the capture before the PREPARE is its snapshot): it takes the guard now. The append prune and close paths (`host_append_batch_prepare`) never carry a session row (`finish_execute`, `src/meta/append_plan.c`, takes only INODE, LANE, APPEND_CUR, APPEND_RSV and CLOSE_STEP images and refuses any other; prune and close add no owner image), so they needed no change and have none (an earlier draft of this page said otherwise; that was wrong). A real update of the row (fence, establish) stays exclusive.

### Change (K132)

`append_atomic_prepare` (`src/meta/append_plan.c`): for the unchanged `SESS_LOCAL` image only, a standing guard is not refused and the entry then writes nothing and does not bump the version; an exclusive intent still refuses; with no guard standing the entry is as before. The predicate "this image only reads the session row" exists in three copies: `host_owner_row_unchanged` (`src/server/raft_host.c`, used by the append path `host_append_image_payload` and by utimens `host_mtime_prepare`, which send it as `EFS_TXN_GUARD_VALUE`), the `owner` test in `append_plan.c` (`append_atomic_prepare`) and the test helper `prepare` in `tests/test_append_transaction.c`. The hashed-directory CREATE with a pending lease does not call it: it builds its `EFS_TXN_GUARD_VALUE` inline in `host_hashed_create_txn`. No new record kind, timer, sleep or bound.

Unit cases (`atomic_owner_guard` in `tests/test_append_transaction.c`, transaction layer, real session row): (1) two value guards of the same session stand: the entry applies, the row version is unchanged, both guard records still stand; (2) a namespace version guard observed before the entry: the entry applies without a bump, the guard's transaction commits (the verdict it had before: the entry was refused, the guard committed); (3) nothing guards the row: the version is bumped exactly as before and a guard that observed the old version is STALE (unchanged verdict); (4) an exclusive intent on the row: BUSY as today, also when the same transaction holds a version guard on the row as well (the guard must not hide the intent); (5) a guard on another input (the inode row) still BUSY, a guard on another session's row does not touch this row; (6) interleavings: a value guard stands, the fence answers BUSY, the entry applies, the fence still answers BUSY; two entries under one guard and the replay of one identity change neither row nor version; (7) fence first: a guard on the pre-fence bytes is STALE, the entry (also one planned before the fence) is FENCED, and a guard on the post-fence bytes does not let it through. Routing: `tests/test_append_owner_guard.py` now also drives `host_mtime_prepare`. The hashed CREATE routing is inline in `host_hashed_create_txn` and is UNTESTED: neither a unit test nor the load driver reaches it (the driver's `mixed` side thread creates plain files; the reviewer traced the driver and it never entered the pending-CREATE session image).

Not a case: "the row changed between capture and prepare". The atomic entry captures the owner image inside the same log entry it applies (`session_owner_capture`), so the image always equals the row and an image that differs from it cannot be built through the public entry; the exact-bytes compare and the `expected_len==new_len && !memcmp` part of the predicate are belts, and the mutants that drop them (reviewer R1, R3) are equivalent.

### Measurement (K132; intel1, TCP, 3 loopback members, 30 s runs, `scripts/evidence/task-gh/k132_pairs.sh`, driver `scripts/evidence/task-gh/k132_load.py` (the reviewer's `gh3_load.py`), 6 alternating pairs each, 4 KiB records, a second mount reads every file back; devel `6290ca516` against this branch)

| Workload | devel: calls over 2 s | devel: runs with one | devel: longest | devel: errors | devel records/s | branch: calls over 2 s | branch: runs with one | branch: longest | branch: errors | branch records/s | pairs with branch slower |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| continuous 4 threads | 0 | 0 | 0.72 s | 0 | 83.4 | 0 | 0 | 0.42 s | 0 | 83.0 | 4 of 6 |
| continuous 16 threads | 0 | 0 | 1.21 s | 0 | 120.9 | 0 | 0 | 0.75 s | 0 | 125.9 | 2 of 6 |
| continuous 64 threads | 190 | 6 | 10.22 s | 0 | 89.3 | 0 | 0 | 1.70 s | 0 | 145.9 | 0 of 6 |
| paused 4 threads | 0 | 0 | 0.48 s | 0 | 82.8 | 0 | 0 | 1.21 s | 0 | 82.8 | 3 of 6 |

All 48 runs: verdict ok, 0 EBUSY, 0 EIO, 0 missing, 0 duplicated, 0 corrupt records on the second mount. At 4 threads the branch mean is 0.5% below devel (4 of 6 pairs slower): inside run-to-run noise (that workload never has a standing guard to apply under), well within the 3% rule used in earlier rounds, but strictly below devel; reported, not hidden. At 64 threads devel has 190 calls over 2 s in every run (longest 10.2 s) and the branch none; 63% more records per second.

### Mutants (K132; each alone on a copy of the final tree on intel1; `scripts/evidence/task-gh/k132_mutants.py`)

All six are caught. Exemption applied to every image, version bumped under a standing guard, exclusive intent ignored, exemption removed: `test_append_transaction` (`atomic_owner_guard`) aborts. utimens owner image exclusive again, a changing session row routed as a guard: `tests/test_append_owner_guard.py` fails.

### Verification (K132; intel1, final tree; `scripts/evidence/task-gh/k132_verify.sh`; raw output `~/efs-artifacts/taskGH-20261113-k132/`)

All exit 0: `make -j8`, `make test-bins`, `make test`, `python3 tests/test_make_test_recipe.py`, `./tests/test_txn`, `./tests/test_session_fence_guard`, `./tests/test_append_transaction k114`, `./tests/test_append_transaction`, `./tests/test_append_cleanup`, `./tests/test_append_receipt`, `./tests/test_session`, `python3 tests/test_append_owner_guard.py`, `python3 tests/test_k129_idle_appender.py` x3, `python3 tests/test_k42_peer_stop_open.py`, `python3 scripts/tests_for.py server/raft_host --run`, `bash tests/sanitizer_check.sh asan`, `bash tests/sanitizer_check.sh tsan`. (Round 1 had a stub of `host_append_image_payload` in `tests/test_append_cohort.py` for a prune/close routing hunk; the hunk and the stub were removed in the review round, see below.)

### Review round (K132, Nov 13)

Independent review of `b6b197aaa`: MERGE, no blocking finding. Changes in this round: the dead `host_append_batch_prepare` routing and its cohort stub removed (item above); transaction cases (4) with a version guard, (6) and (7) added; stale texts corrected (`append_plan.c`, `sessions.md`, `k132_load.py`); errors on this page corrected. Measured by the reviewer and not explained: at 64 threads the `fence` run took 23 s on devel and on this branch (23.1 s and 23.4 s) and the fence landed after the writers' 30 s had ended (BEGIN applied after the writers stopped, no writer error); at 4 and 16 threads the fence took under 5 s on both. Whatever delays the fence at 64 threads is not the K132 defect (it is the same on both trees) and is open.

### Not verified (K132)

The hashed-directory CREATE guard routing is untested (no unit test; the load driver never reaches it; the unit test comes after K128 has landed). The 64-thread fence delay (23 s on devel and branch) is unexplained. The measurement is TCP, three loopback members, one host. utimens under load was not measured. The row timestamp of option B (dead owner) and every part of that note are design only.

## Merge-time review, wave 92 (Nov 13): K132

Independent review, host intel1, `b6b197aaa` against devel `6290ca516`; its findings were answered in a second commit (`307278f2f`: a dead routing hunk in `host_append_batch_prepare` removed, three unit groups added, text corrected). Raw output: intel1 `~/efs-artifacts/taskGH-review-k132-20261113/` (sha256 of `SHA256SUMS`: `76eb5c092fcbf16a2407968e396bef10a1c9db8569a8974c432de2c38bd58b2f`). Verdict: merge, no blocking finding.

| workload, 30 s runs | tree | runs | calls over 2 s | longest call (s) | records/s |
|---|---|---|---|---|---|
| continuous, 64 threads | devel | 3 | 78 | 8.11 | 94.8, 85.1, 87.8 |
| continuous, 64 threads | fix | 3 | 0 | 1.74 | 149.0, 145.2, 147.1 |
| continuous, 4 threads | devel | 3 | 0 | 1.22 | 82.8, 85.1, 77.3 |
| continuous, 4 threads | fix | 3 | 0 | 0.53 | 82.9, 82.0, 84.4 |
| mixed, 64 threads | devel | 1 | 15 | 8.57 | 98.1 |
| mixed, 64 threads | fix | 1 | 0 | 1.70 | 145.8 |

0 errors and 0 missing, duplicated or corrupt records on the second mount in every run.

- **Version bump.** The row's version is read only inside the apply that prepares a guard or an intent; the stored version is never re-read; fence and establish write without a bump. Nothing detects an append by the version, so skipping the bump under a guard loses nothing.
- **Fence.** No lost fence and no append after a fence: by reading, by a probe of 51 checks at the transaction layer, and live at 4 and 16 threads (0 acknowledgements after the fence returned).
- **Open.** The hashed CREATE routing (`host_hashed_create_txn`) has no test: "exclusive again" and "no session image" both pass every repository test. It waits for K128, which rewrites the utimens prepare that shares the code.
- **Not explained.** At 64 threads a fence took 23 s on devel and on the fix alike and landed after the writers had stopped.
- **Not from this change.** utimens returns EIO when a lane image is STALE at PREPARE; it shows more often here because utimens is more than twice as fast. That is K128.

## K129: the dead owner (design note, nothing built, Nov 13)

**The case.** A client SIGKILLed while it holds OPEN append reservation rows (it wrote and its last publication has not run; the idle publication of round 2 narrows this window to about 1.2 s after the last write, it cannot close it). Every other client's append to that file is refused (`append-open-by-other-session`, `EFS_MD_SESSION_APPEND_WAIT_OPEN`) and returns `EIO` after 25.7 s per call, for as long as the rows stand. Measured in round 1: 900 s cap, 35 calls, all `EIO`, nothing ended it.

### What exists today that could end it

| Mechanism | Who triggers it | How long | Notes |
| --- | --- | --- | --- |
| Clean-unmount revoke (`efs_client_session_end`, `src/client/inode_rpc.c`, D31) | the client itself, at unmount | seconds (shard steps in parallel; each shard's cleanup has a 20 s budget, `EFS_SESSION_CLEANUP_BUDGET_MS`, and each barrier step (STORAGE_FENCE, FENCE_LOC, FINISH) its own 15 s, `include/efs/session_revoke.h`; `efs_session_revoke`, `src/common/session_revoke.c`) | needs the owner alive; a SIGKILLed client never runs it |
| Operator: `efs-mgmt raft-session fence UUID`, then `cleanup-leases` and `cleanup-appends` (`cmd_raft_session_fence`, `src/mgmt/efs_mgmt.c`) | a human or a script | operator reaction time, then the barrier steps (15 s each) and per-shard cleanup (20 s budget each); resumable | the only path that ends the dead-owner case today; `docs/how-it-works/failure-routes.md` documents the log lines |
| Fence barrier itself (`ACTIVE(E)` to `FENCING(E+1)` to `FENCE_LOC` on every touched shard to `ACTIVE(E+1)`, I23) | whoever runs the coordinator above | one pass over the touched shards | `FENCE_LOC` is stopped only by standing guards and intents (`efs_txn_key_guarded`) |
| Session or lease liveness on the metadata leader | none | none | `graphify query "session liveness lease expiry revoke"` and a search of `session.c`, `raft_host.c` and `session.h` find no per-session activity stamp, TTL or deadline. The leases (`EFS_LEASE_*`) are per-open-file records, not a liveness signal; `expiry.c` is file-policy expiry. Clients connect to servers, the server keeps no table of client connections and cannot call a client |
| Op-id window ack (`q->ack` on every request) | the live owner, on each request | per request | the only recurring owner-sent signal, but nothing records when it last arrived |

What a fence does to the dead owner's data: the OPEN reservations are retired by session cleanup as `FENCED_HOLE` (`efs_meta_collect_append_completion`, `EFS_META_APPEND_FENCED_HOLE`): the ranges become holes (zeros) in the file. Bytes the application had been told were written (`write()` returned) but that were not yet published are therefore lost in the file. They are dirty client memory; with the owner SIGKILLed they are lost with it whatever the server does, so the fence does not make the loss, it makes the file consistent and writable again.

### Options (nothing here is built; each says which existing bound it uses)

**A. Nothing automatic; the operator command is the procedure.** Document `fence` plus `cleanup-appends` as the runbook for "appends to F fail with EIO and the log shows `append-open-by-other-session`". Sites: docs only (`failure-routes.md`). Bound: none new; the waiter's existing 25.7 s EIO is the signal. Dead owner: ended on operator action, bytes become holes. Partition of a LIVE owner: nothing happens automatically, so no data loss from a partition; but a stuck file stays stuck until a human acts. Risk: the operator may fence a live owner by mistake (same loss as below, human decision).

**B. Waiter-triggered fence on a stale OPEN row (event-driven, no timer thread).** The waiter that has just been refused for `append-open-by-other-session` for a full call budget (the 25.7 s after which it already returns `EIO`) asks the server for the age of the blocking row; the leader fences the owner's session through the existing revoke coordinator (client B runs `efs_session_revoke` against the owner's uuid, the same code `efs-mgmt` runs) when the row is older than a bound. Sites: the OPEN reservation image needs a reserve timestamp stamped by the proposer in the entry (the apply path must not read a clock; the 48-byte reservation value, `append_plan.c`, has none today; no compatibility concern, a new row encoding takes effect on a fresh cluster); the waiter path in `src/client/inode_rpc.c` / `write.c`; the revoke call. Bound: the owner's publication is expected within about 10 s (idle publication 1 s, the 100 ms pass, the REPORT sync deadline 8 s), but that is NOT a bound: the idle pass re-arms what it could not publish (`append_publish_idle`, `src/client/efs_fuse/append.c`), so a live owner whose publication keeps failing holds the row longer. The waiter's call budget 25.7 s is already longer than the expected time. Using "row older than the waiter's call budget" invents no timer. Dead owner: ended after about 26 s plus the revoke (barrier steps 15 s each, per-shard cleanup 20 s each), bytes become holes. Partition of a live owner: a partition longer than that bound fences a healthy client: it gets `FENCED` on its next request and the mount turns read-only (`mount session fenced`), and its acknowledged but unpublished bytes become holes. This is the data-loss case; it is bounded by "row not published for more than ~26 s", which a connected live owner normally does not reach (it can, if its publication keeps failing, see above), a partitioned one can. Risk: any client can fence any session (already true for mgmt); a clock-skew-free comparison needs the leader's clock for both stamp and check.

**C. OPEN rows carry a lease the owner renews through an exchange it already sends.** The leader keeps a per-session last-heard stamp updated by every request of the session (the op-id ack already travels), and the waiter-refusal path on the leader fences a session silent for longer than a bound. Sites: a new per-session stamp row written on request handling (a new write on the hot path, or kept in leader memory and lost at leader change, which then needs a grace period), the refusal path, the revoke. Bound: none exists to reuse (no TTL anywhere); it needs a new one, so it is not allowed without a ruling. Partition of a live owner: the same fence once silent past the bound; an idle but connected owner sends nothing and would be fenced unless it also sends a keepalive, a new timer in every client. Risk: highest.

### Recommendation

**Option A now, option B as the automatic path if the coordinator wants one.** A needs no code and no bound and is what exists; it leaves the stuck file to a human. B is the only automatic option that reuses existing bounds (owner publication expected within about 10 s, not a bound; waiter budget 25.7 s; revoke steps 15 s and per-shard cleanup 20 s) and starts no timer, but it needs a timestamp in the reservation row and makes a partition of a live owner longer than about 26 s lose its unpublished bytes; I recommend it only with that stated. C is not recommended (new timer, new hot-path state). The decision is yours.
