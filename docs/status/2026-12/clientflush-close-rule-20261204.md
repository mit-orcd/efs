# The flush of fsync() and close(): K249 first, step 1 on an entry set (Dec 4, design note for K249 and K171, after the GO with conditions)

**Purpose.** Design note for [K249](../k/K249.md) and [K171](../k/K171.md). The coordinator ruled GO for step 1 as K249's design, with a checkpoint on the sketch (A), corrections to this note (B) and a new piece before the fix (C: the slot flush's node-move arm, section 15).
- K249: `fsync()` or `close()` returns 0 while a chunk written before the call is not stored, after another flusher's upload of it failed.
- K171: `close()` beside a writer that never stops returns `EIO`.

No fix is built. No change under `src/`.

**Verdict.**
- **K249 first: YES, for K249 as registered** (another flusher's failed upload). Not covered: a failed replay or a refused publication (section 5, D3).
- **Step 1, changed at the checkpoint** (A1: a per-inode count let a later chunk's failures start rounds, K171 in shape 3):
  - **The entry set.** The flush captures the chunks dirty or in a PUT window when it begins.
  - **Rounds.** Only a failed upload of a chunk in that set starts a further round. The round sends that chunk again, or waits for the window of the flusher that took it.
  - **Leaving the set.** A chunk leaves once a snapshot taken after the call began is stored.
  - **The first round** is devel's sequence, but its window wait covers the set's windows only.
  - **NOMEM** fails closed.
- **The bound** is stated as it is in section 2:
  - in a scope, `efs_wait_over`, which can start at an inherited stall (case s);
  - without one, the thread deadline, and no further round starts 8 s after the first round ended.
- **K171's rule: open** (section 10).
- **Measured** (harness over the real flush code; Mac clang, nuc gcc 14.3.1; plain, tsan and asan, `tsan_warnings=0`):
  - **devel:**
    - false 0 in a, b, c, g, j, n, o, s and x on every run;
    - q (shape 3 with a later chunk failing fast) BUSY with 4/4 carried in 4/20 runs on the Mac and 14/20 on nuc: K171 in shape 3 on devel, through today's wait;
    - u (a fast-failing taker) false 0 in 6–15/20.
  - **step 1:** all 24 cases pass, 20/20 for p, q, t, u and x; mutants killed 12/12.
  - **the node-move case** (section 15): red on devel, control green.
- **Read** (devel `3121d413d`, `src/client/write.c` unless named):
  - failure sites (section 3);
  - D1–D5 (sections 5, 6);
  - the lane writer is unreachable on a mount (section 16);
  - the node-move arm and its drop callers (section 15);
  - K171's options (section 10).
- **Open:**
  - the spin under a lock-step taker (section 2: one round per foreign failure of a set chunk; about 1M/s in the harness, one shard mutex each), awaiting the coordinator's ruling;
  - the node-move arm (C), which step 1 does not fix and must not hide (section 15).
- **Inferred, not measured:**
  - shapes 1 and 2 on a mount under step 1;
  - the overtaken share in r32 (D1);
  - the kernel claim for shape 2.

**Source.**
- Branch `claude/client-flush-p4`. Its `src/` and `include/` equal devel.
- Commits:
  - `9acd3977b`: sketch v3 and cases p–y;
  - `a7d43d4c2`: the node-move case;
  - this commit: the page;
  - earlier: `a62088e4c`, `44884f0c8`, `ea62c7242`.
- Reproduce, from the repository root:
  - `python3 tests/test_flush_foreign_put_fail.py` (devel: AssertionError naming the false 0s);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py` (step 1: `sketch: harness rc=0`);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants` (`mutants killed 12/12`);
  - `python3 tests/test_slot_flush_node_move.py` (devel: AssertionError, node move);
  - each one again with `EFS_TEST_TSAN=1` and with `EFS_TEST_SANITIZE=1`.
- The stability counts: `for i in $(seq 20); do python3 tests/test_flush_foreign_put_fail.py p q t u x; done`, and the same with the sketch.
- nuc run r36 (section 2, end).

## 1. The harness: stubs and cases

The harness compiles the real code from this tree:
- `efs_dcache_flush_ino`, `dcache_flush_ino_pass`, `flush_pipe_*`, `dcache_flush_complete` and `dcache_flush_keep`;
- `put_window.c` and `progress.c`.

The sketch applies step 1 to copies of them.

Stubs (each names its devel lines in the test source):
- **The landing** `record_landing(ci, seq, background)`:
  - an overtaken upload returns OK with no record and no mark (`dcache_snapshot_superseded` 6582–6590; return 6916–6921);
  - otherwise `object_seq = seq` when `seq >= object_seq` (6982–6987), then the REPORT mark (`efs_client_mark_chunk_dirty`, 7016).
- **The take:** a dirty chunk is taken clean and its window opened, as in `dcache_steal_dirty_budgeted`.
- **The capture** (step 1 only):
  - the window list, then the one shard's dirty chunks under its mutex, then the window list again;
  - the sketch's `dcache_flush_capture` walks every shard's dirty list (9547–9573's walk).
- **The publication clear** (case i): dirty cleared with no upload (7668–7679). That code is lane-writer code, unreachable on a mount (section 16), so **case i shows nothing about the product**.
- **The slot flush's failure exit** (`dcache_flush_slot_inner_budgeted`, case j): window closed (9398) before the re-dirty (9430–9470), shard mutex held throughout. Its callers are the flush of all slots (9525) and the inline help of a `write()` past twice the soft target (12094).
- **"Carried":** read at the call's return. The chunk is marked and its recorded image holds the entry's bytes, or a commit holds them.

| case | order | devel | step 1 |
|---|---|---|---|
| a | foreign upload of X fails after pass 1, before the wait looks | false 0 | pass |
| b | it fails during pass 1 | false 0 | pass |
| c | it fails during the wait; X taken again before pass 2 | false 0 | pass |
| d | control: the foreign upload lands | pass | pass |
| e | churn: every foreign upload overtaken by the next, 300 ms deadline | BUSY, honest | BUSY |
| f | control: a close since the look | pass | pass |
| g | it fails between the wait's return and pass 2 | false 0 | pass |
| h | X recorded (6982), not yet marked (7016), up to 50 ms (D2) | pass | pass |
| i | a lane publication clears X's dirty flag (unreachable on a mount) | pass | pass |
| j | the slot flush closes the window (9398), the wait looks, then the re-dirty | false 0 | pass |
| k | X overtaken (no record); a newer image lands 20 ms later (D1) | pass | pass |
| m | shape 3: a streaming writer with 1 ms gaps, deadline 3 s | pass | pass |
| n | lock-step taker: takes X before each take of the flush and fails it before each wait looks, 1.5 s; deadline 300 ms; within 1 s | false 0 | BUSY in time |
| o | as n, in a scope, B built as 200 ms; within 0.7 s | false 0 | BUSY in time |
| p | shape 3 writer, plus a later chunk Z (clean and landed at entry) failing fast in the writer's gaps from the flush's first take; deadline 3 s | pass | pass, 0 |
| q | as p, in a scope | BUSY with 4/4 carried in 4/20 (Mac), 14/20 (nuc) | pass, 0, 20/20 |
| r | NOMEM at the record's first allocation | n/a | `EFS_ERR_NOMEM` |
| s | in a scope, the operation stalled 250 ms (> B) before the call (progress.c 507–510), X fails at the first wait | false 0 | BUSY at once, no retry |
| t | a second flush starts inside the first's round (captures X in a foreign window), then X fails; each is sampled at its own return | pass, 20/20 | pass, 20/20 |
| u | a free-running taker of X whose upload fails 20 µs after each take | false 0 in 6–15/20 | BUSY at the deadline, honest, 20/20 |
| v | X taken while the flush captures (between its first window list and its walk), fails at the first wait | pass | pass |
| w | chunk 0, stored by the first round, written and failed again, then lock-step taken as n; deadline 300 ms | pass | pass, 0 |
| x | after the first round, X fails, is taken again, its landing recorded but not marked (D2 after the first round) | false 0 | pass |
| y | as w, on Z (first written after the call began) | pass | pass, 0 |

**Criteria.**
- In d, f, h, i, k, m, p, q, w and y nothing written before the call is lost, so the call must return 0 with 4 of 4 carried.
- In r it must return `EFS_ERR_NOMEM`.
- In the others it must return an error or carry 4 of 4.
- n, o and u must also return within their bounds.

## 2. Step 1, and condition 1: what an application sees, and the bound as it is

**The change** (the sketch's `STEP1_PW` and `STEP1_EDITS`; nothing of `put_win_wait_range` changes).

1. **`put_window.c`: a flush record on the flush's stack** (`struct put_win_flush`), linked under `put_win_mu`:
   - the entry set;
   - the list of set chunks that failed and wait to be sent again;
   - a capturing flag and a NOMEM flag.

   The functions:
   - `put_win_flush_begin` links the record;
   - `put_win_flush_add` and `put_win_flush_add_windows` capture;
   - `put_win_flush_captured` ends the capture and returns NOMEM if any allocation failed;
   - `put_win_flush_next` pops a failed chunk;
   - `put_win_flush_done` removes a chunk from the set;
   - `put_win_flush_end` unlinks and frees.

   **`put_win_failed(ino, ci)`**, at every failure exit (section 3), does three things:
   - it adds ci to each record of the inode whose set holds ci;
   - while a record is capturing, it first adds ci to that record's set;
   - a failure of any other chunk changes nothing.

   No `__thread`: the record is a stack variable of the call.
2. **The waits:**
   - `put_win_flush_wait(r, max_ms)`: as `put_win_wait`, for windows of set chunks only;
   - `put_win_wait_ci(ino, ci, max_ms)`: `put_win_wait_range(ino, ci, ci, …)`;
   - `put_win_wait_ci_open(ino, ci, max_ms)`: only for the windows of ci open at its start.
3. **`efs_dcache_flush_ino`:**
   - **Before round 1:** `seq0 = dcache_seq_now()`; link the record; capture; NOMEM returns the error.
   - **Round 1:** devel's body, `dcache_flush_ino_seq(ino, &r, 8000)`, with its `put_win_wait` replaced by `put_win_flush_wait`.
   - **Then:**
     - `efs_wait_begin(&loop)`, `end = now + 8000`;
     - while a set chunk failed: check the bound, then:
       - if its `object_seq > seq0`, it is stored since the call began: remove it from the set and wait for its windows open now (the D2 mark, case x);
       - otherwise take and send it (`dcache_flush_ci`, one step of the pass): a send stored at its own snapshot removes it; a send that fails returns that error;
       - if the take found it clean (in another flusher's window), wait for that window with `put_win_wait_ci`.
4. **Log keys** (piece 5, through the generators):
   - `dcache-flush-fail ino= stage=put-retry rc=` when the bound ends the rounds;
   - a default-level line for a failed upload at the failure exits, rate-limited.

**Why it closes K249's orders.**
- **The capture.** A chunk written before the call is, at every instant from its take to the end of its upload, dirty or in a window: the take opens the window before dirty clears, under the shard mutex, and a failure re-dirties before its window closes, or under the shard mutex after it. So the capture finds it:
  - in the first window list;
  - or dirty under its shard's mutex;
  - or in the second window list;
  - or, if its window closed between them, through the failure counted while capturing.

  Each entry is read under its own shard mutex; no capture across shards is needed.
- **"Not taken means in a window or stored"**, on the real takes:
  - `dcache_steal_dirty_budgeted` returns 0 only for an entry not found or not dirty (8869), or after `dcache_cut_at_lost` left it clean (8876–8879: given-up bytes, whose error the call returns, section 16). It opens the window (8904) before it clears dirty (8913), under the shard mutex.
  - The slot flush and `chunk_put_worker` take through the same order (9304–9316; the worker's take is `dcache_steal_dirty_budgeted`).
  - Replays neither clear dirty nor open a window (11430–11760).
  - The exception is the node move (section 15): clean, out of any window, not stored.
- **The set test, `object_seq > seq0`.** `object_seq` is written only by the landing record, as that upload's snapshot sequence (6987), and by lane code (7624, 7769; unreachable, section 16). A snapshot with a sequence above `seq0` was taken after the call began. Each reachable one holds this client's bytes written before the call:
  - takes and the slot flush copy the body (8883–8912, 9311). Writes patch the body in place (8060), and the body is released only under `owns_body`, with no newer snapshot and not dirty (10959);
  - the replay with a body overlays this client's ranges, or the whole image while `whole_seq` stands, onto the fetched base (11650–11700; section 10, D3);
  - the no-body replay (11455) needs `!e->data`, which a set chunk with unsent bytes does not have.

  By reading; w and x pin the use, not this argument.
- **A failure after the capture.** It puts the chunk on the list before its window closes (section 3), so no wait of the flush can end on that close with the failure unseen.

**What an application sees** (A1 and condition 1 rewritten; the old "no other result changes" was false).
- **No failure of a set chunk during the call.** The call is round 1. It differs from devel in one way: the window wait ignores windows of chunks first written after the call began. Results:
  - `fsync()`/`close()` beside a writer of other chunks returns where devel waited on that writer's windows to the bound. In shape 3 with a later chunk failing fast (q), devel returned BUSY with every pre-call chunk stored in 4/20 runs (Mac) and 14/20 (nuc); step 1 returns 0 in 20/20;
  - shape 1 and 2 (one chunk rewritten, in the set): the wait sees the rewriter's windows as before, so `close()` returns `EIO` as today (K171).
- **A failure of a set chunk:**
  - the call returns 0 once it is stored (by this flush or another, a snapshot after the call began);
  - or this flush's own send's error;
  - or BUSY at the bound.
- **A failure of a chunk first written after the call began** starts nothing (p, q, y). Of a chunk stored since the call began: one look at its landing (w).
- **The node-move arm** (section 15) re-marks nothing and puts nothing on the list. Step 1 neither fixes nor hides it. If the arm's failure is ever listed, the next round finds the chunk clean, out of any window, and returns 0. Section 15's case stays red under step 1 until the arm is fixed.

**The bound, as it is** (B.c, B.d):
- **In a scope** (close, fsync, every FUSE caller): before each further round, `efs_wait_over(&loop)`.
  - `loop` begins after round 1. `efs_wait_begin` takes the operation's recorded stall as its start when nothing advanced since (progress.c 507–510), so `over` holds B after the later of that stall (or round 1's end) and the operation's last event.
  - Stalls are recorded at bufpool.c 327 and 341. K170's loop in append.c 259–293 runs the flush again after one, so a flush after a cache-room wait can find its loop over at round 2.
  - Case s: stall 250 ms before the call, B = 200 ms. The call returns BUSY at round 2 with X unsent and no retry. Devel returns a false 0.
  - Each wait inside a round is bounded the same way.
- **Without a scope:**
  - `efs_wait_over` uses the thread deadline;
  - no further round starts 8 s after round 1 ended;
  - a round started before then runs its take, its upload (the upload's own 30 s bound) and a wait of at most the time left.

  So the call is not bounded by "the first wait's 8 s": round 1 (up to 8 s of waiting plus its passes), then up to 8 s of rounds, plus the last round's upload.

**The spin (A2), measured:**
- **A free-running fast-failing taker** (u: 14,000 failures in 300 ms, 20 µs each): the flush takes X 0–2 times. Its first wait holds across the taker's renewed windows to the deadline: BUSY, honest. Its time is in `efs_wait_cond`, woken by each close; it takes no shard mutex.
- **A zero-hold taker:** the flush wins X within 2–4 takes, in ≤ 1 ms.
- **A lock-step taker** (n, o: the harness takes X inside each flush take and fails it before each wait looks): 290,000 rounds in 300 ms, one per foreign failure.
  - Each round takes one shard mutex (the take of that chunk) and `put_win_mu`, not every shard (the old design's `dcache_dirty_cis_of`, 9547–9573).
  - A round runs only for a popped failure, so with no failure there is no round.
  - Whether "one round per foreign failure" meets "a further round waits on an event" is the coordinator's ruling. An idle-round event wait was tried and dropped: after a failure inside its own round, it can wait to the bound with the chunk dirty and untaken (a false error).

**Mutants** (`--mutants`, 12/12 killed):

| mutant | killed by |
|---|---|
| failure not counted in `dcache_flush_keep` | a, b, c, g, n, o, s, v, x |
| every failure of the inode counts (per inode) | q, y |
| never captured (failures only) | c, e, h, k, q, r, u, y |
| captured after the first round | c, e, h, k, r, u, y |
| no window list after the shard walk (harness capture) | v |
| a chunk stored since the call began stays in the set | w |
| no further rounds (devel) | a, b, c, g, j, n, o, s, v, x |
| stored since the call began: no wait for its open window (D2) | x |
| no wait for the other flusher's window | c, n, o |
| no bound check before a further round | n, o |
| NOMEM ignored | r |
| slot-exit stub: failure counted after the re-dirty, outside the close | j |

**nuc r36** (gcc 14.3.1, load 1.00 before, 1.95 after; inputs at `9acd3977b` / `a7d43d4c2`, md5 in `inputs.md5`; the harness's docstring changed after, not its code):
- **devel:**
  - plain: false 0 in a, b, c, g, j, n, o, s and x;
  - tsan: the same, plus the old t (since reworked, below);
  - asan: the same, plus u.
- **step 1:** passes all cases, plain, tsan and asan; mutants 12/12.
- **The node-move case:** red in all three builds.
- **Stability, 20 runs each:**

  | case | devel | step 1 |
  |---|---|---|
  | p | 20/20 pass | 20/20 pass |
  | q | **14/20 BUSY with 4/4 carried** | 20/20 pass |
  | u | 6/20 false 0 | 20/20 pass |
  | x | 0/20 pass | 20/20 pass |

  Mac, same counts: devel q 4/20, u 10–15/20.
- **t was reworked after r36.** The old t started two flushes at once and was false 0 on devel in 1–2/20 Mac runs and in the r36 tsan run; it did not overlap the flushes reliably. The reworked t (section 2 table) passes on devel and step 1, 20/20 each on the Mac, tsan 10/10 with no warnings. It is a safety case, not a red, and has not run on nuc.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r36-step1v3` (15 files), SHA256SUMS sha256 `67a9d019565774651e576df6bbab7af82e648f12497786c0e2a707982eb97984`.

## 3. Condition 2: every failure site, its order of close and re-mark, and where the count rises

`put_win_failed(ino, ci)` is called at each exit below, where "count rises" says. Every `dcache_set_dirty` in `write.c` is either a new write (7533, 8022, 8060, 8329, 8368, 8588, 10859: bytes of the call's time, not before it) or one of these failure exits. No code sets `dirty = 1` directly.

| site | reached from | order | count rises | case, or the line that makes one unnecessary |
|---|---|---|---|---|
| `dcache_flush_keep` `!put_ok` (9046–9053) | `dcache_flush_complete` (9118): the flush's own pipe, the reclaim thread's pipe (`dcache_reclaim_main` → `flush_pipe_add`/`_drain`, 11988), `chunk_put_worker` (12370) | re-mark (9048, under `dcache_mu(s)` from 9044), unlock, then close (9118) | in the locked block, after the re-mark | a, b, c, g, n (real code) |
| `flush_pipe_add`'s drain failure (9166–9173) | any pipe that fills | `dcache_flush_keep(…, 0)` then close | as above (the same function) | as above |
| take: merge-base allocation (8927–8937) | `dcache_steal_dirty_budgeted` | re-mark under mu, unlock, close | after the re-mark, before the unlock | none: same order as keep, 8930 → 8935 |
| take: base fetch failure (8948–8958) | same | re-mark, unlock, close | same | none: 8951 → 8956 |
| take: the EFS_FAULTS hold (9000–9012) | same | re-mark, unlock, close | same | none: 9003 → 9010 |
| slot flush, NOMEM (9326–9338) | `dcache_flush_slot_inner_budgeted` | re-mark under io+mu, unlock, close | after the re-mark | none: 9330 → 9336 |
| slot flush, base refetch (9346–9364) | same | re-mark, unlock, close; or close with no re-mark when the inode is gone (9350) | after the re-mark | none: 9356 → 9362 |
| slot flush, failed PUT (9385–9470) | same | **close first** (9398), then the re-mark (9430, 9453, 9465 or 9470), io and mu held from 9389 throughout | **under mu, before the close** (a fix puts `put_win_failed` before 9398) | **j** (stub); its mutant shows the placement |
| slot flush, "node dropped while the PUT ran" (9418–9439) | same | close (9398), then the re-mark of whatever holds (ino, ci) only when it has no body (9427) | as above | the moved-node order re-marks nothing: section 15 |
| a failure turned OK: `dcache_snapshot_committed_after` (9105, 9385) | both | no re-mark: a newer snapshot's publication committed (`committed_seq > seq`, 6599) | none | none: the committed snapshot is a later copy of the same entry's body, which writes patch in place (8060), so it holds the older bytes |
| a failure that retires the inode (`dcache_retire_gone`, 9108, 9387) | both | drop and a recorded writeback error (9083–9084) | none | none: the call returns the error through `efs_file_sync_error` |

**Arms that close the window and re-mark nothing** (by reading). Step 1 counts at these exits, but the next round finds nothing dirty for that chunk and ends 0. So step 1 does not change them. Each is either safe for the line named, or an open hole:

| arm | line | the failed bytes | verdict |
|---|---|---|---|
| keep, `e` gone or another chunk's (`e->ino != ino` or `e->ci != ci`) | 9047 | the copy is freed in `dcache_flush_complete` (9115) | safe when the entry went with a drop: truncate or remove (`dcache_drop_locked`), where the bytes are not wanted. Reuse for live data is **unreachable** while the upload runs (section 15) |
| keep, `e->data` NULL | 9047 | freed | **no producer on a mount** while an upload runs (section 15) |
| keep, `e->dirty` already | 9047 | the body stays | safe: a write during the PUT patched `e->data` in place (8060), so the body holds the older bytes and is dirty |
| take exits, the same three conditions | 8929, 8950 | the base or copy is freed | as keep |
| slot flush, inode gone (`retired`) | 9403 | freed | safe: the inode is gone and a writeback error is recorded (9083–9084) |
| slot flush, `drop` (K217) | 9408 | only on `prc == EFS_OK` (9396) | not a failure |
| slot flush, node moved while the PUT ran (another chunk's drop, 7873), `cur` has a body | 9418, 9427, 9439 | freed; the chunk stays clean | **defect, red on devel** (section 15) |
| slot flush, node dropped, no `cur` | 9427 | freed | safe after a drop for truncate or remove, as above |
| slot flush, full image, `back` absent | 9450, 9461 | freed (9473) | as "node dropped, no `cur`" |
| slot flush, full image, `back` dirty with a body | 9461 | freed | safe: the take keeps the body, which a write during the PUT patched and dirtied (section 15) |
| slot flush, partial, `e->dirty` already | 9468 | the body stays | safe: the body was patched in place (8060) |

The node-move arm loses bytes at the failure site whether or not anyone calls `fsync()`, so it is not K249's order: section 15 (C) has its case.

In the keep exit and the take exits the re-mark comes first, so a count raised after it, in the same locked block, comes before the close. In the slot flush's exit the close comes first, so the count must rise under the mutex before the close. The mutex is still held at the re-mark, so a listing that follows the count waits for it (section 4).

## 4. Condition 3: the new order (the wait looks between 9398 and the re-mark)

**Case j, red on devel:**
- The slot-flush stub closes X's window under mu and holds until the flush's first wait is done (at most 50 ms), then re-dirties.
- The wait finds no window open and returns 0, so pass 2 does not run, and the call returns 0 with X dirty.
- Step 1: the failure put X on the flush's list under mu before the close, so the loop pops it after round 1; its take waits for mu, then takes X dirty.

**Only when the wait returns 0:**
- A wait that returns 1 has seen a window open and waited until none was open. X's window closes only at 9398, under mu, so a wait that returns after it ends after 9398.
- Pass 2 then lists the dirty chunks with `dcache_dirty_cis_of`, which takes every shard's mutex in turn (`pthread_mutex_lock(&g_dcache.shard[sh])`, 9547–9573). `dcache_mu(s)` is `&g_dcache.shard[s & (DCACHE_SHARDS - 1)]` (6698–6701), the mutex the slot flush holds from 9389 past the re-mark.
- So pass 2's listing reaches X's shard only after the re-mark and lists X: with a wait of 1, devel is safe. By reading; no case.

## 5. Condition 4: step 1's exposure to D1–D4

**The set and the failed list live in the flush's record, keyed by (inode, chunk), not on the entry.**
- An entry cleared, reset or reused between the failure and the next round (D4) does not lose them.
- The next round takes the chunk as it is now: dirty, it is sent; clean and in a window, that window is waited for; clean and out of any window, it is stored or cleared, and the round ends.

| | exposed? | why |
|---|---|---|
| D1, overtaken upload (6916–6921: OK, no record) | no | an overtaken upload is not a failure, so it puts nothing on the list. Round 1's set wait covers the overtaking snapshot's window (section 7, item 2), as today. A set chunk leaves the set only by a record, so overtaking never removes it |
| D1, a failure turned OK by `dcache_snapshot_committed_after` (9105, 9385) | no | no re-mark, no count: the committed newer snapshot holds the bytes (section 3, last rows) |
| D2, record before mark (6982 / 7016) | no | round 1 ends on the set's window wait, after the close, after the mark (h). A chunk found stored by `object_seq > seq0` is waited on for its windows open then (x; its mutant is killed by x) |
| D3, a failed replay | **yes, as today** | a replay takes a sequence with no window (11455, 11578), and its failure re-marks nothing and raises no count. Its rc goes back to the REPORT run (`replay_busy_step`, 11730). Whether it reaches the `fsync()` caller was not traced. This is the "not covered" part of the YES, on [K225](../k/K225.md)'s side. |
| D4, entry cleared or reused | no | on a mount the only clear is the cut at a lost byte (8820–8826), which records the loss (section 16); a drop is truncate or remove; the lane clears are unreachable (case i shows nothing). The node move is not a clear: section 15 |
| D5, timer | as today | every wait is today's `efs_wait`. The loop's bound can end the rounds with BUSY where a window with no watch (D5) stored the chunk unseen and no event reached the call's record |

## 6. D1–D5 in the first rule

| | claim | verdict | lines | case |
|---|---|---|---|---|
| D1 | an overtaken upload returns OK with no landing recorded | **confirmed** | `dcache_snapshot_superseded` 6582–6590; return 6916–6921 | k (passes under both rules: W2 records); e (BUSY, honest) |
| D2 | the record comes before the mark, and the window closes later still | **confirmed** | record 6982–6987; mark 7016; close in `dcache_flush_complete` 9118 | **h: first rule false 0 (red); step 1 passes** |
| D3 | replays take a sequence with no window; `replay_unheard` lowers `snap_seq` | **confirmed** | `dcache_seq_next` at 11455 (`replay_span_without_body`) and 11578 (`dcache_replay_stale_ex_budgeted`); 11489–11490 | none (see below) |
| D3 | "a replay image may lack new bytes" | **refuted** | the span replay runs only when the entry has no body (`!e->data`, 11545–11546): it rebuilds this client's own stored object; the other copies `e->data` under the mutex (11578) | — |
| D4 | entries are cleared, reset or recycled without an upload | **confirmed** | publication commits 7668–7679, 7774–7782; refused publication `object_seq = 0` 7769; `dcache_cut_at_lost` 8815–8826; dead-node reuse memset 7070–7076; drop memset 7881 | **i: first rule false error (red); step 1 passes** |
| D5 | a window opened without a wait record has no watch | **confirmed** | `put_win_open` sets the watch only when the opener has a record (`put_window.c` 43–44); `put_win_close` matches on `w->watch.rec != rec` | none: no case pins the D64 timer |

**Why no red run for D1, D3 and D5.**
- **D1.** Under the faithful stub, a chunk whose every upload is overtaken has no recorded image of its entry bytes. The first rule then ends BUSY, which is honest in the model. D1's harm is to K171, not K249: a rule keyed to recorded landings can wait for as long as overtakes continue. Section 11 measures how often that happens beside the rewriter.
- **D3.** Replays run inside REPORT runs (`stale_repull_replay` 2292/2993, the replay at 11737), not in the flush. Step 1 reads `object_seq` (the set test `object_seq > seq0`, section 2); a replay's landing raises it only with an image that holds this client's ranges (section 2, "The set test"). Replays neither clear dirty nor open a window (11430–11760).
- **D5.** Step 1's waits use today's `efs_wait` and window watches (`put_win_flush_wait` is `put_win_wait` restricted to the set), so D5's behaviour is today's. The timer is not pinned by a case (limit).

## 7. What today's put_win_wait protects (complete list, by reading)

The postcondition today: when `efs_dcache_flush_ino` returns 0, every chunk of the inode that was in an upload window at the wait's look has either been marked for the REPORT or (wait returned 1) been through pass 2. The REPORT that follows then carries it.

The cases it covers:
1. **Another flusher's upload in flight at entry.** Pass 1 lists only dirty chunks (`dcache_dirty_cis_of`), and a chunk taken by the reclaim thread, the slot flush or `chunk_put_worker` is clean. The wait holds the call until that window closes.
2. **The overtaken upload (D1).** A chunk's overtaken upload closes its window with no record. But the snapshot that overtook it opened its own window. The wait covers every window of the inode, so it holds until that one closes too.
3. **The landing-to-mark gap (D2).** The window closes in `dcache_flush_complete` (9118), after the record (6982) and the mark (7016). A wait that ends on the close therefore ends after the mark, and the REPORT carries the chunk. `put_window.c`'s header describes this case: Sep 30, utimens, an mtime left at close time when the REPORT missed a chunk still uploading.
4. **A foreign failure while the wait looks** (the window was open at the look). The wait returns 1, and pass 2 uploads the re-dirtied chunk. Not covered: the failures of K249's orders a, b, g and j.
5. **The callers that rely on it** (each calls `efs_append_flush_report` → `efs_dcache_flush_ino`, then the REPORT):

   | caller | file | what the REPORT then sets |
   |---|---|---|
   | `close()` | `efs_fuse/write.c:969` | |
   | `fsync()`, O_SYNC | `efs_fuse/write.c:903` | then `efs_client_data_commit` |
   | unit flush | `efs_fuse/write.c:340` | |
   | truncate | `efs_fuse/namespace.c:725` | before the SETATTR size |
   | fallocate | `efs_fuse/ll_run.c:445` | |
   | utimens | `efs_fuse/append.c:499` | before the SETATTR mtime (the Sep 30 case) |
   | reserve | `efs_fuse/append.c:1031` | |
   | burst | `efs_fuse/append.c:1258` | |

   Also `report_dirty_ino_run`'s held-unit flush (write.c 4098) and `efs_dcache_flush_all`.

**Step 1 keeps every item for the chunks of the entry set**, and only those: its first wait covers the windows of set chunks. A chunk first written after the call began is not the call's to carry: its bytes are newer than the call. For truncate and utimens (the Sep 30 case: a REPORT missing a chunk still uploading at the SETATTR), the chunk uploading at the call is in the set (in a window at the capture), so it is waited on as today. By reading; no case beyond h and x.

## 8. The four reading items

1. **The delta chain in the K225 sense.** Step 1 changes no recorded state (it reads `object_seq`, writes none of it): the landing record, the REPORT marks, the delta base choice and the publication path are untouched. Whether a delta image's landing implies its base is stored is therefore as on devel. [K225](../k/K225.md) (VERIFY) is about the replay of a refused publication, which step 1 does not touch.
2. **Does `report_dirty_ino_run` take the append lock against a replay? No.**
   - Replays run inside REPORT runs (`stale_repull_replay` 2292/2993; the replay at 11737), and nothing in `write.c` takes the append lock.
   - A REPORT is serialized per inode by the publication slot (3346–3350), and a synchronous caller waits for it.
   - The background REPORT runs (4382, the meta-flush pool; 4462, the whole set) do not take the file's append lock.
3. **The kernel claim** (FUSE_FSYNC holds the writer, FUSE_FLUSH does not) is **inferred** from write counts (section 12). The kernel source of the host was not read.
4. **Other rows on "superseded" or "PUT window".** `grep -ln 'put_win_wait\|PUT window\|superseded' docs/status/k/*.md`, plus `decisions.md` and `known-errors.md`:
   - [K106](../k/K106.md) (VERIFY): `close()` EIO tied to `put_win_wait(ino, 8000)` timing out beside a halted member. Step 1 leaves each wait as today. Its loop bound applies only before a further round. The K106 order is: a foreign upload to the halted member fails after B, the wait returns 1, and pass 2 sends X again, all inside round 1, as today.
     - If pass 2's upload lands, it stamps the operation's record, so `efs_wait_over` is false. The next round finds nothing dirty and ends 0, as today.
     - If it fails, the round returns that error, as today.

     So K106's results are unchanged, by reading. No case.
   - [K122](../k/K122.md) (FIXED) and [K038](../k/K038.md): a late REPORT copy, and replay of a superseded object. Both are REPORT-side; step 1 does not touch them.
   - The other hits do not bear on the flush: K004, K026, K051, K061 (server GC), K092, K114, K213, and decisions D6, D12 and D59 (candidates or other "superseded" senses).

## 9. Overlap with `claude/k236-finish` (`710d809b0`)

Each function's body was compared at k236's merge base with devel (`a4c8f2daf`) and at `710d809b0` (a script over `git show`).
- Unchanged by k236: `efs_dcache_flush_ino`, `dcache_flush_keep`, `dcache_flush_complete`, `flush_pipe_add`, `flush_pipe_drain`, `dcache_flush_slot_inner_budgeted`, `dcache_steal_dirty_budgeted`, `dcache_dirty_cis_of`, `dcache_flush_ino_pass`, and in `put_window.c` `put_win_open`, `put_win_close`, `put_win_wait` and `put_win_look_locked`.
- `put_win_wait_range` is newer than that base: k236 does not have it.
- **No function is edited by both.**
- Step 1 adds functions to `put_window.c` (`put_win_flush_*`, `put_win_failed`, `put_win_wait_ci_open`) and to `write.c` (`dcache_flush_capture`, `dcache_flush_ci`, `dcache_landed_seq`, `dcache_flush_ino_seq`); k236 has none of these names. The mounted case's hook (section 14b) sits in `dcache_put_now` / `dcache_put_now_budgeted`, present on both.
- `--rule first` was re-run on the current harness: it still fails h (false 0) and i (false error).
- The meaning still overlaps: k236 moves the reclaim thread's uploads into pool workers (`steal_and_put` → `dcache_flush_complete`). They reach the keep exit, which counts, so step 1 covers them unchanged.
- k236 edits `struct chunk_put_job` and `struct dcache_ent`; step 1 edits neither.

## 10. Conditions 5 and 6: K171, open

**Constraints D1–D5 put on any K171 rule:**
- **D1.** It cannot be keyed to recorded landings alone: an overtaken upload records nothing (6916–6921).
- **D2.** It must end after the REPORT mark (7016), not after the record (6982).
- **D3.** Replays take sequences with no window (11455, 11578) and can lower `snap_seq` (11489–11490). A rule on sequences must not read them as the flush's.
- **D4.** It must survive entries cleared, reset or reused with no upload (7668–7679, 7769, 7774–7782, 8815–8826, 7070–7076, 7881).
- **D5.** Its timer must not be renewed for ever by later windows, and must see a background upload that moves even when its window has no watch (`put_window.c` 43–44).
- **And:**
  - it must keep section 7's postcondition for truncate, utimens and fallocate;
  - the capture need not be atomic across shards: each entry read under its own shard mutex is enough, because a chunk is dirty or in a window from its take to its upload's end (section 2);
  - a rule that keeps an entry pointer must survive the node move at 7873: `dcache_drop_locked` of the head copies the next node into the head and frees it (section 15); step 1 keeps (inode, chunk), not pointers;
  - `struct dcache_ent` has a size assert (6344–6345).

**Option A: record an overtaken landing for the flush.** At 6916, when a newer snapshot overtook this one, the upload has stored these bytes but records nothing. Option A records that for the flush.
- *Touches:*
  - `dcache_put_now_budgeted` (6916–6921), with a store under the slot mutex: a field on the entry, which meets the size assert (6344), or a per-inode table like step 1's;
  - the K171 rule's done test.
- *Costs a writer:* nothing on `write()`; one store per overtaken upload.
- *Leaves open:*
  - D2: the overtaken object is never marked for the REPORT, and must not be: [K122](../k/K122.md), a late copy publishing a superseded object over a newer one. So a recorded overtaken landing does not make the bytes visible. The rule must still wait for the newer snapshot's mark, which a writer that never stops keeps renewing: K171 again unless the rule accepts "stored, not yet reported";
  - D4;
  - the capture.
- *Step 1 under A:* the set and the rounds stay. A changes what ends a wait, not failures.

**Option B: a snapshot the flush owns, which nothing can overtake.** At entry the flush takes its own copy of each chunk with entry bytes, uploads it with the superseded test (6582–6590) skipped for it, and waits for its record and mark.
- *Touches:*
  - the take (`dcache_steal_dirty_budgeted`), to copy without clearing dirty (the writer-owned BUSY at 8871 is lane code, unreachable on a mount: section 16);
  - `dcache_snapshot_superseded` and the landing (6916, 6982–6987, `seq >= object_seq`): an older owned snapshot landing after a newer one must neither lower `object_seq` nor be published over it (K122);
  - the flush.
- *Costs a writer:* a copy of each dirty chunk at each `close()`/`fsync()` (memory and drain budget; the chunk is 128 KiB), and one more upload per chunk per call beside the writer's own. The writer is not held: it writes on into `e->data`.
- *Leaves open:*
  - K122 ordering of the owned snapshot's record;
  - the D64 timer for the owned uploads (they stamp the caller's own record, which is good);
  - D4 (an owned snapshot of a since-cleared entry is still stored, so this is harmless).
- *Step 1 under B:* step 1's capture is B's capture, foreign windows included; B replaces the rounds for the set with the flush's own owned copies.

Neither option is chosen here; the coordinator takes the choice to the user. Neither is blocked by step 1: step 1 adds a flush record and a bounded loop of rounds, and changes no recorded state.

**D3, the branch with a body (11680–11695), answered** (the earlier refutation answered the no-body branch, 11545):
- `dcache_replay_stale_ex_budgeted` reaches `!nrange`, not `whole`, with a body only in two ways:
  - after a full write's whole image was stored (`whole_seq` cleared at 10949 when `object_seq >= whole_seq`; a full write sets `whole_seq` at 8033, 8448, 9434, 9457);
  - after a commit cleared the ranges under `owns_body` (10971: no newer snapshot, not dirty).
- In both, no byte of this client's outside the old span is unstored. Any later write adds a range (`nrange > 0`), which takes the ranges branch.
- So copying only the old span drops no unstored byte of this client: refuted for this branch too, by reading. No case.

## 11. Trace r32: recorded landings beside the rewriter (measured)

**Run.**
- Shape 1, once, on nuc: three members over TCP, buffered I/O, chunk 128 KiB, load 1.00 before.
- Build: devel `9ade1e880` `src/` (the `p4` tree).
- Driver: `close_beside_rewriter.py 1 --trace --keep`, which sets `EFS_DCACHE_TRACE=1`, so `write.c` 6379–6388 prints the `snap-copy`, `put-record`, `put-SKIP-old`, `keep-putfail` and `snap-replay` lines.
- Counted per `close()` window from the mount log's timestamps.

| close | result | snapshots (`snap-copy`) | recorded landings (`put-record`) | chunks with a record (of 64) |
|---|---|---|---|---|
| 1 | EIO after 34.3 s | 12,416 | 101 | 54 |
| 2 | EIO after 41.4 s | 6,760 | 89 | 48 |
| 3 | EIO after 43.7 s | 7,509 | 405 | 64 |
| 4 | EIO after 42.5 s | 6,384 | 214 | 64 |
| 5 | EIO after 45.9 s | 7,061 | 316 | 64 |

- `put-SKIP-old`, `keep-putfail` and `snap-replay`: 0 in every window.
- Outside the windows: 1,289 snapshots and 112 records.

**Reading.**
- No `keep-putfail` line during these closes. That line exists only in the keep exit, so the slot flush's or a take's failures would not show. Either way step 1 changes nothing here: the rewritten chunk is in the set, so round 1's wait ends BUSY as today, before any further round. K171 stays.
- 1–6 % of snapshots get a recorded landing. Inferred: the rest were overtaken, since 6916 prints no line.
- Yet in three of five closes every chunk got a recorded landing during the call. A K171 rule keyed to recorded landings after entry would likely have ended in those closes; in closes 1 and 2 it would not have ended by the BUSY time. This is a count, not a test of any rule.

**Raw.**
- `nuc:$HOME/efs-artifacts/clientflush-20261204-r32-trace`: `r32.sh` (the exact command), `result.json`, `out.log`, `err.log`, `mount.log.gz` (7.1 MB), `pre.txt`, `rc.txt`.
- SHA256SUMS sha256 `a81aa2ed67c9e5991d52d50c1c1f7019b1ba0c120a245376b6765d1d8ff7e398`.
- The run directory was removed.

## 12. Shape 2: why fsync() returns 0 where close() of the same descriptor fails

**Answer, by measurement.** `fsync()` stops the writer for its whole length, and `close()` does not. With no write coming in during `fsync()`, no new upload window opens, so today's wait sees the entry windows close and ends 0. During `close()` the writer keeps opening windows, so the same wait ends BUSY at the K171 bound.

| shape 2 (r29), 3 runs × 5 calls | result | duration | writes the writer completed during the call |
|---|---|---|---|
| `fsync()` | 0 in 15 of 15 | 1.2–3.9 s | **1–4** |
| `close()` of the same descriptor | -1 EIO in 15 of 15 | 30.6–34.5 s | **79,046–96,923** |

(Shape 1, `close()` after `open(O_RDONLY)` and `pread()`: EIO in 15 of 15 after 33.9–47.8 s, with 91,899–179,135 writes during each call.)

**The functions and waits each call runs.** Both reach the same daemon path:
- `fsync()`: `efs_fuse_fsync_ino` → `fuse_fsync_run`;
- `close()`: `efs_fuse_flush_ino`;
- then both: `efs_append_flush_report` → `append_flush_room_run` → `efs_append_flush_report_run`, which takes the file's append lock, then `efs_dcache_flush_ino` (pass 1, `put_win_wait`, pass 2), and the REPORT.
- `fsync()` then also proves the stripes (`efs_client_data_commit`).

The daemon treats the two alike. The difference comes before the daemon: the measured count shows the writer's `pwrite()` held for the length of FUSE_FSYNC and not of FUSE_FLUSH. That fits the kernel's FUSE `fsync` holding the inode lock across the request, which a buffered `write()` also takes, while `flush` sends its request without that lock. The kernel source of this host (6.12.0-211.67.1.el10_2) was not read; the conclusion rests on the count.

**Can `fsync()` return 0 with an earlier byte not stored?** Yes: K249, by reading and in the harness (section 3), from another flusher's failed upload. The kernel's lock does not prevent it, because the background uploads of chunks written before the call keep running during FUSE_FSYNC. So the `fsync()` that returns 0 here does not show the data stored. Every byte was verified equal after the writer stopped (section 13), but that is after later flushes.

**Load.** The runs ran back to back. Each one started at load 5.8–12.2 (1-minute average), with nothing but the previous run's cluster on the host (`pre.txt`). Durations are from a loaded host. The conclusion rests on the write counts (1–4 against about 80,000 or more), not on times.

**Source and run.**
- Branch `claude/client-flush-p4` tree, its `src/` equal to devel `9ade1e880`.
- Driver `scripts/evidence/clientflush/close_beside_rewriter.py` at `f73c29c8b` (same file at the head).
- nuc (8 CPUs), three members over TCP, default cache, buffered I/O, chunk 128 KiB, no `EFS_*` variable but `EFS_TRANSPORT=tcp`.
- Script: `nuc:$HOME/efs-clientflush/r29.sh`, also in the archive below. It runs `TMPDIR=<run dir> python3 scripts/evidence/clientflush/close_beside_rewriter.py SHAPE --keep` for shapes 1 and 2, three runs each, after `make all efsd`.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r29-p4` (48 files), SHA256SUMS `2d7a176f3a192550b8b09f3f9cfc414f831412bf35e962e18d61d62699537987`.

## 13. Readback from a second mount after the failed close() (item 6)

The driver mounts the same file system a second time, on node 2, at the start of the run. After the writer stops and closes its own descriptor (the failed `close()` calls on the main thread came before), it reads the file there: `stat()` size and every byte, compared with the writer's last image.

- All 6 runs (shapes 1 and 2, 30 failed `close()` calls): size 8,519,680 on both mounts, every byte equal on both (`verify`, `verify2` in `result.json`).
- This shows the final content only: the writer's own successful `close()` came before the readback and flushes everything. It does not show that the bytes written before each failed `close()` were stored when it returned. That the `EIO` is false is not shown; section 11 gives the trace counts that bear on it.
- Not done: a read after a fresh mount of the first node (no unmount between the failed calls and the readback).

## 14. A mounted case of K249 with no change under `src/`

None isolates a background upload. The existing hooks fail every upload alike:
- `EFS_FAULT_PUT_BUSY_FILE` (`src/server/put_upload.c`, EFS_FAULTS builds): one member answers every fragment upload BUSY while a file exists;
- a small member quota fails every upload with QUOTA.

Either way the flush's own uploads in pass 1 fail too, so `fsync()` returns an error, not 0. A false 0 needs the failure to land on another flusher's chunk inside pass 1 while the flush's own uploads succeed, or, with nothing else to upload, in the microseconds between pass 1 and the wait's look. Neither hook can aim at that. Nothing was added or run.

## 14b. Condition 8: a fault hook for a mounted K249 case that survives k236 (proposal only)

**Why not 11988.** On `claude/k236-finish` the reclaim thread's uploads move to pool workers, so a hook in `dcache_reclaim_main`'s drain goes away. Both trees share one upload function, `dcache_put_now` → `dcache_put_now_budgeted`:
- devel: 7027, 6810;
- k236: 7113, 6895.

Every flusher reaches it: the pipe jobs (devel 12320, 12364; k236 12519, 12538), the slot flush (9383 / 9476) and the replays.

**Proposal** (EFS_FAULTS builds only; piece 5 builds it): `EFS_FAULT_PUT_LOST_REPLY_FILE=<path>`.
- While the file exists and holds the inode number, an upload of that inode sends its fragments and then returns `EFS_ERR_IO` before the landing record (devel 6982): a lost reply.
- The object is on the members, but nothing records or marks it, so the client must send it again. The keep exit then prints `keep-putfail` under `EFS_DCACHE_TRACE`.
- It fails the flush's own uploads too while the file exists. Those give an honest error, not a hit.

**The mounted case** (loops until it hits; budget row measured by the coordinator):
1. A writer writes whole chunks of F, so the reclaim thread (or its k236 pool workers) takes them.
2. The driver creates the fault file and starts `fsync(F)` in a thread, then removes the file after a delay swept across iterations. Uploads issued before the removal fail; the flush's later ones land.
3. **A hit:** `fsync()` returned 0, and the trace shows, between the call's start and its return:
   - a `keep-putfail` line for a chunk of F;
   - no later `snap-copy` or `put-record` of that chunk before the return.
4. On a hit the driver stops the writer and reads the chunk from a second mount before the next REPORT. The old content confirms it.

Expected: red on devel with only the hook added (not measured; it is built in piece 5). With step 1: no hit, because the chunk is sent again before the return. `dcache-put-redirty` does not exist on devel; detection is by `keep-putfail`.

## 15. C: the slot flush's node-move arm (new piece, red on devel)

**In POSIX terms** (case `tests/test_slot_flush_node_move.py`, red on devel):
- `write()` returned the full count for chunk N of file F.
- The slot flush takes N: it copies the body and clears dirty, keeping `e->data` (9311–9316), and N's node is not the slot's head.
- While N's upload runs, the head entry A (another chunk on the same slot) is dropped. `dcache_drop_locked`'s head branch copies the next node, N, into the head and frees it (`*head = *n`, 7873).
- N's upload fails. `dcache_chain_has` (9418) no longer finds the old node. `cur` is the moved copy, which has its body, so 9427 (`!cur->data`) re-marks nothing, although the comment at 9439 says "re-dirtied". The copy is freed.
- The chunk stays clean with the unsent bytes. The flush returns the error to its caller: the flush of all slots, or another file's `write()` through the inline help (12094). Nothing records an error for F.
- A later `fsync()` or `close()` of F finds nothing dirty and returns 0. The bytes are on no storage node, another mount reads the old content, and the bytes go when the cache entry goes.

**The case.** It compiles the real `dcache_flush_slot_inner_budgeted`, `dcache_drop_locked`, `dcache_chain_has`, `dcache_keep_on_drop`, `dcache_snapshot_done_locked`, `dcache_snapshot_committed_after`, `dcache_retire_gone`, `dcache_cut_at_lost` and `dcache_full_overwrite`, with `put_window.c` and `progress.c`.
- The slot's chain is A (file 2, clean, reported, unpinned) then N (file 1, a dirty whole image).
- The stubbed upload drops A as `efs_dcache_drop_if_clean` does (7921), then fails.
- devel: `moved: flush rc=-1 … in_head=1 dirty=0 body_kept=1 wb_error=0 … FAIL`.
- Control (no drop): dirty=1, PASS.
- Same result plain, tsan and asan, Mac and nuc (r36). In NOT_WIRED.

**The drop callers that can hit the head while a chained neighbour is in upload** (by reading). The head branch moves only the node directly behind the head (`head->next`) and tests only the head's own state (7847–7853: owned writer, stalled, snapshots when `skip_dirty >= 0`, `dcache_keep_on_drop` when `skip_dirty > 0`). Nothing tests the neighbours, so each caller can hit when A is the head and N is directly behind it:

| caller | line | skip_dirty | A droppable when |
|---|---|---|---|
| `efs_dcache_drop_if_clean`: attribute refresh with a size shrink or remap (ops.c 1204); truncate of A's file (ops.c 2065) | 7921 | 1 | A clean, unpinned, its object committed (`dcache_keep_on_drop` 7432–7439), no snapshot |
| the given-up drop | 11152 | 1 | A given up (K217), no snapshot, no newer write |
| the cut at a lost byte | 11314 | 0 | A has an entry and no snapshot or writer (`held`), and is past the lost byte or settled and not busy (11300–11314); the loss is recorded first when A had bytes (11312) |
| a removed inode (`dcache_retire_gone`) | 9082 | -1 | A's inode gone on the server; snapshots ignored |

The most common is likely the first: a clean, reported chunk of another file at the head, truncated or remapped while the slot flush uploads N.

No register row names this order (K217 and K102 name this code, not this order). The coordinator opens the row. No fix here.

**Step 1 must not hide it.**
- Step 1's count at the slot exit (`put_win_failed` before 9398) covers this arm too, so N goes on the flush's list.
- The next round then finds N clean and out of any window, and the call returns 0, as on devel. The count rising here starts a round that finds nothing unsent.
- So step 1 neither fixes nor hides it: the case above stays red under step 1, and its fix is separate.

**The other open arms** (C):
- **Full image, `back` dirty with a body (9461): reachable, safe.** The take keeps the body (9311–9316: a copy is made, `e->data` stays), and a `write()` during the upload patches that body and sets dirty. When `dcache_chain_has` holds, `back` is that entry, so its body holds the failed image's bytes plus later ones, and it is dirty. A later flush sends them. Corrects the earlier "after a full steal the entry has no body".
- **Keep with the entry reused: unreachable** (the reviewer's reading, confirmed). Reuse needs `!e->snapshots` (`dcache_metadata_idle`, 7062; `dcache_chain_reuse` 7068), and `dcache_flush_complete` calls `dcache_flush_keep` (9111) before `dcache_snapshot_done` (9117).
- **`e->data` NULL at a failure: no producer on a mount beside the lane code.** The producers:
  - lane only: 7415, 7678, 7781 (section 16);
  - `dcache_body_to_rdcache` (8702), called only from `dcache_note_committed` (10988) under `owns_body`;
  - the span/full release at 10984, also under `owns_body`.

  `owns_body` needs `snap_seq <= object_seq && !dirty` (10959–10960). An upload in flight has the newest `snap_seq`, above the committed `object_seq`, so the body is not released while it runs.

## 16. B.b: the lane writer is unreachable on a mount

- `e->writer` is set only in `efs_dcache_bind_writer_run` (7467) and `efs_dcache_admit_lane_write_run` (8546).
- Their entry points have no caller under `src/` but tests:
  - `efs_dcache_bind_writer` (7487) and `efs_dcache_write_lane` (7548): only tests;
  - `efs_dcache_admit_lane_write` (8568): called only by `efs_client_publication_admit_write` (`publication_writeback.c:30`).
- `publication_writeback.c`'s entry points also have no caller outside that file and tests:
  - `efs_client_publication_admit_write`;
  - `efs_client_publication_writeback`;
  - `efs_client_publication_retire`;
  - `efs_client_publication_progress` (called only at `publication_writeback.c:93`).
- So on a mount `e->writer` is NULL and `efs_writer_state_owned` is 0. The publication clear (7668–7679), the lane commits (7774–7782) and the writer-owned BUSY at 8871 do not run.

What follows:
- **Case i shows nothing about the product.**
- **D4's reachable clear** is `dcache_cut_at_lost` (8820–8826). It clears dirty only when nothing of this client's is left below the lost byte (`own == 0`). The bytes at or past that byte were given up when it was recorded, and `fsync()`/`close()` return that given-up error (`struct wb_inode_error` `given_up`, 256–275). So it drops no byte written before the call that a REPORT should carry, and the call does not return 0 for them. No case gives it a red: there is nothing for the flush to send.
- **Option B's text** (section 10) no longer names 8871: a writer-owned take does not occur on a mount.

## Limits and what is owed
- Step 1 is shown on the real flush code with stubbed landings, takes, uploads and capture (one shard), not on a mounted client. The mounted case is piece 5 (section 14b).
- Of the failure exits only `dcache_flush_keep` runs as real code in the K249 harness. The slot flush's exit is a stub (j). The take exits and the slot flush's early exits are argued by their lines (section 3).
- The scoped bound is pinned with B built as 200 ms (o, s), not the product's 30 s.
- The spin under a lock-step taker awaits the coordinator's ruling (section 2).
- A chunk first written after the call began is not waited on by the first round (section 7). This is the change that fixes q; truncate and utimens keep their postcondition for set chunks by reading.
- D3 (a failed replay) is not covered and not traced to the caller.
- The node-move arm (section 15) is a defect step 1 neither fixes nor hides; no row yet.
- r32 is one run of shape 1; the overtaken share is inferred. r29 (section 12) ran at load 5.8–12.2.
