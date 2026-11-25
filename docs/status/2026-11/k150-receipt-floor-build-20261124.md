# K150: receipt floor and window collection: build (Nov 24)

**Verdict: PASS on `make test` (FAIL 0, 3 host-limit NOTRUN), TSan, ASan, the 24-mutant run, `make docs-check` and five live 3-member runs (collect, 3162 touched shards, leaderless, two controls) at tested head `a2815c627`; NOT VERIFIED: the interference cost of a collect on a writing session, a nonzero live skip mask, failover during a sweep, and where the one 502 ms worker pass came from (section 7).**
This page changes no K row, ledger line, checklist item or status README (the coordinator owns them). Plan and review rounds: [plan](k150-receipt-floor-plan-20261124.md); measurement before the fix: [measurement](k150-receipt-windows-20261121.md).

- Purpose: [K150](../k/K150.md), build the fix (user, Nov 24: "Build the fix"): an acknowledgement floor on the per-shard local row, a collect, a fan-out, every window reader consulting the floor.
- Source: branch `claude/r2-k150-receipt-floor-12ae4b`, cut from devel `f6704c81d`, devel `86a61fa18` merged (`9473c56bd`); tested head `a2815c627` (see "Merged head" in section 3 for the merge with devel `49b09516c`; later commits on the branch: `2a0a1a50c` two docs files, this page and graph files only; no `src/` or test changes). Review rounds 1 to 3 are folded in (B1 to B3, N1 to N8). Not merged into devel; K165 is expected to land first.
- Format change: the per-shard local row `(shard, KIND_SESS_LOCAL, uuid)` is now 28 bytes (`established(4) reject_below(4) floor_epoch(4) floor_op(8) floor_wait(8)`, was 8). A row of any other length is refused with `EFS_ERR_PROTO` (fail closed, no compatibility); a store written before needs a fresh format. New log command `EFS_MD_SESS_COLLECT` (sub 21, 50 bytes).

## 1. What was built

