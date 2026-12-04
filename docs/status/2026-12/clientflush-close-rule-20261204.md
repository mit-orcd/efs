# The flush of fsync() and close(): a rule tied to the bytes present at entry (Dec 4, design note for K171 and K249)

**Purpose.** This is the design note that K171 (`close()` beside a nonstop rewriter returns a false EIO) and [K249](../k/K249.md) (`fsync()` and `close()` return 0 while a chunk written before the call is not stored) wait for. It proposes one rule for the wait of the flush that `fsync()` and `close()` run. The rule must pass both failing cases. No fix is built: a fix waits for the coordinator's go on this note. No change under `src/`.

**Verdict.**
- Shape 2 is explained by measurement: `fsync()` stops the writer (1–4 writes complete during it) and `close()` does not (79,046–96,923). See section 1.
- Picked rule: the flush waits until every chunk that was dirty or uploading when the call entered has a landed upload of an image that holds those bytes. It sends again itself any of those chunks that a failed upload left dirty. It neither waits for nor counts uploads of later bytes.
- Evidence for the rule:
  - The red harness `tests/test_flush_foreign_put_fail.py` fails on devel in five of seven cases: four false 0s (K249: a, b, c, g), one false error (K171: e); the two controls (d, f) pass.
  - Under a sketch of the rule all seven pass, and five mutants of the rule are all killed.
  - One condition on a go: how a fix captures the entry set without a miss is owed (section 2, "Capturing the set").
- Not run: a mounted case of the rule (there is no fix to mount).

