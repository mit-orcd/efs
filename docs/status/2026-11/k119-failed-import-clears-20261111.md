# K119: a failed snapshot import ends in a state the member can leave (Task GE)

**Current state (Nov 12):** on branch `claude/task-ge-k119-977417`, five rounds, reviewed by the coordinator after rounds 1 to 4. Round 5: the load never deletes a mark, every import writes and syncs the mark before its first batch even when the member is already dirty, and a settle delete of an absent mark counts as cleared. A failed import is reported once by the pump. A failure before any store write (the local export, the open, the durable mark) is cleared: the apply block and the import veto are lifted and the member is an ordinary follower; no resync is requested, because the store is untouched and the leader's snapshot mode or log catches it up. Once the first batch may have been written the store may be partly at an image: a durable mark says so, `import_dirty` mirrors it, and applies, queries and elections stay off with a resync requested until a new image completes. The mark survives a restart; the group then comes up dirty with one resync. Round 3: the Raft core makes the snapshot record durable before an install returns, and a stale settle can no longer clear the mark. Round 4: an unreadable mark at attach is written (and synced) before the member goes live, so the next import cannot run unmarked; the pump judges a pending settle before it reports a failure. Unit cases in `tests/test_snap_import_pump.c` cover each path; the lanes of step 8 pass on nuc. Not run live with a real failed import. K119 is not edited here.

Linked item: K119 (OPEN, blocks alpha: no; this page changes no K row).

## Answers (file and line at devel `60c9fcdad`)

- **a. What puts an import in FAIL.** Only `host_snap_import_pass` (`src/server/raft_host.c:11149` to `11157` on devel): a flush error other than BUSY, `efs_kv_lsm_view_pin`, `efs_kv_lsm_view_export`, `efs_kv_import_open`. A flush BUSY re-queues. A step error or the final sync does not go to FAIL: `snap_import_poll` drops the importer and sets IDLE.
- **b. Written before the failure?** For FAIL: nothing. `efs_kv_import_open` writes no data (`src/kv/kv_snap.c:564`, `611` to `659`; the one write is the PACK_V2 reader-format flag, last). The first data write is the first `efs_kv_batch` in `efs_kv_import_step` (`kv_snap.c:764`); a later step or the final `efs_kv_lsm_sync_now` can fail after batches. On devel those unblocked applies.
- **c. What cleared FAIL on devel.** Chunk 0 of an image or a retry of the closing chunk. In FAIL applies were refused, the member did not campaign, chunk 0 was accepted.
- **d. `efs_raft_request_resync`** (`src/raft/raft.c:3206`). Sets `resync_requested`: no campaign, every AppendEntries rejected with match 0, which makes any leader export and send its image (`raft.c:2086` to `2091`). Cleared when a snapshot is installed. That is why it is requested only when the store is dirty.

## The durable mark

