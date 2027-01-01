# src/client/ — client — efs-fuse

## Files

- `efs_fuse/` — the FUSE adapter, one file per area with its interface and contract in `<area>.h` next to it (read `efs_fuse/README.md`, then the area's header; `fuse_internal.h` is the 80-line shared core; the concatenation order is `MODULES["efs_fuse"]` in `tests/csrc.py`): `support.c` crash handlers, stats, features, virtual inodes, invalidation, find, access checks; `find_res.c` the `.find` result cache; `getattr.c` lookup memo, getattr, readdir; `open.c` open references, leases, open, read; `writeback.c` write-back pool; `append.c` append and pressure flush; `write.c` write admission, store, fsync, flush; `namespace.c` create, mkdir, unlink, attributes, link, truncate; `release.c` release, drain, rename, lseek; `plock_init.c` POSIX locks and `FUSE_INIT`; `lookup.c` lookup and setattr; `ll_run.c` operation bodies; `main.c` destroy, gated wrappers, op table, `main`. `client.c` — client setup, connection pool and mount state; `client.c` — client setup, connection pool and mount state; `efs_bench.c` — benchmark driver.
- `ops.c`, `read.c`, `write.c`, `inode_rpc.c` — path logic, reads, writes and inode RPCs; `write.c` owns the dirty cache.
- Map of `write.c` by concern (state, mutexes, entry points, logs, tests, lock order): [write-path-map.md](../../docs/how-it-works/write-path-map.md); `make docs-check` keeps it complete. Where to start:

  | Symptom | Concern |
  | --- | --- |
  | `dcache-flush-fail stage=put` or `stage=put-window` | Flush pipeline, PUT window |
  | `dcache-inode-gone`, `force-discard` | Flush pipeline, Write-back error state |
  | `put_fragments ... only N/M peers live`, `... placing again`, `put quota backpressure` | Fragment PUT send, Node notes and rerouting |
  | `put_fragments ... degraded acknowledgement`, `put-reply fault` | PUT replies and degraded acknowledgements |
  | `report-stuck`, `report-loop`, `report-sync-fail stage=`, `report-slot-timeout`, `report-yield` | REPORT driver |
  | `report-pressure`, `report-admission timeout` | REPORT admission and publication slots |
  | `report-stale`, `report-replay`, `report-span-lost` | Stale replay |
  | `publish-contention`, `publish-stalled` | Publication units |
  | `efs: putid table NOMEM`, `rejected unowned staging observation` | PUT ids and ticket ledger |
  | `mtime-pin: table full` | Dirty sets and mtime pins |
  | `close()` or `fsync()` returns EIO | Write-back error state, then the concern of the log line before it |
  | dirty bytes high, reclaim threads busy | Reclaim |
  | write blocks or fails before any PUT | PUT pool and write entry, Dcache store and read |
- `put_window.c` — the PUT window (per-inode count of PUTs between marking a slot clean and recording its chunk; contract in `put_window.h`, guide below); `writer_state.c` — per-file writer state; `data_commit.c` — per-stripe fsync commit record (K35).
- `progress.c` / `progress.h` — waits that end on lack of progress, and the append lock's FIFO type (K171 change 1; no caller yet; contract in `progress.h`).
- `stage_evict.c` — staging-table evictor; `bufpool.c` — shared body/scratch budget; `buf_memory_limit.h` — startup cgroup-v2 ancestor ceiling and proportional body-budget bound; `node_cache.c` — peer up/down marks.
- `put_phase.c` / `put_phase.h` — compile-OFF PUT phase observer; fixed shared atomic rows, external native bounded snapshot reader, no operation-path output. See [diagnostic contract](../../docs/how-it-works/put-phase-diagnostic.md).
- `put_ticket_owner.c` — the active PUT ticket ledger. [PUT to REPORT ownership](../../docs/how-it-works/put-report-transfer.md) traces landed bytes, dirty snapshots, exact acknowledgement and settlement.
- `stop_phase.c` — unmount progress observer; `commands/` — Python generators for command help (not C).
- Header-only: `client_internal.h` (shared client state), `metadata_read_route.h`, `read_peer_order.h`, `reply_buffers.h`, `sparse_metadata.h`, `stop_control.h`.

## Contract

- Interface: [`client_internal.h`](client_internal.h) (no cache lock may be held across RPCs); public headers `efs/metadata.h`, `efs/writer_state.h`, `efs/write_extent.h`.
- Invariants: I12–I15, I20–I24 on the client side, per [architecture §4](../../docs/how-it-works/architecture.md#4-invariants) and the FUSE contract [§7.7](../../docs/how-it-works/architecture.md#77-fuse--kernel-interface-contract).
- Lifetime rules for ACK queues, buffers and stop callbacks are in the comments of their headers; not summarized here.

A pressure flush selects at most `EFS_WRITE_PIPELINE` dirty chunks.
For 128 KiB chunks, if the first write is a patch, PUT workers can prepare
the snapshots concurrently. The pool must have room for each snapshot and
merge base, the parity reserve and a spare copy. A smaller budget keeps
preparation serial. Each allocation still checks the buffer limit. Workers
act on behalf of the pressure waiter through admission and completion.
The flush waits for every submitted job before returning to REPORT.

Pressure flush allocations return an allocation-local reason through
`efs_buf_alloc_result`. Only `efs_dcache_flush_pressure_ino`,
`efs_client_report_pressure_ino` and `efs_append_flush_report` (the flush a
`write()`, `fsync`, close, `fallocate` or `utimens` runs itself) enable the local `EFS_ERR_DRAIN_BUDGET` status;
`put_pool_run` carries that scope to queued jobs and `put_pool_thread` restores it
afterward, and `replay_fan_run` carries it, with the submitter's pressure waiter,
to the STALE replay threads (so their own frees do not re-run the pass at once).
Copy, merge-base, parity and replay-buffer failures preserve their own result. A
genuine allocation/storage failure takes precedence over a budget cut in
`flush_pipe_drain`, in `replay_fan_thread` and between a flush and its REPORT
(`pressure_flush_locked`); no pool-wide counter classifies errors. In the replay
fan a cut also takes precedence over BUSY (the round's deadline or a replay's
own), as a flush's cut does over its REPORT's BUSY; `flush_pipe_drain` still
lets BUSY replace a cut. A replay's progress is not counted as published
(`pressure_changed_locked`; K170, owed).
This status is internal, never a wire or stored value. Foreground callers retain
NOMEM outside that pressure scope.

A call that must publish first (a `write()`'s unit past 64 chunks, `O_APPEND`
periodic and reservation publications and `O_SYNC`/`O_DSYNC` flush; `fsync`, close,
`fallocate`, `utimens`, `ftruncate`/`truncate` and `open(O_TRUNC)`) goes through `efs_append_flush_report`: a budget cut
there waits on the buffer-pressure waiter, with no append lock held, and
publishes again until the call's deadline, 30 s from its start when it has none
(`flush-room-wait caller=`, printed with `EFS_DCACHE_TRACE`). An `O_APPEND` write
waits there, and for another appender's publication, before it takes an operation
identity (it takes one just before the send, K171); one a reserve was sent under
stays across both waits, to be replayed. A truncate's later REPORT (`efs_client_truncate`)
runs outside the pressure scope: a refused replay buffer there is still ENOMEM.

## Calls

- May call: `common/`, `wire/`, `meta/metadata.c` staging table, `data/` via headers. Observed private includes: `bench/*`, `common/*`.
- Called by: tests and `mgmt/` (observed `client/stop_control.h`). It must not call `server/` internals.

## Tests

Select the catalogue rows ([tests/budgets.tsv](../../tests/budgets.tsv), column `subsystem`) and print their commands (add `--run` to execute after `make all`):

- `python3 scripts/tests_for.py client/bufpool`
- `python3 scripts/tests_for.py client/client_internal`
- `python3 scripts/tests_for.py client/data_commit`
- `python3 scripts/tests_for.py client/efs_fuse` (all 171; one file at a time: `client/efs_fuse.open`, `.append`, `.writeback`, `.write`,
  `.namespace`, `.release`, `.getattr`, `.lookup`, `.ll_run`, `.plock_init`, `.support`, `.find_res`, `.main`; see [`efs_fuse/README.md`](efs_fuse/README.md))
- `python3 scripts/tests_for.py client/inode_rpc`
- `python3 scripts/tests_for.py client/node_cache`
- `python3 scripts/tests_for.py client/ops`
- `python3 scripts/tests_for.py client/progress`
- `python3 scripts/tests_for.py client/read`
- `python3 scripts/tests_for.py client/reply_buffers`
- `python3 scripts/tests_for.py client/stage_evict`
- `python3 scripts/tests_for.py client/write`

**PUT window (`put_window.c`).** Owns the per-inode, per-chunk count of PUTs that have marked a dcache slot clean but not yet recorded the chunk in a dirty set: the list of open windows (inode, chunk, opening order, watch of the opener's wait record), the all-inode total, one private mutex and condition variable. `write.c` calls `put_win_open` and `put_win_close` around a PUT and `put_win_wait` (flush, every chunk of the inode) or, in `read.c`, `put_win_wait_ci_mark` (one chunk, the windows open at the mark) to wait; it never reads the state. Contract in [`put_window.h`](put_window.h): `put_win_mu` is a leaf (opens run with `dcache_io_mu` and `dcache_mu` held, closes with both or neither, waits with none); every open that returned `EFS_OK` is closed once on every exit, in the same wait scope (a close matching no open window does nothing); a wait returns 0, 1, `EFS_ERR_BUSY` at its bound (without a wait scope the earlier of `max_ms` and the RPC deadline; in one, `EFS_WAIT_B_MS` after the later of its start and the progress or close of a window open at entry, K171), or `EFS_ERR_IO`, and a close wakes it. The window does not say what bounds the PUT itself (deadline, retries, quorum, completion): see [`put-lifecycle.md`](../../docs/how-it-works/put-lifecycle.md). Interface test: [`tests/test_put_window_interface.c`](../../tests/test_put_window_interface.c), every case a `test_...` function, `./tests/test_put_window_interface --list` names them.

| Operation or invariant | Cases | Command |
|---|---|---|
| `put_win_open` then `put_win_close` leaves the inode's window closed; two opens need two closes; windows of other inodes do not block | `test_open_close_closes`, `test_two_opens_need_two_closes`, `test_other_inode_not_blocked` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_open_close_closes test_two_opens_need_two_closes test_other_inode_not_blocked` |
| `put_win_wait` returns 0 at once when nothing is open | `test_wait_returns_at_once_when_closed` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_wait_returns_at_once_when_closed` |
| A `put_win_wait` that overlaps a `put_win_close` ends (returns 1 if it blocked, 0 if the close came first); the wake itself is not pinned | `test_close_wakes_wait` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_close_wakes_wait` |
| `put_win_wait` gives up with `EFS_ERR_BUSY` at its own bound and at the caller's RPC deadline, and releases the mutex | `test_wait_gives_up_at_its_bound`, `test_rpc_deadline_caps_the_wait` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_wait_gives_up_at_its_bound test_rpc_deadline_caps_the_wait` |
| Windows of many inodes do not block other inodes | `test_many_inodes_do_not_block_each_other` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_many_inodes_do_not_block_each_other` |
| Concurrent open, close and wait from several threads end closed (TSan entry) | `test_concurrent_open_close_ends_closed` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_concurrent_open_close_ends_closed` |
| A close that matches no open window does nothing | `test_stray_close_does_nothing` | `make tests/test_put_window_interface && ./tests/test_put_window_interface test_stray_close_does_nothing` |

The wait in a wait scope, the reader's scope and closes by the opener only (K171, stopped clock) are in [`tests/test_put_window_deadline.py`](../../tests/test_put_window_deadline.py): `python3 tests/test_put_window_deadline.py`.

**Caller proof (`tests/test_put_window_callers.py`).** Every exit of a flusher closes the window it opened (real `put_window.c`, flusher functions cut out of `write.c`, cache and PUT stubbed): PUT ok, PUT failed and re-dirtied, inode retired, failed batch drain, merge-base allocation failure, merge-base fetch failure, fetch finding the inode gone, and a window that cannot be allocated; `scripts/put_window_mutation.py` deletes each of the nine `put_win_close` calls and lists the scenarios that fail. Scenarios `ok` `fail` `retired` `drain` `nomem` `fetch` `fetch_retired`, one per run: `python3 tests/test_put_window_callers.py ok`; `python3 tests/test_put_window_callers.py fail`; `python3 tests/test_put_window_callers.py retired`; `python3 tests/test_put_window_callers.py drain`; `python3 tests/test_put_window_callers.py nomem`; `python3 tests/test_put_window_callers.py fetch`; `python3 tests/test_put_window_callers.py fetch_retired`.

## Open findings

- [K35](../../docs/status/alpha-1.0-2plus1-checklist.md) — fsync COMMIT on every node returns `EIO` while a member is down (`data_commit.c`).

**READDIR transport retry (K114/U4).** `efs_client_rpc_readdir_cur` repeats a failed send or receive on another voter, from the unchanged name/source cookie, within the existing 16-attempt limit and caller deadline. Each receive uses the silent-peer hook. Failed or malformed attempts publish no entries/count/cursor. Each successful page is freshly proved by the server; this is not a snapshot spanning pages. `python3 tests/test_u4_readdir_retry.py` executes the actual function with lost reply/send, malformed replacement, exhaustion and deadline cases. Live Linux cut/leader/replay qualification is still owed; see the [U4 evidence page](../../results/u4-readdir-identity-work-20261118.md).

**Delegation read retry (K236/K114).** `delegation_query` admits only the
DELEGATION, DELEGATION_NEXT and DELEGATION_ATTRS read tags to the existing
silent-peer exchange. A failed attempt repeats the identical FileID, cursor
and requester identity on another voter, retaining the eight-attempt cap,
caller deadline and full reply validation. A definite application result is
returned unchanged. The callback watcher therefore need not wait out the
raw transport timeout on a stopped member. Delegation mutations and the
revocation ladder retain their existing transport; a late revoke BEGIN
must never be introduced after FINISH. `python3 tests/test_k114_read_sites.py
query` executes the real query and exchange bodies for all three tags and
rejects a mutation tag; `report` retains the raw-revocation exclusion.

**XATTR identity (K114/U4).** SET/REMOVE allocate one bounded client opid slot and carry its UUID/epoch/sequence/ack through retries. The handler requires the full suffix; old session-only mutation frames are refused. GET/LIST remain read requests. Reply cuts remain disabled pending live qualification. `python3 tests/test_u4_xattr_receipt.py` executes the client framing, handler, host packing/apply and metadata blob/window paths with controlled transport/session seams.
