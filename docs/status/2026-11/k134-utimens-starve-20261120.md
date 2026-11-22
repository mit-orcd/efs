# K134: a refused REPORT goes ahead of the next utimens (2026-11-20)

## Current state

**Verdict: PASS for the Linux checks (node9900); the fairness effect is real but one-sided: the writer gains about 1.6x and the utimens loop loses about 95 % of its calls (below).** Branch `claude/w7-k134-utimens-starve-144b18`, cut from `merge-wave107` (`55df2f632`); tested tree `629f0cff3` (fix `c5ae65ddb`; the later commit `96ad20f5d` only stubs the ordering note in the W155 REPORT splice test and was re-run: `test_w155_report_resolve.py` rc 0, then `make test` rc 0). This page is the findings page of K134; the K row, the ledger and `docs/status/README.md` are the coordinator's and are not touched.

## Cause (from [K128](k128-utimens-writer-20261113.md), measured there)

A continuous `utimensat` loop keeps an exclusive intent on the file's inode row for most of every interval (a call is about 11 ms at 8 lanes). A writer's REPORT that meets the intent is answered BUSY (`pub_pin_prepare`, `efs_txn_key_exclusive`), the client pauses `50 ms << attempt` (`rpc_writer_retry_pause`) and the resend meets the next utimens' intent. 71 % of the writer's time was that pause, in streaks (9, 6, 4 refusals in a row). A server-side park (K128 side branch) removed the BUSY answers and the writer was no faster: the woken REPORT finds the next utimens already standing. The order between the refused REPORT and the next utimens PREPARE was what had to change.

## Change

`src/server/raft_host.c` only (the REPORT BUSY pause in `inode_rpc.c`, `pub_pin_prepare`, `txn.c` and `host_pub_unit_commit` are untouched; the pause is neither shortened nor lengthened, and there is no sleep):

- `host_report_queue`: the K142 ordered-wait queue (`src/server/append_queue.[ch]`, leader-local memory, nothing replicated or persisted) keyed by inode and client uuid. It reuses the queue's lease (`EFS_AQ_LEASE_MS`, 1 s, refreshed by each refusal): a mount that gave up drops out by itself.
- `host_report_order_note` (called from `host_report_exec`, after every REPORT verdict): a BUSY verdict queues (or refreshes) the REPORT's mount on each inode of its records; any other verdict takes it out.
- `host_report_waits` (first statement of `host_regular_mtime`, before the read index and the capture): a utimens from a mount other than the queued one answers `EFS_ERR_BUSY` while the inode has a queue. The client's existing BUSY retry re-runs the call, so utimens keeps its POSIX result (0, times set, after the REPORT); U4's STALE receipt handling is not touched (the gate answers before any identity is captured, as `host_append_gate` does).
- Effect: after the first refusal at most the one utimens already past the gate stands in the REPORT's way (about 11 ms against a 100 ms first pause), so the resend finds the inode free; the REPORT's OK removes the entry and the loop continues. utimens from the REPORT's own mount and other inodes are not held back.

Known limits: only utimens yields (other intent-taking calls such as chmod, truncate, rename still refuse a REPORT as before); the queue lease (1 s) is close to the longest client pause (800 ms), so a REPORT whose resend is later than the lease loses its place and the old behaviour returns for that round; two nodes that both lead part of an inode's work do not share the queue (leader-local, as K142).

## Tests and mutants

[`tests/test_mtime_prepare_batch.py`](../../../tests/test_mtime_prepare_batch.py) (fast suite, existing budget row; the real `append_queue.c` is linked): another mount's utimens is BUSY before capture (executor not called) while a REPORT's mount is queued on the inode (also for the second inode of the REPORT); the same mount, an unqueued inode and a queue emptied by an OK verdict are not held back. It fails on the base tree by construction (the helpers do not exist).

| mutant (env of the test) | result |
|---|---|
| `EFS_K134_NO_GATE` utimens does not check the queue | killed (rc 1) |
| `EFS_K134_NO_NOTE` BUSY verdict does not queue the REPORT | killed (rc 1) |
| `EFS_K134_NO_LEAVE` a non-BUSY verdict does not dequeue | killed (rc 1) |

