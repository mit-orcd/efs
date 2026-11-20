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
- **Host settle** (`snap_import_settle` → `host_applied_rewind`): the node-local KV cursor (`\xff\xffraft<g>`, excluded from images) and the `applied.N` checkpoint are restart hints: `load_applied` restores the maximum of both. After a rollback they are above the store, so a restart would skip entries `incl+1..old`. Before the mark is deleted, both are lowered to the core's applied index (cursor written and synced, `applied.N` rewritten with `force`, `applied_saved` and `cursor_durable` lowered). First `host_workers_quiesce` waits for the pump's KV-barrier and checkpoint workers: a job dispatched before the import still carries the old, higher indexes and would publish or write them after the lowering. If the lowering fails the mark stays and the member requests a new image. **No stale dispatch exists.** Every settle runs on the pump: `snap_import_settle` is reached from `snap_import_poll` and `host_snap_import_pump`, and the core (hence `host_snap_chunk`) is stepped only from the pump's inbox drain, never from a network handler thread, which only queues frames. In one pump cycle `host_snap_import_pump` (`raft_host.c:8563`) runs before the cursor capture (`:8635`), and both workers are dispatched after the unlock of `h->mu` (`:8666`, `:8678` and the checkpoint dispatch below it). A capture therefore always follows the settle of the same cycle, and a job from an earlier cycle is waited out by `host_workers_quiesce` before the lowering. Argued by reading; the quiesce itself and the lowerings are covered by `test_settle_quiesces_workers` and `test_settle_rewinds_applied_file`. The quiesce runs on every settle, not only on a rollback: a known cost, since a settle is rare.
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
- `tests/test_snap_import_pump.c`: image below applied with a pending resync runs (devel dropped it); `test_settle_rewinds_cursor`: cursor above the core's applied is lowered before the mark goes, a lower cursor is left alone; `test_settle_rewind_failure_keeps_mark`: a failed cursor sync keeps the mark and asks again; `test_settle_rewinds_applied_file(1)`: `applied.N` file, `applied_saved` and `cursor_durable` lowered; `(0)`: no published view, the rewind fails closed (mark stays, image requested); `test_settle_quiesces_workers`: fake busy KV-barrier and checkpoint workers, held until the settle is seen blocked on each (`pthread_cond_wait` wrapped), so a skipped wait fails instead of racing.

## Results

Verdict: **PASS** for the two gaps on the tests below; sanitizer and gate rows in the table at the end; limits and unverified items last. K127 is not edited here.

Tested source: branch `claude/k127-below-applied-afd61b`, base devel `984751cf3`; the code is the same from the head named in the report (later commits change this page and `tests/test_resync_admission.py` only). Host: fstor007 (96 cores, busy with other sessions: load 5 to 9 during the runs), Raft over `EFS_TRANSPORT=tcp`, buffered I/O, three members, group 2, 8 GB quota, `tests/faults/efsd` build (`make tests/faults/efsd`, build id "unknown").

**Reproduction.** Scripts in the repository: [`scripts/evidence/k127/below_applied_live.py`](../../../scripts/evidence/k127/below_applied_live.py) (live shape) and [`scripts/evidence/k127/below_applied_mutants.sh`](../../../scripts/evidence/k127/below_applied_mutants.sh) (unit tests and nine mutants). Prerequisites: a build tree with `make tests/faults/efsd`, `EFS_FUSE_PREFIX` pointing at a libfuse with `lib64` and `include`, `TMPDIR` on local disk. Commands: `python3 scripts/evidence/k127/below_applied_live.py <tree> <name> [OBS]`, `bash scripts/evidence/k127/below_applied_mutants.sh <tree> <outdir>`. Raw logs stay outside Git: `~/efs-artifacts/k127c-20261119/` on the ORCD shared home (`SHA256SUMS` in that directory). Trees under `/tmp/efs-k127c-*` are deleted at the end of the work.

**Unit tests (fail on devel, pass on the branch).** Devel tree = `984751cf3` with only the two test files of the branch overlaid: `test_raft` fails six checks (image 6 below applied, replay, divergent entry, host install below applied, request pending after the persist); `test_snap_import_pump` fails `cursor after the settle`. Branch: both pass.

**Mutants** (each a copy of the branch with one edit; the named test fails, so all are killed):