| piece | where |
|---|---|
| Row format, single serializer, refusal of other lengths | `src/meta/session.c` (`local_pack`, `local_unpack`; `prepare_owner` re-puts the raw bytes it read) |
| Floor read: `efs_session_floor`, `efs_session_floor_covers`, `efs_session_accept_floor` | `src/meta/session.c`, `include/efs/session.h` |
| Readers: probe and `opid_item` (OPID and WAIT), REDUCE resolve, lock completion and its receipt proof, utimens replay, lease-edge write and probe | `src/meta/meta_apply/init.c`, `src/meta/txn.c`, `src/meta/lock.c`, `src/meta/session.c`, `src/server/raft_host.c` |
| Collect primitive `efs_session_collect` (OPID, WAIT, LEASE_EDGE windows; retires closed-lease tombstones) | `src/meta/session.c` |
| Command `EFS_MD_SESS_COLLECT`: `[tag, sub, uuid:16, epoch:4, word:4, mask:8, ack_op:8, ack_wait:8]`; reply salt is the mask of shards skipped. `host_collect_wrong` (exact length, epoch not 0, mask not 0, word in range, every shard of the mask in this group) refuses a malformed or foreign COLLECT with `EFS_ERR_INVAL` at the leader (RPC entry, before the log, next to FENCE_LOC) and again at the apply dispatch before `apply_session_cmd` (so a wrong-group command never reaches another group's shards from the wrong log, and a wrong length is INVAL, not the incompatible-entry path of UNSUPPORTED). After the proposal the generic command path reads this replica's apply-ring slot for the command's own index and returns its `extra` (the skip mask) as the reply salt; an overwritten slot answers BUSY, never a zero mask | `include/efs/meta_cmd.h`, `src/server/raft_host.c` (`host_collect_wrong`, apply dispatch, RPC entry, generic reply path), allowlist in `include/efs/session_revoke.h` |
| Sweep `efs_session_collect_sweep`: one GET per bitmap word of the owner's touched set, one COLLECT per (word, group) | `src/common/session_revoke.c` |
| Client collector: its own thread (`collect_worker`), started and stopped with the open-retry worker (stopped before the unmount's session revoke). `opid_end` signals an idle edge (both seq spaces empty); the thread waits 100 ms without another edge and then runs one sweep if an ack moved past the last answered sweep. The open-retry worker never sweeps | `src/client/inode_rpc.c`, `src/client/efs_fuse/open.c` |

Rules, as built: a reply is never deleted above the ack (the window stays, the shard is skipped); a probe at or below the floor answers `EFS_ERR_STALE` (ino 0), never a stub OK; a put for a covered seq is dropped and never aborts a REDUCE resolve or a lock completion (B1); a collect skips (never BUSY) while a transaction guards or images the session's local row; floors never decrease and are bound to their epoch; a collect for an epoch the shard has not established changes nothing. The collector sweeps only after an idle edge and 100 ms without another (both seq spaces have nothing in flight, so each ack is next seq minus one) and only when an ack moved past the last answered sweep. A sweep the servers answered, skipped shards or an apply-level refusal (one line on stderr) included, sets done to that ack: the next sweep waits for the ack to move again, there is no timer. Only a transport failure (NOT_PRIMARY, BUSY, IO, NET, NO_QUORUM) repeats on a timer: 5 s, doubling to 60 s, reset by the next answered sweep.

**Deviations from the plan (section 14), all stated.**
- **C3, no dirty bitmap and no `receipt_shard` reply field (accepted by the reviewer).** The sweep reads the owner's touched bitmap (every shard holding a window is in it: a window needs an established session on its shard, and establish registers the touched bit in the same batch). That leaves the directory-operation handlers in `raft_host.c` untouched (R1's K165 area) and removes a client table. The fixed cost is **64 bitmap GETs per sweep** (one per word of the 4096-bit set, whatever the number of touched shards) plus up to 128 COLLECT log entries (one per word and group with a touched shard), paid once per ack advance on an idle mount. One COLLECT covers up to 64 shards of one word and group (the plan said 32).
- **C4, skipped shards.** The plan kept a dirty bit per shard and retried only the skipped shard when its space's ack advanced. As built there is no per-shard state: a sweep that was answered, skips included, sets done to its ack and the next sweep (all words again) waits for the ack to move. A shard that was skipped stays collectable by that next sweep; a mount that goes idle right after a skip leaves that shard's window until its next ack advance, the next fence or unmount. The first build repeated the full sweep every second on a skip (a poll with unbounded log growth); that is fixed (review B3).
- **C5, collector.** As planned: a thread of its own, woken by the idle edge (`opid_end`), stopped before the unmount's revoke; the open-retry worker never sends. Differences: no generation bits (there are no dirty bits), a 100 ms quiet window after the last edge before a sweep, and a transport failure repeats on a 5 s timer doubling to 60 s (bounded, reset by an answered sweep; a refusal at apply level is never repeated on a timer). The first build ran the sweep inside the open-retry worker with a 5 s deadline (review B2); it no longer does.

## 2. Rows and bytes

Apply level, in-memory KV, `./tests/test_session test_k150_window_growth` (a live session and one never collected, 8 shards touched plus one lock-only shard and one lease-edge shard; every op-id acknowledged; `k150-measure:` line):

| | OPID rows / bytes | WAIT rows / bytes | EDGE rows / bytes |
|---|---|---|---|
| before the collect (live and dead session) | 16 / 1524 | 9 / 621 | 1 / 73 |
| after the collect of the live session on its 10 shards | 8 / 552 (the dead session's) | 0 / 0 | 0 / 0 |

Local rows (not windows) are never deleted: one per touched shard and session, 28 B value (was 8): +20 B per touched shard.

Live, 3 members on loopback, one mount, `tests/test_k150_live_collect.py` (40 directories x 3 files, flocks on every 8th directory, then idle and still mounted; rows by `efs-mgmt kvdigest`, groups 0 and 2, member 1):

| build | after workload (OPID / WAIT / EDGE / LOCAL) | idle | killed mount (SIGKILL), second session |
|---|---|---|---|
| devel `f6704c81d` (`none` mode, 60 s idle) | 41 / 5 / 40 / 41 | 41 / 5 / 40 / 41 after 60 s | not run |
| this branch `a2815c627` | 41 / 5 / 40 / 41 | **0 / 0 / 0 / 41 after 2 s** | 41 / 5 / 40 stay 10 s after the kill (LOCAL 82) |

Bytes per row in the live run are not measured (kvdigest counts rows): at one receipt a window is 69 B (OPID, WAIT) or 73 B (EDGE), the apply-level numbers above.

Wide and outage runs (same harness, modes `wide`, `leaderless`, `leaderless0`, `leaderless1`; the mount runs with `EFS_OPEN_RETRY_STATS=1`, which prints one line per sweep and the open-retry worker's longest pass at stop):

| mode, tested head `a2815c627` | windows after | sweeps (rc, ms, touched, commands) | worker passes / longest pass |
|---|---|---|---|
| `wide`: 6000 directories, one file each, 14.2 s | OPID 3162 / EDGE 3162 / LOCAL 3162 -> 0 / 0 / 3162 after 2 s | one: rc 0, 53 ms, 3162 shards, 128 COLLECT commands | 166 / 1 ms |
| `leaderless`: workload, members 2 and 3 SIGKILLed 45 s, restarted | 0 / 0 / 0 (LOCAL 41) | rc -13 5000 ms, rc -6 5003 ms, rc -6 5002 ms (3 attempts inside the outage, then one answered): rc 0, 65 ms, 41 shards, 37 commands | 515 / 1 ms |
| `leaderless1`: workload, collected, then the outage | 0 / 0 / 0 | rc 0, 13 ms, 41 shards, 35 commands | 512 / 1 ms |
| `leaderless0`: no workload, the outage | 0 | none | 473 / 0 ms |

The failed attempts last 5 s each (the rpc deadline of the collector thread) and are spaced by the 5 s timer, so the collector costs one blocked thread, never a pass of the open-retry worker (the first build blocked the worker for 5 s per attempt, review B2). Earlier runs of the `leaderless` mode on the pre-final tree (`00ccd3d37`) showed `max_pass_ms` 503, 502, 0 and 0; both 502/503 ms values are the `efs_open_retry_pass` duty (its own 1 s deadline) in runs where an operation was in flight; two control runs with the collector disabled (a build without the sweep) showed 1 ms and 0 ms and the no-workload and collected-first controls 1 ms, so the control did not reproduce an operation in flight and the attribution of the 502 ms to the retry duty rather than to the collector is not proven (section 7). Final-head runs: 1 ms.

## 3. Evidence run

Hosts: fstor007 (`make test`, `make docs-check` on the Mac worktree) and node9900 (TSan, ASan, mutants, live runs; 192 CPUs, load 1 to 2 at the time, no other session's test on the host during the live runs, `qualify.py` not running); Python 3.9.25 on both; trees from `git archive` under `/tmp/efs-r2-*`; libfuse 3.16.2 prefix `/data1/efs/deps/libfuse` on node9900 (`EFS_FUSE_PREFIX`). Raw logs of the final runs: `~/efs-artifacts/k150-collect-20261124/` (shared ORCD home, `SHA256SUMS` checked, its own sha256 `1c0361dca6c8e0d2d4047ae54b18f2f7b541032efc99ae9ce8d6b8eb6e2a7de4`; an earlier copy under `/data1/efs/evidence` was removed; sha256 prefixes: tsan.log `f48acafb878a72b1`, asan.log `6b79ba9c5069b6ff`, mutants.log `a6774801e40a393d`, live-collect.log `ef4ac44c1889aa1c`, live-wide.log `55c81374e841d52d`, live-leaderless.log `f2bb849fa7bd7f47`, live-leaderless0.log `000811a4968a01fd`, live-leaderless1.log `256846d666377b44`, rc `d343836dd00d4fd1`; the earlier runs and controls in `earlier/`).

| run | exit / result |
|---|---|
| `make test` at `a2815c627` (fstor007, `EFS_TEST_JOBS=8`) | summary: TOTAL 851 FAIL 0 NOTRUN 3 STATUS INCOMPLETE, 982 s, OVERBUDGET 2 (`test_k131_rename_open` 35.6 s of 30, `test_k110_barrier_history` 10.1 s of 10); script rc 3 = INCOMPLETE because of the 3 host-limit NOTRUN (`test_cluster_stop`, `test_rdma_memcheck`, `test_qualify_rdma_live`: no cluster scripts, no valgrind headers, no RDMA), which are the same on every gate host |
| `make test` at `c89bb6421` (first try) | FAIL 7: five source-slicing harnesses (`test_create_request`, `test_open_retry_fairness`, `test_stop_dirty_drain`, `test_namespace_owner_once`, `test_namespace_session_apply`) did not compile after the review commits (`host_collect_wrong`, the worker stats and `collect_idle_edge` landed inside the sliced regions); `test_pump_logging` and `test_server_processes` failed once while R1's suite was running on the same host and passed alone and in the next full runs. Second try at `502197362`: FAIL 2 (`test_fuse_lease_retention`, `test_pending_create_cleanup`: the stats globals moved out of their slices). All fixed in `a2815c627`, then FAIL 0 |
| `make docs-check` (Mac, worktree at `a2815c627` plus the docs commit) | rc 0 after adding `host_collect_wrong` to `docs/how-it-works/raft-host-map.md` and regenerating `diagnostics.md` |
| `bash tests/sanitizer_check.sh tsan` at `a2815c627` (node9900) | PASS, 70 run, 0 failed, 821 s, rc 0 |
| `bash tests/sanitizer_check.sh asan` at `a2815c627` (node9900) | PASS, 84 run, 0 failed, 519 s, rc 0 |
| `python3 scripts/evidence/k150/mutants.py TREE` (node9900, tree of `a2815c627` plus the mutants script; baseline check first) | baseline ok, 24 of 24 mutants killed, rc 0 |
| `python3 tests/test_k150_live_collect.py collect`, `wide`, `leaderless`, `leaderless0`, `leaderless1` (node9900, final head) | rc 0 each (tables in section 2) |
| `./tests/test_session`, `./tests/test_txn`, `./tests/test_session_fence_guard`, `./tests/test_meta_apply`, `./tests/test_open_interface` (fstor007) | rc 0 (the new floor, collect, bounds, snapshot and window-floor invariant cases are in `test_session`) |

A first set of TSan, ASan and mutant runs on node9900 at `c89bb6421` failed to build (no libfuse 3.12 in the host default); they are not counted. The mutants script now refuses a baseline that does not build and pass, so a build failure can no longer read as "killed". The sanitizer and mutant runs before the last two review commits (`00ccd3d37`: TSan 70/0 840 s, ASan 84/0 521 s, 22 of 22 mutants) were rerun on the final head; only the final-head results count.

Mutants (24): probe ignores the floor; `opid_item` records a covered seq; REDUCE resolve writes a covered put; REDUCE resolve aborts instead of dropping it; lease-edge write and lease-edge probe ignore the shard floor (two); collect deletes a window holding a reply above the ack; collect lowers a floor; collect ignores the epoch; collect does not compare the floor epoch; collect floor ignores the window watermark; a row of another length reads as floor 0; the leader and the apply accept any COLLECT (two); the COLLECT check ignores the group of the mask, the length, the epoch, the word range (four); the reply drops the skip mask; the lock receipt proof and the utimens replay ignore the floor (two); the collector never sets done after an answered sweep, retries an apply-level refusal on the timer, sweeps without the quiet window (three).

Equivalent, not claimed: the floor branch in `lock_complete` is unreachable at apply level, because `lock_receipt_probe` answers STALE for a covered seq first in the same apply.

### Merged head (devel `49b09516c`, K165 landed) and the delta-review edits

Tested tree: branch head `a0e74ddbd` merged with devel `49b09516c` (merge conflicts only in two generated files, `include/efs/settings.h` and `docs/how-it-works/diagnostics.md`, both regenerated; `raft_host.c`, `txn.c`, `session.c`, `inode_rpc.c`, `budgets.tsv` merged without conflict) plus two later edits: a lower-bound check on the quiet window in `tests/test_k150_collector.py` (kills the "sweeps without the quiet window" mutant) and the mutant text for the reworked wait. Seams: no function holds both K150's floor check and a K165 intent check; K165's `efs_report_blocked`, `efs_txn_ino_fold`, `host_report_blocked`, `host_ug_pin_victim` and `host_drop_parts` (TXN_BATCH of DROP) sit beside, not inside, the floor code. Hosts fstor007 (`make test` and live runs, other sessions' TSan/ASan runs and a rename test running at the same time) and node9900 (sanitizers, mutants, load 5 to 20). Evidence: `~/efs-artifacts/k150-merge-20261124/` on the ORCD shared home (`SHA256SUMS` there, its own sha256 `3e738839…4472`).

| run | result |
|---|---|
| `make test` (fstor007, `EFS_TEST_JOBS=8`) | TOTAL 859, FAIL 0, NOTRUN 3 (host limits), STATUS COMPLETE, 976 s |
| `tests/sanitizer_check.sh tsan` | PASS, 70 run, 0 failed, 817 s |
| `tests/sanitizer_check.sh asan` | first run FAIL 1: `pump_logging` (log assertion `raft-obs: ` missing; the same test failed once before under load and passed alone); rerun of that entry alone PASS (84 s). Not a K150 test; the cause under load is not found |
| `mutants.py` (baseline: 3 C tests and 5 Python killers) | first run: 27 killed, 1 SURVIVED (collector sweeps without the quiet window: the harness only checked an upper bound); test fixed; final run: baseline ok, 28 of 28 killed, rc 0 |
| `test_k150_collector.py` on Linux | PASS, 1.4 s |
| `make docs-check` (Mac) | rc 0 |
| live `collect`, `wide`, `leaderless`, `leaderless0`, `leaderless1` | rc 0 each. `wide`: sweeps 239 ms (2001 shards, 13 skipped) then 50 ms (3162 shards), worker max pass 2 ms. `leaderless`: three 5 s attempts failed (rc -6), then rc 0 in 13 ms, worker max pass 1 ms. Controls: worker max 1 ms |

## 4. Reproduce

```
make -j16 all efsd tests/faults/efsd          # EFS_FUSE_PREFIX=<libfuse3 >= 3.12 prefix> where the system libfuse is older
./tests/test_session && ./tests/test_txn && ./tests/test_session_fence_guard
make test && python3 tests/test_make_test_recipe.py && python3 scripts/gen_settings.py --check && make docs-check
bash tests/sanitizer_check.sh tsan; bash tests/sanitizer_check.sh asan          # same EFS_FUSE_PREFIX and LD_LIBRARY_PATH
for m in collect wide leaderless leaderless0 leaderless1; do python3 tests/test_k150_live_collect.py $m; done   # `none` on a devel tree prints the baseline
python3 scripts/evidence/k150/mutants.py <built tree>                            # edits and restores the tree; rebuild after
```

Prerequisites: FUSE for the live test (NOTRUN without); run the live and timed modes on a host with no other test running. Cleanup: the live test removes its work directory; scratch trees under `/tmp/efs-r2-*` were deleted with `edelete`. `sh scripts/rebuild-code-graph.sh` and `python3 tests/test_code_graph.py` pass on the Mac.

## 5. Tests added or strengthened

`test_k150_window_growth`, `test_k150_floor_replay`, `test_k150_row_format`, `test_k150_edge_collect`, `test_k150_collect_bounds`, `test_k150_snapshot` (floor row survives `efs_kv_group_export`/`import`, collected windows are not resurrected) and `check_window_floors` (invariant: no OPID/WAIT window holds a reply at or below its floor) in `./tests/test_session`; `test_opid_floor_reduce` and a strict `sk == 1 && busy == BUSY` for the REDUCE-prepare intent in `./tests/test_txn`; 28-byte rows in `tests/test_session_fence_guard.c`; `tests/test_k150_reader_guard.py` with `tests/k150_window_sites.tsv` (every `opid_get`, `edge_window_key` and `efs_meta_apply_opid_probe` site, 62 sites in 14 files with a digest of the matching lines, and every session-row buffer filled by `local_pack`); `tests/test_k150_collect_gate.py` (compiles `host_collect_wrong` from the production source; the leader, apply and reply-salt branches); `tests/test_k150_collector.py` (idle edge, quiet window, skip, refusal, transport retry, an idle edge during a pending retry, the delay clamp, prompt stop; event driven: every positive check waits on the stub sweep's condition variable, timers scaled to 10/50/120 ms); `tests/test_k150_sweep_refusal.py` (a refused or unreadable bitmap word does not starve the later words; the first error is returned); `tests/test_k150_lock_proof.py` (`host_lock_receipt_proof` in both seq spaces); `tests/test_u4_utimens_receipt.py` (a covered seq answers STALE without a transaction or proposal); `tests/test_k150_live_collect.py` (test-long). Source-slicing harnesses got stubs for the new symbols (`collect_idle_edge`, floor functions, `efs_arc_view`/`host_arc_read`) and 28-byte session-row fixtures. New rows in `tests/budgets.tsv`.

## 6. Answers to the review questions and residue

- **Skip mask:** the first build never returned the mask (the reply salt was not read from the apply ring); now the reply reads this replica's apply-ring slot for the command's own index and answers BUSY when the slot was overwritten. Source-tested (`test_k150_collect_gate.py`); no live run produced a nonzero mask.
- **`efs_txn_key_exclusive` under a REDUCE intent:** returns BUSY on any intent row, so a collect skips; asserted strictly by `test_txn`.
- **Snapshots:** the floor is a KV row of its group (selected by shard prefix), so it travels with the snapshot; there is no process-state cache of it (`test_k150_snapshot`).
- **N5, old 8-byte row:** answers `EFS_ERR_PROTO` per request, no startup refusal, fence of such a session also PROTO; a fresh format is required (AGENTS.md).
- **N7, COLLECT authorisation:** by session uuid only, the same trust model as FENCE_LOC.
- A dead client's windows stay until an operator fence (K129 ruling, unchanged); a clean unmount fences and deletes them.
- The local row (28 B value) per touched shard and session is never deleted: the remaining O(touched shards) state.
- A mount that is never quiet is never swept (each window is bounded: one row per kind and shard, 16 receipts).
- A shard skipped (guard or a reply above the ack) is collected by the next sweep after the next ack advance, or at fence or unmount.
- The per-inode `APPEND_RECEIPT` and `TRUNCATE_RECEIPT` windows are not collected (out of scope, plan section 0.6).

### Delta review of `10e6e050d` (nits 1 to 8)

1. **Retry delay:** `collect_next_delay` clamps to the maximum (5, 10, 20, 40, then 60 s); tested directly, and in the harness with a 50/120 ms pair whose doubling (200) would overshoot.
2. **Edge during a retry:** an idle edge no longer replaces a pending retry's wait with the quiet window; only a retry-free wait is debounced. Tested (gap to the next sweep at least the retry delay, not the 10 ms quiet window). With one group leaderless and an active mount the sweep now repeats on the 5 s, 10 s, ... timer, not every 5 s.
3. **Clock:** the collector's condition variable is on `CLOCK_MONOTONIC` (`pthread_condattr_setclock`, as `raft_host.c`, `write.c` and `bufpool.c` do); the deadlines already used it.
4. **Sweep past a refusal:** `efs_session_collect_sweep` continues past a refused or unreadable word and returns the first error; the collector then treats it as before (transport error: timer; apply refusal: done). Test `test_k150_sweep_refusal.py` with a refusing word in the middle and a failing GET.
5. **Op space with a blocking lock wait:** deviation removed, not declared. `opid_end` signals the idle edge when the space of the ended identity is empty (op space: op slots; wait space: wait slots), and `collect_once` already sweeps each space on its own ack, so a blocked flock wait no longer holds the op space's windows. A wait-space window is collected only when no wait is in flight; a lock wait that blocks for hours holds only its own space's windows (at most 16 receipts per shard). Mutant: both-spaces edge.
6. **Mutants:** the baseline now builds and runs the three C tests and the five Python killers (collect_gate, collector, lock_proof, utimens, sweep_refusal); a mutant that only breaks the build prints BUILD and counts as a failure, not as killed. Four mutants added (delay clamp, edge shortens a retry, both-spaces edge, sweep stops at a refused word).
7. **Tests:** the collector test is event driven (sleeps of a few quiet windows only for the "nothing more happens" checks); `tests/test_k150_live_collect.py` polls every 0.5 s and waits on the `receipt collect rc=0` line instead of a fixed sleep where it applies. The negative windows can only weaken a check on a loaded host, never fail it.
8. **Costs and policy not measured or not obvious from the code:**
   - The comment on `collect_idle_edge` said `opid_mu` is held; it is not (`opid_end` unlocks first). Corrected.
   - Unmount waits for a sweep in flight: up to about 5 s (the sweep's RPC deadline) before `efs_client_receipt_collector_stop` returns.
   - Each op end that empties its space takes `col_mu` and signals the condition variable; on a serial workload that is one lock and one wake per op. Not measured.
   - If the collector thread cannot start, the mount continues without collection: one stderr line (`receipt collector unavailable; receipt windows stay until fenced`).

### First review (`78220b104`): N1 to N8

| # | Item | State | Commit |
|---|---|---|---|
| N1 | reader guard counts, callers, headers, `efs_store_be32` | tests/test_k150_reader_guard.py with per-site digests in `k150_window_sites.tsv` | `c2e6e02c9` |
| N2 | mutants for the C1 max, abort instead of drop, `floor_epoch`, one lease-edge site each | added | `6c1778d3f` |
| N3 | `sk == 1 || busy` in `test_txn` | strict `sk == 1 && busy == BUSY` | `c2e6e02c9` |
| N4 | client tick and ack computation; lock-proof and utimens floor branches | `test_k150_collector.py`, `test_k150_lock_proof.py`, utimens test | `c2e6e02c9`, `8100103d1` |
| N5 | store-format marker | not built; documented: an old 8-byte row answers PROTO per request, no startup refusal (AGENTS.md: fresh format) | page only |
| N6 | page omitted C4 and C5, claimed a leader branch | corrected; C3 fixed cost of 64 GETs per sweep stated | this page |
| N7 | COLLECT authorised by uuid only | stated | this page |
| N8 | C7 invariant check for OPID/WAIT rows | `check_window_floors` in `test_session` | `ece082f63` |

## 7. Not verified

- The interference of a collect on a writing session (retries and REPORT/append BUSY per collect) was not measured; the own-row fallback of plan section 5 was not triggered on evidence. The live sweeps ran on an idle mount.
- A live nonzero skip mask: no run produced one; the path is covered by source tests and apply-level tests only.
- Failover during a sweep beyond the leaderless run (both other members killed, then restarted); no leader change under load, no storage fault, restart replay at apply level only.
- The 502 ms worker pass in two earlier `leaderless` runs: tied to the `efs_open_retry_pass` duty with an operation in flight, not reproduced by the controls and not seen at the final head (1 ms); the collector cannot be excluded or confirmed as a contributor from these runs.
- The epoch test uses direct inputs (a window of epoch 2 planted), not a real fence and re-establish sequence.
- The delta-review edits (nits 1 to 9) are untested beyond `test_k150_collector.py` and `test_k150_sweep_refusal.py`; the full gates are to run once on the head merged with K165.
- Not merged with R1's K165 branch; devel `86a61fa18` is merged, and the gates were not rerun after a later devel move. Budget rows carry estimated ceilings (`OVERBUDGET` shows `test_k131_rename_open` and `test_k110_barrier_history` over their slots on a loaded fstor007, neither a K150 test).
