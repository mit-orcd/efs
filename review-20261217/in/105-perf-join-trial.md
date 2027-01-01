# 105 performance branch: trial join

Branch `claude/105-perf-join-trial`, merge commit `8c9fb307a3`: `astra/ior-write-path-20261231`
(04333e81cafb, "perf") into `astra/consolidate-105` (bb234b9d88d4, "cons"); merge base 7a1711b8fc.
Nothing was built or run on a host. A later consolidation round changes write.c, so the write.c part
needs a second look then.

## Conflict hunks

### 1. src/client/put_ticket_owner.c, `g_admit` initializer
- cons (7030bc9170, K408): `.cv` is not set statically; the constructor `ticket_clocks()` makes it monotonic.
- perf (e7a50e7570 and later): adds `.work` for the dispatchers; keeps a static `.cv`.
- Chosen: cons form plus perf's `.work = PTHREAD_COND_INITIALIZER`.
- Why: `.work` is only waited without a timeout. The one timed wait on `.cv` (linger, now in
  `admit_send()`) takes its deadline from `efs_cond_deadline_us`, so the monotonic cv is right.
- Sure: high.

### 2. src/client/read.c, fetch-pool cursor in `get_pool_run_budgeted()`
- cons (2279a2f433, K604) and perf: the same fix, advance by the batch size; `__sync` against `__atomic` relaxed.
- Chosen: cons line. Perf made `rr` unsigned, which the cons line accepts.
- Sure: high. Only difference is memory ordering (full barrier against relaxed) on a counter.

### 3. src/client/write.c, first reroute in `put_fragments_parallel_body()`
- cons (6a2b2fdae7 R1, bddc01119b, K413): `reroute_untried_fragments()` got an `avoid` mask.
- perf (e7a50e7570): skip the reroute for an admitted ticket, its placement is already in the ticket.
- Chosen: both: `if (rc == EFS_OK && !admitted) reroute_untried_fragments(ino, chunk_index, nodes, 0);`
- Sure: high.

### 4. src/common/rdma.c, `harvest_recv_wcs()`
- cons (90ac940d08, 1f9ac02c93, K279): count points under `EFS_RDMA_WAKE_COUNT`, `wake_write()` for `write()`.
- perf (e5ef03ec0c): up to eight completions per `g_reg_lock` hold.
- Chosen: perf's loop with every cons count point and `wake_write()` put back inside it.
- Why: the count points are inside the diagnostic build only; the product path is perf's text. In the
  diagnostic build `wake_bin()` (a clock read) now runs up to eight times per lock hold.
- Sure: high for the product build, medium for the diagnostic build (not type-checked).

### 5. src/common/rdma.c, `efs_rdma_message_ready()`
- cons (90ac940d08): count an empty or no-message wake.
- perf (8178e6548d): return receive credits before saying "nothing to read".
- Chosen: both, count first. The count compares `pr_tail` taken at entry and does not depend on the send.
- Sure: high.

### 6. tests/budgets.tsv
- Both sides rewrote the `test_d173_wire` row and added rows.
- Chosen: perf's `test_d173_wire` row (protocol 35) and `test_compact_inode` row, then all cons rows
  (k637 totals, k391, k670 comment, k592, k677). No duplicate first column.
- Sure: high. The protocol number is 35 (perf), over cons's 33; `test_d173_wire.c` already refuses 28..34.

## Clean merges that interacted (changed by hand)

### A. `park_admit()` (write.c 7532): compile error
git kept perf's three-argument `reroute_untried_fragments()` call. Now passes `avoid = 0`.

### B. R1 / K413 in the parked path (reviewer's P3)
R1 is carried, by this route:
- First placement: `park_admit()` reroutes with `avoid = 0` (7532), the same mask the direct path uses (6490).
- After a refusal or silence: the resumed job runs `put_fragments_parallel_body()` with `admitted` set.
  Only placement 0 skips admission (6514). `full_mask`, `quota_mask` and the `avoid` reroute (6598) are in
  that loop, so a replacement placement is rerouted, admitted and sent as in the direct path. The loop
  writes `job->nodes`, which `dcache_put_now_budgeted()` copies back.
