# K127: an image below the applied index repairs a dirty member; a lost resync request is kept

Linked item: [K127](../k/K127.md) (this page changes no K row); background: [same-index image](k127-same-index-image-20261118.md), [K119](k119-failed-import-clears-20261111.md).

**Current state (Nov 19):** design and implementation on branch `claude/k127-below-applied-afd61b`; results in the "Results" section.

## The two gaps

1. **Image below applied.** Wave 103 hands an image at the member's applied index to the host while a resync is pending. An image at `incl < last_applied` is still answered "already installed" (or only truncates the log). A new leader whose applied index is below a dirty member's cannot commit (the member rejects every AppendEntries while the resync is pending), so its applied index never rises and the member never gets an image it accepts. Permanent, not transient.
2. **Lost request.** The host calls `(void)efs_raft_request_resync(...)` on four failure routes. The call returns BUSY while `recv_persisting` and nothing retries it: a request made in that window leaves the member dirty (`import_dirty`, mark on disk) with no flag, so it neither rejects AppendEntries nor asks for an image.

## Options for gap 1

| Option | Verdict |
|---|---|
| A. The dirty member accepts an image in `[snap_idx, applied]`, rolls the store back to it and replays its own log | chosen |
| B. The leader sends an image at or above the member's index | The leader's image is its own state at its applied index (its pump snapshots at `applied` when `snap_idx < applied`, `snap_want`). That index is below the member's by definition of the case, and the leader cannot raise it without a commit, which needs this member. Not possible. |

Option A is local to the receiver: no wire or leader change.

## Gap 1: the change

