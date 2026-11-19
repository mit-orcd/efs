# K127: a dirty member at the image's own index is repaired by that image

**Current state (Nov 18):** branch `claude/k127-same-index-image-374d38`, round 2 (the independent review of round 1 found the host dropping the image; section "Round 2" below). The Raft core now hands an image whose index equals the member's applied index to the host when the member has a resync request pending. Unit test `test_resync_same_index_image` (`tests/test_raft.c`) fails on devel `9ad1777f9` and passes on the branch; three mutants are killed. Live (second review, fstor007, `~/efs-artifacts/revk127b-20261118/`): leader plus one follower, `raft-resync` at commit = applied = 4: clean in 0.70 s, 0 drops and 1 import in 60 s, replicas identical; devel stays pending (431,197 resync AppendEntries rejects in about 50 s). K127 is not edited here (the coordinator owns it).

Linked item: [K127](../k/K127.md) (OPEN, blocks alpha: no; this page changes no K row); background [K119](k119-failed-import-clears-20261111.md).

## The defect

`on_snap_req` (`src/raft/raft.c`) answered any image with `incl <= last_applied && incl <= snap_idx` as already installed, with no host call, and `efs_raft_snap_imported` refused `incl <= last_applied`. A member whose host set `import_dirty` and requested a resync (`efs_raft_request_resync`) at applied index N therefore never rewrote its store when the leader resent the image at N. Only an image above N repairs it, which needs a new commit. With only the leader and this member up, no commit is possible.

## The choice

| Option | Result |
|---|---|
| A. The core hands an equal-index image to the host while a resync is pending (chosen) | Local to the receiver. No leader or wire change, so every leader build works unchanged. |
| B. The leader sends an image above the member's index | It cannot: the leader's snapshot index is the state it can export, and a snapshot above the committed prefix does not exist. It would need a new entry (a no-op proposal) plus a snapshot, and with a group that cannot commit with this member out the leader still needs the quorum the member is part of. It also changes leader behaviour for one follower's local mark. |

Option A, with no host change: `host_snap_chunk` has no index test, so the existing chunk, diff-import, mark, settle and `efs_raft_snap_imported` machinery of K119 runs as for any image.

## The change

- `on_snap_req`: `same_index_repair = resync_requested && incl == last_applied && incl >= snap_idx`. When set, the early "already installed" answer and the "already applied: truncate" path are skipped, and the image goes to the host as a new one.
- `efs_raft_snap_imported`: accepts `incl == last_applied` only while a resync is pending (an equal-index install without a request is still refused, so a stale host settle cannot reinstall).
- `snap_installed` is unchanged. At `incl == last_applied` it keeps `last_applied`, clears `resync_requested`, rewrites the membership from the image and saves the snapshot record, durably, before the host deletes its mark.

## Why every replica ends in the same state, including on replay

- The image at index N is the state machine's state after applying the committed prefix 1..N, a function of that prefix alone. The host's diff import makes the local store equal to the image whatever mixture it held before, so a repaired member holds exactly the state of a member that applied 1..N normally.
- `last_applied` and the host's applied cursor already equal N (that is the condition), so no cursor moves. Log entries above N are untouched (`save_snap` discards only entries at or below `incl`), and the member applies N+1.. from the same prefix as everyone.
- Replay: the order the K119 mark protocol fixed is unchanged. The mark is set and synced before the first batch; the store is synced after the last batch; `snap_installed` saves the record inside the store's batch scope (synced); only then is the mark deleted. A crash before the delete restarts dirty with one resync and the same equal-index image repairs it again (idempotent: the diff against an already-equal store is empty). A crash after it restarts clean at N. No state exists where the mark is absent and the store differs from the snapshot record.
- An older image (`incl < snap_idx`) and a newer one behave as before. A member with no pending resync still acknowledges the equal-index image without the host.
- Fail closed is kept: until the install completes `import_dirty` and `resync_requested` stay set (no apply, no read, no campaign).

## Test

`test_resync_same_index_image`: (1) image 5 installed; a clean member answers a resent image 5 without a host call; (2) after `efs_raft_request_resync` the resent image 5 reaches the host, the request clears, applied and snapshot index stay 5; an older image 4 is not imported and does not clear a new request; (3) the closing chunk answered BUSY at the equal index installs through `efs_raft_snap_imported` and clears the request, once. Unit test, no sleep, no fault hook. It is a case inside the existing `./tests/test_raft` row of `tests/budgets.tsv` (30 s ceiling, unchanged); no new binary, so no new row.

Mutants (fstor007), each fails a named check: the same-index term without the resync condition (a clean member imports again); `efs_raft_snap_imported` guard reverted (BUSY case fails); the "already applied" truncation path taken for an equal index. On devel (test alone applied) the cases at lines 2556, 2557, 2561 and 2575 fail.

## Not verified

- No live run with a real K119 mark after a restart (the live runs used an operator resync on a clean store). The four K119 routes are exercised only through the core's `efs_raft_request_resync`, which is what the host calls on each of them.
- An image below the member's applied index, when a dirty member's applied index is above every image a leader can send, is still answered unseen: not repaired by this change.
- Gate results are in the final report of the session.

## Round 2 (review of `2399cd502`: DO NOT MERGE)

- **B1, the host dropped the image.** `host_snap_import_pass` (`src/server/raft_host.c`) dropped any queued image with `applied >= incl` before touching the KV, so on a live member the core handed the equal-index image over and the host threw it away, again every 40 to 60 ms (1169 drops in 60 s in the review's live run), each cycle writing and fsyncing the image file. Now the drop is `applied > incl`, or `applied == incl` with no resync pending (`efs_raft_resync_pending`), or a leader. With a resync pending the image at the applied index imports. The unit test's fake host had no such check; the new host test uses the real pass.
- **Tests.** `tests/test_snap_import_pump.c` (`test_queued_import_dropped`, `efs_raft_resync_pending` wrapped in the Makefile link line): resync pending at `applied == incl` runs the import (fails on the round-1 head: "applied below X: the import runs"); pending with `applied > incl` and pending on a leader still drop. `tests/test_raft.c` `test_resync_between_snapshot_and_applied`: image 5, entries 6 to 8 with commit 7, resync, image 6 not imported, image 7 imported and the request cleared, entry 8 applies (kills `incl <= last_applied`, m5); and a closing chunk queued at 7 whose applied then reaches 7 by AppendEntries with no resync: `efs_raft_snap_imported(7)` refused (reaches the equal-index guard, kills m4). Mutants run on fstor007: m5, m4, and the host drop restored to `applied == incl` each fail a named check.
- **`(void)efs_raft_request_resync` (not blocking).** The call returns BUSY while `recv_persisting` and nothing retries it, so a request made in that window is lost and the member stays dirty with `import_dirty` set but no resync flag. Not changed here: the repair now depends on the flag only for the equal-index case; the other paths (K119) request again on the next failed or interrupted import, and a dirty member's applies, reads and elections stay off regardless (fail closed). An unmarked retry would need a pump-side re-request while `import_dirty && !resync_pending`; that is a separate, small, testable change and should be its own row.
- **Open gap kept on K127.** An image below the member's applied index is still answered unseen (a new leader whose applied index is below the member's cannot repair it).
