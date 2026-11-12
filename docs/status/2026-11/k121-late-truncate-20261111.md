# K121: a truncate the caller was told had failed is applied later (Task GA)

**Current state (Nov 12, round 3): PARTLY FIXED. The truncate is refused when its caller's observed state moved before the member that executes the request checks it; K121 stays OPEN and blocks alpha: coordinator to rule on the four cases below.** A truncate names what its caller observed (`revision`, `content_epoch`, `size` from a getattr taken after its own dirty data was flushed). The member that executes the request (any member that hosts both Raft groups, not necessarily the leader) refuses it, with no effect and no receipt, when any of the three moved; the apply refuses a moved epoch or base size and a session that is no longer established. Still open, in order of weight: (1) **a copy checked on a non-leader member and forwarded to the leader**: `host_propose_impl` forwards the finished entry (`host_remote_cmd`, 30 s I/O wait) and the leader appends it unchecked, so a copy that passed the check, was held in the forward past the caller's 8 s deadline and then lands cuts a later overwrite inside the file (touches neither epoch, base size nor session): [`tests/test_k121_fwd.py`](../../../tests/test_k121_fwd.py) RESULT A 3 of 3 on amd (file 50000 bytes after a 100000-byte overwrite that was fsynced and read back); fails by design, listed in `NOT_WIRED`; (2) **the truncate that is proposed and committed only after the caller's error, with a lane-local publication in the other Raft group in between** (the residual window; apply layer: [`test_k121_window_open`](../../../tests/test_meta_apply.c)); (3) **the application's own unflushed write**: the late copy is still applied (mode `unflushed`, RESULT C, 3 of 3 on both trees), bytes 50000 to 200000 are cut although the call failed, the unflushed write survives and fsync succeeds; (4) **directory operations**: a held UNLINK or RENAME applied after their error removes the file or replaces the target (RESULT A; unchanged by this task). Fixed and tested (intel1, round 2, and amd, round 3): the live-client, overwrite and fenced orders (`slow`, `overwrite`, `fenced`) and the session-only order (`session`), the two-client refresh test.

Source: devel `10be1dc15` (phase 1 head) plus this branch's commits. Build: `make` and `make tests/faults/efsd` on intel1 (`-DEFS_FAULTS` for the fault build, build id `unknown`). Environment: intel1 (8 cores), three loopback efsd (`tests/k33_daemons.py`), TCP transport, `EFS_RAFT_DBG=1`, efs-fuse mounts on node 1 (node 2 for the second client), both Raft groups led by node 3, buffered I/O, 1 GiB quota per node. Test-only hook: the existing `EFS_FAULT_HOLD_REQUEST_FILE` (`src/server/handler.c:271`); no new hook. Raw output: `~maik/efs-artifacts/taskGA-20261111/` on intel1 (`SHA256SUMS`); the run trees were deleted after the logs were copied.

## The field and why it is enough

**Field.** `revision` = 1 + the sum of the `seq` of the inode's write lanes, read in the validated getattr collect (`efs_meta_apply_getattr_rev`, `src/meta/meta_apply/attr.c:43`, the sum at `:191`, taken from the same stable lane vector as the size). It travels in the inode reply in the 8 bytes that were `reserved_off`/`reserved_len` (`struct efs_inode.revision`, `include/efs/metadata.h:136`; same size and offset). Zero means unknown; a real value is never zero because the sum starts at 1 (a live file can have sum 0 before its first publication).