- **Core** (`on_snap_req`): `repair = resync_requested && snap_idx <= incl && incl <= last_applied`. With `repair` the early "already installed" answer and the "already applied: truncate" path are skipped and the image goes to the host chunk by chunk, as any image. `efs_raft_snap_imported` refuses `incl <= last_applied` unless a resync is pending.
- `snap_installed` (take_cfg) already sets `last_applied = incl`, rewrites the membership from the image and saves the snapshot record durably inside the store's batch scope; it keeps the log after `incl`. **On a rollback it also drops `commit_index` to `incl`** (volatile state; a restart starts at the snapshot index anyway). The member's log after `incl` is its own and is not trusted (W130, W145): the leader's AppendEntries proves it again, a conflict above the commit truncates normally (no `ae_proto_drop`), and the commit rises with the proven prefix. The kept entries are applied by `apply_committed` as the commit reaches them.
- **Host import pass** (`host_snap_import_pass`): drops a queued image when `applied >= incl` **without** a pending resync, or on a leader. With a pending resync an image at or below `applied` imports.
- **Host settle** (`snap_import_settle` → `host_applied_rewind`): the node-local KV cursor (`\xff\xffraft<g>`, excluded from images) and the `applied.N` checkpoint are restart hints: `load_applied` restores the maximum of both. After a rollback they are above the store, so a restart would skip entries `incl+1..old`. Before the mark is deleted, both are lowered to the core's applied index (cursor written and synced, `applied.N` rewritten with `force`, `applied_saved` and `cursor_durable` lowered). First `host_workers_quiesce` waits for the pump's KV-barrier and checkpoint workers: a job dispatched before the import still carries the old, higher indexes and would publish or write them after the lowering. If the lowering fails the mark stays and the member requests a new image. **Residual window, not closed:** a dispatch the pump captured before a rollback that settles on a handler thread (the leader's retry of the closing chunk) and issues after it could still write one stale checkpoint; closing it needs capture and dispatch under one `h->mu` hold. Not verified by a test.
- **Not covered:** an image below the member's own `snap_idx`. The stores never move a snapshot backwards (`save_snap` returns INVAL), so the log would have a gap `incl+1..snap_idx`; it is still answered unseen. It needs the leader's applied index below the member's last compaction point, which is a distance of a whole snapshot interval; recorded as a limit, fail closed (the member stays pending).

## Why every replica ends in the same state

- The image at `incl` is the state after applying the committed prefix `1..incl`, a function of that prefix alone. The host's diff import makes the member's group keyspace equal to it whatever mixture it held. The member's log after `incl` is not assumed to be committed (see commit above): it is applied only as far as AppendEntries from the leader re-proves it, so every entry applied after the rollback is one the leader's log holds at that index and term, i.e. the state every other replica reaches.
- **No entry reaches the store twice.** The store is at exactly `incl` (cursor = `incl`), and each entry above it is applied once onto a store that has not seen it. This is not a restart replay (a restart resumes at the cursor, which is atomic with the apply). State outside the store that `host_apply` touches: the per-index apply-result ring (`g->arc`, overwritten per index, same index and term give the same verdict), and the in-memory GC-pending watermark and degraded count, which `snap_import_cancel` invalidates at chunk 0 of every import, before the first batch. Read from `host_apply` and its callers, not proven exhaustively; the live run is the check.
- Apply is blocked for the whole import: `import_block` from the pass (and `h->mu` barrier), `import_dirty` from the first batch (mark set and synced before it) until the settle, so no entry is applied onto a half-rewritten store, and `host_apply` returns BUSY meanwhile.
- **Crash mid-install.** Order (unchanged from K119, one step added): mark put+sync → batches → store sync → `snap_installed` saves the Raft snapshot record (durable) → cursor and `applied.N` lowered (durable) → mark deleted. A crash before the mark delete restarts dirty with a resync: whichever step was reached, the next image repeats the diff against whatever the store holds, which is idempotent. A crash before the record is saved: the log is intact, `snap_idx` old, the member is dirty. A crash after the delete: the checkpoints are at or below the store, so a restart replays from them (replay of an entry already in the store is the ordinary restart case, bounded by the cursor atomic with the apply). No state exists where the mark is absent and a checkpoint is above the store.
- **`applied` never moves back for a clean member.** The new paths need `resync_requested`, set only by `efs_raft_request_resync` (operator or a failed/interrupted import). A clean member's image at `incl < applied` takes the old paths (acknowledged unseen, or its log truncated to `incl` with no host call). `efs_raft_snap_imported` refuses the install without the request. A dirty member's applied index moves back, which is the point: its store is not trusted, so its applied index is not either.
- **A dirty member stays fail closed until clean.** Unchanged and not weakened: `resync_requested` (no campaign, AppendEntries rejected with match 0, no votes from it as candidate), `import_dirty` (no apply, no reads: `host_query_capable`, read gate) stay set until `snap_installed` and the mark delete. The rollback adds no step at which either is cleared early; the request clears inside the install and the mark after the checkpoints.
- Leaders are never rolled back (`efs_raft_request_resync` refuses a leader; the pass drops on a leader).

## Gap 2: the change

`efs_raft_request_resync` made while `recv_persisting` still returns BUSY but sets `resync_deferred`; `receive_persist` runs the request once `recv_persisting` is cleared (the end of that persist, the event the member is already in), then clears the flag. No timer, no sleep, no host change: every host route is covered, whether or not it checks the return. A leader at that moment gets NOT_PRIMARY as before and the flag is gone. The operator command `raft-resync` still sees BUSY for such a call although the request is kept; a retry is harmless (idempotent). After the persist returns, the receive handler continues with `resync_requested` set, exactly as if the request had arrived between two messages; the election and vote paths test the flag themselves.

## Tests

- `tests/test_raft.c` `test_resync_between_snapshot_and_applied` (rewritten): clean member, image 6 below applied 7: not imported, applied stays 7; dirty member: image 4 (below `snap_idx`) unseen, image 6 imported and applied rolled back to 6, entries 7 and 8 replay; closing chunk queued below applied: install refused without a resync, accepted and clearing with one.
- `test_resync_during_persist_is_kept`: a request made inside the persist hook is BUSY, then pending when the persist ended.
- `tests/test_snap_import_pump.c`: image below applied with a pending resync runs (devel dropped it); `test_settle_rewinds_cursor`: cursor above the core's applied is lowered before the mark goes, a lower cursor is left alone.

## Results

(filled in below after the runs)
