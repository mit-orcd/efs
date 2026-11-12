# K129: an idle O_APPEND descriptor blocks other clients' appends (fix design and fix)

**Current state (Nov 12, UTC): DESIGN WRITTEN, fix not yet built.** Recommended owner-side fix: the existing 100 ms lease-retry worker in `src/client/efs_fuse/open.c` (`efs_open_retry_worker`) gets one more item per pass: publish the unpublished append ownership of any open descriptor whose ownership is older than the existing one-second bound, through the existing background publication call (`fuse_pressure_flush`, which never consumes a foreground write-back error). No new thread, no new timer, no sleep, no changed bound or attempt count. No stop condition fired. The dead-owner case (A's client SIGKILLed with OPEN rows) is not solved by it, only narrowed (below).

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
- Success is never reported for bytes whose PUT failed: the row is released as published only when the call returned `EFS_OK` **and** the inode has no unpublished data left; otherwise the ownership age restarts and the next pass tries again.

### Stop conditions

- New thread or timer: no. The 100 ms loop and `usleep` exist; no thread, timer, sleep, timeout, bound or attempt count is added or changed (the 400-attempt reserve loop and its 50 ms backoff are untouched).
- New lock order: no (above).
- Success for bytes whose PUT failed: no (above).

### Bound after the fix

B's wait behind an idle A is at most: the owner bound (1,000 ms from the burst start) + one worker period (100 ms) + the publication itself, then B's next reserve retry (backoff at most 50 ms, within the 400-attempt loop that was 25 s): about 1.2 s plus the publication time, against 25.8 s `EIO` today. The gate test derives its limit from the same constants.