**Why a lane `seq` sum moves with every write.** Every writer of a lane record reads it and writes it back with `seq` equal or larger; none sets it lower: publish (`publish.c:436,481,507`), chunk (`chunk.c:476`), pack (`pack.c:182`), truncate sweep (`tsweep.c:226`), lane fence and adoption (`lanes.c:164` does `lane.seq++`; `:316`), utimens stamps (`mtime.c:53,111`), append reservation (`append.c` lane images). The fence-history append at `lanes.c:150` changes only the history record; the lane's `seq` is bumped by the explicit `lane.seq++` that follows. A lane record is deleted in one place only, the sweep of a reaped inode (`sweep.c:291`), whose generation is already dead (the key carries the generation). `active_lanes` is only OR-ed (`lanes.c:44,617`, `publish.c:507`), never cleared; a lane that joins adds its `seq`, so the sum only grows. Creation of a lane at `seq` 0 does not move it, and the first publication does. A wrap of the 64-bit sum is not reachable. `sim_*` and tests were not reviewed.

**Which operations move it.** Every publication (overwrite inside the file, extension, hole fill), every lane fence and adoption, every utimens stamp, every append reservation. **Which do not**, and what covers them: a truncate (shrink moves `content_epoch`, extend moves `base_size`: the caller's tuple also carries `content_epoch` and the stat `size`, and the apply checks the row's epoch and `base_size`), chmod/chown (not content). The caller cannot see `base_size`, so the tuple carries the stat `size`, which an extend always changes unless it changes nothing visible.

**Proof (b), the failure and the decision.** The apply of a truncate entry runs in the inode shard's Raft group, and the lane records of one inode lie in both groups (`efs_kv_lane_shard`, `src/kv/kv_key.c:32`, an odd stride; `efs_raft_shard_group`, `include/efs/raft.h:84`). The apply cannot deterministically recompute the sum on every replica. Coordinator decision (Nov 12): the revision is compared **at execution**, by the member that runs the request, under the ReadIndex over both groups (round 3: this is any member hosting both groups, not only the leader; see the first open case); the apply re-checks `content_epoch` and `base_size`. No per-inode revision was added to the inode row.

## Wire and code

- **Wire.** `struct efs_msg_inode_setattr` gains `pad`, `expect_revision`, `expect_epoch`, `expect_size` (`include/efs/protocol.h:1390`, SIZE only; the 4 bytes of tail padding became `pad`, the struct grew by 24 bytes). `struct efs_inode.revision` replaces two reserved words (same size). No other message changed. The raft entry (`HOST_TRUNC_LAZY_LEN`, 86 bytes) is unchanged: the executing member's check is not in the entry, so a leader that receives a forwarded entry cannot repeat it.
- **Client** (`efs_client_truncate`, `src/client/ops.c:1624`, the loop at `:1676`). After the dirty-data flush it does a fresh `efs_client_rpc_getattr` (so no cached revision to go stale; one extra round trip per truncate), sends the tuple, and on STALE repeats getattr and sends again under a **new** identity, while the caller's deadline (8 s, `efs_fuse_truncate_ino`) has not passed. No new retry count, sleep or bound. Without a deadline (no FUSE caller does that) a STALE is returned as it is. At the deadline the caller gets EIO; a continuous writer can starve a truncate until then.
- **Executing member** (not necessarily the leader; `host_truncate_lazy`, `src/server/raft_host.c:21967`): after `host_read_index`, row, lane read and `getattr_rev` it runs `host_sess_gate` (as chmod, `:22178`) and `efs_meta_apply_truncate_precond` (`src/meta/meta_apply/append.c:321`): OK if the identity already has a receipt (the apply answers the recorded result) or if revision, epoch and size equal the caller's; otherwise STALE. Zero revision never matches. A refusal writes nothing and leaves no receipt (log: `truncate refused: state moved since the caller looked` / `session not established`, `EFS_RAFT_DBG`).
- **Apply** (`apply_truncate_lazy_cmd`, `raft_host.c:1958`): `efs_meta_apply_truncate_checked` (round 3: `efs_session_accept`, then `efs_meta_apply_truncate_lazy`), as SETATTR does; the existing epoch/base-size check refuses a moved state with nothing written.
- **Session in `fenced` mode.** Unmounting the first mount revokes its session on the server: the held copy ran after the unmount and was refused by the executing member's session check (`truncate refused: session not established ... rc=-27`), not by the tuple. The check refuses a copy of any identity whose session is not established when the request runs (unmount, fence); it cannot refuse a copy of a live session, which is the tuple's job.
- `efs-mgmt raft-setattr` with SIZE sends no tuple and is refused (STALE): fail-closed.

