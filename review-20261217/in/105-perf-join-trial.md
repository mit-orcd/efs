# 105 performance branch: trial join

Branch `claude/105-perf-join-trial`, merge commit `8c9fb307a3`: `astra/ior-write-path-20261231`
(04333e81cafb, "perf") into `astra/consolidate-105` (bb234b9d88d4, "cons"); merge base 7a1711b8fc.
Host results are in the last section. A later consolidation round changes write.c, so the write.c part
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
- Sure: high by reading. A refusal through a parked job is now driven by `test_k176_parked_full.py` (F1 below).

**K176 in the parked path (reviewer's F1), fixed in 1df310c250:** when parked admission failed
(`park_finish()` with `rc != EFS_OK`, or a failed verdict on resume) the body's closing rule
`EFS_ERR_BUSY && put_full_cluster()` -> `EFS_ERR_QUOTA` did not run, so a full store answered BUSY where
the direct path answers ENOSPC. Both exits now apply it with `refused = 0` (no fragment of this job was
sent). This came from the perf branch as it was, not from a resolution.
`tests/test_k176_parked_full.py` drives the parked job through six cases; without the fix the two
"BUSY admission on a full cluster" cases fail (`rc=-13 want=-11`, no K481 verdict), the other four pass.
In `make test` (through `test-wb-runtime`) with a `tests/budgets.tsv` row.

### C. `pool_upload()` (write.c 14276): K429 and K481 missing on the parked path
perf's parked branch calls `dcache_put_now_budgeted()` itself and did only the K249 mark. cons added to
`dcache_put_now()` the reclaim wake on a stored PUT (143ed9ba5d, K429) and the final quota verdict to
flush waiters (5182807b6c, K481). Both are now in the parked branch too, only when the job is not still
queued. Sure: high that it was needed; medium on the whole K429/K481 behaviour with parked jobs:
`test_k176_parked_full.py` drives the parked epilogue's refusal and quota verdict, not a parked job that
stores and wakes K429 waiters.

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
`test_k408_ticket.py` (the linger moved to `admit_send()`); `test_fold_observation.py` (`put_full_cluster`
stub for F1); `test_k435_ended_sessions.py` and `test_k486_other_copies.py` (protocol 33 -> 35, manual
mounted tests, not run).

## Checked on the Mac before the host run
- 172 `tests/*.py` that name write.c, read.c, put_ticket_owner.c or rdma.c: every non-zero exit also occurs,
  with the same code, on both parents (14 tests). Reasons were not compared; those tests are unchecked.
- `cc -fsyntax-only`: write.c (with `pthread_condattr_setclock` defined away), put_ticket_owner.c, read.c,
  ops.c, node_cache.c, put_window.c, bufpool.c pass, also with `EFS_FAULTS=1` and `EFS_PUT_PHASE_DIAGNOSTICS=1`;
  handler.c and protocol.c pass plain. Apple clang and Mac headers, so not the Linux build.

## Host run (fcstor012, shared, activity build, 2027-01-01)

- Builds (`make -j12 all test-bins decoder-bins`): head 1df310c250, the same head with
  `EXTRA_DEFS=-DEFS_RDMA_WAKE_COUNT=1` in its own directory, cons bb234b9d88d4, perf 04333e81cafb: all rc=0,
  95 warnings each, same warning lines after line numbers are removed. The wake build's efs-fuse has the
  `K279` report string, the plain one does not.
- `make -i test`, serial, one tree at a time. fcstor012 is server-only, so each tree's `efs-fuse` and
  `fusermount3` were stubs that exit 77: tests needing a mount are NOTRUN. No mount of this run was seen in
  /proc/mounts (sampled every 0.2 s).

| tree | `(ignored)` lines |
|---|---|
| head 1df310c250 | 17 |
| cons bb234b9d88d4 | 11 |
| perf 04333e81cafb | 16 |

- All three, NOTRUN at the mount stub (6): b6_room_claimant, k102_removed_inode_flush,
  k190_swept_base_live, k293_rename_cells, k38_swept_hint_live, k90_unmount_enospc.
- All three, failed on my stub, so **not compared and owed on a mount host** (5): cli_surface, env_removed,
  transport_select, k566_perror_export, build_libfuse (they run or inspect the `efs-fuse` binary without
  needing a mount; build_libfuse reads its RUNPATH, and line 359 expects /data1/efs/libfuse, which this host
  does not have, so it may stay red here with the real binary).
- NOTRUN or skip lines from commands that exited 0, same in all three: cluster_stop (no cluster scripts),
  direct_io_required (mount stub), efs_build (tree has no .git), rdma_memcheck (no valgrind header),
  soak_symlink_probe (skipped=1). A mounted test that passes silently without mounting would not show here.
- **Green on cons, red at head, inherited from perf (5):** k518_lock_window, lookup_parent_boundary,
  node_left_refused (harness compile errors), truncate_prefix (slice marker not found): same output at head
  and perf, so what they cover is untested on the join. live_protocol_version: perf's
  `test_gc_status_expiry.py` form, plus, at head only, two cons harnesses still declaring 33. 87fe83e584
  changes that number to 35 (not asked for; neither harness was run, and whether their hand-built messages
  still fit protocol 35's inode wire form is unchecked). The test stays red on the perf part.
- Head only (1): the new test_k176_parked_full did not compile under gcc 11.5 (`-Werror=array-parameter`).
  Fixed in 3f1fbeeb02. On the host the fixed file then passes 6/6, and with write.c from before F1
  (604b2cd22d) fails the two BUSY-on-full cases.
- The list ran at 1df310c250, where the new harness FAILED (compile). Its 6/6 pass is a by-name run of the
  fixed file; the full `make -i test` was not repeated after 3f1fbeeb02 and 87fe83e584 (test files only).
- `make docs-check` on the Mac at the branch: 5 of 6 pass; `links` fails on two d173 status pages (missing
  `scripts/evidence/rdma-staging/*` and a grok review). Both pages come from the perf branch, which does not
  hold those targets either; cons does not have the pages.
- Not run: any mount, sanitizers, RDMA tests beyond what `make test` holds, the manual and long targets.
- Logs on fcstor012, node-local: /tmp/efs-join1-erbmi1/{head,cons,astra}.test.log, *.build.log, progress.log.
