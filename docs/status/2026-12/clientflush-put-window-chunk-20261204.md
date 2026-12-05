# clientflush piece 2: a read() waits only for the uploads of the chunks it reads (Dec 4)

Purpose: remove a serial wait in the client's read path (coordinator's review of serial waits, session `clientflush`, piece 2). Performance work; does not block alpha 1.0. Verdict for the piece: **PASS** on the counted case and the mounted checks on nuc; the gate is the coordinator's.

Branch `claude/client-flush-p2`, cut from devel `f27326313`. Code commit `a354d4e2a`; the red test `719305a2a` before it. Piece 1 (`claude/client-flush-waits-4ad55b`) is not in this branch.

## In POSIX terms

`read()` or `pread()` of a file on the mount, while the same client is uploading other chunks of that file (a `write()` filled them, a flush or the cache pressure sends them):

- **devel `f27326313`:** the call waits until every upload of the file that was in flight when it started has ended, whatever chunks they carry. That is at most 8 s (the reader's bound); then the call returns -1 `EBUSY`. Measured (series 1 below): `pread(fd, buf, 4096, 0)` of a chunk written and published before the uploads began took up to 3.98 s and 5.07 s. Once it returned -1 `EBUSY` after about 8 s; the client logged `efs-fuse read: resource busy (efs_rc=-13) ino=4097 off=0 len=4096`.
- **branch:** the call waits only for uploads of the chunks its byte range touches. The same `pread()` took at most 14 ms, and no call failed.
- **Unchanged:** a read of a chunk whose full-image upload is in flight still waits for that upload. Until the upload lands, the body is in no place a reader looks (the map has no row), and the read would return zeros (`writev_readv_chunk_straddle`, Oct 1). `fsync()` and `close()` (`efs_dcache_flush_ino` → `put_win_wait`) and the idle REPORT ask (`put_win_busy`) still wait for or see the windows of every chunk of the file.

## The change

`src/client/put_window.c`, `put_window.h`:
- A window records its chunk: `put_win_open(ino, ci)`.
- A close ends the window of its own chunk (`put_win_close(ino, ci)`, matched with the inode and the wait record as before).
- `efs_dcache_put_win_wait(ino, cs, offset, size)` waits for the windows whose chunk lies in `[offset / cs, (offset + size - 1) / cs]`; with `cs` or `size` 0, for every chunk.
- `put_win_look_locked` skips the other chunks' windows with the same test as other inodes'. They are not counted, and their closes and their openers' progress do not renew the reader's wait (K171).
- First-come order, the bound and the lock-free fast path (`put_win_total` 0) are as before.

Call lines (argument changes only):
- `src/client/read.c`: `efs_client_read_refs` passes `(ino, cs, offset, size)`; `client_read_run` passes `(ino, data_chunk_size(), offset, size)`. Both had the range at hand; nothing else in the file changed.
- `src/client/write.c`, the 2 openers and the 9 closers, every one with the chunk in scope:
  - `dcache_steal_dirty_budgeted` (`ci`: 1 open, 3 closes);
  - `dcache_flush_slot_inner_budgeted` (`ci = e->ci`: 1 open, 4 closes);
  - `flush_pipe_add` (`ci`: 1 close);
  - `dcache_flush_complete` (`job->ci`: 1 close).

  These four functions are not named in the brief; only their call arguments changed.

Every opener names its chunk, so no window "covers all chunks"; the cover-all case exists on the waiting side only (`put_win_wait`, and a reader with `cs` or `size` 0).

Not changed, by reading:
- **Prefetch (`prefetch_ahead`)** never waited for windows, on devel either. A new chunk under a full-image upload has no map row, so it is skipped. A published chunk being overwritten still has its old row, so prefetch can fetch the old body; whether that body is served rests on the read cache's generation check, not on the window. Not run: a sequential reader with read-ahead over chunks being overwritten.
- **A read's own bytes** come only from the requested range.
- **A window opened after a read's wait started** was not waited for before either.

## Count: the failing case first

`tests/test_put_window_chunk.py` links the real `put_window.c` and `progress.c`. It makes every call with the argument text cut from its real call line (the 2 openers, 9 closers and 2 reader lines), so the same file runs on any tree. A read counts as waited when it returns non-zero under a 30 ms RPC deadline.

| count | devel `f27326313` (Mac and nuc) | branch `a354d4e2a` |
|---|---|---|
| read of chunk 0 or chunks 4-5 while a window of chunk 3 of the inode is open, per opener and reader line | **8 of 8 waited** | **0 of 8** |
| read of chunk 3, of one byte into it, of its last byte, of chunks 0-7 | 16 of 16 waited | 16 of 16 waited |
| read ending exactly at chunk 3's first byte, read of another inode | 4 waited | 0 |
| windows of chunks 3 and 4, each of the 9 closer lines closes chunk 4: read of chunk 3 still waits | 9 of 9 | 9 of 9 |
| same, read of chunk 4 | **9 waited** | **0** |
| `put_win_wait` and `put_win_busy` see a window of chunk 3 | 8 of 8 | 8 of 8 |

Mutants (`scripts/evidence/clientflush/put_window_mutants.py`; the tree is not touched): **9 of 9 killed**.
- The overlap test always false, which is the brief's mutant.
- The overlap test on the inode only, which is devel.
- The last chunk excluded.
- A close that ignores the chunk.
- The reader's range from its first byte only.
- The steal opening chunk 0.
- The completion closing chunk 0.
- Each `read.c` line with no range.

## Measured on nuc

nuc (16 cores, Rocky, slow disk), three members and one mount from the tree under test, TCP, `scripts/evidence/clientflush/read_beside_put.py 10`.

Setup:
- The file's chunk 0 is written, `fsync()`ed and closed.
- For 10 s one thread writes new chunks from chunk 1 on, and one thread calls `pread(fd, buf, 4096, 0)` in a loop, comparing every byte.
- Then 20 rounds of the posix case `writev_readv_chunk_straddle` run on the mount.
- `--idle`: the reader alone.
- devel tree `f27326313` and branch tree, built from `git archive` on nuc, alternated; `uptime` and a process check before each run.

**Series 1** (driver `674646cc3`: the writer `pwrite()`s 1 MiB runs as fast as it can, 511 MiB, so its uploads are in flight in bursts):

| run | load (1 min) | reads | failed | longest read | mismatch | straddle |
|---|---|---|---|---|---|---|
| devel 1 | 4.5 | 84,286 | 0 | **3,982.7 ms** | 0 | 20/20 |
| branch 1 | 4.8 | 46,568 | 0 | 13.5 ms | 0 | 20/20 |
| devel 2 | 5.8 | 32,510 | 0 | **5,072.5 ms** | 0 | 20/20 |
| branch 2 | 6.5 | 70,351 | 0 | 13.9 ms | 0 | 20/20 |
| devel 3 | 6.6 | (ended) | **1: `EBUSY` after about 8 s** | | | |
| branch 3 | 5.5 | 48,107 | 0 | 10.0 ms | 0 | 20/20 |

Median per read 0.007-0.008 ms in every run. Driver `674646cc3` stopped at the first failed read; the later driver counts failures instead.

**Series 2** (driver `992b189d2`: the writer `fsync()`s each 1 MiB run, about 170 MiB in 10 s, so uploads are in flight through the whole window):

| run | load | reads in 10 s | failed | median | p99 | longest | mismatch | straddle |
|---|---|---|---|---|---|---|---|---|
| devel 1 | 2.3 | 745,592 | 0 | 0.007 ms | 0.014 ms | **49.5 ms** | 0 | 20/20 |
| branch 1 | 3.0 | 1,133,725 | 0 | 0.007 ms | 0.020 ms | 1.6 ms | 0 | 20/20 |
| devel 2 | 3.5 | 719,493 | 0 | 0.007 ms | 0.015 ms | **60.3 ms** | 0 | 20/20 |
| branch 2 | 3.9 | 1,039,263 | 0 | 0.008 ms | 0.022 ms | 5.5 ms | 0 | 20/20 |
| devel 3 | 4.4 | 676,429 | 0 | 0.007 ms | 0.017 ms | **64.8 ms** | 0 | 20/20 |
| branch 3 | 4.1 | 995,370 | 0 | 0.008 ms | 0.023 ms | 0.7 ms | 0 | 20/20 |
| devel idle | 4.3 | 1,084,278 | 0 | 0.008 ms | 0.014 ms | 0.4 ms | 0 | |
| branch idle | 3.5 | 1,103,011 | 0 | 0.008 ms | 0.013 ms | 0.9 ms | 0 | |

**Series 3** (driver `dd36f77b8`, as series 2, which also counts reads over 1 ms and their total time):

| run | load | reads in 10 s | failed | median | longest | reads over 1 ms | their total | mismatch | straddle |
|---|---|---|---|---|---|---|---|---|---|
| devel 1 | 2.5 | 739,315 | 0 | 0.007 ms | 78.3 ms | **171** | **4.17 s** | 0 | 20/20 |
| branch 1 | 3.1 | 1,073,440 | 0 | 0.008 ms | 1.0 ms | 1 | 0.001 s | 0 | 20/20 |
| devel 2 | 4.3 | 696,389 | 0 | 0.007 ms | 52.9 ms | **170** | **4.09 s** | 0 | 20/20 |
| branch 2 | 4.3 | 1,019,321 | 0 | 0.008 ms | 1.2 ms | 1 | 0.001 s | 0 | 20/20 |
| devel 3 | 4.5 | 696,603 | 0 | 0.007 ms | 56.9 ms | **171** | **4.08 s** | 0 | 20/20 |
| branch 3 | 4.1 | 1,007,464 | 0 | 0.008 ms | 0.9 ms | 0 | 0 s | 0 | 20/20 |
| devel idle | 4.7 | 1,100,396 | 0 | 0.008 ms | 0.5 ms | 0 | 0 s | 0 | |
| branch idle | 4.1 | 1,105,139 | 0 | 0.008 ms | 0.4 ms | 0 | 0 s | 0 | |

On devel the reader waits once per writer `fsync()` (170-171 of them in each run, about 24 ms each). Those waits take about 4.1 s of the 10 s window. On the branch it waits for none of them.

What the numbers show:
- **The median does not move** (7-8 µs): most reads find no window open and take the lock-free path on both trees.
- **The waits are in the tail.** On devel a read of an untouched chunk waited once for every upload round of the other chunks. That is 170-171 waits of about 24 ms in 10 s, 4.1 s in all, up to 78 ms each while the uploads ran in step with `fsync()`. When they came in bursts it waited up to 5 s, and once it failed with `EBUSY`.
- **On the branch** the longest read was 0.7-14 ms, and it read 1.4 to 1.5 times as often in the same 10 s with the writer running (devel 0.68-0.75 M, branch 1.00-1.13 M; idle 1.08-1.10 M on both).
- **Correctness:** every byte read matched, and the straddle case passed 20 of 20 in every run with a writer, on both trees.

## Checks

On nuc, trees `p2dev` (devel `f27326313`) and `p2` (`a354d4e2a`):
- `make -j16 all` 0, `make -j16 efsd` 0, `make test-bins` 0 on both.
- `make -i test`: the same 8 failing commands on both trees, by name. They are the 8 recorded for devel `59e85ef68` on Dec 4: `test_k161_retained_create_parent`, `test_append_cohort`, `test_forward_once`, `test_report_session_apply`, `test_k190_cut`, `test_append_extent`, `test_append_prepare_batch`, `test_publication_persistence`.
- On `p2`, rc 0 each (the first script read `$?` after a command substitution, so its per-test codes are not counted; `p2own.sh` reran them):
  - `test_put_window_chunk`, `test_client_memory`, `test_k171_report_wait`, `test_put_window_callers`, `test_put_window_deadline`, `test_read_refs_window`;
  - `test_k185_read`, `test_read_failure_admission`, `test_k122_flush_direct`, `test_u1_owned_write`, `test_writer_fence_merge`;
  - `test_pressure_notifications`, `test_k170_open_flush`, `test_k171_reclaim_count`;
  - `./tests/test_put_window_interface`;
  - `gen_settings --check`.
- `sanitizer_check tsan` (11 entries: `put_window_interface`, `u1_owned_write`, the 7 `put_window_callers_*`, `k171_report_wait`, `k122_flush_direct`): PASS 11/0.
- `sanitizer_check asan`, the same entries and `client_memory`: PASS 12/0.
- With the committed `tests/budgets.tsv`: `test_make_test_recipe` 0. `put_window_mutants.py` under gcc: 9 of 9 killed.
- Mounted K190 and K171 tests (the list of piece 1b), rc 0 each: `test_k225_patched_image`, `test_k237_again_wait`, `test_k171_idle_kick`, `test_k201_mounted`, `test_k190_unmount_hold`, `test_k190_wave` (`none`, `lost`), `test_k190_dead_set` (`prepare-pwrite`, `commit`), `test_k190_split split-live`, `test_k171_exit_overwrite`, `test_k190_swept_base_live`, `test_k190_drain_wait`.

On the Mac at `e1e139174`: the 20 tests that slice a touched function or use the window, rc 0, and the mutants 9 of 9. The new test is single-threaded, so it has no sanitizer entry. `scripts/evidence/k171/pool_mutants.py` had five mutant texts updated to the new call lines (the two openers, the completion close, the two reader-wait lines in `put_window.c`). It was not run. One text in `scripts/evidence/k170/drain_scratch_mutants.py` already matched nothing on devel; it is left as it was.

Budget row for the new `make test` command (`tests/budgets.tsv`): 1.65 s, provisional. That is 1.25 × 1.32 s, the slowest of three rounds of eight copies at once on nuc (1.29-1.32 s, all rc 0). `test_make_test_recipe` passes on the Mac.

## Reproduction

1. `COPYFILE_DISABLE=1 git archive <ref> | gzip | ssh <host> 'mkdir -p <dir> && tar -xz -C <dir>'` for devel `f27326313` and for this branch.
2. In each tree: `make -j16 all efsd`.
3. The count on a devel tree: copy `tests/test_put_window_chunk.py` from this branch into it and run `python3 tests/test_put_window_chunk.py` (rc 1 and the counts above).
4. The mutants: `python3 scripts/evidence/clientflush/put_window_mutants.py [ROUNDS]` (rc 0 when every mutant is killed).
5. The timing: `TMPDIR=<run dir> python3 scripts/evidence/clientflush/read_beside_put.py 10` and `... 10 --idle` in each tree, alternated. It needs FUSE and free local ports, and it removes its work directory unless a byte mismatched (`--keep` keeps it).

Raw logs: nuc `$HOME/efs-artifacts/clientflush-20261204-r7/`. This includes the client log of the failed devel read (`measure1/p2dev-writer-3-load.log`) and the first driver's hang (`smoke-hang/`). That hang came from an earlier driver form (`1b060680e`) that rewrote the same 64 chunks without pause: a flush of the file waited for windows the writer kept opening and ended `EBUSY` every 40 s or so. The same form on the devel tree `f27326313` hangs the same way: 4 `dcache-flush-fail stage=put-window rc=-13` lines on the same cycle, plus one `read: resource busy` (`smoke-hang-devel/`). So it is devel behaviour under that load, not a change of this piece. It is a matter for the coordinator; K106 records `stage=put-window` only with a member halted. Later series use a writer that extends the file. The archive holds 113 files; its SHA256SUMS has sha256 `4973068623df1a85f4b6ef7caf35f15da02124af63641352b9171330d8e0f9e9`.

## Not verified

- Over RDMA, on a host that is not disk-bound, or with two mounts.
- A gate host. `test-long` and the full sanitizer lists.
- A reader of the chunk under upload, timed (the count shows that it waits).
- A sequential reader with read-ahead over chunks being overwritten (the runs read 4 KiB of chunk 0 while the file grows).
- Piece 1 together with this piece (separate branches). Piece 1 moves the base fetch inside the put-pool job, but the window still opens in the steal, so no interaction is expected; not run.