- Sure: high by reading. No test drives a refusal through a parked job.

**Open, not changed (K176, older than R1):** when parked admission fails (`park_finish()` with `rc != EFS_OK`,
or a failed verdict on resume), the body's closing rule `EFS_ERR_BUSY && put_full_cluster()` →
`EFS_ERR_QUOTA` does not run. The direct path runs it when admission fails. A store already judged full
can answer BUSY instead of ENOSPC on a parked PUT. This is perf's code as it was; adding the rule to the
parked path is a design choice for its author.

### C. `pool_upload()` (write.c 14276): K429 and K481 missing on the parked path
perf's parked branch calls `dcache_put_now_budgeted()` itself and did only the K249 mark. cons added to
`dcache_put_now()` the reclaim wake on a stored PUT (143ed9ba5d, K429) and the final quota verdict to
flush waiters (5182807b6c, K481). Both are now in the parked branch too, only when the job is not still
queued. Sure: high that it was needed; medium on the whole K429/K481 behaviour with parked jobs, which no
test drives (the sliced harnesses abort on or stub the parked epilogue).

## Is a PUT still parked when `efs_client_put_settle_stop()` runs? (reviewer's P2)

No line at or before write.c 4880 checks it. What prevents it is that every producer waits for its jobs, and
a parked job is not complete:
- `put_pool_thread()` takes `continue` for a waiting job (14052) and does not reach `put_pool_complete()` (14063).
- `put_pool_run()` returns only at `bp.remaining == 0` (14265); the flush pipe drains `while (p->n)` (9807).
- `efs_dcache_reclaim_stop()` waits for `g_reclaim.active == 0` (13797).
- Order: `efs_wb_stop()` (efs_fuse/main.c 129), then in `efs_client_shutdown()` reclaim stop, flush all,
  `efs_client_stop_meta_flush()` (node_cache.c).

So the guarantee is structural; the comment above `efs_client_put_async_stop()` states it and nothing asserts
it. Two limits: `efs_client_stop_meta_flush()` returns at 4850 when the flush thread never started, so the
dispatchers are then not joined; the PUT pool threads are never joined at shutdown.

## Clean merges looked at, not changed
- `message_pause()` (rdma.c): perf's credit return and early ready check sit before cons's K588 arm and
  recheck. Both kept by git; the arm/recheck still precedes every sleep.
- read.c: cons's K665 victim choice and K667 cursor recovery and perf's prefetch mark and reply key share
  `was_read`/`tick` and no lock across the two sides (`seq_left_mu` is cons only). Read of both diffs only.
- raft_host.c, ops.c, ll_run.c, client_internal.h: both sides' hunks are in different functions.
- K439 gate (cons): a parked PUT holds its window longer, so a writer behind a dead unit span waits longer.
  It still ends when the resumed job closes the window.

## Tests changed to match
`put_worker_slice.py` and `test_u1_owned_write.py` (stubs for the two new calls in `pool_upload()`);
`test_k147_placement_cap.py` (the body's new argument); `test_k279_message_pause.py` (`advertised_data`);
`test_k408_ticket.py` (the linger moved to `admit_send()`).

## Checked on the Mac, and not
- 172 `tests/*.py` that name write.c, read.c, put_ticket_owner.c or rdma.c: every non-zero exit also occurs,
  with the same code, on both parents (14 tests). Reasons were not compared; those tests are unchecked.
- `cc -fsyntax-only`: write.c (with `pthread_condattr_setclock` defined away), put_ticket_owner.c, read.c,
  ops.c, node_cache.c, put_window.c, bufpool.c pass, also with `EFS_FAULTS=1` and `EFS_PUT_PHASE_DIAGNOSTICS=1`;
  handler.c and protocol.c pass plain. Apple clang and Mac headers, so not the Linux build.
- Not checked at all: rdma.c (also not with `EFS_RDMA_WAKE_COUNT`), raft_host.c, inode_rpc.c, efs_bench.c
  (Linux headers), linking, C tests, sanitizers, `scripts/evidence` mutants, any mount.
