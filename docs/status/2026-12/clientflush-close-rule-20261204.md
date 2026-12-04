# The flush of fsync() and close(): a rule tied to the bytes present at entry (Dec 4, design note for K171 and K249)

**Purpose.** This is the design note that K171 (`close()` beside a nonstop rewriter returns a false EIO) and [K249](../k/K249.md) (`fsync()` and `close()` return 0 while a chunk written before the call is not stored) wait for. It proposes one rule for the wait of the flush that `fsync()` and `close()` run. The rule must pass both failing cases. No fix is built: a fix waits for the coordinator's go on this note. No change under `src/`.

**Verdict.**
- Shape 2 is explained by measurement (see the first section).
- Picked rule: the flush waits until every chunk that was dirty or uploading when the call entered has a landed upload of an image that holds those bytes. It sends again itself any of those chunks that a failed upload left dirty. It neither waits for nor counts uploads of later bytes.
- Evidence for the rule:
  - The red harness `tests/test_flush_foreign_put_fail.py` fails on devel in four of five cases: three false 0s (K249), one false error (K171), and the control passes.
  - Under a sketch of the rule all five pass, and five mutants of the rule are all killed.
- Not run: a mounted case of the rule (there is no fix to mount).

**Source.** Branch `claude/client-flush-p4`, cut from devel `9ade1e880`. Its `src/` equals `9ade1e880`. Commits:
- `61ed83d07`: harness;
- `f73c29c8b`: driver;
- `ae30d3e26`: harness case e and the sketch;
- `fd81d67a7`: mutants and write-path-map.

Devel has since moved to `88fbcd5c8`, which changed documents only (wave 270, K249).

## 1. Shape 2: why fsync() returns 0 where close() of the same descriptor fails

SHAPE2

## 2. The rule

### What today's rule does (devel `9ade1e880`, `efs_dcache_flush_ino`, `src/client/write.c`)
1. Pass 1 (`dcache_flush_ino_pass`): list the inode's dirty chunks once (`dcache_dirty_cis_of`), take each, upload it, and drain.
2. `put_win_wait(ino, 8000)`: wait while any upload window of the inode is open. Windows open at entry renew a wait scope; later ones keep it waiting without renewing it. It ends BUSY `EFS_WAIT_B_MS` (30 s) after the last progress of an entry window.
3. Pass 2: only if the wait returned 1.

It fails in both directions:
- **K171 (a false EIO).** A writer that never stops keeps a window of later bytes open, so the wait never sees none open and ends BUSY. `close()` gets `EIO` although every byte written before it landed: the readback from a second mount is equal (section 5).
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
- (iii) Otherwise, wait for a window of the inode to close (`put_win_wait_close(ino, seen)`, where `seen` is a close count read before (i)), then go to (i).

Windows of later bytes are neither waited for as a set nor counted. A close only makes the flush look again. A needed chunk whose upload of later bytes lands is done, because those later snapshots also hold the entry bytes.

**When it fails (D64).**
- It returns `EFS_ERR_BUSY` when no needed chunk has landed for `EFS_WAIT_B_MS` (30 s), counted from the start or from the last landing.
- It returns at the caller's deadline when there is one.
- It returns an upload's own error from step (i): QUOTA, IO, and so on, as `dcache_flush_ino_pass` does today.
- There is no fixed total: a rewriter whose uploads keep landing lets every needed chunk finish.
- A needed chunk that is neither dirty nor in a window, and not landed, cannot happen by reading. The sketch returns `EFS_ERR_IO` there, not 0.

**Cost.**
- `write()`: none. The rule only reads entries, under the slot mutexes that the entry walk and the take already use. No lock, sleep or bound is added to the write path.
- An upload: one counter increment in `put_win_close`, under `put_win_mu`, which it already holds.
- The flush: the entry walk costs the inode's dirty list (as `dcache_dirty_cis_of` today) plus the inode's open windows (one walk of the window list under `put_win_mu`, as the wait does today).
- No raised bound or budget. The 8 s bound of an unscoped wait stays as it is.