## Condition 1: nothing can park the request between the compare and the proposal

(Round 3 correction: this holds inside the executing member. Between that member's proposal and the leader's append there is the forward, which can be held: first open case.)

In `host_truncate_lazy` the order inside one loop pass is: `host_read_index` / row / lanes / `getattr_rev` (`:22006`-`:22013`), `host_sess_gate`, `efs_meta_apply_truncate_precond` (local KV reads), the `kind` decision (`:22041`), packing, `host_propose` (`:22059`). The only hook between them, `EFS_FAULT_TRUNCATE_BEFORE_FILE` (`:22055`, test builds), answers BUSY and recaptures, it does not park. `EFS_FAULT_HOLD_REQUEST_FILE` holds in the handler before the request is dispatched (`handler.c:271`-`:300`, released and dispatched at `:1571`), i.e. before `server_raft_host_setattr`, not inside it. `host_propose_impl` can wait only on its own locks (disk-sync hold, `h->mu`, proposal queue); no hook, no external wait. So a hold can delay a request before the check, never between check and proposal. The wait after the proposal (`host_wait_verdict`) is after it.

## The residual window, from the code

A truncate entry that **passed the check, was proposed, and commits and applies only after the caller's error**, with a lane-local publication in the other Raft group in between:

- **(a) Can it stay uncommitted longer than the 8 s bound and still commit?** Yes. `host_wait_applied_own` gives up after its wait cap (`HOST_APPLY_WAIT_CAP_US`, 2 s, `raft_host.c:104`) and answers BUSY, but nothing removes the entry from the Raft log. If it reached a follower and the leader is lost, or the inode's group has no leader for a while, a later leader commits it (Raft commits entries of earlier terms with the next entry of its own term) at any time after the caller's error. The client's 8 s deadline is client-side only.
- **(b) What the apply does to a lane in the other group that has a newer publication.** It cuts it. The apply checks the row's `content_epoch` and `base_size`; a lane-local publication (`publish.c:504`, `lane_local`) changes neither (the row is not in that KV). A SHRINK bumps the epoch and appends the boundary to the fence history; the lane keeps its old `fenced_epoch` until its adoption (`lanes.c:164`, `:316`), and the getattr collect counts a lane's EOF only under the current epoch (`attr.c:115`), so the newer chunk is masked and then swept (`tsweep.c`). Neither the lane fence nor an epoch check on the lane side refuses or keeps the newer chunk.
- **(c) Reproduced at the apply layer:** `./tests/test_meta_apply test_k121_window_open` (unwired, run by name, **fails by design**, 2 checks): the check passes, a lane-local publication on lane 1 extends the file to 257 chunks, the entry applies with the row it was proposed from, the apply returns OK and the size is 64 chunks plus 100 bytes. Not fixed: coordinator rules.
- **Two leaders (condition 4).** A deposed leader that still passes the check proposes an entry that cannot commit unless the new leader's log has it (the election restriction makes the new leader's log contain every committed entry, and an entry that did not reach a majority is overwritten), and the waiter matches `(index, term)` (`host_arc_verdict`), so the deposed leader cannot answer success for it. If the new leader's log has it, it is the same late-commit case as (a).

## Tests, before and after (intel1)

Nine consecutive fixed-tree runs (3 each of `slow`, `fenced`, `overwrite`) passed with the refusal line in the server log. An earlier chain of the same runs, started right after the devel runs, lost 4 of 9 to the shared harness (`tests/k33_daemons.py` `status()`: `Cannot connect to 127.0.0.1:<port>` when a daemon takes longer than three 0.5 s tries to listen); that is a startup race of the harness, not of the test or the fix, and was not changed.