## Writer throughput beside the utimens loop (node9900, 192 cores, load 0.3 to 3.5 at the starts)

Environment: node9900, three loopback daemons (`tests/k33_daemons.py`, `tests/faults/efsd`), buffered FUSE, two mounts; base tree `55df2f632` and branch `629f0cff3`, both built by `make -j16 all` with `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`. Writer: 128 KiB pwrite + fsync on the 8-lane file; loop: `utimensat` on the other mount. Raw logs on node9900 `~/efs-artifacts/k134-20261121/` (`SHA256SUMS` there, not committed).

Reproduce (in each tree, `TMPDIR` on the host): `python3 scripts/evidence/k121/utimens_cost.py --lanes 1 --b-lanes 8 --runs 1 --calls 200 --no-c --out DIR` (part b) and `python3 tests/test_k128_writer_stall.py` (8 s window). Cleanup: the scripts stop their daemons; `~/bin/edelete --force --delete` the trees.

**8 s window (`test_k128_writer_stall.py`, 3 runs each, fraction = writer rate beside the loop / alone):**

| tree | writer fraction | writer ops/s | writer longest ms | utimens calls in 8 s |
|---|---|---|---|---|
| base `55df2f632` | 0.32, 0.24, 0.27 | 187, 132, 146 | 705, 707, 705 | 3,686; 3,924; 3,792 |
| branch `629f0cff3` | 0.51, 0.44, 0.42 | 296, 247, 227 | 108, 141, 108 | 200; 245; 217 |

**Part b, 200 `utimensat` calls, 5 runs each:** writer fraction base 0.27, 0.57, 0.59, 0.29, 0.33 (windows of 0.4 to 0.7 s, because 200 utimens calls take 0.3 s there); branch 0.60, 0.62, 0.52, 0.63, 0.56 (windows of 7.7 to 9.3 s). No utimens failed and no writer error in any run of either tree.

Reading. The 700 ms writer pause is gone (longest 108 to 141 ms, the first 100 ms pause plus the reply) and the writer runs at 0.42 to 0.51 of its alone rate instead of 0.24 to 0.32 (about 1.6x). **The cost moved to the utimens loop**: it makes 200 to 245 calls in 8 s instead of about 3,800, because each refusal of a utimens takes the client's BUSY pause (100 ms and up) and the loop meets a queued REPORT about once per writer refusal. Neither side starves (the utimens loop completes every call, p50 1.8 ms, max 355 to 755 ms), but the two do not progress in proportion: the invariant of K134 ("both make progress in proportion") is met for the writer and only loosely for the utimens loop. A finer gate (yield only for the one utimens that would overlap, or a bounded number of yields per queue entry) is the next step if the coordinator wants proportion; not built here. The base gap to the K128 numbers (0.00 to 0.35) is the host: node9900 has far lower latency (utimens p50 1.4 ms against 11 ms on intel).

## Linux checks (node9900, tree `629f0cff3` unless noted)

| command | rc |
|---|---|
| `make -j16 all` (base and branch), `make -j16 tests/faults/efsd` (both), `make -j16 efsd` | 0 |
| `make test` first run | 2: `test_w155_report_resolve.py` spliced `host_report_exec` without the new note function; fixed in `96ad20f5d` |
| `make test` after the fix | 0 |
| `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check` | 0, 0 |
| `tests/sanitizer_check.sh tsan` | 0 (70 run, 0 failed) |
| `tests/sanitizer_check.sh asan` first run | 1 (84 run, 1 failed: `pump_logging`, an assertion on telemetry text in the node logs) |
| `pump_logging` under ASan alone, branch twice, base once | 0, 0, 0 |
| `tests/sanitizer_check.sh asan` second run | 0 (84 run, 0 failed) |

The first ASan failure is in a logging test the change does not touch; it passed in three isolated reruns and in the full rerun, and I did not find its cause (the run overlapped no other job of mine; the host is shared).

## Review follow-up: design answers, no product code (2026-11-21)

