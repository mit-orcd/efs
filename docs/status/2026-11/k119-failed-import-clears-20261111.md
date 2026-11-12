# K119: a failed snapshot import ends in a state the member can leave (Task GE)

**Current state (Nov 12):** on branch `claude/task-ge-k119-977417`, two rounds, reviewed by the coordinator after round 1. A failed import is reported once by the pump. A failure before any store write (the local export, the open, the durable mark) is cleared: the apply block and the import veto are lifted and the member is an ordinary follower; no resync is requested, because the store is untouched and the leader's snapshot mode or log catches it up. Once the first batch may have been written the store may be partly at an image: a durable mark says so, `import_dirty` mirrors it, and applies, queries and elections stay off with a resync requested until a new image completes. The mark survives a restart; the group then comes up dirty with one resync. Unit cases in `tests/test_snap_import_pump.c` cover each path; the lanes of step 8 pass on nuc. Not run live with a real failed import. K119 is not edited here.

Linked item: K119 (OPEN, blocks alpha: no; this page changes no K row).

## Answers (file and line at devel `60c9fcdad`)

- **a. What puts an import in FAIL.** Only `host_snap_import_pass` (`src/server/raft_host.c:11149` to `11157` on devel): a flush error other than BUSY, `efs_kv_lsm_view_pin`, `efs_kv_lsm_view_export`, `efs_kv_import_open`. A flush BUSY re-queues. A step error or the final sync does not go to FAIL: `snap_import_poll` drops the importer and sets IDLE.
- **b. Written before the failure?** For FAIL: nothing. `efs_kv_import_open` writes no data (`src/kv/kv_snap.c:564`, `611` to `659`; the one write is the PACK_V2 reader-format flag, last). The first data write is the first `efs_kv_batch` in `efs_kv_import_step` (`kv_snap.c:764`); a later step or the final `efs_kv_lsm_sync_now` can fail after batches. On devel those unblocked applies.
- **c. What cleared FAIL on devel.** Chunk 0 of an image or a retry of the closing chunk. In FAIL applies were refused, the member did not campaign, chunk 0 was accepted.
- **d. `efs_raft_request_resync`** (`src/raft/raft.c:3206`). Sets `resync_requested`: no campaign, every AppendEntries rejected with match 0, which makes any leader export and send its image (`raft.c:2086` to `2091`). Cleared when a snapshot is installed. That is why it is requested only when the store is dirty.

## The durable mark

- **Key:** `\xff\xffimpt` followed by the group byte (7 bytes, value one byte), `host_import_mark_key`. Same prefix as the applied cursor (`host_kv_cursor`). `kv_key_in_group` (`src/kv/kv_order.h:14`) accepts only shard numbers inside the group space, so neither the export nor the image diff (`rd_next` refuses any other key) reads, writes or deletes it. No format change.
- **Write:** `snap_import_mark_set` (put, then `efs_kv_lsm_sync_now`) in `snap_import_poll` before the first `efs_kv_import_step`. If the put or the sync fails the import does not start: the importer and image file are dropped, nothing was written, the pump reports "cleared". `import_dirty` is set after the mark is durable.
- **Delete:** `snap_import_mark_clear` (not synced) in `snap_import_settle`, after the Raft core installed the image: directly after `efs_raft_snap_imported` returned OK on the pump path; on the path where the leader's retry of the closing chunk completed the import, the pump's next cycle confirms the install by `efs_raft_applied(r) >= incl`. A refused install, or a delete that fails, leaves the mark and the flag and requests a resync.
- **Load:** `snap_import_mark_load`, called from `attach_replica` after the applied index is restored and before the group is published: mark present sets `import_dirty` and requests a resync.

| Crash or failure point | Mark | Restart / what the member does |
|---|---|---|
| before the mark | none | clean store, normal restart |
| mark durable, before the first batch | present | dirty, one resync, new image; the store was untouched, the redundant image is harmless |
| during the steps | present | dirty, applies off, no campaign, a leader's AppendEntries is rejected with match 0 and an image follows |
| after the final sync, before the Raft record | present | same; store is at the image, Raft is at the old position |
| after the Raft record, before the delete (the delete is not synced) | present | same: one redundant image; never a delete before the record |
| after the delete | none | clean: store and Raft record agree |

Order reason: the mark may exist while store and Raft agree (costs one image) but must never be absent while they disagree.

## Failure points without a restart

| Point | Written before? | Now |
|---|---|---|
| flush (not BUSY), pin, export, `efs_kv_import_open` | no | FAIL cleared by the pump: IDLE, block lifted, image file removed, `raft-snap: import failed ... rc=%d: cleared`, no resync |
| mark put or sync | no | same, import not started |
| step error, final sync | possibly | dirty stays, `...: store changed, waiting for an image`, one resync |
| core refuses the install (store wholly at the image) | yes | dirty and mark stay, `import incl=N not installed: store changed, waiting for an image`, one resync |
| a new import completes and installs | | mark deleted, flag cleared, applies, queries and elections resume |

`host_apply`, `host_query_capable` and `snap_import_pending` (the election veto input) all test `import_dirty`. The pump acts once per failure and goes back to its normal wait; no self-kick.

## Tests (`tests/test_snap_import_pump.c`; the Makefile wraps `efs_kv_lsm_sync_now`)

Each was checked against a mutant with its logic removed (mark not set, dirty not set after the mark, install failure ignored, resync always, load not setting dirty, retry-path settle off): each mutant fails a named check. The unit harness cannot re-attach a group, so the restart is exercised through `snap_import_mark_load`, the function `attach_replica` calls, on a store with a mark; no live restart test was added.

- `test_pre_write_failure_clears`: one cycle, IDLE, block 0, file gone, log `cleared`, 0 resyncs, an ordinary apply accepted, veto off, later cycles do nothing, a new image completes.
- `test_hard_error_requests_resync` (extended): dirty log text, mark kept, applies and veto, completed import clears.
- `test_final_sync_failure_is_dirty`, `test_retry_step_error_is_reported_by_pump`, `test_failed_install_stays_dirty`.
- `test_durable_mark`: failed mark write leaves the import unstarted and the store untouched; mark present after the first step, absent after the install; "restart" with a mark comes up dirty with one resync and applies refused; a completed import clears mark and flag.
- `test_retry_completion_settles`: the retry path's completion is confirmed by the applied index (cleared) or kept dirty with one resync.

## Verification

nuc (GCC 14), tree = this branch, each command returned 0: `make`, `test_snap_import_pump`, `test_raft`, `test_host_inbox.py`, `test_raft_ack_window.py`, `test_k22_snapshot_import.py`, `test_k22_leader_admission.py`, `tests_for.py server/raft_host --run`, `make test`, `test_make_test_recipe.py`, `sanitizer_check.sh asan` and `tsan` (whole lists; K123 did not appear). Raw output stays on nuc in `~/efs-artifacts/taskGE-20261111/r2/` with `SHA256SUMS`.

## Not verified

- No live run with a real failed import (full disk, bad image) and no cluster or restart run of the resync path.
- A dirty member with no leader stays blocked and does not campaign (fail closed); any leader's next AppendEntries pulls an image.
- An image at or below the member's applied index never reaches the pass: the core answers it earlier (`raft.c:2227`). A dirty member whose applied index is above every image a leader can send is then not repaired by that image; not examined.
- The mark delete is not synced; a lost delete costs one redundant image.