| Mutant | Edit | Killed by |
|---|---|---|
| m1 | `repair` without `resync_requested` (a clean member rolls back) | `test_raft`: clean member keeps applied 7 |
| m2 | only the wave 103 equal index | `test_raft`: image 6 below applied |
| m3 | `efs_raft_snap_imported` refuses below applied again | `test_raft`: host install below applied |
| m4 | host pass drops below applied with a resync pending | `test_snap_import_pump` |
| m5 | no checkpoint rewind before the mark goes | `test_snap_import_pump`: cursor lowered |
| m6 | deferred request never applied | `test_raft`: pending after the persist |
| m7 | install guard without the resync condition (clean member late install) | `test_raft`: refused without a resync |
| m8 | commit not dropped on a rollback | `test_raft`: divergent entry replaced |
| m9 | no-resync equal-index drop removed from the host pass | `test_snap_import_pump` |
| m10 | no `host_workers_quiesce` before the rewind | `test_snap_import_pump`: waited for the KV-barrier worker |
| m11 | `applied.N` never lowered | `test_snap_import_pump`: applied.N lowered |
| m12 | `cursor_durable` never lowered | `test_snap_import_pump`: durable cursor mark lowered |
| m13 | no view: rewind reports success without writing | `test_snap_import_pump`: fail closed |
| m14 | quiesce skips the checkpoint worker | `test_snap_import_pump`: waited for the checkpoint worker |
| m15 | quiesce skips the KV-barrier worker | `test_snap_import_pump`: waited for the KV-barrier worker |

**Live, leader-change shape.** Member 2's apply of group 2 is held (`EFS_FAULT_GROUP_APPLY_FILE`), writes through member 1 raise members 1 and 3 above it, leadership of group 2 moves to member 2, member 1 stops. Member 3 gets `raft-resync` and, with member 1 gone, no commit is possible until it accepts an image. Observed 60 s.

| Tree | Positions before (applied, commit) | Result in 60 s | Replicas |
|---|---|---|---|
| branch | member 2 (3, 11), member 3 (11, 11) | clean in 0.60 s; 1 import start (incl 3, "applied was 11"), 0 drops, 1 AppendEntries reject; commit resumed (11 to 39) | identical (members 2, 3) |
| devel | member 2 (5, 13), member 3 (13, 13) | STILL PENDING: 0 imports, 0 drops, 518,960 AppendEntries rejects (`rejects=` counter at 60 s); it installed only at 70 s, after the held leader's apply was released and caught up to 13 (the wave 103 equal-index case) | identical after the release |

**Final head run (same code as the head named in the report, fresh tree from the final commit, fstor007, load 5 to 14).** Live: clean in 0.40 s, 1 import (incl 5, "applied was 13"), 0 drops, replicas identical, commit resumed (13 to 44). Gates, all exit 0:

| Step | Result |
|---|---|
| `make -j16 all`, `make -j16 efsd`, `make tests/faults/efsd` | rc 0 |
| `make -k test` | rc 0 (224 s); an earlier tree failed `test_resync_admission.py`, `test_applied_interval.py` (ASan row) and `test_kv_prefix_worker.py`, which slice `raft.c` and `raft_host.c` by text; fixed (the test knows the deferral flag; the new host functions sit outside the sliced regions) |
| `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check` | rc 0 |
| `./tests/test_raft`, `./tests/test_snap_import_pump` | rc 0 |
| `tests/sanitizer_check.sh tsan` | PASS, 68 run, 0 failed (837 s) |
| `tests/sanitizer_check.sh asan` | PASS, 82 run, 0 failed (539 s) |
| Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` | rc 0 |

The devel baseline ran on the head before the three source-slicing fixes (same logic, functions moved); it was not rerun. **Review round (N1 to N7), head named in the report, fresh tree, fstor007, load about 2 (`uptime` in `gates/uptime.txt`).** Raw logs: `~/efs-artifacts/k127d-20261119/` on the ORCD home (`SHA256SUMS` inside). The quiesce runs on every settle, not only on a rollback: a known cost.

| Step | Result |
|---|---|
| `make -j16 all`, `make -j16 efsd`, `make tests/faults/efsd` | rc 0 |
| `make -k test` | rc 0 (208 s); a first run failed `check_group_view_privacy.py` because the new test set `v_has` through the slot table; it now publishes through `host_publish_view` with wrapped core getters |
| `test_make_test_recipe.py`, `gen_settings.py --check`, `test_raft`, `test_snap_import_pump` | rc 0 |
| `below_applied_mutants.sh`: baseline and m1 to m15 | baseline passes; every mutant fails one of the two tests (`mut3/times.tsv`); a first m15 run hung because one releaser thread served both workers, fixed with one releaser each |
| `tests/sanitizer_check.sh tsan` | PASS, 68 run, 0 failed (816 s) |
| `tests/sanitizer_check.sh asan` | PASS, 82 run, 0 failed (529 s) |
| Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` | rc 0 |

The live run was not repeated in this round: it exercises code the round did not change except the fail-closed return in `host_applied_rewind`.

## Limits and not verified

- An image below the member's own `snap_idx` is still unseen (log gap, see above); not tested live.
- The no-stale-dispatch argument (pump-only settles, Gap 1 section) is read, not tested; the quiesce and the lowerings have unit tests.
- Side effects of `host_apply` outside the store were audited by reading; no exhaustive proof.
- The live run is one shape on one host with a held apply, not a K119 mark after a restart; a crash during the rollback install was argued, not injected.
- Gap 2 is tested in the core (a hook inside the persist); the host routes are not driven through a real network persist.