**The two cases the old wait protected still hold.**
1. *A failed upload sent again.* A chunk in the entry set whose upload fails is dirty again. Step (i) takes it and uploads it, or another flusher has taken it, in which case the flush waits for that window, and `object_seq` decides. This is harness cases a and b (it fails before or during the flush's own pass) and case c (it fails during the wait, and another flusher takes it again).
2. *A dirty chunk taken under pressure during the wait.* It was dirty at entry, so its need is a snapshot after entry. The pressure flusher's snapshot is one, so the flush waits for its window. If that upload fails, the chunk is dirty again and (i) takes it.

**Both failing cases.** The rule passes K249 (cases a, b, c) and K171 (case e: a writer rewrites a needed chunk nonstop, a window always open, and the flush ends 0 when an image at or past the need lands).

## 3. Mutants

- **'window: done once the entry windows are'** and **'window: a later window renews it'** (`scripts/evidence/k171/pool_mutants.py`, `put_window.c` `put_win_look_locked`): the flush stops calling `put_win_wait`. The inode-wide wait has no other caller (`put_win_wait` is only called from `efs_dcache_flush_ino`; readers call `efs_dcache_put_win_wait`), so a fix removes `put_win_wait` and the scoped renewal that only it uses.
  - 'a later window renews it' becomes moot, because no scoped caller is left (a reader has no wait scope, as piece 3 recorded), and is removed with that code.
  - 'done once the entry windows are' stays, against the reader's range wait (`test_put_window_deadline` reader cases).
- **New mutants, which pin the new rule** (`scripts/evidence/clientflush/flush_rule_sketch.py --mutants`, Mac, all killed):

| mutant | killed by |
|---|---|
| set: taken again each round (chases later bytes) | e |
| set: an in-flight chunk left out (dirty ones only) | a, b, c |
| need: not raised for a dirty chunk | c, d, e |
| pass: a needed dirty chunk is not uploaded again (wait only) | c, d, e |
| done: when no window is open, landed or not | a, b |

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

Runs, all on the Mac with Apple clang, `tsan_warnings=0` in every run:
- devel: plain, repeated;
- devel: `EFS_TEST_TSAN=1`, twice;
- sketch: plain and `EFS_TEST_TSAN=1`.

The earlier a–d runs under ASan were also clean.

Not run on a gcc host.

Run:
```
python3 tests/test_flush_foreign_put_fail.py                        # devel: fails a b c e
python3 scripts/evidence/clientflush/flush_rule_sketch.py --mutants # sketch: passes; 5/5 mutants killed
```
The sketch replaces `efs_dcache_flush_ino` in a temporary copy of `write.c`. It adds `dcache_flush_needed_pass`, and adds `put_win_close_count` and `put_win_wait_close` to a copy of `put_window.c`. The entry walk (`dcache_entry_needs`) and the landed sequence (`dcache_landed_seq`) are modelled in the harness, because they read cache entries that the harness stubs.

## 5. Readback from a second mount after the failed close() (item 6)

SECONDMOUNT

## 6. Functions a fix would edit, against `claude/k236-finish` at `710d809b0`

**A fix** (by name):
- `src/client/write.c`:
  - `efs_dcache_flush_ino`: rewritten as the loop above.
  - New `dcache_flush_needed_pass`. It replaces the use of `dcache_flush_ino_pass(ino, 0)` in the flush. `dcache_flush_ino_pass` stays for `efs_dcache_flush_pressure_ino`.
  - New `dcache_entry_needs`: a walk like `dcache_dirty_cis_of`, plus the chunks of the inode's open windows.
  - New `dcache_landed_seq` (`object_seq` under the slot mutex).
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

## Limits and what is owed
- The rule is shown on a sketch over stubs, not on a mounted client. The mounted case of K249 is still owed.
- By reading only:
  - that `object_seq` is raised by every landed upload of the chunk (including a superseded one, `dcache_snapshot_committed_after`);
  - that a delta image's landing implies its base is stored (K225's chain);
  - that a dropped entry (truncate, remove) needs nothing.

  A fix reads each again.
- The D64 timer is not pinned by a case (section 3).
- The harness ran on the Mac only (Apple clang); not on a gcc host.
