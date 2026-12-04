# The flush of fsync() and close(): K249 first, with today's window wait kept (Dec 4, revised design note for K249 and K171)

**Purpose.** Design note for [K249](../k/K249.md) and [K171](../k/K171.md), revised after the coordinator's NO GO on the first note (`524ce4999`).
- K249: `fsync()` or `close()` returns 0 while a chunk written before the call is not stored, after another flusher's upload of it failed.
- K171: `close()` beside a writer that never stops returns `EIO`.

No fix is built; a fix waits for the coordinator's go. No change under `src/`.

**Verdict.**
- **Item 4: YES, for K249 as registered** (another flusher's failed upload). The answer is conditional: a failed replay or a refused publication is not covered (section 2, "Not covered").
- **Proposed: step 1 only, for K249.** This scope is my proposal: the question to the coordinator, whether to propose step 1 alone, is unanswered. It keeps today's sequence (pass 1, `put_win_wait`, pass 2 when the wait saw a window). It adds a process-wide count of failed uploads. When the count moved during the call, the flush runs the sequence again. With no failed upload it runs exactly devel's sequence, so shape 3 (the streaming writer whose `close()` returns 0 today) is unchanged.
- **K171's rule is not proposed.** The first rule rested on two false premises (D1, D2). Section 5 lists the constraints that a second design must meet.
- **Measured** (harness over the real flush code, and one mounted trace):
  - Harness `tests/test_flush_foreign_put_fail.py`, with stubs that name the devel lines they model: devel fails a, b, c, g, j (false 0s).
  - On real code, step 1 edits `efs_dcache_flush_ino`, `put_window.c` and the keep exit (`dcache_flush_keep`).
  - The slot's exit (case j) is a harness stub, and its count placement was set by hand.
  - The three take exits (8930, 8951, 9003) and the two early slot exits (9330, 9356) have no case.
  - Step 1 passes all 12 cases; its 4 mutants are all killed.
  - The first rule fails h (D2, false 0) and i (D4, false error): the red runs.
  - Mac clang and nuc gcc 14.3.1, each plain, tsan and asan; identical results, `tsan_warnings=0`.
  - Mounted trace r32 (shape 1): every one of 5 `close()` calls returns `EIO` while 48–64 of 64 chunks get a recorded landing during the call (section 6).
- **Read** (devel source; line numbers are `src/client/write.c` at `27e66852b` unless named):
  - D1, D2, D4 and D5 confirmed; D3 confirmed except one claim, which is refuted (section 3);
  - the list of what `put_win_wait` protects (section 4);
  - the four reading items (section 5).
- **Inferred, not measured:**
  - that the 94–99 % of uploads in r32 with no record line were overtaken (D1), since the overtaken return prints no trace line;
  - that the kernel holds the writer during FUSE_FSYNC and not during FUSE_FLUSH (from write counts; the kernel source was not read; K171 says inferred);
  - that step 1's extra rounds end (each round follows a new failed upload; nothing bounds how many fail).

**Source.**
- Branch `claude/client-flush-p4`. Its `src/` and `include/` equal devel.
- Commits:
  - `a62088e4c`: the harness with devel-faithful stubs (cases h–m), the step-1 sketch and mutants, and the driver's `--trace`;
  - `10dedf538`: the count's placement in the keep exit and the slot stub; this page;
  - `370a779bf`: merge of devel `27e66852b`;
  - earlier: `61ed83d07`, `f73c29c8b`, `ae30d3e26`, `fd81d67a7`, `14bd4b6e2`, `47bdcfb81` (harness, driver, first sketch).
- Reproduce, from the repository root:
  - `python3 tests/test_flush_foreign_put_fail.py` (devel: AssertionError naming a b c g j);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py` (step 1: `sketch: harness rc=0`);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py --rule first` (AssertionError naming h i);
  - `python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants` (`mutants killed 4/4`);
  - each one again with `EFS_TEST_TSAN=1` and with `EFS_TEST_SANITIZE=1`.
- nuc run r33 (gcc 14.3.1, Python 3.12, load 1.11): the harness and sketch files at `10dedf538` (md5 in `inputs.md5`), each command plain, tsan and asan. Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r33-step1` (13 files), SHA256SUMS sha256 `153f471578cd37b6e2438b7422305ba29d98e9a9dc8ab4925f8e1cf3538f4ed2`.
- The harness compiles the real `efs_dcache_flush_ino`, `dcache_flush_ino_pass`, `flush_pipe_*`, `dcache_flush_complete`, `dcache_flush_keep`, `put_window.c` and `progress.c` from this tree. The sketch applies its edits to copies of them.

## 1. The harness: what is real and what each stub models

Stubs (each names its devel lines in the test source):
- **The landing** `record_landing(ci, seq, background)`:
  - an upload whose snapshot a newer one overtook returns OK with no record and no mark (`dcache_snapshot_superseded`, 6582–6590, return 6916–6921);
  - otherwise `object_seq = seq` when `seq >= object_seq` (6982–6987);
  - then the mark for the REPORT (`efs_client_mark_chunk_dirty`, 7016).

  A background upload can stop between the record and the mark (case h).
- **Sequences:** one counter for all snapshots (`dcache_seq_next`). "Carried" means the chunk is marked and its recorded image holds the entry's bytes, or a commit already holds them. It is read when the call returns.
- **The publication clear:** dirty cleared with no upload (7668–7679, 7774–7782), case i.
- **The slot's failure exit:** the window closes (9398) before the re-dirty (9430–9470), with the shard mutex held throughout, case j.

| case | order | devel | first rule | step 1 |
|---|---|---|---|---|
| a | foreign upload of X fails after pass 1, before the wait looks | false 0 | pass | pass |
| b | it fails during pass 1 | false 0 | pass | pass |
| c | it fails during the wait; X taken again before pass 2 | false 0 | pass | pass |
| d | control: the foreign upload lands | pass | pass | pass |
| e | churn: every foreign upload overtaken by the next snapshot, 300 ms | BUSY, honest | BUSY, honest | BUSY, honest |
| f | control: a close since the look | pass | pass | pass |
| g | it fails between the wait's return and pass 2 | false 0 | pass | pass |
| h | X recorded (6982) but not yet marked (7016), up to 50 ms (D2) | pass | **false 0** | pass |
| i | a publication clears X's dirty flag at the first take (D4) | pass | **false error** | pass |
| j | the slot closes the window (9398) before the re-dirty (9430) | false 0 | pass | pass |
| k | X overtaken (W1 lands with no record), W2 lands 20 ms later (D1) | pass | pass | pass |
| m | shape 3: a streaming writer with 1 ms gaps, deadline 3 s | pass | pass | pass |

**Criteria.**
- In d, f, h, i, k and m nothing is lost, so the call must return 0 with 4 of 4 chunks carried.
- In the others it must return an error or carry 4 of 4.
- Case e's BUSY is honest in the model: X's entry bytes have no recorded landing when the call ends. It is not K171 evidence (the coordinator's point); K171's evidence is the mounted r32 (section 6).

## 2. Step 1: K249 with today's window wait kept

**The change** (shown in the sketch's `STEP1_EDITS`, `STEP1_PW`):
1. `put_window.c`/`.h`:
   - add `put_win_failed()`: an atomic add, release;
   - add `put_win_failures()`: an acquire load.

   It is one process-wide count, so two flushes of one inode each read it for themselves and neither uses the other's signal up.
2. Every failure exit that re-dirties a chunk calls `put_win_failed()` before it closes the window, at a point where the chunk is already dirty or the shard mutex is held until it is:
   - in the take: 8930–8935 (merge-base allocation), 8951–8956 (fetch failure), 9003–9010 (the EFS_FAULTS hold);
   - `dcache_flush_keep`, the `!put_ok` block (9046–9053), reached from `dcache_flush_complete` (9118) and from `flush_pipe_add`'s drain failure (9170–9173);
   - `dcache_flush_slot_inner_budgeted`: 9330–9336, 9350–9362, 9398–9470.

   - In `dcache_flush_keep` the re-dirty (9048) comes before the close (in `dcache_flush_complete`), under the shard mutex `dcache_mu(s)` taken at 9044. The sketch raises the count after the re-dirty, before the unlock (9052). Raising it anywhere in that locked block is equivalent, because the listing takes the same mutex.
   - In the slot's exit the close (9398) comes before the re-dirty (9430–9470), with the shard mutex `dcache_mu(slot)` (6698–6701) held throughout, so the count rises under that mutex before the close. `dcache_dirty_cis_of` takes the same mutex, so a listing after the count was read sees the chunk dirty. Raised after the re-dirty, a flush can finish its final read between the close and the re-dirty: a first run with the count placed there failed case j (false 0).
   **Every `dcache_set_dirty` in `write.c`, classified** (`grep -n 'dcache_set_dirty(' src/client/write.c`):
   - failure exits, all listed above: 8930, 8951, 9003, 9048, 9330, 9356, 9430, 9453, 9465, 9470;
   - new writes, which carry bytes written during the call, not before it: 7533 (`efs_dcache_write_lane_run`), 8022 (`dcache_patch_full`), 8060 (`dcache_patch`), 8329 (`dcache_patch_sparse`), 8368 (`dcache_take`, a new body), 8588 (`dcache_merge_owned`), 10859 (`efs_client_append_stage_commit`);
   - the definition itself is at 6754.

   No path sets `dirty = 1` directly outside `dcache_set_dirty`.

   **Not covered:** paths that leave entry bytes unstored without a re-dirty. These are:
   - a replay that fails (D3: no window, no re-dirty; its rc goes to the REPORT run through `replay_busy_step`, 11730);
   - a refused publication (`object_seq = 0`, 7769).

   Both are on the REPORT side and are [K225](../k/K225.md)'s territory. Whether their failure reaches the `fsync()` caller was not traced.
3. `efs_dcache_flush_ino`:
   - read the count before pass 1;
   - after today's sequence, if `rc == EFS_OK` and the count moved, read it again and run the sequence again.

   ```
   uint64_t fails = put_win_failures();
   rc = dcache_flush_ino_pass(ino, 0);
   again:
   w = put_win_wait(ino, 8000);  /* and its error handling, as on devel */
   if (w == 1) rc = dcache_flush_ino_pass(ino, 0);
   if (rc == EFS_OK && put_win_failures() != fails) {
       fails = put_win_failures(); rc = dcache_flush_ino_pass(ino, 0); goto again;
   }
   return rc;
   ```
4. Log key: `dcache-put-redirty ino= ci= rc=` at the same exits, rate-limited. Today such a failure prints nothing at the default level (K249).

**Why it closes K249's orders.** A foreign failure re-dirties X and closes its window, at any time from before pass 1's listing to after pass 2. The count rises before that window closes, so one of two things holds:
- the call's final read of the count sees the rise, and the call runs the sequence again;
- or the rise came before the call's first read. Then pass 1's listing, which comes after that read, sees X dirty. It cannot fall between the rise and the re-dirty, because at both exits both are under the shard mutex that the listing takes.

The re-run lists X dirty and uploads it, or finds it in a new window and waits for that window as today. This argument is by reading; cases a, b, c, g and j pin the orders.

**Shape 3 stays at 0.** With no failed upload, the count does not move, and the flush is devel's sequence instruction for instruction (case m). Mutant "a further round without a failed upload" makes the flush never return (the harness times out).

**Cost.**
- Two atomic loads per flush.
- One extra round per failure anywhere in the process: a foreign inode's failure also triggers one. That round is cheap, because nothing of this inode is dirty or open.

**Bound.**
- Each round waits at most as today (D64's 30 s, `put_win_wait(ino, 8000)` as on devel).
- Rounds repeat only after a new failed upload. There is no fixed total: a member that fails every upload makes the flush's own pass 1 fail, and the flush then returns that error. This is a limit, stated.

**Mutants** (`--mutants`, 4/4 killed, Mac and nuc):

| mutant | killed by |
|---|---|
| count not raised in `dcache_flush_keep` | a, b, c, g |
| count read after the first pass lists | b |
| a further round without a failed upload | m and every case (the flush never returns) |
| the pass only, no wait | c |

## 3. D1–D5

| | claim | verdict | lines | case |
|---|---|---|---|---|
| D1 | an overtaken upload returns OK with no landing recorded | **confirmed** | `dcache_snapshot_superseded` 6582–6590; return 6916–6921 | k (passes under both rules: W2 records); e (BUSY, honest) |
| D2 | the record comes before the mark, and the window closes later still | **confirmed** | record 6982–6987; mark 7016; close in `dcache_flush_complete` 9118 | **h: first rule false 0 (red); step 1 passes** |
| D3 | replays take a sequence with no window; `replay_unheard` lowers `snap_seq` | **confirmed** | `dcache_seq_next` at 11455 (`replay_span_without_body`) and 11578 (`dcache_replay_stale_ex_budgeted`); 11489–11490 | none (see below) |
| D3 | "a replay image may lack new bytes" | **refuted** | the span replay runs only when the entry has no body (`!e->data`, 11545–11546): it rebuilds this client's own stored object; the other copies `e->data` under the mutex (11578) | — |
| D4 | entries are cleared, reset or recycled without an upload | **confirmed** | publication commits 7668–7679, 7774–7782; refused publication `object_seq = 0` 7769; `dcache_cut_at_lost` 8815–8826; dead-node reuse memset 7070–7076; drop memset 7881 | **i: first rule false error (red); step 1 passes** |
| D5 | a window opened without a wait record has no watch | **confirmed** | `put_win_open` sets the watch only when the opener has a record (`put_window.c` 43–44); `put_win_close` matches on `w->watch.rec != rec` | none: no case pins the D64 timer |

**Why no red run for D1, D3 and D5.**
- **D1.** Under the faithful stub, a chunk whose every upload is overtaken has no recorded image of its entry bytes. The first rule then ends BUSY, which is honest in the model. D1's harm is to K171, not K249: a rule keyed to recorded landings can wait for as long as overtakes continue. Section 6 measures how often that happens beside the rewriter.
- **D3.** Replays run inside REPORT runs (`stale_repull_replay` 2292/2993, the replay at 11737), not in the flush. Step 1 does not read `snap_seq` or `object_seq`, so a replay's sequence has no effect on it.
- **D5.** Step 1 keeps `put_win_wait` and its timer as they are, so D5's behaviour is today's. The timer is not pinned by a case (limit).

## 4. What today's put_win_wait protects (complete list, by reading)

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

**Step 1 keeps every item:** it runs the same sequence and only adds rounds. Removing `put_win_wait` (the first rule) would have had to give truncate, utimens and fallocate the same postcondition. Section 5 leaves that to K171's design.

## 5. The four reading items, and K171's open constraints

1. **The delta chain in the K225 sense.** Step 1 changes no recorded state: the landing record, `object_seq`, the REPORT marks, the delta base choice and the publication path are all untouched. Whether a delta image's landing implies its base is stored is therefore as on devel. [K225](../k/K225.md) (VERIFY) is about the replay of a refused publication, which step 1 does not touch.
2. **Does `report_dirty_ino_run` take the append lock against a replay? No.**
   - Replays run inside REPORT runs (`stale_repull_replay` 2292/2993; the replay at 11737), and nothing in `write.c` takes the append lock.
   - A REPORT is serialized per inode by the publication slot (3346–3350), and a synchronous caller waits for it.
   - The background REPORT runs (4382, the meta-flush pool; 4462, the whole set) do not take the file's append lock.
3. **The kernel claim** (FUSE_FSYNC holds the writer, FUSE_FLUSH does not) is **inferred** from write counts (section 7). The kernel source of the host was not read.
4. **Other rows on "superseded" or "PUT window".** `grep -ln 'put_win_wait\|PUT window\|superseded' docs/status/k/*.md`, plus `decisions.md` and `known-errors.md`:
   - [K106](../k/K106.md) (VERIFY): `close()` EIO tied to `put_win_wait(ino, 8000)` timing out beside a halted member. The wait's bound follows D64; step 1 keeps it.
   - [K122](../k/K122.md) (FIXED) and [K038](../k/K038.md): a late REPORT copy, and replay of a superseded object. Both are REPORT-side; step 1 does not touch them.
   - The other hits do not bear on the flush: K004, K026, K051, K061 (server GC), K092, K114, K213, and decisions D6, D12 and D59 (candidates or other "superseded" senses).

**Constraints on a K171 rule (step 2, not designed here):**
- It cannot be keyed to recorded landings alone (D1: an overtaken upload records nothing).
- It must end only after the REPORT mark, not the record (D2).
- It must survive entries cleared, reset or recycled with no upload (D4).
- The D64 timer must not be renewable for ever by later windows, and must count a background upload that moves (D5).
- It must keep section 4's postcondition for truncate, utimens and fallocate.
- It must capture the entry set atomically. The reviewer notes:
  - a per-shard list must keep every link and unlink site and the "on list means dirty" walkers;
  - `struct dcache_ent` has a size assert (~6344);
  - a take that the writer owns returns BUSY (~8871);
  - a global close count with a broadcast wakes every flusher.

## 6. Trace r32: recorded landings beside the rewriter (measured)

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
- No upload failed during these closes (`keep-putfail` 0), so step 1 changes nothing here: K171 stays.
- 1–6 % of snapshots get a recorded landing. Inferred: the rest were overtaken, since 6916 prints no line.
- Yet in three of five closes every chunk got a recorded landing during the call. A K171 rule keyed to recorded landings after entry would likely have ended in those closes; in closes 1 and 2 it would not have ended by the BUSY time. This is a count, not a test of any rule.

**Raw.**
- `nuc:$HOME/efs-artifacts/clientflush-20261204-r32-trace`: `r32.sh` (the exact command), `result.json`, `out.log`, `err.log`, `mount.log.gz` (7.1 MB), `pre.txt`, `rc.txt`.
- SHA256SUMS sha256 `a81aa2ed67c9e5991d52d50c1c1f7019b1ba0c120a245376b6765d1d8ff7e398`.
- The run directory was removed.

## 7. Shape 2: why fsync() returns 0 where close() of the same descriptor fails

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

**Can `fsync()` return 0 with an earlier byte not stored?** Yes: K249, by reading and in the harness (section 2), from another flusher's failed upload. The kernel's lock does not prevent it, because the background uploads of chunks written before the call keep running during FUSE_FSYNC. So the `fsync()` that returns 0 here does not show the data stored. Every byte was verified equal after the writer stopped (section 8), but that is after later flushes.

**Load.** The runs ran back to back. Each one started at load 5.8–12.2 (1-minute average), with nothing but the previous run's cluster on the host (`pre.txt`). Durations are from a loaded host. The conclusion rests on the write counts (1–4 against about 80,000 or more), not on times.

**Source and run.**
- Branch `claude/client-flush-p4` tree, its `src/` equal to devel `9ade1e880`.
- Driver `scripts/evidence/clientflush/close_beside_rewriter.py` at `f73c29c8b` (same file at the head).
- nuc (8 CPUs), three members over TCP, default cache, buffered I/O, chunk 128 KiB, no `EFS_*` variable but `EFS_TRANSPORT=tcp`.
- Script: `nuc:$HOME/efs-clientflush/r29.sh`, also in the archive below. It runs `TMPDIR=<run dir> python3 scripts/evidence/clientflush/close_beside_rewriter.py SHAPE --keep` for shapes 1 and 2, three runs each, after `make all efsd`.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r29-p4` (48 files), SHA256SUMS `2d7a176f3a192550b8b09f3f9cfc414f831412bf35e962e18d61d62699537987`.

## 8. Readback from a second mount after the failed close() (item 6)

The driver mounts the same file system a second time, on node 2, at the start of the run. After the writer stops and closes its own descriptor (the failed `close()` calls on the main thread came before), it reads the file there: `stat()` size and every byte, compared with the writer's last image.

- All 6 runs (shapes 1 and 2, 30 failed `close()` calls): size 8,519,680 on both mounts, every byte equal on both (`verify`, `verify2` in `result.json`).
- This shows the final content only: the writer's own successful `close()` came before the readback and flushes everything. It does not show that the bytes written before each failed `close()` were stored when it returned. That the `EIO` is false is not shown; section 6 gives the trace counts that bear on it.
- Not done: a read after a fresh mount of the first node (no unmount between the failed calls and the readback).

## 9. A mounted case of K249 with no change under `src/`

None isolates a background upload. The existing hooks fail every upload alike:
- `EFS_FAULT_PUT_BUSY_FILE` (`src/server/put_upload.c`, EFS_FAULTS builds): one member answers every fragment upload BUSY while a file exists;
- a small member quota fails every upload with QUOTA.

Either way the flush's own uploads in pass 1 fail too, so `fsync()` returns an error, not 0. A false 0 needs the failure to land on another flusher's chunk inside pass 1 while the flush's own uploads succeed, or, with nothing else to upload, in the microseconds between pass 1 and the wait's look. Neither hook can aim at that. Nothing was added or run.

## Limits and what is owed
- Step 1 is shown on the real flush code with stubbed landings, takes and uploads, not on a mounted client.
  - Of the failure exits, only `dcache_flush_keep` runs as real code.
  - The slot's exit is a stub (case j).
  - The take exits and the early slot exits have no case. A mounted K249 case is still owed (section 9).
- Each stub names its devel lines; a fix reads them again at its own base.
- The bound on step 1's rounds is not fixed (section 2).
- The D64 timer is not pinned by a case.
- D3 has no case. The replay paths were read only as far as section 3 states; whether a failed replay can re-dirty a chunk with entry bytes was not traced.
- Two flushes of one inode at once: argued by reading (each reads the global count), with no case.
- r32 is one run of shape 1. The overtaken share is inferred.
- r29 (section 7) ran at load 5.8–12.2 from its own back-to-back runs; the conclusion rests on write counts.