- **Key:** `\xff\xffimpt` followed by the group byte (7 bytes, value one byte), `host_import_mark_key`. Same prefix as the applied cursor (`host_kv_cursor`). `kv_key_in_group` (`src/kv/kv_order.h:14`) accepts only shard numbers inside the group space, so neither the export nor the image diff (`rd_next` refuses any other key) reads, writes or deletes it. No format change.
- **Write:** `snap_import_mark_set` (put, then `efs_kv_lsm_sync_now`) in `snap_import_poll` before the first `efs_kv_import_step`. If the put or the sync fails the import does not start: the importer and image file are dropped, no batch was written, the pump reports "cleared". The put itself may have survived a failed sync (the best-effort delete after it can fail too); the next restart is then dirty with one resync. `import_dirty` is set after the mark is durable.
- **Delete:** `snap_import_mark_clear` (not synced) in `snap_import_settle`, after the Raft core installed the image: directly after `efs_raft_snap_imported` returned OK on the pump path; on the path where the leader's retry of the closing chunk completed the import, the pump's next cycle (the same pump cycle that follows the retry, both under `h->mu`) confirms the install by `efs_raft_snap_index(r) >= incl` (the installed snapshot's index; `apply_committed` also advances applied over empty and config entries). A settle still pending when a newer import is about to write its first batch is resolved first (`snap_import_poll`), and the pump resolves it whatever the import state is. A refused install, or a delete that fails, leaves the mark and the flag and requests a resync.
- **Load:** `snap_import_mark_load`, called from `attach_replica` after the applied index is restored and before the group is published (`tests/test_host_inbox.py` fails if the call is removed or moved): mark present sets `import_dirty` and requests a resync. A mark that cannot be read counts as present (fail closed).

**Durability of the delete (round 3).** Before round 3 nothing guaranteed that the Raft snapshot record was on disk when `efs_raft_snap_imported` returned: `save_snap` has no barrier of its own and `raft_log_append` skips its fsync while any thread holds the shared raft-disk sync hold (a propose holds it before `h->mu`), so the mark delete could reach disk first; a power loss then restarted the member with no mark, the store at the image and Raft at the old position. `snap_installed` (`src/raft/raft.c`) now brackets `save_cfg` and `save_snap` with the store's `batch_begin`/`batch_end`, whose end syncs regardless of foreign holds, the way `save_hard` is covered. If the batch cannot be opened or closed the install fails, storage is fenced as for a failed `save_snap`, and the host stays dirty with the mark. A store without the batch callbacks supplies its own boundary per mutation. `test_snapshot_install_durable` (`tests/test_raft_store.c`, real disk store) installs a snapshot with a foreign hold open and without, through the one-call path and through `efs_raft_snap_imported`, and requires the synced bytes to equal the log bytes when the install returns; it fails without the bracket. I did not count fsyncs, only that the record is covered.

| Crash or failure point | Mark | Restart / what the member does |
|---|---|---|
| before the mark | none | clean store, normal restart |
| mark durable, before the first batch | present | dirty, one resync, new image; the store was untouched, the redundant image is harmless |
| during the steps | present | dirty, applies off, no campaign, a leader's AppendEntries is rejected with match 0 and an image follows |
| after the final sync, before the Raft record | present | same; store is at the image, Raft is at the old position |
| after the Raft record, before the delete (the delete is not synced) | present | dirty at restart; see the known limitation below. Since round 3 the delete cannot reach disk before the record (the install syncs it first); before round 3 nothing guaranteed that |
| after the delete | none | clean: store and Raft record agree |

Order reason: the mark may exist while store and Raft agree but must never be absent while they disagree.

**Known limitation (not fixed here; the coordinator opens a row).** A dirty member whose applied index equals the image's index is not repaired by "one redundant image": the core acknowledges an image at the member's own incl without calling the host (`raft.c:2218` to `2229`), the resync stays set, and only an image above incl repairs it, which needs a new commit. With the leader and this member only, the group stalls until the third member returns. Four cases reach it: a lost unsynced mark delete, "installed but the mark could not be removed", a crash after the Raft record and before the delete, and a read error at attach that leaves a durable mark on a possibly clean store.

## Failure points without a restart

| Point | Written before? | Now |
|---|---|---|
| flush (not BUSY), pin, export, `efs_kv_import_open` | no | FAIL cleared by the pump: IDLE, block lifted, image file removed, `raft-snap: import failed ... rc=%d: cleared`, no resync |
| mark put or sync | no batch (the put may survive a failed sync) | same, import not started |
| step error, final sync | possibly | dirty stays, `...: store changed, waiting for an image`, one resync |
| core refuses the install (store wholly at the image) | yes | dirty and mark stay, `import incl=N not installed: store changed, waiting for an image`, one resync |
| a new import completes and installs | | mark deleted, flag cleared, applies, queries and elections resume |

`host_apply`, `host_query_capable` and `snap_import_pending` (the election veto input) all test `import_dirty`. The pump acts once per failure and goes back to its normal wait; no self-kick.

## Tests (`tests/test_snap_import_pump.c`; the Makefile wraps `efs_kv_lsm_sync_now`)

Each was checked against a mutant with its logic removed (round 2: mark not set, dirty not set after the mark, install failure ignored, resync always, load not setting dirty, retry-path settle off; round 3: no store bracket, stale settle allowed, applied index as the proof, unreadable mark not dirty, mark load call removed, sync before put, mark deleted before the install): each mutant fails a named check. The unit harness cannot re-attach a group, so the restart is exercised through `snap_import_mark_load`, the function `attach_replica` calls, on a store with a mark; no live restart test was added.

- `test_pre_write_failure_clears`: one cycle, IDLE, block 0, file gone, log `cleared`, 0 resyncs, an ordinary apply accepted, veto off, later cycles do nothing, a new image completes.
- `test_hard_error_requests_resync` (extended): dirty log text, mark kept, applies and veto, completed import clears.
- `test_final_sync_failure_is_dirty`, `test_retry_step_error_is_reported_by_pump`, `test_failed_install_stays_dirty`.
- `test_durable_mark`: failed mark write leaves the import unstarted and the store untouched; mark present after the first step, absent after the install; "restart" with a mark comes up dirty with one resync and applies refused; a completed import clears mark and flag.
- `test_retry_completion_settles`: the retry path's completion is confirmed by the snapshot index (cleared) or kept dirty with one resync.
- `test_stale_settle_cannot_clear_mixed_store`: image N completes on the retry path, N2 is queued in the same drain, N2's first step fails: the mark and the flag survive every cycle.
- `test_durable_mark` also observes, from the wrapped sync, step and install calls, that the mark is in the store when the first sync and the first batch run and still there when the core installs (a "sync, then put" or "delete before install" mutant fails), and that an unreadable mark makes the group dirty.
- `test_snapshot_install_durable` (`tests/test_raft_store.c`) and the splice check in `tests/test_host_inbox.py`, above.

## Verification

nuc (GCC 14), tree = this branch, each command returned 0: `make`, `test_snap_import_pump`, `test_raft`, `test_host_inbox.py`, `test_raft_ack_window.py`, `test_k22_snapshot_import.py`, `test_k22_leader_admission.py`, `tests_for.py server/raft_host --run`, `make test`, `test_make_test_recipe.py`, `sanitizer_check.sh asan` and `tsan` (whole lists; K123 did not appear). Round 3 repeated the whole list plus `test_raft_store` and `tests_for.py raft --run` (each 0; ASan 77 run, 0 failed; TSan 53 run, 0 failed). A first round-3 run failed everywhere because I had set `TMPDIR=/data1/tmp`, which does not exist on nuc; its logs are kept under `r3/badtmp-run/` and the run was repeated. Raw output stays on nuc in `~/efs-artifacts/taskGE-20261111/r2/` and `r3/` with `SHA256SUMS`.

## Round 4

- **Unreadable mark at attach.** `snap_import_mark_load` set `import_dirty` on a read error but no mark existed, and a dirty import skips its own mark write, so the next image's first batch ran unmarked. On any read error other than NOT_FOUND the load now calls `snap_import_mark_set` (put and sync); if that fails the attach fails. Test `test_unreadable_mark_is_written`: the mark is in the store and synced, the first batch of the next image finds it, the install clears mark and flag with no "mark could not be removed" line, and an unwritable mark fails the attach.
- **Poll half of the settle.** `test_poll_settles_before_next_import_writes` (N completes on a retry, N2 queued, one pass, N2's retry hits a failing step, three pump cycles: dirty with the mark). Removing the settle from `snap_import_poll` fails it. The pump half alone (settle only in IDLE) is killed by `test_prewrite_fail_after_installed_settle`; both are needed.
- **Failure before settle in the pump.** The pump now judges the settle first (`snap_import_settle`), then reports a failure. `test_prewrite_fail_after_installed_settle`: N installed, N2 fails before writing: no resync, mark cleared, no "store changed".
- **`snap_installed` batch results.** `test_snapshot_install_durable` has cases where `batch_begin` fails and where `batch_end` fails (the real scope is still balanced): the install returns an error, nothing is installed and storage is fenced (the next receive returns IO). Ignoring either result fails.
- **`host_query_capable`.** `test_query_capable_refuses_dirty` runs the real function: capable when clean, refused with `import_dirty` set. The test wraps `efs_raft_voters` to give the fake groups voters.
- **Comments.** The mark-key comment and the settle header now say what the code does.
- **Mutants (nuc, each fails a named check):** load without the mark write; load ignoring the set failure; poll half removed; pump half only removed; both halves removed; `batch_end` ignored; `batch_begin` ignored; no `import_dirty` term in `host_query_capable`; failure before settle; bracket removed.

## Round 5

- **The load never deletes.** `snap_import_mark_set` no longer cleans up after itself; round 4's cleanup delete could remove a mark that existed but could not be read, so the next start read NOT_FOUND over a cut-off import. The poll deletes only when the store was clean (`import_dirty` was 0) and its own set failed. Test: mark present, get fails, put fails: the mark is still there, the group dirty with the resync requested.
- **Every import marks first.** `snap_import_poll` calls `snap_import_mark_set` (put and sync) once per import (`import_marked_gen == import_gen`), also when the member is already dirty; an existing mark is rewritten. If it fails the first batch is not written (the failed-mark-set handling applies; a dirty member stays dirty). So "dirty in memory, no mark on disk" cannot reach a batch, whatever caused it. Tests: dirty with no mark: the mark is in the store at the first sync and at the first step, the install ends clean with no resync; the mark's sync failing writes no batch.
- **Settle of an absent mark.** `snap_import_mark_clear` treats NOT_FOUND from the delete as cleared: no "could not be removed" line, no resync.
- **Runtime attach (chosen: the load requests the resync).** `attach_replica` has a startup caller that tears down on failure and two runtime callers (`host_cfg`, the membership path) that neither detach nor retry; there `g->r` and `hosted` are set before the load runs, and the other attach failures (`load_applied`, `restore_applied`) already leave the same half-attached group. Undoing the attach in both runtime callers would be a larger change to paths that today do not undo any attach failure. Instead the load, on any failure, returns with `import_dirty` set and the resync already requested, so a leader's image repairs the group through the every-import-marks rule above. The other option is not needed. The unit harness cannot re-attach a group: the behaviour is tested on `snap_import_mark_load` (the function the callers use), and `tests/test_host_inbox.py` fails if `attach_replica` stops calling it before the view is published or stops returning its failure (the mutant "attach ignores the load failure" is killed by that source check only).
- **Tests.** The no-"store changed" check of `test_prewrite_fail_after_installed_settle` now captures each pump cycle in its own buffer. The sync wrapper runs the real WAL sync under the real vtable when a test swapped the vtable (otherwise `efs_kv_lsm_sync_now` returns OK without syncing), so "synced" in the unreadable-mark tests means a real `kv_wal_sync_now` ran with the mark already written. What it does not show: that the bytes reached the device (no power loss).
- **Limitation, fourth route.** The equal-index limitation above is also reached after a read error at attach, which leaves a durable mark on a possibly clean store.
- **Two follow-up tests (tests only).** `test_failed_mark_set_keeps_existing_mark` (planted mark, load, new image, its mark sync fails: dirty, mark kept, no step) fails if the poll's cleanup delete loses its `!was_dirty` guard; the multi-batch import in `test_durable_mark` asserts the WAL is synced exactly twice (the mark once, then the final sync) and fails if `import_marked_gen` is never recorded.
- **Mutants (nuc):** the table of 14 (round 5: load deletes, poll skips the set when dirty, NOT_FOUND at settle, resync not requested before return, attach ignoring the failure; rounds 3 and 4: load without mark write, poll half, pump half, both halves, `batch_end`, `batch_begin`, `host_query_capable` without the dirty term, failure before settle, bracket removed) each fails a named check; `mutants.md` is in `r5/`.

- **Verification (round 5, nuc, all 0):** `make`, `test_snap_import_pump`, `test_snap_import_host`, `test_raft`, `test_raft_store`, `test_host_inbox.py`, `test_raft_ack_window.py`, `test_k22_snapshot_import.py`, `test_k22_leader_admission.py`, `tests_for.py server/raft_host --run`, `tests_for.py raft --run`, `make test`, `test_make_test_recipe.py`, ASan (77 run, 0 failed), TSan (53 run, 0 failed). The first pass of the four k22 and `tests_for` lanes failed only because `tests/faults/efsd` was not built in that tree; their logs are in `r5/first-run-no-faults-binary/` and they were rerun after building it. Raw output: `~/efs-artifacts/taskGE-20261111/r5/` with `SHA256SUMS`.

## Background work while the member is dirty

Not gated by `import_dirty`: `host_expiry_refresh`, `host_member_learn_kv`, `host_maybe_snapshot` and the snapshot export pass (they may export a mixed store under the old index; that image is never served, because a dirty member cannot lead), and KV compaction. Gated by leadership or ReadIndex, so off for a member that cannot lead or serve: the GC passes, transaction recovery, the packer, segment rebuild, reclaim, the recovery scan and follower reads.

## Not verified

- No live run with a real failed import (full disk, bad image) and no cluster or restart run of the resync path.
- A dirty member with no leader stays blocked and does not campaign (fail closed); any leader's next AppendEntries pulls an image.
- An image at or below the member's applied index never reaches the pass: the core answers it earlier (`raft.c:2227`). A dirty member whose applied index is above every image a leader can send is then not repaired by that image; not examined.
- The mark delete is not synced; a lost delete costs one image, and in the equal-index case above that image does not repair the member.
