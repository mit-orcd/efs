# K119: a failed snapshot import ends in a state the member can leave (Task GE)

**Current state (Nov 12):** committed on branch `claude/task-ge-k119-977417`, unmerged. A failed import no longer leaves the member stuck in FAIL. The pump reports it once and requests a resync. A failure before any store write (the local export, the open) is cleared at once: the image file is removed, the state goes to IDLE, applies and elections resume. A failure after batches were written (a step or the final sync) now keeps applies and elections off (`import_dirty`) until an import completes; before this change that path unblocked applies on a possibly partial store. The unit cases fail on devel (they do not compile there) and pass; the lanes of step 5 pass on nuc. Not run live with a real failed import. K119 is not edited here.

Linked item: K119 (OPEN, blocks alpha: no; this page changes no K row).

## Answers (file and line at devel `60c9fcdad`)

- **a. What puts an import in FAIL.** Only `host_snap_import_pass` (`src/server/raft_host.c:11149` to `11157`): the local flush with an error other than BUSY (`11093`), `efs_kv_lsm_view_pin` (`11110`), `efs_kv_lsm_view_export` (`11112`), and `efs_kv_import_open` (`11124`: open or framing of either image, ordering, a reserved row, the PACK_V2 barrier). A flush BUSY re-queues instead (`11096`). A step error or the final sync does not go to FAIL: `snap_import_poll` (`3900` to `3917`) drops the importer and sets IDLE.
- **b. Written before the failure?** The review's claim holds for FAIL. `efs_kv_import_open` "writes nothing" (`src/kv/kv_snap.c:564`, `611` to `659`): both images are scanned read-only. The one write is `efs_kv_lsm_require_reader` (`kv_snap.c:651`), a manifest format requirement (no data key), and it runs last in open. The first data write is the first `efs_kv_batch` in `efs_kv_import_step` (`kv_snap.c:764`); a step can fail after an earlier batch (`kv_snap.c:746`, sticky error) and the final `efs_kv_lsm_sync_now` (`raft_host.c:3891`) can fail after the last batch. Those two are the "something was written" points, and on devel they unblocked applies (`3914`).
- **c. What clears FAIL, and what the member does in it.** On devel: chunk 0 of an image (`snap_import_cancel`, `3824`) or a retry of the closing chunk (`snap_import_poll`, last branch). In FAIL `import_block` stays 1 (`11158`), `host_apply` returns BUSY (`3518`), `snap_import_pending` is true, so no election (`8523`). Chunks are answered: chunk 0 is accepted (FAIL is not "active"), a retry returns the error.
- **d. `efs_raft_request_resync`** (`src/raft/raft.c:3206`). A follower sets `resync_requested`, drops read proofs and any candidacy; no campaign while it is set (`1424`, `1516`). Every AppendEntries is then rejected with match 0 (`1726` to `1736`), which sets the leader's next_index to 1 and makes the leader export and send its image (`2086` to `2091`), whether or not its log still covers this member. It is cleared when a snapshot is installed (`2131`). It returns BUSY while a receive persists and NOT_PRIMARY on a leader; the pump ignores the result, as before.

## Failure points

| Point | Written to the store before? | Now |
|---|---|---|
| flush (not BUSY), pin, export | no | pump: FAIL to IDLE, `import_block` 0, image file removed, one log line `...: cleared, resync requested`, one resync request |
| `efs_kv_import_open` | no (only the reader-format flag, last) | same |
| `efs_kv_import_step` error (first or later batch) | possibly (conservatively assumed even on the first step) | `import_dirty` set; applies stay refused and the veto stays on; one log line `...: store changed, waiting for an image`; one resync request; IDLE so chunk 0 is accepted |
| final `efs_kv_lsm_sync_now` | yes, all batches | same as the step error |
| a new import completes (`snap_import_poll`, done) | | `import_dirty` cleared: the diff against the new image repairs the store, applies and elections resume |

Fail closed: no entry is applied on a store that may be partly at an older or newer image. If no leader exists, the dirty member stays blocked (also not campaigning); any leader's next AppendEntries pulls an image through the resync. `import_dirty` is in memory only (see limitations).

## Change

`src/server/raft_host.c`: fields `import_dirty`, `import_failed`, `import_fail_rc`, `import_fail_incl`; `snap_import_failed` (new, called by the pump only); `host_apply` and `snap_import_pending` also test `import_dirty`; the FAIL branch of `snap_import_poll` no longer clears (the pump does). The pump acts once and goes back to its normal wait: no kick on a failure. Test-only stub structs in `tests/test_apply_unsupported.py` and `tests/test_txn_apply_exact.py` gained the field.

## Tests (`tests/test_snap_import_pump.c`)

- `test_pre_write_failure_clears` (new; the flush failure is injected through `flush_fail_rc` in the existing `__wrap_efs_kv_lsm_flush` of `tests/test_snap_import_host.c`): after one pump cycle IDLE, `import_block` 0, image file gone, log line present, one resync, veto input off; eight more pump cycles add no resync and no kick; a closing chunk at offset 0 of a new image is accepted and the import completes through the pump with the store equal to the image.
- `test_hard_error_requests_resync` (extended): after a step error applies are refused (`host_apply` returns BUSY), the veto stays on, a fresh chunk keeps them off, and a completed import clears `import_dirty` and lifts both.

## Verification (nuc, GCC 14, tree = this branch)

`make`, `test_snap_import_pump`, `test_raft`, `test_host_inbox.py`, `test_raft_ack_window.py`, `test_k22_snapshot_import.py`, `test_k22_leader_admission.py`, `test_make_test_recipe.py`, `sanitizer_check.sh asan` (77 run, 0 failed) and `tsan` (53 run, 0 failed) returned 0. `tests_for.py server/raft_host --run` and `make test` first failed on the two stub structs above (compile error: no member `import_dirty`); after the fix both return 0 (rerun on the final tree). Raw output stays on nuc in `~/efs-artifacts/taskGE-20261111/` with `SHA256SUMS`.

## Not verified

- No live run with a real failed import (full disk, bad image) and no cluster run of the resync path.
- `import_dirty` is not persisted: a restart during a dirty period begins on a store that may be partly at the image with the old Raft position. That risk exists on devel as well and is not addressed here.
- A dirty member whose offered image is at or below its applied index is dropped by the pass (`11066`); not changed.
- K123 (`k37_segment_rebuild`) did not appear in the TSan lane.
