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