**Source.** Branch `claude/client-flush-p4`, cut from devel `9ade1e880`. Its `src/` equals `9ade1e880`. Commits:
- `61ed83d07`: harness;
- `f73c29c8b`: driver;
- `ae30d3e26`: harness case e and the sketch;
- `fd81d67a7`: mutants and write-path-map.
- `d12334912`: merge of devel `88fbcd5c8`;
- then this page, and the advisor-review corrections (cases f and g, the sketch's wait answers a close first).

Devel has since moved to `88fbcd5c8`, which changed documents only (wave 270, K249).

## 1. Shape 2: why fsync() returns 0 where close() of the same descriptor fails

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

**Can `fsync()` return 0 with an earlier byte not stored?** Yes: K249, by reading and in the harness (section 4), from another flusher's failed upload. The kernel's lock does not prevent it, because the background uploads of chunks written before the call keep running during FUSE_FSYNC. So the `fsync()` that returns 0 here does not show the data stored. Every byte was verified equal after the writer stopped (section 5), but that is after later flushes.

**Load.** The runs ran back to back. Each one started at load 5.8–12.2 (1-minute average), with nothing but the previous run's cluster on the host (`pre.txt`). Durations are from a loaded host. The conclusion rests on the write counts (1–4 against about 80,000 or more), not on times.

**Source and run.**
- Branch `claude/client-flush-p4` tree, its `src/` equal to devel `9ade1e880`.
- Driver `scripts/evidence/clientflush/close_beside_rewriter.py` at `f73c29c8b` (same file at the head).
- nuc (8 CPUs), three members over TCP, default cache, buffered I/O, chunk 128 KiB, no `EFS_*` variable but `EFS_TRANSPORT=tcp`.
- Script: `nuc:$HOME/efs-clientflush/r29.sh`, also in the archive below. It runs `TMPDIR=<run dir> python3 scripts/evidence/clientflush/close_beside_rewriter.py SHAPE --keep` for shapes 1 and 2, three runs each, after `make all efsd`.
- Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r29-p4` (48 files), SHA256SUMS `2d7a176f3a192550b8b09f3f9cfc414f831412bf35e962e18d61d62699537987`.

## 2. The rule

### What today's rule does (devel `9ade1e880`, `efs_dcache_flush_ino`, `src/client/write.c`)
1. Pass 1 (`dcache_flush_ino_pass`): list the inode's dirty chunks once (`dcache_dirty_cis_of`), take each, upload it, and drain.
2. `put_win_wait(ino, 8000)`: wait while any upload window of the inode is open. Windows open at entry renew a wait scope; later ones keep it waiting without renewing it. It ends BUSY `EFS_WAIT_B_MS` (30 s) after the last progress of an entry window.
3. Pass 2: only if the wait returned 1.

It fails in both directions:
- **K171 (a false EIO).** A writer that never stops keeps a window of later bytes open, so the wait never sees none open and ends BUSY. `close()` gets `EIO` although every byte written before it can land: harness case e (every chunk landed, rc BUSY) and the reading above. The second-mount readback (section 5) shows only the final content.
- **K249 (a false 0).** Another flusher, such as the reclaim thread or writeback, holds chunk X of earlier bytes in its window. When that upload fails, X is marked dirty again and the window closes.
  - If that happens before the wait looks, the wait returns 0, pass 2 does not run, and X stays dirty (orders a and b).
  - If it happens during the wait and X is taken again before pass 2, X is in a window that nobody waits for (order c).

  In each case the call returns 0 without X.

### Candidates

| candidate | K249 (false 0) | K171 (false EIO) | cost | taken |
|---|---|---|---|---|
| sweep: pass and wait again until the inode has no dirty chunk and no open window | passes | fails: beside a nonstop rewriter the inode is never clean | none | no |
| wait on the set of chunks dirty or uploading at entry, done when none of them is dirty or in a window | fails order c: X taken again by another flusher after its failed upload is in a window, and that window's upload can fail in turn | passes | small | no |
| exclude other flushers from the inode during a flush (the reclaim thread, writeback and the whole-chunk worker take the file's append lock) | passes | fails: the writer's windows still end the wait | a lock on three upload paths, and the reclaim thread blocks behind a flush | no |
| hold the file's writers for the length of the flush | passes | passes | a wait on the `write()` path for the length of an upload | no (cost on `write()`) |
| **per entry chunk, a snapshot sequence that its bytes need; done when each has a landed upload at or past it** | passes | passes | an entry walk as today's, one counter under the window mutex | **yes** |

### The picked rule
**What it waits for.** At entry, the flush takes the inode's chunks that are dirty, or uploading (an open window of the inode), or whose newest snapshot has not landed (`snap_seq > object_seq`, the test `unit_chunk_state` already uses for a settled chunk). For each it records `need`:
- dirty: a snapshot taken after entry, that is `need = snap_seq + 1` (the counter is global and monotonic, so every later snapshot is past it, and a snapshot copies the whole entry, so it holds the bytes);
- not dirty: `need = snap_seq`, the newest snapshot, which holds every byte written before the call.

A chunk is done when `object_seq ≥ need`. `object_seq` is the snapshot of the newest successful upload, which `dcache_put_now_budgeted` records under the slot's mutex only when its sequence is not older. It is not `img_seq`: fetches, accepted bytes and merges also raise `img_seq` (`write.c` ~8032, ~8384, ~8598).

**The event that ends it.** It loops:
- (i) Take and upload every needed, not-done chunk that is dirty. A failed upload, its own or another flusher's, has made it dirty again.
- (ii) If none is left, return 0.
- (iii) Otherwise, wait for a window of the inode to close (`put_win_wait_close(ino, seen)`, where `seen` is a close count read before (i)), then go to (i). The wait answers "a window closed since `seen`" before it answers "none is open": a foreign upload of a needed chunk that lands, or fails and is re-dirtied, between the count in (ii) and the wait's look must make the flush look again (cases f and g), not return.

Windows of later bytes are neither waited for as a set nor counted. A close only makes the flush look again. A needed chunk whose upload of later bytes lands is done, because those later snapshots also hold the entry bytes.

**When it fails (D64).**
- It returns `EFS_ERR_BUSY` `EFS_WAIT_B_MS` (30 s) after the later of its start, the last landing of a needed chunk, and the last progress of the opener of a needed chunk's window. The flush keeps today's watch of an opener's wait record, but only for the windows of needed chunks; windows of later bytes renew nothing. Without the opener's progress, an upload of a needed chunk that is still moving after 30 s would end the flush BUSY, which today's rule does not do; keeping it is the pick. The sketch does not model it (the harness has no wait scope).
- It returns at the caller's deadline when there is one.
- It returns an upload's own error from step (i): QUOTA, IO, and so on, as `dcache_flush_ino_pass` does today.
- There is no fixed total: a rewriter whose uploads keep landing lets every needed chunk finish.
- A round with no window closed since `seen`, no needed chunk dirty and none in a window, and one still not landed, cannot happen by reading. The sketch returns `EFS_ERR_IO` there, not 0.

**Capturing the set (owed: a condition on a go).** The sketch's model reads every chunk under one mutex. In write.c the dirty list (per shard) and the window list (`put_win_mu`, a leaf taken under `dcache_mu`, so it cannot be held across the dirty walk) are two walks under different locks:
- dirty walk first: a chunk clean in a window at the dirty walk can fail, be re-dirtied and close before the window walk, and is in neither: Order A again;
- window walk first: a chunk dirty at the window walk can be taken (clean, window opened) before the dirty walk: the mirror miss;
- `snap_seq > object_seq` (the third clause) is not found by either walk: it needs the entry itself.

A fix must see each chunk's state at one instant. Each chunk moves from dirty to in a window, and back on a failure, under its slot's `dcache_mu`. So keeping an entry on its shard's list from dirty until its snapshot lands or is re-dirtied (one per-shard list of unpublished entries, walked under the same lock as the take and the failed keep) gives a capture with no miss and no retry loop beside a rewriter. That the shard lock and the slot mutex order allow this is not yet read. A retry on a moved close count is not enough: beside a rewriter it closes all the time.

**Cost.**
- `write()`: none. The rule only reads entries, under the slot mutexes that the entry walk and the take already use. No lock, sleep or bound is added to the write path.
- An upload: one counter increment in `put_win_close`, under `put_win_mu`, which it already holds.
- The flush: the entry walk costs the inode's dirty list (as `dcache_dirty_cis_of` today) plus the inode's open windows (one walk of the window list under `put_win_mu`, as the wait does today).
- No raised bound or budget. The 8 s bound of an unscoped wait stays as it is.

**What it logs.** Today a failed background upload prints nothing at the default log level: `dcache_flush_keep` and the reclaim thread are silent, and the `put ino= rc=` line needs `EFS_PUT_TICKET_DBG`. The fix adds one diagnostics key, `dcache-put-redirty ino= ci= rc=` (no flusher name: that would need `struct chunk_put_job`, `dcache_reclaim_main` and `chunk_put_worker`, which k236 edits). It prints where `dcache_flush_keep` re-dirties after a failed upload, rate-limited as `put_upload.c` already does (the first 10, then every 1000th), and gets a row in `docs/how-it-works/diagnostics.md`.

**The two cases the old wait protected still hold.**
1. *A failed upload sent again.* A chunk in the entry set whose upload fails is dirty again. Step (i) takes it and uploads it, or another flusher has taken it, in which case the flush waits for that window, and `object_seq` decides. This is harness cases a and b (it fails before or during the flush's own pass), case g (it fails when the flush has nothing of its own to upload) and case c (it fails during the wait, and another flusher takes it again).
2. *A dirty chunk taken under pressure during the wait.* It was dirty at entry, so its need is a snapshot after entry. The pressure flusher's snapshot is one, so the flush waits for its window. If that upload fails, the chunk is dirty again and (i) takes it.

**Both failing cases.** The rule passes K249 (cases a, b, c, g) and K171 (case e: a writer rewrites a needed chunk nonstop, a window always open, and the flush ends 0 when an image at or past the need lands).

## 3. Mutants

- **'window: done once the entry windows are'** and **'window: a later window renews it'** (`scripts/evidence/k171/pool_mutants.py`, `put_window.c` `put_win_look_locked`): the flush stops calling `put_win_wait`. The inode-wide wait has no other caller (`put_win_wait` is only called from `efs_dcache_flush_ino`; readers call `efs_dcache_put_win_wait`), so a fix removes `put_win_wait` and the scoped renewal that only it uses.
  - 'a later window renews it': today's entry-order filter goes with `put_win_wait`. The new wait keeps the openers' watches for the windows of needed chunks, so the mutant's counterpart is 'a window of later bytes renews the flush' (a fix pins it against the new wait with a scoped case in `test_put_window_deadline.py`).
  - 'done once the entry windows are' stays, against the reader's range wait (`test_put_window_deadline` reader cases).
  - The other `WIN` mutants (a window carries no record, any thread closes it, a close keeps the watch, a close wakes nobody, a close renews nothing) stay: the watch, the close match and the wake remain, and the new wait depends on the wake.
- **New mutants, which pin the new rule** (`scripts/evidence/clientflush/flush_rule_sketch.py --mutants`, Mac and nuc, all killed):

| mutant | killed by |
|---|---|
| set: taken again each round (chases later bytes) | e |
| set: an in-flight chunk left out (dirty ones only) | a, b, c, f, g |
| need: not raised for a dirty chunk | a, c, d, e |
| pass: a needed dirty chunk is not uploaded again (wait only) | c, d, e |
| wait: "none open" answered before "a close since `seen`" | e, f |

Not pinned: the D64 timer of the rule. No case keeps a needed chunk failing for longer than `EFS_WAIT_B_MS`. A fix adds one, with a smaller `EFS_WAIT_B_MS` at compile time.

## 4. The failing case on devel

`tests/test_flush_foreign_put_fail.py`, in NOT_WIRED of `tests/test_make_test_recipe.py` (to be wired with the fix).
- **Real:** `efs_dcache_flush_ino`, `dcache_flush_ino_pass`, `flush_pipe_*`, `dcache_flush_complete`, `dcache_flush_keep`, `put_window.c`, `progress.c`.
- **Stubbed:** a 4-chunk cache, the take (it opens the window, then marks clean), the upload pool (a landed upload enters the REPORT set), and atomic landed and in-flight arrays. A background thread is the other flusher. Python 3.9 parses it.
- **Overrides:** `WRITER_TEST_SOURCE` and `PUT_WINDOW_SOURCE` replace the sources. The hooks name no step of devel's flush (the n-th wait, the first take after a wait), so a rule sketch runs the same cases.

| case | what happens | devel `9ade1e880` | sketch |
|---|---|---|---|
| a | X's background upload fails after pass 1, before the wait looks | rc 0, REPORT 3/4, X dirty: **FAIL** | rc 0, 4/4: PASS |
| b | it fails during pass 1 | rc 0, 3/4: **FAIL** | PASS |
| c | it fails during the wait, X taken again before pass 2 | rc 0, 3/4, X in a new window: **FAIL** | PASS |
| d | control: it lands | rc 0, 4/4: PASS | PASS |
| e | K171: a thread rewrites chunk Y nonstop, a window always open, caller deadline 300 ms | rc -13 (BUSY), 4/4: **FAIL** | rc 0, 4/4: PASS |
| f | control: X is the only chunk not landed, its upload lands just before the first wait looks | rc 0, 4/4: PASS | PASS |
| g | as f, but that upload fails | rc 0, 3/4, X dirty: **FAIL** | PASS |

Cases f and g were added after a review of the first sketch: its wait answered "none open" first, so in f it returned `EIO` although X had landed. The mutant of that order is in section 3.

Runs on the Mac with Apple clang, `tsan_warnings=0` in every run (a–e first; a–g again after the review, plain, tsan and asan, same verdicts):
- devel: plain, repeated;
- devel: `EFS_TEST_TSAN=1`, twice;
- sketch: plain and `EFS_TEST_TSAN=1`.

The earlier a–d runs under ASan were also clean.

On nuc (gcc 14.3.1, Python 3.12; tree `3b31d109b`, its `src/` equal to devel), the same:
- devel: plain, `EFS_TEST_TSAN=1` and `EFS_TEST_SANITIZE=1` (asan) each fail a, b, c and e and pass d, with `tsan_warnings=0`;
- sketch: passes plain and under tsan, mutants 5/5 killed.

That nuc run (r30) predates cases f and g. The seven-case set ran again on nuc as r31, at harness `47bdcfb81` (load 1.27):
- devel: plain, tsan and asan each fail a, b, c, e and g and pass d and f, with `tsan_warnings=0`;
- sketch: passes plain, tsan and asan, mutants 5/5 killed.

The first r31 attempt, at `14bd4b6e2`, failed under asan with a leak in the harness's dirty-list stub, which allocated a list when nothing was dirty (cases f, g). The stub now returns none, as write.c does.

Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r31-harness` (9 files), SHA256SUMS `096b41ff5bb1ec03212e0ff8c4f20b44593a539281c9b39a2ef6706423673891`.

Raw: `r30-harness` in the r29 archive (section 1).

Run:
```
python3 tests/test_flush_foreign_put_fail.py                        # devel: fails a b c e g
python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants # sketch: passes; 5/5 mutants killed
```
The sketch replaces `efs_dcache_flush_ino` in a temporary copy of `write.c`. It adds `dcache_flush_needed_pass`, and adds `put_win_close_count` and `put_win_wait_close` to a copy of `put_window.c`. The entry walk (`dcache_entry_needs`) and the landed sequence (`dcache_landed_seq`) are modelled in the harness, because they read cache entries that the harness stubs.

## 5. Readback from a second mount after the failed close() (item 6)

The driver mounts the same file system a second time, on node 2, at the start of the run. After the writer stops and closes its own descriptor (the failed `close()` calls on the main thread came before), it reads the file there: `stat()` size and every byte, compared with the writer's last image.

- All 6 runs (shapes 1 and 2, 30 failed `close()` calls): size 8,519,680 on both mounts, every byte equal on both (`verify`, `verify2` in `result.json`).
- This shows the final content only: the writer's own successful `close()` came before the readback and flushes everything. It does not show that the bytes written before each failed `close()` were stored when it returned. That the `EIO` is false rests on harness case e and the reading in section 2.
- Not done: a read after a fresh mount of the first node (no unmount between the failed calls and the readback).

## 6. Functions a fix would edit, against `claude/k236-finish` at `710d809b0`

**A fix** (by name):
- `src/client/write.c`:
  - `efs_dcache_flush_ino`: rewritten as the loop above.
  - New `dcache_flush_needed_pass`. It replaces the use of `dcache_flush_ino_pass(ino, 0)` in the flush. `dcache_flush_ino_pass` stays for `efs_dcache_flush_pressure_ino`.
  - New `dcache_entry_needs`: a walk like `dcache_dirty_cis_of`, plus the chunks of the inode's open windows.
  - New `dcache_landed_seq` (`object_seq` under the slot mutex).
  - `dcache_flush_keep`: the `dcache-put-redirty` line.
  - The capture of the entry set (section 2): if it is a per-shard list of unpublished entries, its link and unlink in the take (`dcache_steal_dirty_budgeted`), in `dcache_flush_keep` and in the landing (`dcache_put_now_budgeted`'s record). k236 edits none of these by name, but `steal_and_put` calls the take.
  - `efs_dcache_flush_all` and `report_dirty_ino_run` call the flush unchanged.
- `src/client/put_window.c`, `put_window.h`:
  - `put_win_close` (the close count);
  - new `put_win_wait_close`;
  - new lister of the inode's open window chunks;
  - `put_win_wait` removed, together with its scoped renewal in `put_win_look_locked` and `put_win_wait_range` (the reader's range wait stays).
- Tests and documents:
  - `tests/test_put_window_interface.c` and `tests/test_put_window_deadline.py` (the cases of `put_win_wait` move to the new wait);
  - `pool_mutants.py` (the two mutants above);
  - wire `tests/test_flush_foreign_put_fail.py`;
  - `src/client/README.md` (the put window contract);
  - `docs/how-it-works/write-path-map.md`.

**`claude/k236-finish`** (`git diff devel...claude/k236-finish -- src/client/write.c`, read only) edits in `write.c`:
- `struct dcache_ent` (a delegation-grant field) and `struct chunk_put_job` (a reclaim-take flag and its rc);
- `dcache_reclaim_main`: it no longer takes chunks on its own thread through a `flush_pipe`, but claims them and hands each to a pool worker;
- `chunk_put_worker` and the new `steal_and_put`;
- `put_pool_run`, `put_pool_thread`, `put_pool_ensure`, the new `put_pool_pick`;
- `report_dirty_ino_run`, `report_replay_snapshot`, `stale_repull_replay`;
- the publication, putid and identity functions.

It does not touch `put_window.c`.

**Both touch:** none of the same functions.
- Both edit `write.c`.
- The fix needs no new field in `struct dcache_ent`, which k236 edits.
- `report_dirty_ino_run` calls the flush in both, but neither branch changes that call.

The interaction is by meaning, not text. On k236 the reclaim thread's takes run in pool workers (`steal_and_put` → `dcache_flush_complete`), which are still flushers without the file's append lock. So K249 holds there too (that session's reading, on K249), and the rule covers them as it does any other flusher: it reads `object_seq` and windows, not who flushes.

## A mounted case of K249 with no change under `src/`

None isolates a background upload. The existing hooks fail every upload alike:
- `EFS_FAULT_PUT_BUSY_FILE` (`src/server/put_upload.c`, EFS_FAULTS builds): one member answers every fragment upload BUSY while a file exists;
- a small member quota fails every upload with QUOTA.

Either way the flush's own uploads in pass 1 fail too, so `fsync()` returns an error, not 0. A false 0 needs the failure to land on another flusher's chunk inside pass 1 while the flush's own uploads succeed, or, with nothing else to upload, in the microseconds between pass 1 and the wait's look. Neither hook can aim at that. Nothing was added or run.

## Limits and what is owed
- The rule is shown on a sketch over stubs, not on a mounted client. The mounted case of K249 is still owed.
- By reading only:
  - that `object_seq` is raised by every landed upload of the chunk (including a superseded one, `dcache_snapshot_committed_after`);
  - that a delta image's landing implies its base is stored (K225's chain);
  - that a dropped entry (truncate, remove) needs nothing.

  A fix reads each again.
- The D64 timer is not pinned by a case (section 3).
- The r29 series ran at load 5.8–12.2 from its own back-to-back runs; its times are from a loaded host (section 1).
