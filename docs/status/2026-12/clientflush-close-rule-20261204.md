# The flush of fsync() and close(): K249 first, with today's window wait kept (Dec 4, revised design note for K249 and K171)

**Purpose.** Design note for [K249](../k/K249.md) and [K171](../k/K171.md), revised after the coordinator's NO GO on the first note (`524ce4999`). The coordinator then ruled the scope: step 1 alone, for K249, and K171's rule as an open design, under eight conditions. Sections 2–10 answer them in order.
- K249: `fsync()` or `close()` returns 0 while a chunk written before the call is not stored, after another flusher's upload of it failed.
- K171: `close()` beside a writer that never stops returns `EIO`.

No fix is built; a fix waits for the coordinator's go. No change under `src/`.

**Verdict.**
- **K249 first: YES, for K249 as registered** (another flusher's failed upload). Not covered: a failed replay or a refused publication (section 5, D3).
- **Step 1.** The rounds:
  - devel's sequence (pass 1, `put_win_wait`, pass 2 when the wait saw a window) becomes one round;
  - another round runs only when an upload of this inode failed during the round and left its chunk to send again.

  The count is per inode, held while a flush pins it, in `put_window.c`. With no failure the call is one round: devel's sequence.

  The rounds are bounded by the call's own bound:
  - without a wait scope, every round within the first wait's 8 s;
  - in a scope, `efs_wait_over` of one wait begun at the flush's start: B after the later of that start and the operation's last real event.
- **K171's rule: open** (section 10). The two options are written out, with no choice made.
- **Measured** (harness over the real flush code, Mac clang and nuc gcc, plain, tsan and asan, `tsan_warnings=0`; one mounted trace):
  - devel: false 0s in a, b, c, g, j, n and o (n and o: rounds with no progress, the bound cases);
  - step 1: all 14 cases pass (n and o end BUSY within their bounds); mutants killed 8/8;
  - the first rule: false 0 in h (D2), false error in i (D4);
  - r32, mounted shape 1: 5 of 5 `close()` calls return `EIO`; during each, 48–64 of 64 chunks get a recorded landing, and no `keep-putfail` line (the only failure exit that prints one: writeback's and the take's print none).
- **What runs as real code in the harness:**
  - step 1's edits to `efs_dcache_flush_ino`, `put_window.c` (count and pin) and the keep exit (`dcache_flush_keep`);
  - writeback's exit (case j) is a stub, its count placement set by hand, and a mutant shows that placement matters;
  - the take exits and writeback's early exits have no case (section 3 gives the line that orders each).
- **Read** (devel `3121d413d`; `src/client/write.c` unless named):
  - the failure sites and their order of close and re-mark (section 3);
  - D1–D5 (sections 5, 6);
  - what `put_win_wait` protects (section 7);
  - the reading items (section 8);
  - k236 overlap (section 9);
  - K171's options (section 10).
- **Open, by reading:**
  - one order in which step 1's bound turns a true 0 into BUSY: a window with no watch stores the chunk unseen (section 2);
  - four failure arms that free the failed bytes without a re-mark. They lose bytes with or without `fsync()`, so they are not K249's order, and step 1 does not change them (section 3).
- **Inferred, not measured:**
  - that shapes 1 and 2 return what they return today under step 1 (by reading: no failure, same sequence; with a failure, section 2);
  - that the 94–99 % of uploads in r32 with no record line were overtaken (D1);
  - the kernel claim for shape 2 (write counts only; the kernel source was not read).

**Source.**
- Branch `claude/client-flush-p4`. Its `src/` and `include/` equal devel.
- Commits:
  - `a62088e4c`: the harness with devel-faithful stubs (cases h–m), the driver's `--trace`;
  - `44884f0c8`, `ea62c7242`: step 1 per inode and bounded, cases n and o, mutants;
  - `10dedf538`, `23c1112a8` and this commit: the page;
  - earlier: `61ed83d07`, `f73c29c8b`, `ae30d3e26`, `fd81d67a7`, `14bd4b6e2`, `47bdcfb81`.
- Reproduce, from the repository root:
  - `python3 tests/test_flush_foreign_put_fail.py` (devel: AssertionError naming a b c g j n o);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py` (step 1: `sketch: harness rc=0`);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants` (`mutants killed 8/8`);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py --rule first` (AssertionError naming h i);
  - each one again with `EFS_TEST_TSAN=1` and with `EFS_TEST_SANITIZE=1`.
- nuc run r35 (section 2, end) archives this round's output.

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
- **The publication clear:** dirty cleared with no upload (7668–7679), case i.
- **Writeback's failure exit:** window closed (9398) before the re-dirty (9430–9470), shard mutex held throughout, case j.
- **"Carried":** the chunk is marked and its recorded image holds the entry's bytes, or a commit holds them, read at the call's return.

| case | order | devel | first rule | step 1 |
|---|---|---|---|---|
| a | foreign upload of X fails after pass 1, before the wait looks | false 0 | pass | pass |
| b | it fails during pass 1 | false 0 | pass | pass |
| c | it fails during the wait; X taken again before pass 2 | false 0 | pass | pass |
| d | control: the foreign upload lands | pass | pass | pass |
| e | churn: every foreign upload overtaken by the next, 300 ms deadline | BUSY, honest | BUSY | BUSY, same as devel |
| f | control: a close since the look | pass | pass | pass |
| g | it fails between the wait's return and pass 2 | false 0 | pass | pass |
| h | X recorded (6982) but not yet marked (7016), up to 50 ms (D2) | pass | **false 0** | pass |
| i | a publication clears X's dirty flag at the first take (D4) | pass | **false error** | pass |
| j | writeback closes the window (9398), the wait looks, then the re-dirty (9430) | false 0 | pass | pass |
| k | X overtaken (no record); a newer image lands 20 ms later (D1) | pass | pass | pass |
| m | shape 3: a streaming writer with 1 ms gaps, deadline 3 s | pass | pass | pass |
| n | rounds with no progress: the foreign flusher takes X just before each take of the flush and fails it just before each wait looks, for 1.5 s; deadline 300 ms, no scope; must return within 1 s | false 0 | BUSY | BUSY in time |
| o | as n, in a wait scope, B built as 200 ms, no deadline; must return within 0.7 s | false 0 | BUSY | BUSY in time |

**Criteria.**
- In d, f, h, i, k and m nothing is lost, so the call must return 0 with 4 of 4 chunks carried.
- In the others it must return an error or carry 4 of 4.
- Case e's BUSY is honest in the model: X's entry bytes have no recorded landing when the call ends. It is not K171 evidence (the coordinator's point); K171's evidence is the mounted r32 (section 11).

## 2. Step 1, and condition 1: no other result changes, bounded by the call's bound

**The change** (the sketch's `STEP1_PW` and `STEP1_EDITS`; `put_win_wait_range` is unchanged):
1. **`put_window.c`: a per-inode failure count, pinned by a flush.** All under `put_win_mu`.
   - `put_win_flush_begin(ino)` creates or finds the inode's node, adds a pin, and notes the count for this thread's flush.
   - `put_win_flush_failed_since(ino)` says whether the count moved since the round began, and starts the next round.
   - `put_win_flush_end(ino)` drops the pin and frees the node at zero.
   - `put_win_failed(ino)` adds 1 when a node exists. With no flush of the inode pinned there is nobody to tell; a later flush's pass lists the chunk, which is already dirty.

   Failure exits already take `put_win_mu` under the shard mutex (`put_win_close` at 9398), so no lock order is new.
2. **`efs_dcache_flush_ino`:**
   - devel's body becomes `dcache_flush_ino_seq(ino, max_ms)`; the only change is `put_win_wait(ino, 8000u)` → `put_win_wait(ino, max_ms)`;
   - the new body pins, begins one `struct efs_wait loop`, sets `end = now + 8000`, and runs rounds of `dcache_flush_ino_seq(ino, end - now)`;
   - after a round it stops if the round failed, or if `put_win_flush_failed_since` is 0;
   - otherwise, before the next round, it returns `EFS_ERR_BUSY` if `efs_wait_over(&loop)`, or, with no scope, if `end` has passed;
   - then it unpins.
   - If the pin cannot allocate its node (NOMEM), the call runs devel's one round, with no count.
3. **Each failure exit** raises the count (section 3).
4. **Log keys:**
   - `dcache-put-redirty ino= ci= rc=` at the failure exits, rate-limited (today such a failure prints nothing at the default level);
   - `dcache-flush-fail ino= stage=put-retry rc=` when the bound ends the rounds.

**Why it closes K249's orders.** A foreign failure re-dirties X and closes its window. The count rises before the event that ends the flush's wait (section 3), while the flush holds its pin. Then one of two things holds:
- the rise falls inside a round: the round's final read sees it, and another round runs. That round lists X dirty, or waits for X's new window;
- the rise falls before the round began: the round's listing comes after the re-dirty, because both are under the shard mutex the listing takes (section 3), so it sees X dirty.

This argument is by reading. Cases a, b, c, g, j, n and o pin the orders.

**Condition 1: what an application sees.**
- **No failed upload of the inode during the call.** The count does not move, so the call is one round: devel's `efs_dcache_flush_ino` text, called with 8000. Added are two `put_win_mu` sections (pin and unpin) and `efs_wait_begin`/`efs_wait_end` of `loop`. That wait sleeps on nothing, stamps nothing and changes no record. So no result changes, and no timing changes except those few instructions. This holds for:
  - shape 3 (case m: 0);
  - shape 1 (`close()` ends BUSY in the wait);
  - shape 2 (`fsync()` returns 0);
  - the controls d and f.
- **A failed upload of the inode during the call:**
  - If the round returned an error, the call returns it as today, at the same time. In shape 1 the wait's BUSY comes first, so `close()` beside the rewriter returns `EIO` as today whether or not an upload failed.
  - If the round returned 0, another round runs. It either stores the chunk (0, now true), returns that round's error, or ends `EFS_ERR_BUSY` at the bound. Only a call that would have returned 0 after a failed upload changes: it takes longer, or ends with an error.
  - **One case where an error replaces a true 0** (by reading, no case). The bound ends the rounds before a further round when `efs_wait_over(&loop)` holds: B after the later of the flush's start and the operation's last event. Every round's wait passes the events of the windows it watches up to the operation's record (progress.c `look`: `stamp(self, v.event)`), and the flush's own uploads stamp it too. So `over` holds only when nothing the call waited on moved for B. A true 0 that the bound would turn into BUSY needs all three of these:
    - the failed chunk to be stored by a window that has no watch (D5: opened on a thread with no wait scope);
    - its landing seen by no wait of the call;
    - B with no event.

    Today the same call's wait on such a window already ends BUSY at B (D5), so this needs the window to open after the last wait. Not excluded.
- **The bound, with no new timeout:**
  - **In a scope** (close, fsync and every FUSE caller): `efs_wait_over(&loop)`, B after the later of the flush's start and the operation's last real event. A failure stamps nothing (progress.h: a refusal is no progress). Each round's own wait is today's (D64).
  - **Without a scope:** `efs_wait_over` uses the thread deadline (none for `efs_dcache_flush_all` and background REPORT runs), so `end` (the first wait's 8 s) also ends the rounds; each round's wait gets what is left of it.
  - **Rounds with no wait at all** (case n's order: the foreign flusher takes X just before the flush does and fails just before the wait looks) spin until the bound. Mac plain: about 350,000 rounds in 300 ms. A real foreign cycle includes a PUT attempt, so far fewer. The CPU cost is bounded in time, not in count.
  - **Pinned by cases:**
    - case n (no scope, thread deadline 300 ms: BUSY by then);
    - case o (in a scope, B built as 200 ms: BUSY by then, no deadline);
    - mutants "no check before a further round" and "a fresh bound each round" (o).

    The K106 setup (a halted member, a foreign upload that fails after B) is not a case; see the K106 row in section 8.
- **The stall of the first design is gone:** a series wait that outlived the flush changed the start of the REPORT's and the commit's waits. The loop's `efs_wait` is local, changes no record, and ends with the call.

**Mutants** (`--mutants`, 8/8 killed, Mac and nuc):

| mutant | killed by |
|---|---|
| count not raised in `dcache_flush_keep` | a, b, c, g, n, o |
| count read after the first pass lists | b |
| one round only (devel) | a, b, c, g, j, n, o |
| a round whenever the round ended OK (no failure check) | every case (without a scope or deadline the call runs to `end`) |
| no bound check before a further round | o |
| a fresh bound each round | o |
| a further round of the pass only, no wait | c, n, o |
| writeback stub: count raised after the re-dirty, after the call's last read | j |

**nuc r35.** Same commands, on this commit's harness and sketch: `nuc:$HOME/efs-artifacts/clientflush-20261204-r35-step1c` (13 files; gcc 14.3.1, load 1.00; the harness and sketch at `ea62c7242`, md5 in `inputs.md5`). Results equal the Mac: devel fails a, b, c, g, j, n, o; step 1 passes all 14; mutants 8/8; the first rule fails h and i; plain, tsan and asan, `tsan_warnings=0`. SHA256SUMS sha256 `3d781c87c7ffcd45d55c354ffd7466098bbe8436d037354fea88bd3a3580bd32`.

## 3. Condition 2: every failure site, its order of close and re-mark, and where the count rises

Every `dcache_set_dirty` in `write.c` is either a new write (7533, 8022, 8060, 8329, 8368, 8588, 10859: bytes of the call's time, not before it) or one of these failure exits. No code sets `dirty = 1` directly.

| site | reached from | order | count rises | case, or the line that makes one unnecessary |
|---|---|---|---|---|
| `dcache_flush_keep` `!put_ok` (9046–9053) | `dcache_flush_complete` (9118): the flush's own pipe, the reclaim thread's pipe (`dcache_reclaim_main` → `flush_pipe_add`/`_drain`, 11988), `chunk_put_worker` (12370) | re-mark (9048, under `dcache_mu(s)` from 9044), unlock, then close (9118) | in the locked block, after the re-mark | a, b, c, g, n (real code) |
| `flush_pipe_add`'s drain failure (9166–9173) | any pipe that fills | `dcache_flush_keep(…, 0)` then close | as above (the same function) | as above |
| take: merge-base allocation (8927–8937) | `dcache_steal_dirty_budgeted` | re-mark under mu, unlock, close | after the re-mark, before the unlock | none: same order as keep, 8930 → 8935 |
| take: base fetch failure (8948–8958) | same | re-mark, unlock, close | same | none: 8951 → 8956 |
| take: the EFS_FAULTS hold (9000–9012) | same | re-mark, unlock, close | same | none: 9003 → 9010 |
| writeback, NOMEM (9326–9338) | `dcache_flush_slot_inner_budgeted` | re-mark under io+mu, unlock, close | after the re-mark | none: 9330 → 9336 |
| writeback, base refetch (9346–9364) | same | re-mark, unlock, close; or close with no re-mark when the inode is gone (9350) | after the re-mark | none: 9356 → 9362 |
| writeback, failed PUT (9385–9470) | same | **close first** (9398), then the re-mark (9430, 9453, 9465 or 9470), io and mu held from 9389 throughout | **under mu, before the close** | **j** (stub); its mutant shows the placement |
| writeback, "node dropped while the PUT ran" (9418–9439) | same | close (9398), then the re-mark of whatever holds (ino, ci) (9430), under mu | under mu, before the close (as above) | j's order; its own branch has no case |
| a failure turned OK: `dcache_snapshot_committed_after` (9105, 9385) | both | no re-mark: a newer snapshot's publication committed (`committed_seq > seq`, 6599) | none | none: the committed snapshot is a later copy of the same entry's body, which writes patch in place (8060), so it holds the older bytes |
| a failure that retires the inode (`dcache_retire_gone`, 9108, 9387) | both | drop and a recorded writeback error (9083–9084) | none | none: the call returns the error through `efs_file_sync_error` |

**Arms that close the window and re-mark nothing** (by reading). Step 1 counts at these exits, but the next round finds nothing dirty for that chunk and ends 0. So step 1 does not change them. Each is either safe for the line named, or an open hole:

| arm | line | the failed bytes | verdict |
|---|---|---|---|
| keep, `e` gone or another chunk's (`e->ino != ino` or `e->ci != ci`) | 9047 | the copy is freed in `dcache_flush_complete` (9115) | safe when the entry went with a drop: truncate or remove (`dcache_drop_locked`), where the bytes are not wanted. **Open** when the entry was reused for live data (7070–7076): not traced |
| keep, `e->data` NULL | 9047 | freed | **open**: when the pipeline's entry loses its body before the PUT ends was not traced |
| keep, `e->dirty` already | 9047 | the body stays | safe: a write during the PUT patched `e->data` in place (8060), so the body holds the older bytes and is dirty |
| take exits, the same three conditions | 8929, 8950 | the base or copy is freed | as keep |
| writeback, inode gone (`retired`) | 9403 | freed | safe: the inode is gone and a writeback error is recorded (9083–9084) |
| writeback, `drop` (K217) | 9408 | only on `prc == EFS_OK` (9396) | not a failure |
| writeback, node dropped while the PUT ran, `cur` has a body | 9418, 9427, 9439 | freed | **open**: if a write re-created (ino, ci) after the drop, its body was built from the stored object, which lacks the failed bytes |
| writeback, node dropped, no `cur` | 9427 | freed | safe after a drop for truncate or remove, as above |
| writeback, full image, `back` absent | 9450, 9461 | freed (9473) | as "node dropped, no `cur`" |
| writeback, full image, `back` dirty with a body | 9461 | freed | **open**: after a full steal the entry has no body, so a write during the PUT built a new one (8060's comment names that path). Whether it holds the stolen bytes was not traced |
| writeback, partial, `e->dirty` already | 9468 | the body stays | safe: the body was patched in place (8060) |

The open arms lose bytes at the failure site whether or not anyone calls `fsync()`, so they are not K249's order. They are listed here for the register; this note does not file them.

In the keep exit and the take exits the re-mark comes first, so a count raised after it, in the same locked block, comes before the close. In writeback's exit the close comes first, so the count must rise under the mutex before the close. The mutex is still held at the re-mark, so a listing that follows the count waits for it (section 4).

## 4. Condition 3: the new order (the wait looks between 9398 and the re-mark)

**Case j, red on devel:**
- The writeback stub closes X's window under mu and holds until the flush's first wait is done (at most 50 ms), then re-dirties.
- The wait finds no window open and returns 0, so pass 2 does not run, and the call returns 0 with X dirty.
- Step 1: the count rose under mu before the close, so the round's final read sees it; the next round's listing waits for mu, then lists X dirty.

**Only when the wait returns 0:**
- A wait that returns 1 has seen a window open and waited until none was open. X's window closes only at 9398, under mu, so a wait that returns after it ends after 9398.
- Pass 2 then lists the dirty chunks with `dcache_dirty_cis_of`, which takes every shard's mutex in turn (`pthread_mutex_lock(&g_dcache.shard[sh])`, 9547–9573). `dcache_mu(s)` is `&g_dcache.shard[s & (DCACHE_SHARDS - 1)]` (6698–6701), the mutex writeback holds from 9389 past the re-mark.
- So pass 2's listing reaches X's shard only after the re-mark and lists X: with a wait of 1, devel is safe. By reading; no case.

## 5. Condition 4: step 1's exposure to D1–D4

**The count is per inode, not a mark on the entry.**
- It is keyed by the inode in `put_window.c` and held by the flush's pin.
- An entry cleared, reset or reused between the failure and the next round (D4) does not lose it.
- A mark on the entry would be lost with the entry; that is why it is not one.
- What the next round does with a changed entry is devel's sequence: it lists what is dirty now.

| | exposed? | why |
|---|---|---|
| D1, overtaken upload (6916–6921: OK, no record) | no | step 1 reads no record and no `object_seq`. An overtaken upload is not a failure, so it raises nothing. The window wait covers the overtaking snapshot's window (section 7, item 2), as today. |
| D1, a failure turned OK by `dcache_snapshot_committed_after` (9105, 9385) | no | no re-mark, no count: the committed newer snapshot holds the bytes (section 3, last rows) |
| D2, record before mark (6982 / 7016) | no | step 1 ends a round on the window wait, which ends after the close, after the mark (case h passes) |
| D3, a failed replay | **yes, as today** | a replay takes a sequence with no window (11455, 11578), and its failure re-marks nothing and raises no count. Its rc goes back to the REPORT run (`replay_busy_step`, 11730). Whether it reaches the `fsync()` caller was not traced. This is the "not covered" part of the YES, on [K225](../k/K225.md)'s side. |
| D4, entry cleared or reused | no | count per inode (above). Each clear has its own reason: a publication commits the bytes (7668–7679); a cut at a lost byte records the error (8815–8826, `wb_error_record_lost`); a drop is truncate or remove. A next round finds nothing to send, which is correct (case i). |
| D5, timer | as today, plus one order | every round's wait is today's. The loop's bound can end the rounds with BUSY where a window with no watch (D5) stored the chunk unseen (section 2, condition 1). |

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
- **D3.** Replays run inside REPORT runs (`stale_repull_replay` 2292/2993, the replay at 11737), not in the flush. Step 1 does not read `snap_seq` or `object_seq`, so a replay's sequence has no effect on it.
- **D5.** Step 1 keeps `put_win_wait` and its timer as they are, so D5's behaviour is today's. The timer is not pinned by a case (limit).

## 7. What today's put_win_wait protects (complete list, by reading)

The postcondition today: when `efs_dcache_flush_ino` returns 0, every chunk of the inode that was in an upload window at the wait's look has either been marked for the REPORT or (wait returned 1) been through pass 2. The REPORT that follows then carries it.

The cases it covers:
1. **Another flusher's upload in flight at entry.** Pass 1 lists only dirty chunks (`dcache_dirty_cis_of`), and a chunk taken by the reclaim thread, writeback or `chunk_put_worker` is clean. The wait holds the call until that window closes.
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

**Step 1 keeps every item:** it runs the same sequence and only adds rounds. Removing `put_win_wait` (the first rule) would have had to give truncate, utimens and fallocate the same postcondition. Section 10 leaves that to K171's design.

## 8. The four reading items

1. **The delta chain in the K225 sense.** Step 1 changes no recorded state: the landing record, `object_seq`, the REPORT marks, the delta base choice and the publication path are all untouched. Whether a delta image's landing implies its base is stored is therefore as on devel. [K225](../k/K225.md) (VERIFY) is about the replay of a refused publication, which step 1 does not touch.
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
  - capturing the entry set must be atomic. A per-shard list must keep every link and unlink site; `struct dcache_ent` has a size assert (6344–6345).

**Option A: record an overtaken landing for the flush.** At 6916, when a newer snapshot overtook this one, the upload has stored these bytes but records nothing. Option A records that for the flush.
- *Touches:*
  - `dcache_put_now_budgeted` (6916–6921), with a store under the slot mutex: a field on the entry, which meets the size assert (6344), or a per-inode table like step 1's;
  - the K171 rule's done test.
- *Costs a writer:* nothing on `write()`; one store per overtaken upload.
- *Leaves open:*
  - D2: the overtaken object is never marked for the REPORT, and must not be: [K122](../k/K122.md), a late copy publishing a superseded object over a newer one. So a recorded overtaken landing does not make the bytes visible. The rule must still wait for the newer snapshot's mark, which a writer that never stops keeps renewing: K171 again unless the rule accepts "stored, not yet reported";
  - D4;
  - the capture.
- *Step 1 under A:* the count and extra rounds stay. A changes what ends a round's wait, not failures.

**Option B: a snapshot the flush owns, which nothing can overtake.** At entry the flush takes its own copy of each chunk with entry bytes, uploads it with the superseded test (6582–6590) skipped for it, and waits for its record and mark.
- *Touches:*
  - the take (`dcache_steal_dirty_budgeted`): a take of a writer-owned chunk returns BUSY (8871–8874), so B must copy under the mutex instead;
  - `dcache_snapshot_superseded` and the landing (6916, 6982–6987, `seq >= object_seq`): an older owned snapshot landing after a newer one must neither lower `object_seq` nor be published over it (K122);
  - the flush.
- *Costs a writer:* a copy of each dirty chunk at each `close()`/`fsync()` (memory and drain budget; the chunk is 128 KiB), and one more upload per chunk per call beside the writer's own. The writer is not held: it writes on into `e->data`.
- *Leaves open:*
  - K122 ordering of the owned snapshot's record;
  - the D64 timer for the owned uploads (they stamp the caller's own record, which is good);
  - D4 (an owned snapshot of a since-cleared entry is still stored, so this is harmless).
- *Step 1 under B:* for chunks in the owned set, B makes the count redundant: a failure of the flush's own upload is its own error. Chunks in a foreign window at entry need B's capture to include them. Until it does, the count stays. B can drop it once the capture covers foreign windows.

Neither option is chosen here; the coordinator takes the choice to the user. Neither is blocked by step 1: step 1 adds a per-inode count and a bounded loop of rounds, and changes no recorded state.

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
- No `keep-putfail` line during these closes. That line exists only in the keep exit, so writeback's or a take's failures would not show. Either way step 1 changes nothing here: the wait's BUSY ends the call before the count is read. K171 stays.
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

## 14b. Condition 8: the smallest fault hook for a mounted K249 case (proposal only)

**What a mounted case needs.** A failure that lands on another flusher's upload of a chunk written before `fsync()`, while the flush's own uploads succeed. Neither hook that exists can aim at that (section 14).

**Proposal** (EFS_FAULTS builds only, nothing built): `EFS_FAULT_RECLAIM_PUT_FAIL_FILE=<path>`. While the file exists, `dcache_reclaim_main`'s pipe jobs complete with `EFS_ERR_BUSY`, set before `dcache_flush_complete` in `flush_pipe_drain`'s reclaim caller (11988). That is one branch in the reclaim thread only.
- The flush's own pipe and `chunk_put_worker` are untouched, so `fsync()`'s own uploads succeed.
- **Test:** a writer fills whole chunks so the reclaim thread takes them, creates the file, then calls `fsync()`.
  - Today `fsync()` returns 0 while a chunk is still dirty: read from a second mount before the writer's `close()`, or count `dcache-put-redirty` lines.
  - With step 1 it returns 0 with the chunk stored, or `EIO`.
- Nothing under `src/` before your go.

## Limits and what is owed
- Step 1 is shown on the real flush code with stubbed landings, takes and uploads, not on a mounted client. A mounted K249 case is owed (section 14b).
- Of the failure exits, only `dcache_flush_keep` runs as real code. Writeback's exit is a stub (j). The take exits and writeback's early exits are argued by their lines (section 3).
- The scoped bound is pinned by case o with B built as 200 ms, not with the product's 30 s.
- One order where step 1's bound can turn a true 0 into BUSY is not excluded (section 2, condition 1).
- D3 (a failed replay) is not covered and not traced to the caller.
- Two flushes of one inode at once share the inode's node (pins). Each reads the count for its own round, so neither consumes the other's signal: by reading, no case.
- r32 is one run of shape 1. The overtaken share is inferred.
- r29 (section 12) ran at load 5.8–12.2 from its own back-to-back runs.