The coordinator's review of `9f2b0de91` says DO NOT MERGE: the queue turns a utimens away instead of removing the conflict, and its 1 s lease outlives the client's utimens retry budget (8 tries, 2, 4, 8, 16, 32 ms pauses and the rest 32 ms: about 156 ms, `src/client/inode_rpc.c:3237-3256`), so a dead writer mount can make other mounts' `utimensat` return EBUSY for up to 1 s. The queue is not to be patched further; K134 stays a known limit unless the design below is chosen. Everything below is read from source and not run.

**1. Why utimens refuses a REPORT, and can it not conflict at all?**

- A regular-file utimens is an exact-image transaction: `efs_meta_capture_mtime` (`src/meta/meta_apply/mtime.c:8-60`) captures the inode row image and the image of every active lane (up to 65 keys), sets `mtime_gen = old + 1` and `base_mtime` on the row, and sets each lane's `mtime_gen`, `max_mtime = 0`, `++seq`. The PREPARE puts an EXCL intent on each key until DECIDE/RESOLVE (`efs_meta_execute_mtime`, `mtime.c:63-`). The reason for exactness is that utimens is the only time source that can move a timestamp backwards (`docs/how-it-works/architecture.md` lines 919-920, 948-953), so lanes must be fenced at one generation.
- The REPORT's pin is `pub_pin_prepare` (`src/meta/meta_apply/pub_stage.c:336-381`). Its first check is `efs_txn_key_exclusive(kv, key, klen)` (line 358; `src/meta/txn.c:249-263`), which answers BUSY if any intent stands on the inode key. That check cannot tell a utimens intent from a truncate, rename or unlink intent. What the pin then relies on is only `row.generation == gen && row.content_epoch == epoch` (lines 361-367). A utimens image changes neither (mtime.c:41-45 touches `mtime_gen`, `base_mtime`, `base_atime`, `base_ctime`). The pin itself writes a separate pin record (line 368-379), not an intent or guard on the inode key.
- So the conflict is one-way and avoidable in principle: the pin refuses because the check is blind to what the standing intent changes. Option A (preferred): when the standing intent on the inode key is an EXCL whose new image keeps `generation` and `content_epoch` (the intent stores its value; `parse_excl`, `txn.c:484`), the pin does not refuse. The pin stays valid whichever way the utimens ends, a later truncate or rename still conflicts with the pin record as today, and the utimens needs no change, so U4's STALE receipts are untouched. Not an option: making the pin a shared GUARD (`EFS_TXN_GUARD_VALUE`, `txn.c:1058-1065`), because any EXCL prepare conflicts with a guard (`guards_conflict`, `txn.c:172-189`), which would turn the starvation around onto utimens.
- The REPORT's lane side already has its own mtime rule (lane `mtime_gen` guard: an older-generation REPORT mtime cannot resurrect an invalidated one, architecture.md line 951). Whether the lane publication itself (a plain one-entry write on the lane shard) is refused by a standing lane intent was not read and must be checked first; if it is, the same intent-kind test is needed there. Commutative application of the utimens (apply it as an ordered attribute update and drop the exact-image PREPARE) is a larger change: it breaks the backwards-time fence that needs the 65-key atomic generation, so it is not recommended for alpha.

**2. If they must conflict: who waits, and where does a fair hand-off live?**

The REPORT should wait, once, on the server, and the utimens should never be told BUSY because of a REPORT. Fair order: the leader that already holds the inode keeps a leader-local FIFO of REPORTs refused on that inode and runs them in the gap between two utimens transactions (the utimens executor, not the client, takes the hand-off: after RESOLVE and before the next capture, drain the queue). Required properties, all of which the rejected queue lacked: (a) no utimens is ever failed or told to retry because of a queued REPORT, so no application call can see EBUSY from it; (b) an entry is owned by the REPORT's in-flight RPC, not by a time lease: it is removed when that RPC ends for any reason (reply, connection loss, fence, deadline), so a dead mount cannot hold it; (c) the wait is bounded by the REPORT's own deadline, which is already sent by the client; (d) it is keyed per inode, not per mount, so two writer mounts refusing each other cannot starve a third mount (review S1), and it covers `irecs` as well as `recs` (S2). The K128 side branch (park without order) showed that a wait alone is not enough; the order at the executor is what is new. This is a design of the same size as K142 and needs the lane-intent question in 1 answered first.

