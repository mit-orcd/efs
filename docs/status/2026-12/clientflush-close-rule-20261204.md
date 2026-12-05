# The flush of fsync() and close(): K249's fix, step 1 on an entry set (Dec 4, design note for K249 and K171, after the checkpoint ruling)

**Purpose.** Design note for [K249](../k/K249.md) and [K171](../k/K171.md). The coordinator ruled GO for step 1 as K249's design, with:
- a checkpoint on the sketch (A);
- corrections to this note (B);
- a new piece before the fix (C: the slot flush's node-move arm, section 15).

The checkpoint ruling then took the set-only first wait out of the fix (section 10, candidate C).

The rows:
- K249: `fsync()` or `close()` returns 0 while a chunk written before the call is not stored, after another flusher's upload of it failed.
- K171: `close()` beside a writer that never stops returns `EIO`.

No fix is built. No change under `src/`. (Piece 5b, Dec 4, builds step 1 on branch `claude/client-flush-p5b`: section 18.)

**Verdict.**
- **K249: YES, for K249 as registered** (another flusher's failed upload). Not covered: a failed replay (section 5, D3).
- **Step 1, as ruled at the checkpoint:**
  - **The entry set.** The flush captures the chunks dirty or in a PUT window when it begins.
  - **Rounds.** Only a failed upload of a chunk in that set starts a further round. The round sends that chunk again, or waits for the window of the flusher that took it.
  - **Leaving the set.** A chunk leaves once a snapshot taken after the call began is stored.
  - **NOMEM** fails closed.
  - **The first round is devel's body, unchanged:** pass, then `put_win_wait(ino, 8000)` over every window of the inode, then pass. So section 7's list stays covered by the same code as today.
- **The bar** (condition 1 as first written): apart from the false 0, no result that devel does not already give.
  - With no failure of a set chunk, the call is devel's call.
  - With one, the call returns 0 once the chunk is stored, the error of its own send, or BUSY at the bound (section 2).
  - Cases p and q, run as series: BUSY with 4/4 carried on both trees in some runs. Per series as seen, devel: q 4/20 (Mac, r36 era), 14/20 (nuc r36), 16/20 (Mac), 15/20 (nuc r39 plain), 1/10 (coordinator); p 3/200 (nuc r40). Step 1: q 16/20 (Mac), 11/20 (nuc r39 plain); p 1/200 (nuc r40). 0 under the sanitizers in r39. That is K171 in shape 3, through today's wait, which both run.
- **The bound** is stated as it is in section 2:
  - in a scope, `efs_wait_over`, which can start at an inherited stall (case s);
  - without one, the thread deadline, and no further round starts 8 s after the first round ended.
- **K171's rule: open** (section 10). The set-only first wait is candidate C there.
- **Measured** (harness over the real flush code; Mac clang and nuc gcc 14.3.1; plain, tsan and asan, `tsan_warnings=0`):
  - **The default set** (22 cases; p, q and u are series cases):
    - devel returns a false 0 in a, b, c, g, j, n, o, s and x on every run (nuc r40: 20/20 in each build);
    - step 1 passes 440/440 in each build (nuc r40).
  - **Series** (20 runs per build):
    - p and q give results devel gives, on both trees (p BUSY with 4/4: devel 3/200, step 1 1/200, nuc r40);
    - u: devel false 0 in 2/20 plain, 20/20 tsan and 19/20 asan; step 1 honest in 60/60.
  - **Mutants:** 14/14 killed, the two spin mutants and the bound-order mutant included.
  - **The node-move case** (section 15): red on devel, control green.
- **Not compiled by any case** (piece 4; piece 5b compiles the real capture and every exit, section 18): the capture. The harness's `dcache_flush_capture` is a one-shard stand-in, and the sketch's own is not compiled. `put_win_failed` runs as real code only in the keep exit (`dcache_flush_keep`); the slot exit is a stub (j). So "all pass" covers the rounds, not the capture or the other failure exits (section 3, by reading).
- **Read** (devel `3121d413d`, `src/client/write.c` unless named):
  - failure sites (section 3);
  - D1–D5 (sections 5, 6);
  - the lane writer is unreachable on a mount (section 16);
  - the node-move arm and its drop callers (section 15);
  - K171's candidates (section 10);
  - the statements for the delta review (section 17).
- **Open:** the node-move arm (C), which step 1 does not fix and must not hide (section 15).
- **Inferred, not measured:**
  - shapes 1 and 2 on a mount under step 1;
  - the overtaken share in r32 (D1);
  - the kernel claim for shape 2.

**Source.**
- Branch `claude/client-flush-p4`. Its `src/` and `include/` equal devel.
- Commits:
  - `a87d39595`, `c3e50880d` and this commit: the sketch (round 1 back to devel's body; the stored test before the bound), the series split (p, q, u), the spin cases, case z, a harness race fixed, and the page;
  - `d1013b6ee`: t reworked, node-move stubs;
  - `9acd3977b`: cases p–y;
  - `a7d43d4c2`: the node-move case;
  - earlier: `a62088e4c`, `44884f0c8`, `ea62c7242`.
- Reproduce, from the root of a tree at `2d25a92ca` (piece 4; from piece 5b on, the fix replaces the sketch, which then refuses, and the test passes: section 18). Each command again with `EFS_TEST_TSAN=1` and with `EFS_TEST_SANITIZE=1`:

  | command | result |
  |---|---|
  | `python3 tests/test_flush_foreign_put_fail.py` | devel: AssertionError naming a, b, c, g, j, n, o, s, x |
  | `python3 scripts/evidence/clientflush/flush_rule_sketch.py` | step 1: `sketch: harness rc=0` |
  | `python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants` | `mutants killed 14/14` |
  | `python3 scripts/evidence/clientflush/flush_rule_sketch.py --rule first` | h and i fail; z cannot run ("the window wait never saw the background PUT open": the first rule has no window wait) |
  | `python3 tests/test_slot_flush_node_move.py` | devel: AssertionError, node move |

- **Series:**
  - `for i in $(seq 20); do python3 tests/test_flush_foreign_put_fail.py p q u; done`, and the same with the sketch;
  - count `rc=` per case.
- nuc runs r37, r39 and r40 (section 2, end); the methods are `$HOME/efs-clientflush/r39.sh` and `r40.sh` there.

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
- **The listing** `dcache_dirty_cis_of` counts its calls by the flush (`passes=`). Under step 1, more than 2 fails the case: devel's round 1 lists twice at most, and a further round takes one chunk under one shard mutex (spin condition ii).
- **The capture** (step 1 only):
  - the window list, then the one shard's dirty chunks under its mutex, then the window list again;
  - the sketch's `dcache_flush_capture` walks every shard's dirty list (9547–9573's walk).
- **The publication clear** (case i): dirty cleared with no upload (7668–7679). That code is lane-writer code, unreachable on a mount (section 16), so **case i shows nothing about the product**.
- **The slot flush's failure exit** (`dcache_flush_slot_inner_budgeted`, case j): window closed (9398) before the re-dirty (9430–9470), shard mutex held throughout. Its callers are the flush of all slots (9525) and the inline help of a `write()` past twice the soft target (12094).
- **"Carried":** read at the call's return. The chunk is marked and its recorded image holds the entry's bytes, or a commit holds them.

Kinds:
- **red:** fails on devel every run, the K249 cases; the default set is the reds and safety cases;
- **safety:** passes on both, and guards a result devel gives;
- **series:** intermittent on devel, run by name and counted, out of the default set.

| case | order | kind | devel | step 1 |
|---|---|---|---|---|
| a | foreign upload of X fails after pass 1, before the wait looks | red | false 0 | pass |
| b | it fails during pass 1 | red | false 0 | pass |
| c | it fails during the wait; X taken again before pass 2 | red | false 0 | pass |
| d | control: the foreign upload lands | safety | pass | pass |
| e | churn: every foreign upload overtaken by the next, 300 ms deadline | safety | BUSY, honest | BUSY in round 1's wait, as devel |
| f | control: a close since the look | safety | pass | pass |
| g | it fails between the wait's return and pass 2 | red | false 0 | pass |
| h | X recorded (6982), not yet marked (7016), up to 50 ms (D2) | safety | pass | pass |
| i | a lane publication clears X's dirty flag (unreachable on a mount) | safety | pass | pass |
| j | the slot flush closes the window (9398), the wait looks, then the re-dirty | red | false 0 | pass |
| k | X overtaken (no record); a newer image lands 20 ms later (D1) | safety | pass | pass |
| m | shape 3: a streaming writer with 1 ms gaps, deadline 3 s | safety | pass | pass |
| n | lock-step taker: takes X before each take of the flush and fails it before each wait looks, 1.5 s; deadline 300 ms; within 1 s | red | false 0 | BUSY in time |
| o | as n, in a scope, B built as 200 ms; within 0.7 s | red | false 0 | BUSY in time |
| p | shape 3 writer, plus a later chunk Z (clean and landed at entry) failing fast in the writer's gaps from the flush's first take; deadline 3 s. Criterion as q | series | BUSY with 4/4 in 3/200 plain (nuc r40), 0 otherwise | BUSY with 4/4 in 1/200 (r40), once in r38; 0 otherwise |
| q | as p, in a scope. Criterion: 4/4 carried with 0 or BUSY (results devel gives) | series | BUSY with 4/4 carried in 15/20 plain (nuc r39), 16/20 (Mac); 0 under sanitizers | 11/20 plain (nuc), 16/20 (Mac); 0 under sanitizers |
| r | NOMEM at the record's first allocation | step 1 only | n/a | `EFS_ERR_NOMEM` |
| s | in a scope, the operation stalled 250 ms (> B) before the call (progress.c 507–510), X fails at the first wait | red | false 0 | BUSY at once, no retry |
| t | a second flush starts inside the first's round (captures X in a foreign window), then X fails; each is sampled at its own return | safety | pass, 20/20 | pass, 20/20 |
| u | a free-running taker of X whose upload fails 20 µs after each take; deadline 300 ms | series | false 0 in 2/20 plain, 20/20 tsan, 19/20 asan (nuc r39) | honest 60/60: BUSY, or 0 with 4/4 |
| v | X taken while the flush captures (between its first window list and its walk), fails at the first wait | safety | pass | pass |
| w | chunk 0, stored by the first round, written and failed again, then lock-step taken as n; deadline 300 ms | safety | pass | pass, 0 |
| x | X fails at the first wait (K249's order a); after round 1 it is taken again, its landing recorded but not marked | red | false 0 | pass |
| y | as w, on Z (first written after the call began) | safety | pass | pass, 0 |
| z | X fails while round 1's wait blocks (the wait returns 1); pass 2 stores X, and the deadline passes during that upload | safety | true 0 | 0 (BUSY before the order fix below) |

**x on devel** is red through the failure at the first wait (order a), not through the record-to-mark gap: devel's call has returned before the second take. D2 is not a devel defect. Case x pins step 1's own wait for a chunk found stored after round 1 (`put_win_wait_ci_open`; its mutant is killed only by x).

**Criteria.**
- In d, f, h, i, k, m, w, y and z nothing written before the call is lost, so the call must return 0 with 4 of 4 carried.
- In p and q: 4 of 4 carried, and 0 or BUSY (round 1 is devel's wait, which a later chunk's windows can hold to the bound).
- In r it must return `EFS_ERR_NOMEM`.
- In the others it must return an error or carry 4 of 4.
- n, o and u must also return within their bounds.
- Under step 1, no case may list more than twice.

## 2. Step 1, and condition 1: what an application sees, and the bound as it is

**The change** (the sketch's `STEP1_PW` and `STEP1_EDITS`; nothing of `put_win_wait`/`put_win_wait_range` changes).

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
2. **Two new waits, for further rounds only:**
   - `put_win_wait_ci(ino, ci, max_ms)`: `put_win_wait_range(ino, ci, ci, …)`;
   - `put_win_wait_ci_open(ino, ci, max_ms)`: only for the windows of ci open at its start.
3. **`efs_dcache_flush_ino`:**
   - **Before round 1:** `seq0 = dcache_seq_now()`; link the record; capture; NOMEM returns the error.
   - **Round 1:** devel's body, renamed `dcache_flush_ino_devel` and otherwise unchanged.
   - **Then:**
     - `efs_wait_begin(&loop)`, `end = now + 8000`;
     - while a set chunk failed:
       - if its `object_seq > seq0`, it is stored since the call began: remove it from the set and wait for its windows open now (the mark, case x). This test comes before the bound, so a chunk stored by round 1's pass 2 never ends BUSY (case z);
       - otherwise check the bound, then take and send it (`dcache_flush_ci`, one step of the pass): a send stored at its own snapshot removes it; a send that fails returns that error;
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

  **No case compiles this capture:** the harness's `dcache_flush_capture` is a stand-in over one shard, and the sketch's walk over every shard is not compiled. `put_win_failed` runs as real code only in the keep exit. The argument above is by reading; piece 5b compiles the real capture and every exit.
- **A defect of the sketch, to be fixed in the build: membership is a linear scan.** `put_win_flush_has` scans the set under `put_win_mu`, for every add of the capture and for every failure exit of the inode. For a file with n unsent chunks the capture costs O(n²) under `put_win_mu`, the mutex every window open, close and wait on the mount takes. The build needs O(1) membership (a hash or a bitmap by chunk), and the capture's cost measured on every `fsync()`/`close()` with no failure.
- **"Not taken means in a window or stored"**, on the real takes:
  - `dcache_steal_dirty_budgeted` returns 0 only for an entry not found or not dirty (8869), or after `dcache_cut_at_lost` left it clean (8876–8879: given-up bytes, whose error the call returns, section 16). It opens the window (8904) before it clears dirty (8913), under the shard mutex.
  - The slot flush and `chunk_put_worker` take through the same order (9304–9316); `chunk_put_worker` takes by `dcache_steal_dirty` (12349), which calls `dcache_steal_dirty_budgeted` (9027).
  - Replays neither clear dirty nor open a window (11430–11760).
  - The exception is the node move (section 15): clean, out of any window, not stored.
- **The set test, `object_seq > seq0`.** `object_seq` is written only by the landing record, as that upload's snapshot sequence (6987), and by lane code (7624, 7769; unreachable, section 16). A snapshot with a sequence above `seq0` was taken after the call began. Each reachable one holds this client's bytes written before the call:
  - takes and the slot flush copy the body (8883–8912, 9311). Writes patch the body in place (8060), and the body is released only under `owns_body`, with no newer snapshot and not dirty (10959);
  - the replay with a body overlays this client's ranges, or the whole image while `whole_seq` stands, onto the fetched base (11650–11700; section 10, D3);
  - the no-body replay (11455) needs `!e->data`, which a set chunk with unsent bytes does not have.

  By reading; w and x pin the use, not this argument.
- **A failure after the capture.** It puts the chunk on the list before its window closes (section 3), so no wait of the flush can end on that close with the failure unseen.

**What an application sees** (A1; condition 1 as first written).
- **No failure of a set chunk during the call.** The call is round 1, devel's body: the same waits, the same passes, the same result. The capture and `put_win_failed` add a lock of `put_win_mu` per window and per dirty chunk at entry, and one per failure exit.
  - That includes devel's BUSY beside a writer: shapes 1 and 2 (`close()` returns `EIO`, K171), and p's and q's BUSY in shape 3 when a later chunk keeps a window open (q nuc r39: devel 15/20, step 1 11/20, plain).
- **A failure of a set chunk:**
  - the call returns 0 once the chunk is stored (by this flush or another, a snapshot after the call began);
  - or this flush's own send's error;
  - or BUSY at the bound.

  Where devel returned 0 here, that 0 was false (the K249 cases), except in one order: the chunk stored unseen by a window with no watch (D5), as today's wait already can.
- **A failure of a chunk first written after the call began** starts no round (p, q, y); round 1's wait still sees its windows, as devel's does. Of a chunk stored since the call began: one look at its landing (w).
- **The node-move arm** (section 15):
  - step 1's count at the slot exit (`put_win_failed` before 9398) covers this arm too, so N goes on the flush's list;
  - corrected (piece 5b): with the K250 fix (piece 5a) the failed upload marks the moved entry unsent again, so the next round finds N dirty and sends it; the call returns 0 only once N is stored, else its send's error or BUSY at the bound. Before 5a, the next round found N clean and out of any window and returned 0, as devel does;
  - step 1 does not fix the arm (5a does), and with 5a it does not hide it.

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

**The spin (A2, ruled: one round per popped failure of a set chunk is an event wait).** Conditions, each pinned:
- **(i) A further round that does not send blocks on an event.**
  - A further round runs only for a popped failure; with none popped the call returns.
  - A round that does not send (the chunk not taken) blocks in `put_win_wait_ci` on that chunk's window, which closes after the failure is on the list (section 3).
  - Mutant "a further round that does not send does not block on the window's close": killed by c, n, o.
- **(ii) A further round takes one shard mutex and does not run the listing over all shards.**
  - `dcache_flush_ci` steals one chunk: `dcache_steal_dirty` takes that chunk's shard mutex. `dcache_dirty_cis_of`, which takes every shard's mutex (9547–9573), is not called.
  - The harness fails any case in which the flush lists more than twice.
  - Mutant "a further round runs the listing over all shards": killed by c, n, o.
- **The rate, case u** (a free-running taker failing 20 µs after each take; up to 14,400 foreign failures in 300 ms, mean about 10,100 in r38):
  - further rounds per run, nuc r39, 60 runs over three builds:
    - 0 in 18 runs, 1–3 in 14;
    - 5–43 in 13;
    - 131–383 in 15;
    - median 3.
  - Mac, 20 runs: 0–2.
  - Each further round is one popped failure of X, a set chunk. Rounds run well below the failure count: at most 383 in a run, against a mean of about 10,100 failures, so each round waits on one.
  - The call ends at the 300 ms deadline, mostly in round 1's wait, which is devel's `put_win_wait`. The result is BUSY with X unsent, or 0 with X stored, both honest. Devel returns a false 0 in some runs.
- **n and o** are lock-step by construction: the harness takes X inside each of the flush's takes and fails it before each wait looks, so every round pops a failure. 200,000–300,000 rounds in 300 ms there count those failures, not a spin.
- No sleep and no pacing beyond this.

**Mutants** (`--mutants`, 14/14 killed; the default set):

| mutant | killed by |
|---|---|
| failure not counted in `dcache_flush_keep` | a, b, c, g, n, o, s, v, x |
| every failure of the inode counts (per inode) | y |
| never captured (failures only) | r, y |
| captured after the first round | r, y |
| no window list after the shard walk (harness capture) | v |
| a chunk stored since the call began stays in the set | w, z |
| no further rounds (devel) | a, b, c, g, j, n, o, s, v, x |
| stored since the call began: no wait for its open window | x |
| spin (i): a further round that does not send does not block on the window's close | c, n, o |
| spin (ii): a further round runs the listing over all shards | c, n, o |
| the bound tested before the stored test | z |
| no bound check before a further round | n, o |
| NOMEM ignored | r |
| slot-exit stub: failure counted after the re-dirty, outside the close | j |

**Mac, at `c3e50880d`** (plain 10 runs of the default set; the p/q/u series 20 runs plain and 20 under tsan, `tsan_warnings=0`):
- devel: a, b, c, g, j, n, o, s and x false 0, 10/10; step 1 210/210 pass.
- p: 0 with 4/4 on both. q: BUSY with 4/4 in 16/20 on both (0 under tsan). u: devel false 0 5/20 plain, 19/20 tsan; step 1 honest 40/40.
- `--rule first`: h false 0, i false error (at `c3e50880d`, before z; from `1549b6b74` z also fails, as it cannot run under the first rule).

**The order fix, found in review of this commit's first draft.** The sketch tested the bound before the stored test. A chunk that failed during round 1's wait and was stored by its pass 2, with the deadline passing during that upload, then ended BUSY with 4/4 carried where devel returns a true 0: a result devel does not give. Case z shows it (BUSY 3/3 on the old order, devel 0). The stored test now comes first; its mutant is killed by z only.

**A harness race, fixed in this commit.** The take stub read the flush thread's hook pointers (`on_first_take`, `on_steal`, `on_steal_x`, and `on_put` in the upload stub) before testing the thread. The background streamer of p and q takes through the same stub. tsan reported it in 3/20 q/u runs on each tree in nuc r38. The thread is now tested first. r39: 0 warnings in every run.

**nuc r40** (gcc 14.3.1, Python 3.12; load 1.00 before, 2.23 after; the harness and sketch of this commit, md5 in `inputs.md5`):
- **The default set with z, 20 runs per build** (plain, tsan, asan):
  - devel: a, b, c, g, j, n, o, s and x false 0 in 20/20 in each build, z passes;
  - step 1: 440/440 in each build;
  - `tsan_warnings=0` throughout.
- **p, 200 runs plain:** devel 197 × 0 and 3 × BUSY, all 4/4; step 1 199 × 0 and 1 × BUSY, all 4/4.
- Mutants 14/14.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r40-step1v4c` (12 files), SHA256SUMS sha256 `b4d021b0748d976da5ea15d72c95a7935a93e5870f019fcab5213a5735de63ba`.

**nuc r39** (before z and the order fix; gcc 14.3.1, Python 3.12; load 1.35 before, 2.33 after; inputs md5 in `inputs.md5`, the harness and sketch of this commit):
- **The default set without z, 20 runs per build** (plain, tsan, asan):
  - devel: a, b, c, g, j, n, o, s and x false 0 in 20/20 in each build;
  - step 1: 420/420 in each build.
- **The p/q/u series, 20 runs per build:**

  | case | build | devel | step 1 |
  |---|---|---|---|
  | p | all | 0, 4/4, 20/20 | 0, 4/4, 20/20 |
  | q | plain | 15 BUSY + 5 × 0, all 4/4 | 11 BUSY + 9 × 0, all 4/4 |
  | q | tsan, asan | 0, 4/4, 20/20 | 0, 4/4, 20/20 |
  | u | plain | **false 0 2/20**, BUSY 18 | BUSY 20, honest |
  | u | tsan | **false 0 20/20** | BUSY 19, 0 with 4/4 1 |
  | u | asan | **false 0 19/20** | BUSY 13, 0 with 4/4 7 |

- Mutants 13/13; `--rule first`: h and i fail.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r39-step1v4b` (17 files), SHA256SUMS sha256 `39ec71db23d2e6257dcea7f3fd0d5415ed993e0f894dca8617717ef61ab28ad2`.
- **r38** (`…-r38-step1v4`, SHA256SUMS `d9cc98bf4a7ef158be912c5025eeeaa9da4f8df2d6494351e294cccc8ea76318`) ran `a87d39595`, before the race fix and with p in the default set. Results:
  - step 1 failed p once (BUSY with 4/4, from round 1's devel wait), which moved p to the series;
  - tsan reported the race above;
  - otherwise as r39.

**nuc r37** (gcc 14.3.1, load 1.00 before, 1.57 after; inputs at `d1013b6ee`, md5 in `inputs.md5`):
- the reworked t, 20 runs each on devel and on the sketch before the checkpoint ruling: 20/20 pass in plain, tsan and asan;
- the node-move case with the new stubs: red in all three builds.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r37-t-nodemove`, SHA256SUMS sha256 `a28f7548a9343d34b667d033792d79fad25faaa4314f63844724de3275531f5e`.

**nuc r36** (superseded design: set-only first wait; inputs at `9acd3977b` / `a7d43d4c2`):
- devel q BUSY with 4/4 carried in 14/20;
- that design passed q 20/20.

Its devel counts for a, b, c, g, j, n, o, s and x match r39.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r36-step1v3`, SHA256SUMS sha256 `67a9d019565774651e576df6bbab7af82e648f12497786c0e2a707982eb97984`.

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
| D1, overtaken upload (6916–6921: OK, no record) | no | an overtaken upload is not a failure, so it puts nothing on the list. Round 1's wait, devel's `put_win_wait`, covers the overtaking snapshot's window (section 7, item 2), as today. A set chunk leaves the set only by a record, so overtaking never removes it |
| D1, a failure turned OK by `dcache_snapshot_committed_after` (9105, 9385) | no | no re-mark, no count: the committed newer snapshot holds the bytes (section 3, last rows) |
| D2, record before mark (6982 / 7016) | no | round 1 ends on devel's window wait, after the close, after the mark (h). A chunk found stored by `object_seq > seq0` is waited on for its windows open then (x; its mutant is killed by x) |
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
- **D5.** Round 1 is today's wait; the further rounds' waits use today's `efs_wait` and window watches (`put_win_wait_ci` is `put_win_wait_range` for one chunk), so D5's behaviour is today's. The timer is not pinned by a case (limit).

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

**Step 1 keeps every item by the same code:** round 1 is devel's body with `put_win_wait(ino, 8000)` over every window of the inode, unchanged. The further rounds add waits only after it. The set-only first wait that the earlier sketch used is K171 candidate C (section 10), where it has to answer this list item by item.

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
- `--rule first` on the current harness fails h (false 0) and i (false error), and z, which it cannot run (no window wait).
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
  - the capture;
  - [D73](../decisions.md) (user, Dec 1: `fsync()` waits until every record of a file's extension is applied; the commit step does not publish the size early) bears on accepting "stored, not yet reported": a recorded overtaken landing is a stored record that is not yet applied for readers.
- *Step 1 under A:* the set and the rounds stay. A changes what ends a wait, not failures.

**Option B: a snapshot the flush owns, which nothing can overtake.** Chosen by D80; designed, with its cost measured, in [K171 rule B](k171-rule-b-20261204.md). At entry the flush takes its own copy of each chunk with entry bytes, uploads it with the superseded test (6582–6590) skipped for it, and waits for its record and mark.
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

**Candidate C: the first round's wait over the entry set's windows only** (the earlier sketch, `9acd3977b`; out of the K249 fix by the checkpoint ruling).
- *What it changes:* round 1's `put_win_wait(ino, 8000)` becomes a wait for the windows of set chunks only. A window of a chunk first written after the call began neither holds the call nor renews its wait.
- *What it fixes:* K171 in shape 3 when a later chunk keeps a window open. Case q:
  - devel: BUSY with 4/4 carried in 4/20 (Mac) and 14/20 (nuc r36);
  - under C: 0 with 4/4 carried in 20/20 (Mac) and 20/20 (nuc r36).
  - Today's step 1, with devel's wait: BUSY with 4/4 in 11/20 (nuc r39 plain; devel 15/20 there) and 16/20 (Mac, devel 16/20): results devel gives.
- *What it does not fix:* shapes 1 and 2. The rewritten chunk is in the set, so its rewriter's windows still hold the wait.
- *Section 7, item by item:*
  1. Another flusher's upload in flight at entry: the chunk is in the set (in a window at the capture), so it is waited on. Kept.
  2. The overtaken upload (D1): the overtaking snapshot's window is a window of the same chunk, a set chunk, so it is waited on. Kept for set chunks; for a chunk first written after the call began, not waited on.
  3. The landing-to-mark gap (D2): kept for set chunks (h).
  4. A foreign failure while the wait looks: kept for set chunks.
  5. The callers:
     - **truncate, utimens, fallocate:** they rely on every upload of the inode being marked before the SETATTR (the Sep 30 utimens case: a REPORT missing a chunk still uploading).
     - Under C, a chunk first written after the call began and uploading at the SETATTR is not waited on. Its REPORT mark can then come after the SETATTR's mtime or size.
     - Whether that order can show in POSIX terms (a size or mtime from the SETATTR, then a later REPORT moving it) was not traced. It is the open item for C.
     - **The append callers** too: reserve (`efs_fuse/append.c` 1031), burst (1258) and the unit flush (`efs_fuse/write.c` 340). The comment at write.c 7018–7023 ties the server's append barrier to a REPORT after the landing: it releases only when a REPORT grows the table size past the reservation. Under C a later chunk's landing need not be reported before these callers go on. Not traced.
     - **`close()`, `fsync()`:** they owe only the bytes written before the call, so C is enough for them.
- *Possible shape:* C for `close()`/`fsync()` only, keeping today's wait for the SETATTR callers. Not designed further here.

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

**Proposal, corrected** (EFS_FAULTS builds only; piece 5b builds it): `EFS_FAULT_PUT_LOST_REPLY_FILE=<path>`.
- **Aim: only uploads the calling flush does not own.** The two background callers of `dcache_put_now` set a fault-build thread flag around their call: `chunk_put_worker`'s steal-and-put path (devel 12364; on k236 the reclaim's uploads run in this path in pool workers) and the slot flush (9383). The `fsync()`/`close()` flush's own uploads (`flush_put` pipe jobs, 12319) and the replays never set it. The first proposal failed every upload of the inode, the flush's own and replays too, so it could not aim.
- **Where:** in `dcache_put_now_budgeted`, right after the fragments are stored (devel 6851, `efs_client_put_fragments_parallel` returned OK) and before anything local records the object. While the file exists and holds the inode number and the flag is set, it releases the ticket as devel's own early exits after the fragments do (`efs_client_put_release(ticket.id.seq, 0)`, as at 6865 and 6919) and returns `EFS_ERR_IO`: a lost reply. The first proposal returned before 6982 without the release.
- The object is on the members, but nothing records or marks it, so the client must send it again. The keep exit then prints `keep-putfail` under `EFS_DCACHE_TRACE`.
- **k236:** its edit of `dcache_put_now_budgeted` (`b268af814`) meets this; the hook is a few lines after the fragments' return, named in piece 5b's hand-over.

**The mounted case** (loops until it hits; budget row measured by the coordinator):
1. A writer writes whole chunks of F, so the reclaim thread (or its k236 pool workers) takes them.
2. The driver creates the fault file and starts `fsync(F)` in a thread, then removes the file after a delay swept across iterations. Background uploads of F issued before the removal fail; the flush's own uploads are never failed.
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
- The chunk stays clean with the unsent bytes. The flush returns the error to its caller: the flush of all slots, or another file's `write()` through the inline help (12094), which discards it (`(void)dcache_flush_slot(s, 0, 0)`), so that `write()` sees no error either. Nothing records an error for F.
- A later `fsync()` or `close()` of F finds nothing dirty and returns 0. The bytes are on no storage node, another mount reads the old content, and the bytes go when the cache entry goes.

**The case.** It compiles the real `dcache_flush_slot_inner_budgeted`, `dcache_drop_locked`, `dcache_chain_has`, `dcache_keep_on_drop`, `dcache_snapshot_done_locked`, `dcache_snapshot_committed_after`, `dcache_retire_gone`, `dcache_cut_at_lost` and `dcache_full_overwrite`, with `put_window.c` and `progress.c`.
- The slot's chain is A (file 2, clean, reported, unpinned) then N (file 1, a dirty whole image).
- The test calls `dcache_flush_slot_inner_budgeted(0, 1, 1)`; devel's callers pass `(s, 0, 0)`. The result is the same here: N has `have_base = 1`, so no merge base is fetched either way.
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

My reading, not measured: the most common is likely the first: a clean, reported chunk of another file at the head, truncated or remapped while the slot flush uploads N.

No register row names this order (K217 and K102 name this code, not this order). Row: [K250](../k/K250.md), opened by the coordinator on Dec 4 (wave 272). No fix here.

**Step 1 must not hide it.**
- Step 1's count at the slot exit (`put_win_failed` before 9398) covers this arm too, so N goes on the flush's list.
- Corrected (piece 5b): with the K250 fix (piece 5a, `claude/client-flush-p5a`) the failed upload marks the moved entry unsent again, so the round the count starts finds N dirty and sends it. Without 5a it found N clean and out of any window and returned 0, as devel does.
- So step 1 does not fix the arm, and with 5a it does not hide it: 5a is its fix.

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
- **D4's reachable clear** is `dcache_cut_at_lost` (8820–8826). It clears dirty only when nothing of this client's is left below the lost byte (`own == 0`). The bytes at or past that byte were given up when it was recorded, and `fsync()`/`close()` return that given-up error (`struct wb_inode_error` at 119, its `given_up` at 123, kept and resolved at 256–278). So it drops no byte written before the call that a REPORT should carry, and the call does not return 0 for them. No case gives it a red: there is nothing for the flush to send.
- **Option B's text** (section 10) no longer names 8871: a writer-owned take does not occur on a mount.

## 17. For the delta review: the changed parts, as statements with lines

The sketch's functions are named, not numbered: they live in `scripts/evidence/clientflush/flush_rule_sketch.py` (`STEP1_PW`, `NEW_FLUSH`, `STEP1_EDITS`). Devel lines are `src/client/write.c` at `3121d413d` unless named.

**1. The capture and its "capturing" phase.**
- `put_win_flush_begin` zeroes the record, sets `capturing = 1` and links it at the head of `put_win_flushes`, under `put_win_mu`.
- `dcache_flush_capture` does three steps:
  - lists the inode's windows (`put_win_flush_add_windows`, under `put_win_mu`);
  - walks each shard's dirty list under that shard's mutex, adding each dirty chunk of the inode with a body (`put_win_flush_add`);
  - lists the windows again.
- `put_win_flush_captured` clears `capturing` under `put_win_mu` and returns NOMEM if any add failed.
- While `capturing`, `put_win_failed` adds a failed chunk of the inode to the set before testing it. So a chunk whose window closed after the first list and before the walk reached its shard, after a failure, is in the set: its failure ran while capturing, which re-dirties it.
- That covers the gap between the first list and the walk. A chunk passed by the walk is either dirty there or in a window, which the second list finds.
- Lock order: the walk holds a shard mutex and takes `put_win_mu` inside it. That is the order the failure exits already use: `put_win_close` under the shard mutex at 9398, and `dcache_flush_keep` under `mu`.
- The invariant used: dirty or in a window from the take to the upload's end (section 2, "Not taken means…", with lines).
- The one exception is the node move (section 15).

**2. The leave rule, `object_seq > seq0`, against:**
- **An overtaken upload** (6916–6921: OK, no record, no mark).
  - The chunk does not leave the set, and an overtaken upload is not a failure, so nothing is popped.
  - A chunk in the set matters only when it fails again. Then the round sends it.
  - If that send is itself overtaken (OK, no record), the round waits for the chunk's windows (`put_win_wait_ci` = `put_win_wait_range(ino, ci, ci, …)`, put_window.c 105–140). That wait, like devel's `put_win_wait`, keeps waiting on a window opened after its look (the comment at put_window.c 114–115).
  - So beside a rewriter of that chunk that never stops, the call returns BUSY at the bound, and only if one of the chunk's uploads failed during the call.
  - **Devel beside the same rewriter:** round 1's `put_win_wait` over every window of the inode returns BUSY while one is always open (case e: devel BUSY; step 1 BUSY in round 1's wait, as devel).
  - **The order that differs:** the rewriter leaves the inode with no window open at round 1's look, and a set chunk's foreign upload fails after the look.
    - Devel then returns 0: the pass after the wait, or no pass, and the failed bytes unsent, which is K249.
    - Step 1 sends the chunk again, and returns BUSY only if every one of its own sends is overtaken until the bound.
    - In that last order, devel's 0 is false (K249), so step 1's BUSY is no new result for a call whose bytes are stored and reported.
- **Cleared or reused entries:**
  - The record holds `(ino, ci)`, not entries. `dcache_landed_seq(ino, ci)` and the take look the entry up under its shard mutex each time.
  - The cut at a lost byte (8815–8826) clears dirty after recording the loss (11312), and the take returns 0 (8876–8879). The round waits for no window (none open) and goes on. `fsync()`/`close()` return the given-up error (`struct wb_inode_error` at 119, its `given_up` at 123, kept and resolved at 256–278).
  - Reuse of a dead node (7062, memset 7070–7076) needs `dcache_metadata_idle`: not dirty, no snapshot. A set chunk that failed is dirty until taken again, so it is not reused while it has unsent bytes.
  - A dropped entry (truncate, remove; drop memset 7881): the take finds none and returns 0.
  - The lane clears are unreachable (section 16).
- **The node move at 7873:** the record keeps no entry pointer, so a moved node is found by `(ino, ci)` at the next look. The move's own loss, the arm at 9418–9439 that re-marks nothing, is section 15; step 1 counts that failure at the slot exit; with the K250 fix (piece 5a, on devel since wave 275) the failed upload marks the moved entry unsent again, so the round finds it dirty and sends it (before 5a it found it clean and returned 0, as devel did).

**2b. Two more differences from devel (the third review's reading; no case yet, piece 5b gives each a case red on the sketch at `2d25a92ca`):**
- **(a) A stored chunk behind a rewriter's window.** A failure of set chunk X is popped while another flusher's window holds a later snapshot of X. The round does not take X and waits in `put_win_wait_ci`. That snapshot lands, so X is stored and marked, but a rewriter keeps windows of X open, and the wait holds across them. It ends BUSY at B, and the stored test is not run again. `close()`/`fsync()` returns `EIO` with X's pre-call bytes stored and reported. Devel's false 0 there becomes a false error (K171's class). The build must run the stored test again after such a wait, or end the wait on X's landing.
- **(b) Case z's fix holds only in a scope.** With no scope and nothing left of the 8 s, the stored path's `put_win_wait_ci_open(ino, ci, 0)` returns BUSY on a window of X still open. A true 0 becomes BUSY for the callers without a scope: `efs_dcache_drain_pending` and `efs_dcache_flush_all`. The build must not end the stored path BUSY on the time left alone.

**3. The flush's stack record, which failure exits on other threads reach.**
- `struct put_win_flush r` is a local of `efs_dcache_flush_ino`. Its fields are read and written only under `put_win_mu`, by:
  - the flush, through the `put_win_flush_*` functions;
  - `put_win_failed`, on any thread, walking `put_win_flushes` under `put_win_mu`.
- `efs_dcache_flush_ino` has one return. `put_win_flush_end(&r)` comes right before it and unlinks `r` under `put_win_mu`; it then frees `set` and `failed` after the unlock. Every path reaches it:
  - NOMEM from the capture: round 1 and the loop are skipped;
  - an error from round 1: the loop is skipped;
  - the loop's breaks: none popped, NOMEM from `put_win_flush_next`, BUSY at the bound, an error from a wait or a send;
  - the normal end.
- After the unlink no thread can reach `r`: `put_win_failed` finds records only in the list. So nothing reads it after the call returns.
- The arrays are freed after the unlock. No other thread holds a pointer to them: `put_win_failed` reads `r->set` and grows `r->failed` only under `put_win_mu` while `r` is linked.
- A grow (`realloc`) that fails sets `r->nomem` and leaves the arrays as they were, and both pops and the capture return NOMEM (case r).
- A failure exit calls `put_win_failed` before it closes its window (section 3), with the chunk re-dirtied or the shard mutex held until it is.

## 18. Piece 5b: the fix (K249)

**Branch** `claude/client-flush-p5b`, from piece 5a (`a3fde9209`). Commits: `d251d1d61` (cases A, B), `031e58548` (the fix), `c0e0c2b3c` (exits, the set, cases C, D, E, mutants), then wiring and this section.

**What is built** (step 1 as ruled, section 2):
- `put_window.c`/`put_window.h`: the flush record (`struct put_win_flush`, on the caller's stack, linked under `put_win_mu`): the entry set as an open-addressing table (O(1) membership, load at most one half), the failed chunks (each queued at most once), NOMEM failing closed; `put_win_failed`; `put_win_wait_ci_open` (the windows of one chunk open at the look).
- `write.c`: `put_win_failed` at every failure exit of section 3's table, before the window closes: the take's base alloc, base fetch and fault hold (`dcache_steal_dirty_budgeted`), the keep exit (`dcache_flush_keep`), the slot flush's base alloc, base refetch and PUT exit (`dcache_flush_slot_inner_budgeted`, before `put_win_close`, not for a retired PUT). devel's body becomes `dcache_flush_ino_devel` (round 1, unchanged); `efs_dcache_flush_ino` adds the capture (`dcache_flush_capture`: windows, each shard's dirty list under its mutex, windows) and the further rounds (`dcache_flush_ci`). Log `dcache-flush-fail ino= stage=put-retry ci= rc=` when a further round's bound passes.

**The review's differences, fixed:**
- **(a)** A stored chunk behind a rewriter's overlapping windows: the sketch's wait for a chunk it did not take was renewed by every later window, so it ran to the bound (BUSY) with the chunk stored. The wait now covers only the windows open at its look (`put_win_wait_ci_open`), and the chunk is looked at again after it (requeued when the wait returned 1). Case A.
- **(b)** The wait for a stored chunk's mark was cut by the further rounds' time (8 s after round 1): with that time spent, a stored chunk taken again by another flusher returned BUSY. Case B.
  - **First form, not accepted** (`9b287ef3b`: `put_win_wait_ci_open(ino, ci, 8000u)`). The lead's reading: at the wait's end it returned BUSY for a stored chunk, so `fsync()`/`close()` returned EIO with the chunk stored (difference (b) moved by 8 s, not removed). It waited for every window of the chunk open at the look, also a later taker's, which owes nothing for bytes written before the call and can stay open for an upload's 30 s. And the waits added up, one per stored chunk.
  - **Now:** a stored chunk waits only for the PUT that stored it, until that PUT has returned (`put_win_wait_marked`, `put_window.c` 204). Each window carries the snapshot sequence its PUT sends (`put_win_open(ino, ci, seq)`, from the take at `write.c` 8917 and the slot flush at 9307). `dcache_put_now` sets the window's mark flag once the PUT returned OK (7052, `put_win_marked`). The flush waits for the window whose sequence is the chunk's `object_seq` (9772). A later taker's window neither holds the wait nor renews it, and a window whose PUT has returned does not hold it either, even while a pipe keeps it open for the batch's other PUTs (`flush_pipe_drain` closes after `put_pool_run`).
  - **No RPC between the record and the mark** (by reading). The record is at 7000, under the shard mutex. Then `efs_buf_pressure_renew` (7025: `g_bp_mu`, a leaf, no RPC), `efs_client_put_done` (7026: `g_ledger.mu`, then `efs_client_put_settle_kick`, which only signals the settle thread under `g_settle.mu`), `efs_client_put_release` (7028: the same two), and the mark itself, `efs_client_mark_chunk_dirty` (7029: `dirty_mu`, held across no RPC in `src/client`; the ledger's RPCs run with no lock held, `put_ticket_owner.c` comments at `own_ticket_state`). So the remaining wait has no network in it, and it has no bound of its own: in a wait scope the scope's rule, else the thread's RPC deadline (`progress.h` 102).
  - **Cases F and G** (red on `9b287ef3b`: BUSY at the 2 s deadline in each build; 0 with 4/4 here). F: after round 1 stored every chunk, each fails at another flusher and is taken again by a later taker whose window stays open past the call. The call must return 0 within 1 s with every chunk carried, whatever the count. G: X stored by another flusher whose PUT returned while its window stays open past the call. Mutants: the wait on every window open (F, G), the wait for any snapshot (F), the wait to the close and not the mark (G).
  - **Not covered:** two uploaders store a chunk without a window, the replays at `write.c` 11600 and 11839 (`dcache_put_now` from the K225/K38 replay paths). A chunk they stored is not waited for between its record and its mark, as on devel; no case. And the lane writer (7637) writes `object_seq` with no window; it is unreachable on a mount (section 16).

**What "stored" rests on** (by reading `write.c`): `object_seq` is written by the PUT's record (`dcache_put_now_budgeted`, after the fragments are stored, only for a snapshot not older than the recorded one) and by the lane writer (`efs_writer` publication paths, unreachable on a mount, section 16). A chunk whose stored object is later given up (K217) keeps that `object_seq`; its loss is the lost byte (D71), whose error the call returns (section 2), not a 0 from this test.

**A stored chunk returns no error.** After a failed own send, and after a wait that ended in an error, the stored test runs again; a chunk stored meanwhile (a snapshot since the call began) gives no error and leaves the set at the next pop. Case C.

**Cases** (`tests/test_flush_foreign_put_fail.py`, default set now 29; must be 0 with 4/4 carried; A must also return within 200 ms):

| case | order | sketch `2d25a92ca` | devel `3bebe3641` | 5b |
|---|---|---|---|---|
| A | (a): X stored behind a rewriter's overlapping windows, deadline 300 ms | BUSY 15/15 per build | false 0 | 0 |
| B | (b): no scope, rounds' time spent, a stored X taken again, lands 20 ms later | BUSY 15/15 per build | 0 | 0 |
| C | stored by another flusher between the stored test and the take; own send fails | not run | false 0 | 0 |
| D | in a further round's wait the other image is overtaken (no record) and a third PUT lands 20 ms later | not run | false 0 | 0 |
| E | stored, then rewritten and failed nonstop by a taker (2 ms windows), deadline 300 ms | not run | 0 | 0, in time |
| F | every chunk stored, each then failed at another flusher and taken by a later taker held past the call, deadline 2 s | `9b287ef3b`: BUSY at 2 s | not run | 0, 4/4, under 1 s |
| G | X stored by another flusher whose PUT returned, its window held open past the call, deadline 2 s | `9b287ef3b`: BUSY at 2 s | not run | 0, 4/4, under 1 s |

E pinned that a stored chunk leaves the set while the mark wait waited for every window. With the wait keyed to the storing PUT, a stored chunk left in the set costs one look per later failure and no wait, so that mutant is equivalent in result (named in the mutants script).

**The capture and every exit, compiled** (`tests/test_put_window_callers.py exits`, real `write.c` slices and `put_window.c`, built with `-DEFS_FAULTS=1` for the fault-hold exit): for each of the seven exits, `put_win_failed` is called once, before the close, with the window open and the chunk dirty or the shard mutex held; a record that captured the chunk with the real `dcache_flush_capture` pops it once; one still capturing takes it into its set; another inode's record gets nothing. A retired and a stored PUT call nothing. The set: 100,000 keys (fmix32, about 17% share a first probe slot) through growths, done, dedupe, and NOMEM at a growth.

**Mutants** (`python3 scripts/evidence/clientflush/flush_rounds_mutants.py`): 21 of 21 killed on the Mac, plain: each exit's `put_win_failed` removed (7), the slot PUT exit's call after the close, the set's capture, dedupe, done, probe and NOMEM, no round 1, no stored test first, none before an error, no look again after a wait, the wait renewed by later windows (A's time), and the three mark-wait mutants of (b). Two equivalent mutants are named in the script's header. On nuc (r44, gcc, at `753583a01`, before the mark-wait change) two mutants did not compile (an empty `if` body under `-Werror`); the script now writes `(void)0`.

**Measured on the Mac** (clang, plain, tsan, asan): the default set passes, `tsan_warnings=0`; `test_put_window_callers.py` all ten scenarios pass in each build; the neighbouring harnesses pass.

**nuc r44** (at `53771f628`, before the hook and the mark-wait change; raw `nuc:$HOME/efs-artifacts/clientflush-20261204-r44-p5b`, `SHA256SUMS` sha256 `f2bd3b0bea3243a7558ab4a4e77b518c0bbf603b8691bea1d1eb5f6d7a9dbdb4`): the default set 20/20 in each build (slowest 1,642 / 1,703 / 1,936 ms plain / tsan / asan, `tsan_warnings=0`), and eight copies at once, three rounds: 24/24 in each build for the default set and for `exits`. The series p, q, u honest 20/20 in each build. A, C, D false 0 on devel in every build, B and E 0. The neighbouring harnesses and both sanitizer lists pass. The default set takes about 1.6 s a run: for the lead, `make test` or `test-long`.

**The mounted case** (`tests/test_k249_slot_put_mounted.py`; hook B: `slot-put` in `EFS_FAULT_U1_HOLD`; nuc, three local members over TCP, `EFS_DCACHE_BYTES` 1 MiB, buffered FUSE, 6 iterations, each on a fresh mount). Every step is ordered by a hold the case releases: a reclaim thread parked on N's take, the inline help of a `write()` to another file reaching N's slot, `fsync(F)` parked on M's take, then N's upload lost. Each iteration's verdict is read through a second mount.

| tree | reached | fsync() | N on the second mount |
|---|---|---|---|
| `a3fde9209` (5a) + hook `753583a01` | 6/6 | 0 in 6 | old byte in 6: **false 0** |
| `753583a01` (5b, the first mark wait) | 6/6 | 0 in 6 | new byte in 6 |
| r45: devel `a191e6c62` + hook | 10/10 | 0 in 10 | old byte in 10: **false 0** |
| r45: p5b `12e8b208e` (the mark wait keyed to the storing PUT) | 10/10 | 0 in 10 | new byte in 10 |

Raw `nuc:$HOME/efs-artifacts/clientflush-20261204-k249m1` (`SHA256SUMS` sha256 `c29e16beabb80438cb9c84a7b6aeca48d753d3ac3e4ee073c869cac4b013bc11`). r45 rows: see below.

**nuc r45** (at `12e8b208e`, gcc, fault build; load 8.3 at the start, 7.4 at the end; raw `nuc:$HOME/efs-artifacts/clientflush-20261204-r45-p5b`, `SHA256SUMS` sha256 `572ed52adaf837d7eb7a87503cb174268a889e99ddccbb53bb55cc8cc0d42664`; fixtures removed). Results:
- The default set (with F and G) passed 20/20 in each build. Slowest runs: 1,645 / 1,737 / 1,999 ms (plain / tsan / asan). `tsan_warnings=0`.
- Eight copies at once, three rounds: 24/24 in each build, for the default set and for `exits`.
- The series passed 20/20, and the callers 5/5.
- Cases A to G on devel: A, C and D gave a false 0 in 5/5; B, E, F and G passed.
- F and G on `9b287ef3b` (the first mark wait): BUSY past the bound, 15/15.
- Mutants: 21 of 21 killed in every round in each build; the put-window mutants 9 of 9.
- The 15 neighbouring harnesses and both sanitizer lists pass.
- The mounted case is in the table above.

**Cost of a call with no failure** (`python3 scripts/evidence/clientflush/flush_record_cost.py`: the real `dcache_flush_capture` and `put_window.c` with begin, one `next` and end, beside the real `dcache_dirty_cis_of`, which each pass of round 1 runs; `-O3 -march=native`; median ns per call; before = the same script on `a3fde9209`'s sources, which has no record). Mac, one copy, 5 rounds:

| row | listing (before and after) | record (added) |
|---|---|---|
| few: 4 dirty chunks of the file | 317 | 379 |
| many: 65,536 dirty chunks of the file | 3,652,950 | 766,200 |
| few_beside: 4 of the file, 65,536 of other inodes | 393,400 | 395,750 |

The capture walks every shard's dirty list as the listing does, so it costs one more listing walk per call (no sort); with many chunks of the file it is about a fifth of the listing, which sorts.

nuc (r44, gcc 14.4.1, `-O3 -march=native`, 15 rounds; p5b at `53771f628`, before `a3fde9209`; the capture is unchanged since). One copy at quiet load (load 0.00 before, 0.71 after), then eight copies at once (median of the eight medians, range in brackets):

| row | before: listing | p5b: listing | p5b: record (added) | 8x before: listing | 8x p5b: listing | 8x p5b: record |
|---|---|---|---|---|---|---|
| few | 390 | 390 | 456 | 714 | 713 | 847 (845–848) |
| many | 2,233,992 | 2,231,647 | 1,269,401 | 3.68 ms (3.67–3.69) | 3.60 ms (3.54–3.67) | 3.75 ms (3.59–3.78) |
| few_beside | 530,724 | 529,044 | 528,827 | 2.76 ms (2.74–2.77) | 3.47 ms (2.81–3.65) | 3.42 ms (2.82–3.83) |

With no failure the record adds about 70 ns to a call over a few chunks (130 ns at eight copies), one listing walk with 65,536 chunks of other inodes, and about half a listing with 65,536 chunks of the file (about one at eight copies, where the walks compete for the memory bus).

**Uploaders, by route** (ruling B on the hook's aim; by reading `write.c` and `efs_fuse/`):
- **The write-back path** (by reading, devel `a191e6c62`; no test). A `write()` the cache refused at once goes to the write-back pool, one job per chunk piece (`efs_fuse/write.c` 794). The job is not asynchronous: `efs_wb_enqueue_owned` waits for it (`writeback.c` 554) and returns its result (558), so the `write()` itself gets a failed piece's error, or the count of the pieces before it (`efs_fuse/write.c` 813, D53). The job (`chunk_put_worker`, `write.c` 12451) patches the cache, takes the chunk and uploads it. A failed upload is marked dirty again before its window closes (`dcache_flush_complete` → `dcache_flush_keep`, 9117–9128). The bytes then stay in the cache, unsent, and the file's own next flush sends them; only K249's orders can lose them.
  - **The mount's single error slot.** A failed job's error is also kept for `fsync()`, but in one slot per mount: recorded only when the slot is empty (`writeback.c` 388–390). Another inode's failure while it is full is only logged (`also failed`, 395–403). `efs_wb_sync_ino` returns it only to the inode that holds it (670). The whole-pool drain takes it whatever the inode (579). So a failed job's error is returned to `fsync()` only for the one inode that holds the mount's single error slot. Because the `write()` already returned that error, a later `fsync()` 0 for the other inode hides no failed `write()` that returned success.
  - **Observed while reading, for the lead:** the failed piece's bytes are marked unsent and stored by the next flush, though the `write()` reported them as not written (an error, or a count that ends before them). By D53 a `write()` that returns an error has no effect, later either. The comment at `efs_fuse/write.c` 809–811 covers only a piece the cache refused, which accepted none of its bytes. Not traced further and not tested.
- **The uploaders that remain for K249** are the reclaim thread (takes in its own thread, uploads in pool workers through `flush_pipe`) and the slot flush (`dcache_flush_slot_inner_budgeted`). Both can be in a window while a `fsync()` lists.
- **The slot flush has a mounted case** (`tests/test_k249_slot_put_mounted.py`, hook `slot-put` of `EFS_FAULT_U1_HOLD`), below.
- **The reclaim thread's route has no mounted case.** It is covered by the harness only. A mounted case needs a field in `struct chunk_put_job` to aim a hold at the pool worker's upload, so it waits for K236.

## 19. Piece (c): an older copy put back over a confirmed write (the reviewer's finding)

**In POSIX terms.** `write(W1)` covers all of chunk N and returns n. The slot flush takes snapshot S1, and its upload is slow. `write(W2)` into N returns n. Another flusher (for example `fsync()`'s) takes S2, S2 is stored, its REPORT is accepted, and `fsync()` returns 0. Then S1's upload fails. On devel the slot flush puts S1's copy back as the chunk's whole content, marked unsent, with an unconditional base. `read()` on this mount then returns W1's bytes over W2's range. The next flush publishes them under a newer sequence, and from then on every mount reads them. A write that `fsync()` confirmed is undone.

**The window** (lines at the p5c head):
- `dcache_note_committed` frees the body under `owns_body` (write.c 11103), which does not count snapshots.
- The slot flush tests "a newer REPORT covers this failure" without the lock (9398), then relocks (9401-9402). A REPORT that lands between the two is not seen.
- After the relock, the body-less arm (9467) installs the failed copy.

**Fix** (write.c 9417, one test): the same test again under the relocked mutex, for this flush's entry (`ours`). The failure then counts as superseded: rc 0, nothing installed, the window closed without `put_win_failed`.

**Harness** (`tests/test_slot_flush_node_move.py`):
- `committed_early`: S2's REPORT lands before the unlocked test, so devel already catches it.
- `committed_late`: the REPORT lands after the unlocked test, before the relock. Here it lands in `dcache_retire_gone`'s getattr, the only call between the two; S1's PUT is refused with STALE.

| tree | `committed_late` | other 13 cases |
|---|---|---|
| devel `a191e6c62` | **FAIL**: rc -14, dirty, body W1 (S1's copy installed) | pass |
| p5c | pass: rc 0, clean, no body | pass |

- Mutant "tested only before the relock" (devel's form): killed by `committed_late`. All 5 of 5 mutants of the file are killed.
- Plain, tsan and asan pass on the Mac, and on nuc (r46, gcc, Python 3.12, `--mutants` in each build: 5/5). On nuc, devel's tree fails `committed_late` alone. Raw `nuc:$HOME/efs-artifacts/clientflush-20261204-r46-p5c`, `SHA256SUMS` sha256 `75495e549154edde4b01cc15c166e7560d23ee1fce1e9df7f26c324aa48b40ca`.
- The neighbouring harnesses pass: `test_client_memory`, `test_flush_foreign_put_fail`, `test_k122_flush_direct`, `test_k171_report_wait`, `test_pressure_notifications`, `test_put_window_callers`, `test_put_window_chunk`, `test_put_window_deadline`, `test_u1_owned_write` and `test_writer_fence_merge`.
- `flush_rounds_mutants.py` kills 21 of 21; `gen_settings --check` and `test_sanitizer_run` pass.

**Which routes can leave an entry in upload without its body** (by reading):
- The upload holds a snapshot reference (`snapshots`).
- **Writer lanes.** The three lane releases (7429 `efs_dcache_retire_clipped`, 7692 `efs_dcache_complete_publication`, 7795 `efs_dcache_consume_publication`) need `e->writer` of the same generation. A writer attaches only at:
  - 7482 (`efs_dcache_bind_writer_run`), which refuses at 7470 through `dcache_keep_on_drop` (1 while `snapshots`);
  - `efs_dcache_write_lane_run` (`efs_writer_state_write_lane(&e->writer, ..)`), which refuses an unowned entry at 7540 through `dcache_keep_on_drop`;
  - `efs_dcache_admit_lane_write_run` (8547, 8558), which needs `dcache_typed_admission_idle`, that is `dcache_metadata_idle`, false while `snapshots`.

  An entry that was already owned is refused at the take: the slot flush at 9271, the steal at 8886. So no writer attaches after the take.
- **One lane route stays open in the code.** It needs a writer bound before the take and still unowned: `efs_writer_state_owned` (`include/efs/writer_state.h` 16) is false with no ranges and no publication.
  - `dcache_patch` (8055-8065) keeps such a writer while `write()` dirties the chunk.
  - The take refuses only an owned entry.
  - `efs_dcache_retire_clipped` then frees the body (7429) with no `snapshots` test. `efs_writer_state_retire_clipped` (`writer_state.c` 210) returns OK when no range survives.

  Neither `efs_dcache_bind_writer` nor `efs_dcache_retire_clipped` has a caller in `src`, only tests. So a mount cannot reach this route (section 16), and no case covers it.
- **Other releases:**
  - `dcache_body_to_rdcache` (8717) and 11122 run under `owns_body`; that is this finding.
  - `dcache_drop_locked` (7881, 7924) frees an entry with `snapshots` only for a removed inode (`skip_dirty < 0`); then no entry is the flush's (section 15).
  - `dcache_take` (8376) replaces the body; it does not empty it.
- So on a mount the commit is the only route. `moved_bodyless` pins the install arm, which the fix leaves for the lane route above. Its comment now points here.

**Same window on the pipeline route** (by reading, not fixed, no case): `dcache_flush_complete` (9119) tests without a lock too, and the keep that follows re-marks only a chunk with a body (9068). So that route puts no old copy back. But a REPORT that lands in the window leaves the failure counted: `put_win_failed` runs and the error goes to the pipe. That may be a false error for a stored chunk. It is not traced to the caller (`fsync()`'s rounds of section 18).

## 20. The review of 5b (GO with conditions): what changed, and the readings

5b and piece (c) (row K251) land as one wave from `claude/client-flush-p5c`. Lines are at the p5c head.

**A. Wiring.** `tests/test_k249_slot_put_mounted.py` is NOT_WIRED: it needs Linux FUSE and an `EFS_FAULTS=1` build, as the U1 mounted test does. `tests/test_make_test_recipe.py` now fails only on the two budget rows the lead adds: `test_put_window_callers.py exits` and `test_flush_foreign_put_fail.py`. The marked probe runs inside `exits`, so it needs no row of its own.

**B. Mutants and the test that kills each** (`scripts/evidence/clientflush/flush_rounds_mutants.py`: 31 of 31 on the Mac):
- (1) no `put_win_marked` in `dcache_put_now` (write.c 7052);
- (2) `put_win_marked` before the upload;
- (3) sequence 0 at the take's open (8919);
- (4) sequence 0 at the slot flush's open (9309).

  Mutants (1) to (4) are killed by `callers exits`, its marked part. It compiles the real `dcache_put_now` wrapper over a stubbed `dcache_put_now_budgeted`, and the real steal and slot flush. It probes the real `put_win_wait_marked` under a deadline already past, which returns at once. During the upload an unmarked window of the snapshot's sequence must be open; before the slot close, after a PUT that returned OK, that window must be marked.
- (5) `==` to `>=` in `put_win_wait_marked`'s match: killed by rounds F.
- (6) the capture's second `put_win_flush_add_windows` removed: killed by `callers exits`. A take lands between the first window pass and the dirty scan, so the chunk is only in a window.
- (7) capture NOMEM still running round 1: killed by rounds r, which now also asserts that round 1 does not list.
- Also killed: D's two mutants (no broadcast for a mark waiter; a mark waiter not counted) by rounds H, and the K251 pipeline test under the keep's lock by `callers exits`.

What each harness compiles:
- **`test_flush_foreign_put_fail.py`:**
  - Real: `efs_dcache_flush_ino`, `dcache_flush_ino_devel`, `dcache_flush_ino_pass`, `dcache_flush_needed_pass`, `dcache_flush_ci`, `flush_pipe_*`, `dcache_flush_complete`, `dcache_flush_keep`, `put_window.c`, `progress.c`.
  - Stubs: `dcache_flush_capture`, `dcache_landed_seq`, the steal (it opens with the sequence itself), the PUT pool and the PUT (it calls `put_win_marked` itself), `dcache_snapshot_committed_after`, `dcache_retire_gone`, the cache, the deadline.
- **`test_put_window_callers.py`:**
  - Real: `dcache_steal_dirty_budgeted`, `dcache_flush_slot_inner_budgeted`, `dcache_put_now` (the wrapper), `dcache_flush_keep`, `dcache_flush_complete`, `dcache_flush_capture`, `flush_pipe_*`, `dcache_snapshot_done_locked`, `dcache_full_overwrite`, `dcache_fetch_merge_base`, `dcache_cut_at_lost`, `dcache_snapshot_committed_after`, `dcache_retire_gone`, `put_window.c`, `progress.c`.
  - Stubs: `dcache_put_now_budgeted`, `put_pool_run`, the cache lookups, the dirty list, pins, the allocator and RPCs. `put_win_open`, `put_win_close` and `put_win_failed` are wrapped to count calls.

**C. The mark wait once the thread's RPC deadline has passed** (by reading; no change). The question is whether `fsync()` could have returned 0 after the mark wait returns BUSY at write.c 9785-9787. It cannot: with the deadline passed, every step after the flush refuses before any RPC.
- `efs_append_flush_report_run` refuses at append.c 203 and 217, before the append lock.
- The flush's caller then runs `efs_client_report_dirty_ino(ino, 1)` (append.c 237). There `report_dirty_ino_run` returns BUSY first thing (write.c 3346-3347).
- `report_dirty_ino_complete` does not replace a passed outer deadline (4044 sets its 8 s only when it comes before the outer one). Its retry rounds run only for AGAIN or a resolved STALE, and AGAIN ends as BUSY or IO (4152-4156), so nothing turns that BUSY into OK.
- So devel's `fsync()` gets BUSY (EIO) as well, and the mark wait's BUSY is not a false error.

**Not asked, open:** a plain `fsync()` has no RPC deadline but runs in a wait scope (`efs_fuse_fsync_ino`; `efs_append_flush_report`, append.c 316-318). RPCs are bounded only by the net deadline (`efs_recv_all`, network.c 412; `send_iov_run`, protocol.c 23). Two links are not checked:
- whether `put_win_wait_marked` returns at once in a scope whose rule is spent;
- whether devel's own path (round 1's window wait, the REPORT's slot wait) gets through that same scope.

If both hold, the REPORT could succeed where the mark wait gave BUSY. Returning 0 there without the mark would let the REPORT miss the record, the false 0 the wait exists for.

**D. `put_win_marked` broadcasts only to mark waiters.**
- `put_win_mark_waiters` (put_window.c 31) counts threads asleep in `put_win_wait_marked` (225-227). It is changed under `put_win_mu` and atomic so that a test can read it.
- `put_win_marked` keeps the flag on every window of the snapshot and broadcasts only while the count is not 0 (197).
- The walk is over the mount's open windows. A window is open from a take to its PUT's end. Windows are opened only at the steal (write.c 8919: up to `EFS_WRITE_PIPELINE` = 32 per pipe, closed by the pipe's drain) and at the slot flush (9309: one at a time per walker). So the walk is bounded by the uploads in flight: at most 32 for each thread draining a pipe, plus one for each slot-flush walker.
- Case H: the flush sleeps in the mark wait, and the storing window stays open past the call, so only the mark can wake it. Result 0 with 4/4 within 1 s.

Cost of one upload's window work (open, mark, close), median ns, with the real `put_window.c` (`scripts/evidence/clientflush/mark_cost.py`; before = `9ba18b009`'s `put_window.c`):

| other windows | threads asleep in a window wait | before | after |
|---|---|---|---|
| 0 | 0 | 49 | 42 |
| 0 | 4 | 831 | 751 |
| 64 | 0 | 142 | 136 |
| 64 | 4 | 2,744 | 2,462 |

These are Mac runs (clang, 7 rounds, one copy); nuc r47 is below. The gain is small because `put_win_close` still broadcasts on every upload (put_window.c 69); the mark's broadcast was the other half.

**E. Limits, by reading.**
1. **A span replay can take a chunk out of the set.**
   - A span replay of the same inode can run during this flush's rounds. A background REPORT (`meta_flush_main`, write.c 4388: `efs_client_report_dirty_ino(ino, 0)`) takes the inode's publication slot (3374) whenever it is free. `fsync()` takes it only for its own REPORT after the rounds (append.c 237). The append stripe the flush holds (append.c 217-218) is not taken by that REPORT, and the unit gate is raised only around `fsync()`'s own REPORT (4052).
   - On STALE, that REPORT replays: `report_replay_snapshot` → `stale_repull_replay` (2999) → `replay_fan_run` (2506) → `replay_span_without_body`. The replay takes a new sequence (11607) for an image that stores nothing new (11608), and its record sets `object_seq` above `seq0`.
   - A set chunk queued as failed then leaves the set at the stored test (9781) while its later bytes are still unsent. `fsync()` returns 0, as on devel. This is a limit of the fix.
2. **The replay uploads open no window** (11607 and 11730), so a chunk they store is not waited for between its record and its mark. This is unchanged and was already stated in section 18.
3. **`dcache_flush_complete`'s unlocked committed test** (9133) is now fixed. It was the same test, repeated under the lock.
   - Before the fix, a REPORT of a newer snapshot landing after that test ran the keep's failure branch: `put_win_failed`, the chunk marked unsent again, and the error returned (9172-9178). `flush_pipe_drain` then gave the error to its caller: `dcache_flush_ino_pass` → `dcache_flush_ino_devel` → `efs_dcache_flush_ino` → append.c 234, with no REPORT. That is EIO from `fsync()` for a chunk whose newer bytes are committed. On devel this happens in round 1, and 5b returns a round-1 error unchanged.
   - Now `dcache_flush_keep` repeats the test under the shard mutex (write.c 9069) and returns 1 when superseded, and `dcache_flush_complete` returns 0 (9139).
   - A new `callers exits` part checks this: the REPORT lands in `dcache_retire_gone`'s getattr, which is between the two tests. It is red before the fix (rc -14, `put_win_failed` called, the chunk marked unsent) and green now; its mutant is killed.

**The reviewer's other readings, recorded:**
- All seven exits call `put_win_failed` before the close, with the chunk unsent or the mutex held.
- No lock inversion: the shard mutex, then `put_win_mu`; `put_win_mu` is never held while taking a shard, io or dirty mutex.
- The record is unlinked on the single exit.
- Nothing between the record and the flag blocks on the network.
- The eleven changed harnesses changed only stubs and signatures.
- The test seam `put_win_test_nomem` (put_window.c 248) is compiled into release builds, where it is always 0; it is left as is.

## 21. Piece (c2): D53 — a failed piece of a `write()` is stored later (by reading)

Branch `claude/client-flush-p5d`, cut from `b9485d6d3`. Line numbers are at `b9485d6d3`. Nothing was run and no source was changed: the lead asked for a reading only until wave 277 lands.

**In POSIX terms.**
- `pwrite(fd, buf, n, off)` on a file without `O_APPEND`, for a piece smaller than a chunk (the head or tail of the request, or a short request).
- The direct copy into the cache (`efs_dcache_try_patch`) refuses that piece with something other than `-EAGAIN`, so it goes to the write-back pool.
  - A whole-chunk piece never takes this route. If its store fails, it is patched and counted as written, or the request fails with EIO/EAGAIN (`efs_fuse/write.c` 730–762 at `057029962`).
- The pool's job writes the piece's bytes into the cache, then uploads the chunk, and the upload fails.
- What the call returns:
  - **first piece:** `-1`, with `errno` from that upload's error (EIO, ENOSPC for QUOTA, EAGAIN for BUSY);
  - **later piece:** the byte count of the pieces before it (a short write).
- Either way the call reports the failed piece's bytes as not written.
- The failed job also fills the mount's one write-back error slot, but only when that slot is free (`efs_fuse/writeback.c` 388–403 at `057029962`). The file's next `fsync()`/`close()` takes that error once (670–673).
- What POSIX expects:
  - a `write()` that fails changes nothing;
  - a short write of `k` bytes changes only those `k` bytes (D53: a failed call has no effect, later either).
- What happens instead: the failed piece's bytes stay in the cache, marked dirty.
  - The file's next flush (`fsync()`, `close()`, the background flush) uploads them.
  - On disk, bytes the caller was told were not written replace the old contents of that range.
  - If the old contents differ, the file ends up differing from what any sequence of successful calls could produce.

**The route.**
- `efs_fuse_write_buf_store` (`efs_fuse/write.c` 701) walks the request in pieces of at most one chunk.
  - Only a piece smaller than a chunk whose direct patch is refused (not `-EAGAIN`) goes to `efs_wb_enqueue_owned` (794). A whole chunk whose store fails is patched and counted, or ends the request with EIO/EAGAIN (730–762).
  - A refusal ends the request: it returns the prefix count (813), or the error.
  - The comment at 809–811 holds only for a piece the cache refused at the first try, which accepted none of its bytes.
- `efs_wb_enqueue_owned` waits for its job (`writeback.c` 554) and returns the job's result (558), so the write-back job is synchronous for the `write()`.
- The pool worker runs `efs_client_write_no_replicate` (`writeback.c` 360), then `write_chunks_no_replicate`, which returns the first failed job's rc (`write.c` 12641).
- The job (`chunk_put_worker`, `write.c` 12468):
  1. patches the cache with the piece (12484); from here the bytes are in the cache and dirty;
  2. takes the chunk (`dcache_steal_dirty`, 12501) and uploads it (`dcache_put_now`, 12516);
  3. returns `dcache_flush_complete`'s rc (12522).
- On a failed upload `dcache_flush_complete` (9128) calls `dcache_flush_keep` (9056), which:
  - marks the chunk dirty again (9073) when it still has its body;
  - returns the upload's error, unless a newer REPORT covers it (K251) or the inode is gone (`dcache_retire_gone`).
- So the error reaches the `write()` while the bytes stay queued for the next flush.
- When the patch itself fails (12484–12495), the bytes were not accepted, and the error with `wb_error_record_lost` is right.
- Also not affected:
  - a job refused before it starts (a passed deadline or a cancelled call, `writeback.c` 336–337);
  - a take that finds the chunk owned by another flusher (`st <= 0`, 12507–12514), which returns OK.

**`O_APPEND` does not take this route.**
- Both write callbacks send an `O_APPEND` descriptor to `fuse_append_prepared` before any cache or write-back step: `efs_fuse/write.c` 410–411 (`write`) and 674–687 (`write_buf`).
- `fuse_append_prepared` (351–372) fails only before `efs_client_append_stage_commit` (365):
  - allocating the stage;
  - the publish burst;
  - the lock;
  - reserving the offset.
- None of those places bytes. The commit returns nothing, and after it the call returns the full count (368), so an upload failure there belongs to `fsync()`.
- So an `O_APPEND` `write()` has no form of this breach.
- The ordinary `write` callback (`efs_fuse_write_store`, 426) has the same route with one piece: it returns the job's error at 442–449. `main.c` 1138–1141 selects it only for the mounted U1 fault test.

**Which direction the code allows cheaply.** Not decided here. Two candidates, and only a reading of what each costs:
1. **Count the accepted piece and leave its upload failure to `fsync()`.**
   - Once step 1 has patched the cache, the job returns OK whenever `dcache_flush_complete` kept the bytes, so the `write()` counts the piece.
   - That is what the direct cache patch in the same function already does (the `patch_rc == 0` arms): the bytes are accepted and their upload is the flush's business.
   - Size: the job's return after a successful patch.
   - Needs a check that every failure path of `dcache_flush_complete` either keeps the bytes dirty or records the loss for `fsync()`:
     - `dcache_flush_keep` re-dirties only an entry that still has its body (`e->data`, 9073);
     - an entry without one would lose the bytes with no error for `fsync()`.
     - Whether the take can leave the entry without a body is not traced (compare section 19's body-less arm).
2. **The cache gives the piece back.**
   - Undo step 1's patch after a failed upload.
   - The cache keeps no copy of the bytes the patch replaced, and other `write()`s may have patched the same chunk since. So this needs a pre-image per job and a merge against later patches.
   - Not cheap. Not looked at further.

**The case** (piece 2, after wave 277): `tests/test_d53_failed_piece.py`.
- It compiles the real `chunk_put_worker`, `dcache_flush_complete` and `dcache_flush_keep` over a one-entry cache, with these stubs:
  - the patch writes the piece and marks it dirty;
  - the take copies the body and marks it clean;
  - the upload fails with EIO;
  - there is no newer REPORT, and the inode exists.
- The `write()`'s answer is read from the job's rc (efs_fuse/write.c 794, 813). That mapping is by reading, not compiled: the FUSE callback needs libfuse.
- **Devel `057029962`:** `job_rc=-1`, the entry dirty and holding the piece's bytes: FAIL in plain, tsan and asan.
- **Direction 1 as a sketch** (the job returns 0 after the patch; not committed) passes.
- Not in `make test`: it is red by design until a direction is chosen (`NOT_WIRED` in `tests/test_make_test_recipe.py`).
- It is row K252 (OPEN, blocks alpha; the lead's ruling, which the user can overrule). The lead ran the case against devel `057029962`'s sources: rc 1.
  - It stays `NOT_WIRED` on `claude/client-flush-p5d`.
  - No fix from this branch: `chunk_put_worker` is the K236 work's.

## 22. Next piece 1: the mark wait in a stalled wait scope (the reviewer's follow-up to 5b)

Branch `claude/client-flush-p5d`, devel `057029962` merged. Line numbers are at that tree. Test only: no source change before the lead's go.

**In POSIX terms.**
- `fsync(fd)` from a caller whose wait scope has already stalled longer than its allowance B, with no RPC deadline on the thread.
- Before the call, another flusher's PUT stored chunk X: its record is written and its mark is not yet set, and no RPC lies between the two.
- Devel returns `-1`/EIO (BUSY inside) although every byte written before the call is stored, and the REPORT would carry it.
- POSIX expects `fsync()` to return 0 once the data written before it is durable.
- On disk nothing is lost: X's bytes are stored. The caller is told otherwise, and an application that retries or aborts on EIO does so needlessly.

**Why.**
- `efs_dcache_flush_ino` (write.c 9785) waits for the storing PUT's mark with `put_win_wait_marked` (put_window.c 206).
- In a scope that is not `follow_only`, `efs_wait_begin` starts the wait's B at the scope's stall (progress.c 510, `w->from_ms = stalled`), so the first look finds B spent and `efs_wait_cond` returns BUSY without sleeping.
- The REPORT that would follow does not refuse there:
  - `report_dirty_ino_run` refuses only past the deadline (3346);
  - its slot wait (`pub_get_locked`, 1342) waits only behind another REPORT;
  - a reply that has arrived is judged by the deadline alone (progress.h 238–239).
- So with a free slot devel would return 0, and the mark wait's BUSY is the only reason for the error.

**The case.** `tests/test_flush_foreign_put_fail.py I`: case H, in a wait scope stalled 250 ms (> B = 200) as in case s, with no deadline.
- Required: 0 within 1 s with 4/4 carried.
- Devel `057029962`: `rc=-13`, `report_carries=4/4`, FAIL in plain, tsan and asan, 3 of 3 each.
- Until the fix it ran by name, kept out of the default set (`OPEN = 'I'`). With the fix (section 23) it is in the default set.

**Design line (the reviewer's proposal). Superseded by section 23:** the line taken is the narrow form, only behind a window without a record. The unconditional form below was not taken.
- The mark wait starts its B at its own begin, not at the scope's stall: one line after `efs_wait_begin` in `put_win_wait_marked`, `wait.from_ms = wait.since_ms`.
- The wait has no RPC in it (put_window.h), so a stall of the operation before it says nothing about it.
- It stays bounded:
  - B without progress from its own begin;
  - the thread deadline;
  - cancellation (`look` returns 1 for a cancelled operation).
- A sketch with that one line passes I, and the default set, in plain, tsan and asan on the Mac. It is not committed.
- With the fix, I joins the default set.
- Not chosen: running the mark wait outside the scope (`follow_only`). It would also drop the scope's absolute end and its record's events.

## 23. Piece 1, the lead's question: can a real window be in case I's state? (by reading)

At `2449aa12e`, devel `057029962`. Nothing was run on a host.

**The rule.**
- The mark wait ends B after the later of its own start (`from_ms`, the scope's stall in a stalled scope) and the last event of its source (progress.c 584).
- `put_win_wait_marked` merges into that source the record the storing window watches (put_window.c 223–224).
- A window gets that record at its opening, from the opener's scope (put_window.c 43–44: `efs_wait_record()`, NULL without a scope).
- An upload stamps its scope's record at every fragment acknowledgement: `put_recv_reply`, write.c 4772, `efs_wait_event()`, which stamps `t_scope->rec` (progress.c 426–430).
- The last acknowledgement comes inside `efs_client_put_fragments_parallel` (6853). After it there is local work only:
  - the record of the stored chunk (`object_seq`, 7000), with no RPC between;
  - the mark (`put_win_marked`, 7052).
- So a window that carries a record has an event moments before its record, and a mark wait on it does not end at its first look, even in a stalled scope. It ends only if the storing thread stays more than B between its last acknowledgement and its mark: local work, under the rule.

**1. The openers and their records.** Windows are opened in two places: the take (`dcache_steal_dirty_budgeted`, 8919) and the slot flush (`dcache_flush_slot_inner_budgeted`, 9317).

| route | where the window is opened | scope, so record | event on it |
|---|---|---|---|
| `fsync()` | the take in `dcache_flush_ino_pass` (9638) and `dcache_flush_ci` (9734); pipeline jobs join the submitter (`jobs[i].rec`, 12422; the pool's join, 12311) | `efs_fuse_fsync_ino` (`efs_fuse/write.c` 951) | the acks, on the fsync's record |
| `close()` | the same take | `efs_append_flush_report` (`efs_fuse/append.c` 318) | the same |
| write-back of a `write()` | the take in `chunk_put_worker` (12501 → `dcache_steal_dirty` → 8919) on a write-back worker | the worker joins the write's record (`writeback.c` 320), taken at the enqueue (`efs_wait_record()`, `writeback.c` 543). Both enqueues (`efs_fuse/write.c` 442, 794) run inside the write callbacks' scopes (621, 878), so the record is the write's. The job runs on a put pool thread that joins `job->rec` (12311), or inline in the submitter (12408). Checked again in piece (d): a record. Without a scope only through `efs_client_write` (12547 → `client_write_run`), whose callers are `efs_bench.c` 514 and 731, not a mount route | the acks, on the write's record |
| inline reclaim from a `write()` | the slot flush via `efs_dcache_maybe_reclaim` (12246), called from the write callbacks (`efs_fuse/write.c` 434, 816) | the write's. Checked in piece (d): 434 and 816 are in `efs_fuse_write_store` / `efs_fuse_write_buf_store`, reached only from `efs_fuse_write_admitted_run_inner` (387) / `efs_fuse_write_buf_admitted_run_inner` (649), which run from `efs_fuse_write_run` (627) / `efs_fuse_write_buf_run` (884) inside the scopes entered at 621 / 878 | the acks |
| unmount drain | `efs_dcache_drain_pending` | `main.c` 100 | the acks |
| **the reclaim thread** | the take in `dcache_reclaim_main` (12109), pipe at 12136 | **none**: no scope anywhere in 11973–12210; its pipe jobs get `rec` = NULL (12422), and the pool installs nothing | **none** |
| **the meta flush thread** | a held-unit flush of an async REPORT, `efs_dcache_flush_ino(only_ino)` at 4104 via `meta_flush_main` (4388), when the REPORT returns AGAIN; also `fuse_pressure_flush`'s callers if unscoped (append.c 355 enters one) | **none** (no scope in `meta_flush_main` outside its shutdown arm, 4467) | **none** |
| **the meta flush thread, whole mount** (added in piece (d), the wave 279 review) | the same held-unit flush for a whole-mount REPORT (`only_ino` 0): `efs_dcache_flush_all` (4104 → 9917) → `dcache_flush_all_slots` → `dcache_flush_slot` (9550) → the slot flush's open (9317) | **none**, as the row above | **none** |
| `efs_client_shutdown` | `efs_dcache_flush_all` (node_cache.c 1339), after the drain's scope has left (`main.c` 163) | none | none; nothing waits on a mark then |

**2. The last event.**
- It is the acknowledgement of the last fragment (4772), stamped before the record (7000) and the mark (7052).
- `efs_client_put_done`, the ticket release (7028), `efs_client_mark_chunk_dirty` and `report_landed_note` follow the record, before the mark; none stamps an event or sends an RPC.
- Without a scope, `efs_wait_event()` stamps nothing (progress.c 428).

**3. Case I's stub window.**
- It is opened by the harness's background thread (`background`, test line 588; `bg_do(B_STEAL)`), which enters no scope. So it carries no record.
- The stub landing (`record_landing`) stamps no event.
- So case I models the reclaim thread, or the meta flush thread, as the storing flusher.
- **Check (Mac, scratch copy, not committed):** with the background thread in a scope and `efs_wait_event()` just before the record (as 4772 → 7000), devel `057029962` passes I in 3 of 3. With the stub as committed it is red.

**Outcome: b.** Only the unscoped openers leave the mark wait without a fresh event: the reclaim thread, and by reading the meta flush thread's held-unit flush.

The defect for that route, in POSIX terms:
- `fsync(fd)` from a caller whose scope has stalled longer than B, with no deadline. Chunk X of the file failed in the call's flush and was taken by the reclaim thread.
- The reclaim thread's PUT has stored X and recorded it, and is between its record (7000) and its mark (7052).
- `fsync()` returns -1/EIO. POSIX expects 0: every byte written before the call is stored, and the REPORT would carry it.
- The window is microseconds long unless the reclaim thread is descheduled or waits on a lock there. Rare, not observed on a mount.

**Weighed.**
- **My line** (`wait.from_ms = wait.since_ms` in `put_win_wait_marked`):
  - covers every opener, the unscoped ones included;
  - is one line in one function;
  - adds an exception to "waits in series": a mark wait in a stalled scope may take up to one more B, of local work only;
  - needs the header sentence and the checks the lead listed under c.
  - A narrower form changes `from_ms` only when the storing window carries no record (`!w->watch.rec`). It acts exactly where the defect is, and leaves the scoped routes under the plain rule.
- **Giving those windows an event:** a scope on the reclaim thread and the meta flush thread.
  - `follow_only` keeps their RPCs' bounds (progress.c 423), and `efs_wait_begin` skips its stall (507).
  - But `look()` (552; only `!t_scope` returns the plain deadline, 556) treats a `follow_only` scope as a scope, so every wait of those two threads would end B after its last event. Today they run to their deadline, or with none.
  - That changes two background threads' waits, K171's ground, and needs its own reading and cases. It keeps "waits in series" without an exception.
- **Recommendation:** my line in its narrow form, `if (!w->watch.rec) wait.from_ms = wait.since_ms`.
  - Set once, at the first look that finds the window.
  - With the header sentence: a mark wait for a window that carries no record starts its B at its own begin. Up to one more B, local work only.
  - Case I into the default set, plus the lead's three further checks (the hooked-clock case, the next-wait case, the mutant).
  - A companion case (I with a scoped storing flusher and its event) is green on devel and stays so.
  - Waiting for the go.

**The fix (the lead's go, on `claude/client-flush-p5d`).**
- **In POSIX terms:**
  - `fsync(fd)`, or the flush of `close()`, from a caller whose wait scope has stalled longer than B, with no RPC deadline.
  - Chunk X of the file failed in the call's flush and was stored by an uploader without a scope (the reclaim thread, or the background REPORT's held-unit flush), which is between its record and its mark.
  - Before: -1/EIO although every byte written before the call is stored.
  - After: 0, once the mark comes.
- **The allowance:** that call can now wait up to one more B in each such mark wait, from the wait's own begin, for local work only. Between its record and its mark the uploader sends nothing.
  - Correction (wave 279 review, piece (d)): the allowance is one B per mark wait, not per call. The flush makes one mark wait per stored chunk (`put_win_wait_marked`, write.c 9785) and fails at the first that runs out. So a call whose k failed chunks were all stored by uploaders without a scope can block up to k × B in the worst case. The `progress.h` sentence says so since `a1ea96ee2`.
  - If the mark does not come within B, the call fails BUSY/EIO as before.
  - The thread deadline and a cancel still end it.
- **Source:**
  - `put_win_wait_marked`, one line: a window without a record (`!w->watch.rec`) sets `wait.from_ms = wait.since_ms`. A window with a record keeps the series rule.
  - The sentence under "Waits in series" in `src/client/progress.h` names the exception and the allowance.
- **Cases:**
  - `test_flush_foreign_put_fail.py`:
    - I: red on devel, 0 now.
    - J, the companion: a scoped storing flusher with an event before its record; 0 on devel and now.
  - `test_put_window_deadline.py`, hooked clock (all three red on devel `put_window.c`, which aborts):
    - `a_mark_wait_behind_no_record_gets_its_own_b`: the mark never comes; still waiting at B-1 after its begin, BUSY at B, no hang;
    - `a_mark_wait_behind_an_old_record_ends_at_its_first_look`: a window with a record, its last event 2 B old, in a stalled scope; BUSY without a sleep;
    - `the_next_wait_still_starts_at_the_stall`: after a mark wait that got its mark, the scope's next window wait ends at its first look. It began at the stall, after `efs_wait_end` stamped the scope with the mark wait's source.
    - `a_foreign_close_does_not_move_its_b` (added in piece (d), the wave 279 review): another chunk's window closes B/2 after the mark wait began; the wait looks and sleeps again. It is still waiting at B-1 and BUSY at B, not B after the wake.
- **Mutants**, in `flush_rounds_mutants.py`, each killed by its named case:
  - the line removed (I);
  - the line without its condition (`a_mark_wait_behind_an_old_record_ends_at_its_first_look`);
  - every wait exempt in `efs_wait_begin` (`test_k171_progress.py stalled_series`);
  - added in piece (d): the B re-anchored at every look (`wait.from_ms = efs_wait_now_ms()`), killed by `a_foreign_close_does_not_move_its_b`.
    - It also fails `a_mark_wait_behind_no_record_gets_its_own_b`, whose clock step wakes the waiter too.
    - Before piece (d) that case hung there until the test's 5 s timeout, which the review counted as a survivor. Both cases now end on an assertion at B (`ends_now`).
- **Budget:** I and J cost about 0.5 s on nuc, so the default set without them stays under its row and they run as their own command, `python3 tests/test_flush_foreign_put_fail.py I J` (make test, both sanitizer lists).
  - Provisional row 1.33 s: nuc, gcc 14, eight copies at once, three rounds; slowest copy 1.061 s, × 1.25.
  - The lead set the row in wave 279 from node9900 (gcc 11): 0.98 s, slowest of 24 copies 0.781 s. nuc is the slower host, so an OVERBUDGET there under eight copies is not a regression.
  - On nuc the default set without I and J: slowest 1.875 s with eight at once, 1.643 s alone. Its row is 2.03 s from node9900.
  - Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r48-p5d`.
- **Checks (PASS):**
  - Mac:
    - the mutant driver, three rounds: 34 of 34 killed in every round, with the three above;
    - all 58 `tests/*.py` that slice `put_window.c` or `progress.c`;
    - the I/J command and `test_put_window_deadline.py` in plain, tsan and asan;
    - `test_env_inventory.py`, `test_make_test_recipe.py`, `test_sanitizer_run.py` (asan 130, tsan 115);
    - `check_doc_links.py`, `check-architecture.py`.
  - nuc (gcc 14, run r48), `tests/sanitizer_check.sh` by name: `put_window_callers_exits`, `flush_foreign_put_fail`, `flush_foreign_put_fail_stall` and `k171_progress`.
    - tsan: 4 run, 0 failed.
    - asan: 4 run, 0 failed.
    - SHA256SUMS sha256 `c3e07d87877973ad4a8676ab88de75ee8a03b64d3b45149455667471bcfea988`.
- Lands as wave 279.

## 24. Piece (d): K250's tests-only follow-up, and the wave 279 review's conditions a, b, c

Branch `claude/client-flush-p6`, cut from devel `f24681371`. Tests and this page only; no change under `src/`. Line numbers are at `f24681371`.

**K250 (owed: "a case with a third unsent chunk behind the moved one"; "the test calls the flush with other arguments than its two callers").** `tests/test_slot_flush_node_move.py`:
- Every case now calls `dcache_flush_slot_inner_budgeted(0, 0, 0)`, as its two callers do: `dcache_flush_slot` for all slots (9550) and the inline help of a `write()` (12246). That means no file and every entry; the clean head A is skipped. All 14 earlier cases give the same results as with `(0, 1, 1)`.
- New case `moved_third`: a third dirty chunk M (another file) behind N, and N's PUT fails after the move.
  - N is marked unsent again with its body.
  - The walk goes on after it (`e = held; … e = e->next`, the arm after the re-mark), so M is sent: clean, its image installed, its bytes uncounted.
  - The rc is N's error.
  - In POSIX terms: the failure of one chunk's background PUT leaves that chunk for the next `fsync()`/`close()` of its file, and does not stop the same flush from storing the other files' chunks behind it.
- New mutant "moved: the walk stops after the re-mark" (`break` instead of `e = e->next`): killed by `moved_third` only. Mutants are 6 of 6 killed.
- On devel `3bebe3641` (before the K250 fix) the test no longer builds: `put_win_open` now takes three arguments. The mutant "the old pointer trusted (devel)" models that source and also fails `moved_third`.
- Not covered by this piece, still owed in K250: the mounted case, the candidate run, the rate and the trigger.

**(a) The allowance is per mark wait.** Section 23's allowance now says one B per mark wait and up to k × B for a call whose k failed chunks were all stored by uploaders without a scope. The flush makes one mark wait per stored chunk (write.c 9785) and fails at the first that runs out. Same wording as `progress.h` since `a1ea96ee2`.

**(b) The openers table (section 23, part 1), checked by reading:**
- **The whole-mount REPORT's slot flush in the meta flush thread: no record**, added to the table.
  - The route: `report_dirty_ino_complete` with `only_ino` 0 → `efs_dcache_flush_all` (4104 → 9917) → `dcache_flush_all_slots` → `dcache_flush_slot` (9550) → the open at 9317.
  - `meta_flush_main` enters no scope there. The same path runs at shutdown (node_cache.c 1339), already in the table.
- **`chunk_put_worker`'s take for a write-back job** (12501 → `dcache_steal_dirty` → 8919): **a record** on a mount.
  - The write-back job carries `efs_wait_record()` from its enqueue (`writeback.c` 543), and the worker joins it (320).
  - Both enqueues (`efs_fuse/write.c` 442, 794) are inside the write callbacks' scopes (621, 878).
  - The put pool joins `job->rec` (12311), or the job runs inline in the submitter (12408).
  - Without a record only through `efs_client_write` (12547), whose callers are `efs_bench.c` 514 and 731: not a mount route.
- **The inline help in `write()`** (`efs_dcache_maybe_reclaim` → `dcache_flush_slot`, 12246 → 9317): inside the FUSE write scope, so **a record**.
  - Its two calls (`efs_fuse/write.c` 434, 816) are reached only from the admitted-run paths (387, 649), which `efs_fuse_write_run` (627) and `efs_fuse_write_buf_run` (884) call after entering the scope at 621 / 878.
- So the unscoped openers are:
  - the reclaim thread;
  - the meta flush thread (one inode or the whole mount);
  - shutdown;
  - outside a mount, `efs_client_write` (the benchmark tool).

  All of these are covered by the K249 line, which looks only at whether the window carries a record.

**(c) The surviving mutant.** `wait.from_ms = efs_wait_now_ms()` re-anchors B at every look.
- Before this piece no case failed it cleanly. `a_mark_wait_behind_no_record_gets_its_own_b` hung until the harness's 5 s timeout, because each hooked clock step also wakes the waiter.
- New case `a_foreign_close_does_not_move_its_b` in `tests/test_put_window_deadline.py`:
  - a window of another chunk, opened without a scope, closes B/2 after the mark wait began, and the wait looks and sleeps again;
  - it is still waiting at B-1, and BUSY at B.
- Both cases now end through `ends_now`, an assertion at B instead of an unbounded spin.
- The mutant is in `flush_rounds_mutants.py` ("deadline: the B re-anchored at every look"). It is killed by the new case alone (checked with the older case left out) and by the full test.

**Checks (PASS):**
- Mac:
  - the mutant driver, three rounds: 35 of 35 killed in every round;
  - `test_slot_flush_node_move.py --mutants`: 15 cases, 6 of 6 mutants;
  - `test_put_window_deadline.py` and `test_slot_flush_node_move.py` in plain, tsan and asan;
  - `test_make_test_recipe.py`, `test_env_inventory.py`, `test_sanitizer_run.py`, `check_doc_links.py`, `check-architecture.py`.
- nuc r49 (gcc 14.4.1, Python 3.12; uptime 5 h 41 min, load 0.0–0.5; the raft pump session's tree untouched): eight copies at once, three rounds, devel `f24681371` against this piece. All 24 pass on each side.

  | test | devel | this piece |
  |---|---|---|
  | `test_slot_flush_node_move.py`, slowest copy | 0.486 s | 0.506 s |
  | `test_put_window_deadline.py`, alone | 0.183 s | 0.191 s |

  - Devel is already over the 0.33 s row on nuc (the row is from node9900, slowest copy 0.261 s), so nuc is the slower host. The new case adds about 4%, about 0.272 s scaled to the row's host. The row stays.
  - The nuc copy of the slot-flush test differs from the committed one only in its docstring.
  - Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r49-p6`, SHA256SUMS sha256 `ca5e603685df90e622cec8f019f7575f8ad2931a3a0326f117021e5d6aabcc98`.
- Reproduce: `python3 tests/test_slot_flush_node_move.py --mutants`; `python3 tests/test_put_window_deadline.py`; `python3 scripts/evidence/clientflush/flush_rounds_mutants.py 3`.

**Budget, the lead's ruling after the hand-over.**
- On node9900 (gcc 11, eight copies at once, three rounds) the slot-flush test with `moved_third` was 0.269–0.282 s. That is above the 0.33 s row with the × 1.25 margin.
- So `moved_third` runs under its own command, `python3 tests/test_slot_flush_node_move.py moved_third`: in `make test`, in both lists of `tests/sanitizer_check.sh` (`slot_flush_node_move_third`) and in `tests/sanitizer_run.py` (asan 131, tsan 116).
  - Provisional row 0.60 s: nuc r50, slowest of 24 copies 0.477 s, × 1.25. The lead sets the final row on node9900.
  - `--mutants` still runs every case, and the walk-stop mutant is killed by `moved_third`.
- **Measured on nuc (r50; gcc 14.4.1, Python 3.12, uptime 5 h 57 min, load below 1.7), eight copies at once, interleaved by round:**

  | command | rounds | slowest | median | mean |
  |---|---|---|---|---|
  | devel default | 3 | 0.491 s | 0.476 s | |
  | this piece's default (no `moved_third`) | 3 | 0.510 s | 0.480 s | |
  | `moved_third` alone | 3 | 0.477 s | 0.466 s | |
  | devel default | 6 | 0.504 s | 0.481 s | 0.485 s |
  | this piece's default | 6 | 0.506 s | 0.484 s | 0.483 s |
  | this piece's default, the call put back to `(0, 1, 1)` | 6 | 0.503 s | 0.487 s | 0.488 s |

  - On nuc neither the callers' arguments nor `moved_third` changes the cost measurably; nearly all of a command's time is its compile.
  - The separate command adds one more compile, about 0.48 s, to the gate.
  - r49 had measured the default set with `moved_third` at 0.506 s against devel's 0.486 s.
  - Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r50-p6`, SHA256SUMS sha256 `9f98e60b3e96fd728d49a4ebe6fba0ff3a2bb5b4fb663fa37fae5384e42eee95`.

## Limits and what is owed
- Step 1 is shown on the real flush code with stubbed landings, takes and uploads, not on a mounted client. The mounted case is piece 5 (section 14b). Piece 5b compiles the real capture and every failure exit (section 18).
- Before piece 5b, of the failure exits only `dcache_flush_keep` ran as real code in the K249 harness; `test_put_window_callers.py exits` now runs all seven.
- The scoped bound is pinned with B built as 200 ms (o, s), not the product's 30 s.
- The harness and sketch were compiled with Python 3.12 (nuc) and the Mac's Python; no Python 3.9 was at hand, so the gate hosts' 3.9 is not checked.
- p, q and u are series cases (p: BUSY on devel in 3/200): intermittent on devel, so none is a red-before. q's BUSY is K171 in shape 3 on both trees (candidate C, section 10).
- D3 (a failed replay) is not covered and not traced to the caller.
- The node-move arm (section 15) is a defect step 1 neither fixes nor hides; row [K250](../k/K250.md).
- r32 is one run of shape 1; the overtaken share is inferred. r29 (section 12) ran at load 5.8–12.2.