| test | devel `10be1dc15` | fixed tree |
|---|---|---|
| `test_k121_late_truncate.py slow` | RESULT A 3 of 3 (phase 1 and again with the final script) | RESULT B 3 of 3, refusal line seen |
| `... fenced` | RESULT A 1 of 1 | RESULT B 3 of 3, refused by the session check |
| `... overwrite` (100000 bytes overwritten inside the file, size unchanged) | RESULT A 3 of 3 (file 50000 bytes, the overwrite lost) | RESULT B 3 of 3 |
| `... unflushed` (write past the end, no fsync, copy released, then fsync) | RESULT C 3 of 3 | RESULT C 3 of 3: **late copy applied**, fsync ok, A bytes 50000-200000 cut, Z bytes kept |
| `test_k121_client_refresh.py` (client B extends between A's look and A's truncate) | fails 1 of 1 (`refused=0 applied=1`, A's truncate applied on the stale look) | PASS 3 of 3: A returns OK in 0.08-0.13 s, file 50000 bytes intact, node 3 `refused=1 applied=1` |
| `./tests/test_meta_apply test_k121_truncate_precond` | does not exist | PASS (6 cases: matching tuple applies; stale refused with nothing changed; same identity after success returns the recorded answer; a refused copy leaves no receipt, the same identity and a later one apply; extend after only `base_size` changed refused at the check and at the apply; overwrite inside the file, size and epoch unchanged, refused by the revision) |
| `./tests/test_meta_apply test_k121_window_open` | n/a | fails by design (the window) |

Registered: `slow`, `fenced`, `overwrite`, the refresh test in `make test-long` (budget rows 20, 20, 20, 10 s = 1.25 x the slowest of three solo runs, 14.3, 15.0, 14.6, 6.0 s, rounded up to 5 s); the precondition unit case in `make test`. Not registered: `unflushed` and `test_k121_dirop.py` (fail by design; the second is listed in `NOT_WIRED`). Stubs of `test_truncate_prefix.py`, `test_truncate_read_reuse.py` and `test_client_metadata_authority.py` were extended (the extracted truncate functions now call getattr, the precondition check and the session gate; the first two assert the resend and the refusals).

**Mode `stopped` (SIGSTOP of nodes 3 and 2) on the fixed tree, not fixed or asserted:** 4 runs, 3 of them NOTRUN-ORDER (the client's own repeat, same identity, applies when the members resume, before the application writes; the call returned an error for a truncate that took effect, and nothing acknowledged is cut after it) and 1 RESULT B (the late copy refused). The error-after-effect ambiguity is K114's, not changed here.

## Directory operations (STEP 4, determination only)

[`tests/test_k121_dirop.py`](../../../tests/test_k121_dirop.py) (unwired): UNLINK or RENAME(s over f) held on node 3, nodes 3 and 2 SIGSTOPped until the call returns (38 s and 16 s: EBUSY), the application appends 60000 bytes to f and closes, the copy is released. **UNLINK: the file is gone after the release (RESULT A)**; **RENAME over an existing target: f is replaced by s (RESULT A)**, the 260000 acknowledged bytes lost. Devel: UNLINK 2 of 3 A (1 NOTRUN-ORDER: the repeat applied first), RENAME 3 of 3 A. Fixed tree (unchanged code): UNLINK 3 of 3 A (earlier 1 NOTRUN-ORDER, 1 A), RENAME 3 of 3 A (earlier 1 NOTRUN-ORDER, 1 A). These ops carry an op-id and a session like the truncate, but their preconditions are evaluated at execution and no tuple is sent. Not fixed; the coordinator rules (the same shape as the truncate fix would be a name-level precondition, e.g. the target's inode generation and the directory's revision).

## Other lanes

On intel1, tree `claude/task-ga-k121-b357d3`: `make` 0; `make test` 0; `tests/test_make_test_recipe.py` 0; `tests_for.py meta/meta_apply --run` and `client/inode_rpc --run` 0; `test_k114_false_cut.py` truncate, append, create 0; `test_node_waiter_cut.py` halted, slow, two, noreply, deadline, race, gating 0; `sanitizer_check.sh asan` 77 of 77 PASS on the final run (one earlier run failed `k109_stalled_member` once; it then passed 3 of 3 alone on the same build; an unrelated intermittent, not fixed here); `sanitizer_check.sh tsan` 52 of 53, the one failure `k37_segment_rebuild` (K123, reported, not touched).

## Round 3 (amd, Nov 12; tree `claude/task-ga-k121-b357d3`)

Host amd (32 cores, Python 3.14), tree copied with `git archive HEAD`, work in `~/efs-taskGA`, raw output in `~/efs-artifacts/taskGA-20261112-r3/` on amd (`SHA256SUMS`). Both Raft groups led by node 3, mounts on node 1 (and node 2), TCP, `tests/faults/efsd` (build id `unknown`), `EFS_RAFT_DBG=1` for the log lines the tests read.

**Step 0.** Devel `d59f038be` (wave 87) merged without hooks. Conflicts: `Makefile` (both sides kept), `docs/status/2026-11/ledger.md` (devel's, regenerated). `src/server/raft_host.c` and `src/client/inode_rpc.c` merged without conflict; the reply-wait hook calls (`efs_client_conn_await_reply`, `rpc_reply_wait_cut`) are as devel has them. The ledger entry is one file, `20261112-018-k121-late-truncate.md`. `make -j` and `make test` pass on the merged tree (step 7).

**Step 1: tests for the two session checks.** Both checks sat untested: `fenced` reported "state moved" with both removed. New: mode `session` of `test_k121_late_truncate.py` (as `fenced`, nothing written after the remount, so only a session check can refuse the held copy; registered in `make test-long`, budget row 20 s) and the unit case `test_k121_session_at_apply` in `tests/test_meta_apply.c` (a session revoked between propose and apply: the entry is refused `FENCED`, nothing written, no receipt; an unknown session `UNREGISTERED`). For the unit case the apply-side check moved into `efs_meta_apply_truncate_checked` (`src/meta/meta_apply/append.c`, session check then `efs_meta_apply_truncate_lazy`); `apply_truncate_lazy_cmd` calls it, and a source-order assert in `tests/test_k121_recapture.py` fails if the apply calls the bare function. Same behaviour as before.

| mutant (built and run on amd) | `test_k121_session_at_apply` | `session` live, 2 runs |
|---|---|---|
| handler-side `host_sess_gate` call removed | passes | fails: no refusal line; **the file is not cut**: the apply-side check refuses (`apply truncate-lazy rc=-27`), so the handler gate saves the proposal, not the data (the live script now labels this RESULT D) |
| apply-side session check removed | **fails** (3 checks) | passes (the handler refuses first) |
| both removed | **fails** | **fails: RESULT A, file cut to 50000 bytes**, 2 of 2 |
| none (the tree) | passes | RESULT B, 3 of 3 |

So the reviewer's cut file needs both checks gone; with only the handler check gone the data survives.

**Step 2: a ReadIndex for every attempt.** `host_truncate_lazy` cleared `covered` only once, so after a BUSY recapture the precondition compared the caller's tuple with state no ReadIndex of that attempt covered. `covered = 0;` now starts every attempt (the extra round trip is paid only on a retry). Checks that fail without the clear: `tests/test_truncate_read_reuse.py` (the production function with stubbed hooks: after a failed verdict the retry must read both groups again, `reads == 2` each; it aborts on the mutant) and a source-order assert (`tests/test_k121_recapture.py`, in `make test`, because no unit harness stages a BUSY recapture of the real hook order).

**Step 4: the probe.** [`tests/test_k121_fwd.py`](../../../tests/test_k121_fwd.py) (the reviewer's probe, `time.sleep` replaced by a wait on the apply line): leaders on node 3, the truncate held on node 3, leaders moved to node 2, released (node 3 is a follower, checks, passes, forwards), the forward held on node 2, EBUSY at 8.0 s, 100000 bytes overwritten, fsynced and read back whole, the forward released. **RESULT A 3 of 3** (file 50000 bytes; apply line `applied truncate-lazy ... size=50000 kind=1 rc=0`). Not wired; fails by design; in `NOT_WIRED`.

**Step 5: what the exact-image mtime transaction costs today** (measurement only; [`scripts/evidence/k121/utimens_cost.py`](../../../scripts/evidence/k121/utimens_cost.py), `--calls 200`; quiet host, load 0.07). An active lane is one a client has written a chunk for (chunk index % 64; the lane bootstrap sets the inode row's `active_lanes` bit); a file with N lanes is N chunks, 4096 bytes each at `i * 128 KiB`, fsynced. `host_regular_mtime` (`raft_host.c`, driver of `host_mtime_prepare`) proposes one PREPARE entry per image (the inode row and each active lane) with a wait each, then DECIDE and RESOLVE.

(a) 200 calls each, ms (run 3 of 3 full runs; the other two full runs for 8 and 64 lanes agree within 10%):

| active lanes | utimensat p50 | p95 | max | ftruncate +1 byte p50 | p95 | max |
|---|---|---|---|---|---|---|
| 1 | 2.16 | 2.77 | 6.22 | 0.41 | 0.57 | 1.18 |
| 2 | 2.87 | 3.32 | 3.67 | 0.44 | 0.57 | 0.80 |
| 8 | 5.46 | 6.04 | 7.66 | 0.45 | 0.60 | 0.74 |
| 32 | 15.65 | 17.59 | 20.35 | 0.46 | 0.63 | 0.95 |
| 64 | 29.14 | 32.24 | 34.94 | 0.46 | 0.59 | 0.82 |

(b) a writer on a second mount (`pwrite` 128 KiB at chunk `i mod N`, then `fsync`, in a loop; the file is created and filled by that mount, because a second client overwriting chunks another mount wrote fails with report-stale and EIO with no utimens running, a separate failure) against 200 utimens calls on the first mount; the "alone" writer runs for the same wall time. BUSY answers = `busy_n` of the writer mount's `EFS_RPC_PROF` counter (the client logs no BUSY line otherwise):

| lanes, run | writer ops (with utimens / alone) | writer errors (with / alone) | writer longest call (with / alone) | BUSY answers (with / alone) | utimens EIO of 200 |
|---|---|---|---|---|---|
| 8, run 1 | 1 / 785 | 0 / 0 | 1571.6 ms / 4.7 ms | 4 / 0 | 0 |
| 8, run 2 | 10 / 538 | 0 / 0 | 706.7 ms / 3.3 ms | 6 / 0 | 6 |
| 8, run 3 | 1 / 708 | 0 / 0 | 1512.9 ms / 21.0 ms | 4 / 0 | 0 |
| 64, run 1 | 67 / 2746 | 0 / 0 | 4713.7 ms / 9.9 ms | 13 / 0 | 14 |
| 64, run 2 | 65 / 3091 | 0 / 0 | 4708.7 ms / 15.3 ms | 12 / 0 | 14 |
| 64, run 3 | 30 / 2721 | 0 / 0 | 5508.6 ms / 4.7 ms | 9 / 0 | 10 |

While the transaction runs, the writer makes 1 to 10 operations in about 1.5 s (8 lanes) and 30 to 67 in 5.6 to 6.4 s (64 lanes), against hundreds and thousands alone; no writer call fails, its longest call is 0.7 to 5.5 s. The `utimensat` caller itself gets EIO on 0 to 6 of 200 calls (8 lanes) and 10 to 14 of 200 (64 lanes) while a writer runs. Latency of the calls that return does not change (p50 5.0-5.5 ms and 29.0-29.3 ms).

(c) Raft entries per `utimensat` (commit-index delta of groups 0 and 2 on the leader over 10 calls; idle drift 0): **6, 8, 14, 38.2, 70 for 1, 2, 8, 32, 64 lanes**, i.e. N + 6 beyond one lane. The server has no PREPARE counter or log line, so the split between PREPARE, DECIDE and RESOLVE is read from the code (N + 1 PREPAREs, one each), not counted.

**Step 6: does every acknowledged publication bump its lane `seq` before the acknowledgement?** `test_k121_publication_bumps_seq` (`tests/test_meta_apply.c`, in `make test`) and `test_pub_stage` (staged kind):

| kind | lane `seq` after > before |
|---|---|
| whole-chunk image, first publication and replacement | yes |
| delta span (two spans on one chunk) | yes, each |
| append: the publication within the reserved bar | yes |
| staged publication (PREPARE, DECIDE, RESOLVE COMMIT), both lanes | yes (`tests/test_pub_stage.c`) |
| **append completion** (`efs_meta_apply_append_resolve` COMPLETED, which makes the bytes visible) | **no**: the visible size moves 0 to 64, no lane `seq` and not the revision. `./tests/test_meta_apply test_k121_append_completion_open` (by name, outside the gate, fails by design, 2 checks). The truncate tuple still carries the stat size, which moves, so the truncate check sees it; a design that relied on the revision alone would not. Product not changed. |

*The comment above `struct host_resize_ctx`* (`raft_host.c:18940`, "SETATTR SIZE must not select this path until authoritative client masks/cache validation and writer epochs are wired") dates from the staged D25 logical resize, a transaction that resized a file in one step (PREPARE kind 9, resize capture and execute). That code was removed from devel in commit `09f8af09c` ("remove experimental group A: repair, D25 resize, admission, Raft flow"; the tree has no `meta_resize` or `TXN_RESIZE`), and SETATTR SIZE takes the lazy truncate path (content epoch plus fence history). The struct is now only `{host, hint}` handed to every transaction callback (append, mtime, bootstrap), so the comment is stale. Of the two things it names: client masks exist as `efs_dirty_ranges_clip` (`include/efs/dirty_ranges.h`, clipping a dirty snapshot by the fence history and an authority epoch), which has no caller under `src/` (header and tests only); a writer epoch exists only as the `authority_epoch` / `oldest_complete_epoch` arguments of that function and the lane's `fenced_epoch`; client cache validation by content epoch exists (`efs_client_epoch_note`, `src/client/inode_rpc.c:1582`). Whether they are enough for a resize path was not assessed.

**Step 7 (amd, tree at the commit named in the report).** See the commands and exit codes in the report; raw logs in `~/efs-artifacts/taskGA-20261112-r3/s7/`.

## Still open

- The forwarded-entry case above (new in round 3, first in weight): the check must run where the entry is appended, or the entry must carry what the leader needs to repeat it. Not designed: coordinator rules.
- The residual window above: the coordinator rules.
- The unflushed case: a truncate that was decided before the application's unflushed write is applied after it. The server cannot see the write; closing it needs the client to refuse (abandon) the identity or a server-side fence of the identity at the caller's deadline. Not designed (per the brief).
- UNLINK and RENAME (and the other identified directory operations): same defect, not fixed.
- Reproduction and cleanup: copy the tree with `git archive HEAD | ssh intel1 'mkdir -p ~/efs-taskGA && tar -x -C ~/efs-taskGA'`, `make && make tests/faults/efsd`, `python3 tests/test_k121_late_truncate.py [slow|fenced|overwrite|unflushed|stopped]`, `python3 tests/test_k121_client_refresh.py`, `python3 tests/test_k121_dirop.py [unlink|rename]`, `./tests/test_meta_apply test_k121_window_open`; remove `~/efs-taskGA` afterwards.