**3. What a gate test must assert**

On the same cluster, with the writer (128 KiB pwrite + fsync, 8 lanes) and the `utimensat` loop each run alone for a fixed window and then together on two mounts, 3 or more runs per tree, with a latency histogram of both sides:
- writer rate beside the loop at least 0.5 of its solo rate (base 0.24 to 0.32), and its maximum pause below the lower of 300 ms and half the window;
- utimens rate beside the writer at least 0.5 of its solo rate (the rejected queue: about 0.05);
- zero EBUSY or any non-zero errno returned to either application call, across all runs, counted at the syscall; a utimens that returns a result must carry the POSIX result (the times set);
- a dead-writer case: kill or fence the writer mount mid-refusal, and every `utimensat` from the other mount in the following 2 s returns 0 within its solo p99 times a small factor;
- two writer mounts plus a utimens mount: all three above their floors;
- the test is wired into a make target with a `tests/budgets.tsv` row (the current `tests/test_k128_writer_stall.py` is not wired and asserts only a writer fraction of 0.02, which the base already meets).
The page still lacks utimens-alone rates and latency histograms for both trees and a log path for part b; those belong in that gate's first run.

## Option A checked against the lane publication: unsafe as a pin-only change (2026-11-21, source only)

Coordinator's point 1: is the REPORT's lane write refused by a standing utimens lane intent? **Yes.**
- A REPORT stages one `EFS_TXN_PUBLISH` per chunk key and, last, the pin on the inode key (K128 page, notes on the REPORT handler). The chunk-key stage runs `publish_inner_as(kv, &p, NULL, &dry)` (`src/meta/meta_apply/pub_stage.c:438`), which ends in `meta_write_batch_as(..., dry)` (`src/meta/meta_apply/publish.c:88-92`). Its check, `meta_write_check_as` (`src/meta/meta_apply/rows.c:17-65`), answers BUSY through `efs_txn_key_exclusive` for the lane row and for the chunk's lane key (CHUNK case, rows.c:31-40), and for the inode row when the publish writes it (`touch_inode`, `publish.c:573-580`). The COMMIT repeats the same check (`pub_stage_commit`, `pub_stage.c:491-512`, `publish_inner_as(..., &self)`).
- utimens holds exclusive intents on the inode row and on every active lane for the same window (`mtime.c:41-60`). So a REPORT is refused at its chunk stage whenever the pin would have been refused. A change of the pin alone changes nothing measurable, because the stage in front of it still answers BUSY.
- The lane test cannot be relaxed the same way. The pin never writes the inode row, so ignoring an intent that keeps `generation` and `content_epoch` is safe. The publication read-modify-writes the lane row (chunk map, `max_end`, `seq`, mtime) and, on an extension, the inode row. utimens' exclusive image on those rows is the exact bytes its COMMIT writes back, so a publication applied over it would be lost or would break the image the backwards-time fence relies on. Admitting the stage over the intent and applying it at RESOLVE does not help: the stage's "applies now" proof (`pub_stage.c:436-437`) no longer holds, a COMMIT-decided publication would be refused again by the next utimens intent, and nothing orders the two, so the starvation moves to after the durable decision.

So option A, as asked, is stopped here: no code, no new branch kept, no queue. What remains is the other direction named earlier: remove the exclusion on the lane rows by making utimens' lane images commutative (an `EFS_TXN_REDUCE` carrying `mtime_gen`, which exists at `txn.c:1068-1075` and never conflicts among reduces), keeping the inode row as the exact image. Open questions for that design, not answered: that a reduce can express "reset `max_mtime`, raise `mtime_gen`, adopt the epoch" and the `seq` bump; that a publication racing the reduce keeps the backwards-time rule; the 65-key atomicity the fence relies on. That is a transaction-layer change and a design of its own.

## Not verified

More than three members, more than 8 lanes, other hosts (the K128 numbers are intel; this run is node9900 only); the cause of the one `pump_logging` ASan failure; the queue lease against an 800 ms client pause under heavy load; a leader change between the REPORT's refusal and the utimens (the queue is leader-local; a new leader starts empty, so the old behaviour returns for one round).
