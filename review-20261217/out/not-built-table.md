# Not-built rows: one table for fable

Devel head `e34ed47b9`. State and Blocks alpha are read from `docs/status/k/<row>.md` on devel. Verdicts are mine, for the Owed line only; fable rules the states. No state is changed.

Name search used for every row: `git log e34ed47b9 --oneline -E --grep='(^|[^[:alnum:]])K(N|0N)([^[:alnum:]]|$)'`, with N the row number without zeros.

## Table

| Row | State (devel) | Blocks alpha (devel) | Verdict | What is built (commit) | What is not built | Command and output on this page |
|---|---|---|---|---|---|---|
| K020 | VERIFIED | yes | Not built (both readings) | `9bc1d4512`, merge `5a09fd938`: B5 geometry and full-member behaviour (Codex's citation) | Real-host capacity and protection-debt acceptance; the only record is loopback PASS and real-host NOTRUN in `bd067f9e1` | `git log e34ed47b9 --oneline -E --grep=...K20...` gives 1 commit: `bd067f9e1 B1-B5 evidence: loopback PASS on xorinox, two defects fixed, real-host NOTRUN`. Command with `--grep='real-host'` gives the same single note |
| K376 | OPEN | yes | Not built (both readings) | Nothing in src. `27dd242a6` ("K376 truncate stamps the client clock") changes three docs files only | Send 0 so the member stamps its own clock; red-before with a faked process clock; plan line | Name search: 6 commits. `--grep='^fix'`: 0. `git grep -n K376 e34ed47b9 -- src`: no output |
| K399 | OPEN | yes | Not built (both readings) | Design and opening notes only: `6ec80ace0` (opened), `7be6d4869` (sighting and design questions), `1bef4184c` (check-quorum design merge), `03ca53687` (archive note) | Red-before unit in `tests/test_raft.c`; mounted face; fix and effect on K367 | Name search: 4 commits, the four above. `--grep='^fix'`: 0. `--grep='red-before'`: 0 |
| K036 | VERIFIED | **no** | Not built (both readings) | `e8d25cc22` (efsd: K36 verified recovery after an unclean stop), `0f0a79eac`, `fc3af9169` (merge), `9124398ea`, `73b759e8a` (tests and docs) | One verification pass; distinct-host gate. Codex: `src/server/recovery.c` still runs physical then reference verification (Codex's citation, not re-read here) | Name search: 43 commits. `--grep='one pass' --grep='twice'`: 0 |
| K374 | OPEN | yes | Design only (partly built) | Design and conditions, docs only: `1f5ad1eba` (B plus write age design; `git show --stat` shows one docs file and two binary docs), `2b699e156` (conditions a-e), `043f62a0e` (per-chunk write time design), `5ca00bfd8` (residual directions) | Product code for B plus write age; red-before; ASan acceptance; plan case | Name search: 21 commits. `--grep='^fix'`: 0 |
| K012 | VERIFIED | yes | Partly built | `d7ea6b00a` (exclusive-create retention across verified transfer), `f46186655` (k106_accept_starved names unique per mount), `a9d89e2f0` and `88bcc6bb8` (qualification and rerun records) | Separate-host, physical-loss, stopped-voter and accept-starvation combinations (NOTRUN, per the Owed) | Name search: 12 commits, first lines `f92110e86`, `88bcc6bb8`, `a9d89e2f0`, `e20f415bc`. All four built commits are ancestors of devel |
| K219 | VERIFIED | yes | Partly built | `7cc5c4329` (fix: an append whose reservation or cleanup the 5 s scan aborted is run again, not EIO; `src/server/raft_host.c`), `465054789` (test cases), `97a764cc1` (wave 190 record) | A PREPARE accepted after its recorded ABORT and the plain-decide cleanup, release, abandon and fence paths. `456282ce6` says the late PREPAREs are accepted, explained by reading only | Name search: 35 commits. `--grep='late PREPARE'`: 1 commit, `456282ce6` |
| K118 | VERIFIED | **no** | Partly built | `09e54f897` (port(w123): local fragment rebuild takes the wire path's fresh authority; `src/server/raft_host.c`), `105a97375` (one-host harness; `scripts/evidence/k118/local_rebuild.py`), `c518bc8d4` (wave 79 rows) | Non-default chunk-size geometry (INVAL until a client PUT); fenced local PUT; a live run. The refusal controls in `tests/test_rebuild_local_authority.py` are stubbed (Codex's citation) | Name search: 2 commits (`105a97375`, `c518bc8d4`). `--grep='INVAL' --grep='leads'`: 0 |
| K174 | VERIFIED | yes | Rename part built; residual not built (see the K174 section) | `acc5047f0` (rename leaves no REPORT mark; ancestor of devel), `tests/test_renamed_truncate_live.py` (test-long reproducer) | `efs_wb_pending` outside the unpublished-data predicate; the bench create marks an empty file the same way (not checked on devel) | Name search: 4 commits. `git log -S` / text search found `acc5047f0`; ancestor check: yes |

## K174 residual: what a program can see

Source facts on devel `e34ed47b9`:
- The predicate `efs_client_ino_has_unpublished_data` (`src/client/write.c:1727`) is the dirty set (`efs_client_ino_is_dirty_locked`) or a dcache pin (`efs_dcache_ino_pinned`). It does not call `efs_wb_pending`.
- Its getattr and read callers: `overlay_local_size` (`src/client/ops.c:1376`), the fstat path (`ops.c:1477`), the RPC inode adoption (`ops.c:1261`), read gating (`src/client/read.c:2431, 2555, 2583, 2612, 2621, 2776`), release (`src/client/efs_fuse/release.c:188`).
- `efs_wb_pending(ino)` (`src/client/efs_fuse/writeback.c:610`) is true while a write-back job is queued or in flight for the inode. It is used in `append.c:179` (combined with the predicate in `efs_ino_has_unpublished`), `append.c:1066` (stage gate), `append.c:1352` (idle publish: "only queued write-back jobs count as left"), and pool-wide in `main.c:68`, `release.c:82`.
- `efs_wb_enqueue_owned` (`writeback.c:480`) "blocks until the PUT has 2-of-3 fragment quorum"; the writer waits for its own job.
- The dirty mark for a landed PUT is set at `src/client/write.c:7354` (`efs_client_mark_chunk_dirty`) and `:7361` (ino), after the PUT lands.

What follows, per POSIX:
- In the window where a write-back job for the inode is queued or in flight and neither the dirty set nor a dcache pin is set, the overlay and read gates do not see the pending bytes. A `stat()` on the same mount returns the RPC size, which lacks the in-flight extension, and a `read()` gates on the RPC view.
- `write()` has not returned in that window. POSIX lets a `stat()` or `read()` concurrent with an unreturned `write()` see the size before or after it. No POSIX requirement is broken in that window.
- After `write()` returns, the job is done (the enqueue waits) and the dirty mark is set at write.c:7354, so the overlay applies again.
- Settled below ("K174 open points, settled from source"): neither open point produces a window after `write()` returns.


Errno and bytes: no errno is involved in the window as read; the observable is a size (and mtime) that is older than an unreturned write, and possibly a truncate from another mount. I did not run anything.

Register search:
- K rows (`docs/status/k`): only `K174.md` names `efs_wb_pending`.
- `docs/status/decisions.md`: no decision names the write-back queue. Related: K286 ("Option 1: stored size": another mount's `stat()` reports the stored size and mtime, matching its `read()`), K285, and K188 (a reader holding its own unpublished data), which cross-references K174.
- The POSIX limits page: I searched `docs/using/alpha-1.0-posix.md` and found no P-row about write-back pending or stat during an in-flight write. I did not find the P-row numbering on this page in the time spent; the limits rows named in other K rows (P23, P25, P27, P28) are not re-read here.

Verdict on the residual: within K174's Owed, which names this exact item ("`efs_wb_pending` is not counted by the unpublished-data check (untraced)"). It is not a new row on the evidence read, unless the two open questions above show a post-return window. Those would need a row. Fable rules.

## Notes
- Codex's pin `4a05f903d` is not an ancestor of devel; every commit cited in the table is an ancestor of devel (checked by `merge-base --is-ancestor`).
- K036 and K118 are blocks-no. They are in the table because the tech lead asked for the nine rows.
- My earlier verdicts changed: K012 and K219 and K118 to partly built; K374 to design only. See `not-built-compare.md` (`fa64f4c0a`).
- Not checked: diffs behind each merge; whether the Codex citations for K036 and K118 hold (I did not re-read those lines); the bench create half of K174.

## K174 open points, settled from source

Both points were traced on devel `e34ed47b9`. Line numbers are from that tree.

### 1. Can a queued write-back job outlive its write()?
No. `write()` waits for the job, and every queued job runs.
- Callers: `src/client/efs_fuse/write.c:463` (`efs_fuse_write_store`) and `:916` (write_buf loop) call `efs_wb_enqueue_owned`, and return its rc.
- `efs_wb_enqueue_owned` (`writeback.c:480`): early returns at `:526` happen before the job is queued ("not enqueued"). Once queued (`:540`), the caller runs `while (!done) pthread_cond_wait(...)` (`:554`) and returns `job_rc`. There is no exit from that wait.
- The worker (`efs_wb_thread`) runs `efs_client_write_no_replicate` (`:360`), then sets `*job.done = 1` (`:378`). On shutdown it exits only when the queue is empty (`:274`), so queued jobs are drained, not dropped.
- So `efs_wb_pending(ino)` is true only while a `write()` on that inode is in progress. The `append.c:1352` "left" check (idle publish) counts jobs of writes still in progress; it does not see orphaned jobs.
- The comment at `writeback.c:480` ("Blocks until the PUT has 2-of-3 fragment quorum") is stale in one way: the worker does not check the upload rc (see point 2), so the write returns OK.

### 2. Is the job's body pinned in dcache while in flight?
Yes, once it is stored. The body is not pinned before it is stored.
Trace (`write.c`):
- `efs_client_write_no_replicate` (`:13526`) → `write_chunks_no_replicate` (`:13558`) → `put_pool_run` → `chunk_put_worker` (`:13439`).
- `chunk_put_worker` marks `job->deferred = 1` (`:13458`) and calls `dcache_try_patch_run` (`:13459`) with the job's copy of the bytes. Failure there records a loss and returns EIO (`:13462`).
- `dcache_try_patch_run` (`:8671`) stores the bytes through `dcache_store_full_chunk` (`:8621`), `dcache_patch` (`:8412`) or `dcache_load_and_patch`. The stored entry is dirty and pinned: `dcache_pin_add` at `:8437` ("keeps dirty ⟹ pinned") and at `:8791`.
- After the store, `chunk_put_worker` calls `steal_and_put(job)` (tail, after `:13470`) and sets `job->rc = EFS_OK` whatever the upload returns (K252 comment). So the PUT attempt runs inside `write()`. A failed upload leaves the chunk dirty and pinned.
- After the PUT loop, `write_chunks_no_replicate` grows the export size under `idx_mu` and calls `efs_client_mark_ino_dirty(ino)` (`:13618`), then returns.

### What a program can see
- Before the store (bytes only in the job's copy): `efs_client_ino_has_unpublished_data` is false for the inode's dirty set and pins, and `efs_wb_pending` is true. A `stat()` returns the RPC size. This is inside a `write()` that has not returned.
- After the store and before the export size grows and the ino mark is set (`:13600` to `:13618`): the pin is set, so the overlay applies, but it reads the export size, which does not yet include the write. A `stat()` can return the pre-write size for bytes beyond the old end. This is also inside an unreturned `write()`.
- After `write()` returns: the export size includes the write, the ino mark is set (`:13618`), and the chunk is dirty and pinned. The overlay and the read gates see the write. No post-return window found.
- POSIX: a concurrent `stat()` or `read()` may see either state while `write()` has not returned. After return, the next `stat()` and `read()` must show the written bytes. The source gives that after return.

### Limits and what I did not check
- `mark_ino_dirty` (`write.c:1799`) returns early if `g_client.meta_batch` is zero. I did not check when `meta_batch` is zero. If it is, the ino mark is skipped; the pinned dirty chunk still keeps the predicate true, so the conclusion above holds for the chunk path.
- Nothing was run. Everything here is from reading the source.
- Not checked: whether the pin is released after a successful PUT (`steal_and_put`), which would matter for a later stat().

### POSIX limits page
- The page is `docs/using/alpha-1.0-posix.md` (devel `e34ed47b9`). No row names `efs_wb_pending`, the write-back queue, or a `stat()` after `write()` has returned.
- Nearest row: **P27** (K262, "`read()` and `write()` on one mount are atomic per FUSE request"). It covers a concurrent `read()` during a `write()` on one mount, per FUSE request, and says "a concurrent `read()` can return the bytes of the first requests only". The in-flight window above falls under P27's scope.
- **P21** (K236) is cross-mount (`write()` seen by another mount), not this mount.
- **P10** (unpublished buffered writes lost on death) is unrelated.

### Verdict on the residual
- The two open points do not produce a post-return window on the source read. The residual is the concurrent case inside `write()`, which P27 already describes as a limit, so on this evidence it does not need a new row.
- Stated as an open point for fable: the `meta_batch` check, and whether the pin survives a successful PUT for a later `stat()`.
