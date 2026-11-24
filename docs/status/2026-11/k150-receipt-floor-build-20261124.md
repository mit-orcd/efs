# K150: receipt floor and window collection: build (Nov 24)

**Verdict: PASS on the apply-level tests, `make test`, TSan, ASan and one live 3-member run; NOT VERIFIED: the interference cost of a collect on a writing session, a sweep over thousands of touched shards, failover during a sweep (section 7).**
This page changes no K row, ledger line, checklist item or status README (the coordinator owns them). Plan and review rounds: [plan](k150-receipt-floor-plan-20261124.md); measurement before the fix: [measurement](k150-receipt-windows-20261121.md).

- Purpose: [K150](../k/K150.md), build the fix (user, Nov 24: "Build the fix"): an acknowledgement floor on the per-shard local row, a collect, a fan-out, every window reader consulting the floor.
- Source: branch `claude/r2-k150-receipt-floor-12ae4b`, cut from devel `f6704c81d`; tested code commit `665cbe66c` (later commits on the branch are this page and graph files only). It merges into devel `fdc1fa9ef` without a conflict (`git merge-tree`), not merged here.
- Format change: the per-shard local row `(shard, KIND_SESS_LOCAL, uuid)` is now 28 bytes (`established(4) reject_below(4) floor_epoch(4) floor_op(8) floor_wait(8)`, was 8). A row of any other length is refused with `EFS_ERR_PROTO` (fail closed, no compatibility); a store written before needs a fresh format. New log command `EFS_MD_SESS_COLLECT` (sub 21, 50 bytes).

## 1. What was built

| piece | where |
|---|---|
| Row format, single serializer, refusal of other lengths | `src/meta/session.c` (`local_pack`, `local_unpack`; `prepare_owner` re-puts the raw bytes it read) |
| Floor read: `efs_session_floor`, `efs_session_floor_covers`, `efs_session_accept_floor` | `src/meta/session.c`, `include/efs/session.h` |
| Readers: probe and `opid_item` (OPID and WAIT), REDUCE resolve, lock completion and its receipt proof, utimens replay, lease-edge write and probe | `src/meta/meta_apply/init.c`, `src/meta/txn.c`, `src/meta/lock.c`, `src/meta/session.c`, `src/server/raft_host.c` |
| Collect primitive `efs_session_collect` (OPID, WAIT, LEASE_EDGE windows; retires closed-lease tombstones) | `src/meta/session.c` |
| Command `EFS_MD_SESS_COLLECT`: `[tag, sub, uuid:16, epoch:4, word:4, mask:8, ack_op:8, ack_wait:8]`; reply salt is the mask of shards skipped | `include/efs/meta_cmd.h`, `apply_session_cmd` and a leader branch in `src/server/raft_host.c` (the apply ring's `extra` carries the mask), allowlist in `include/efs/session_revoke.h` |
| Sweep `efs_session_collect_sweep`: one GET per bitmap word of the owner's touched set, one COLLECT per (word, group) | `src/common/session_revoke.c` |
| Client trigger `efs_client_receipt_collect_tick`, called from `efs_open_retry_worker` every 100 ms | `src/client/inode_rpc.c`, `src/client/efs_fuse/open.c` |

Rules, as built: a reply is never deleted above the ack (the window stays, the shard is skipped); a probe at or below the floor answers `EFS_ERR_STALE` (ino 0), never a stub OK; a put for a covered seq is dropped and never aborts a REDUCE resolve or a lock completion (B1); a collect skips (never BUSY) while a transaction guards or images the session's local row; floors never decrease and are bound to their epoch; a collect for an epoch the shard has not established changes nothing. The client sweeps only when (1) the identity set did not change since the previous call, (2) the space has nothing in flight (the ack is then next seq minus one), (3) the ack moved past the last complete sweep; a skipped shard repeats after 1 s, a failed sweep after 5 s.

**Deviation from the plan (section 14).** No dirty bitmap and no `receipt_shard` reply field: the sweep reads the owner's touched bitmap (every shard holding a window is in it: a window needs an established session on its shard, and establish registers the touched bit in the same batch). That leaves the directory-operation handlers in `raft_host.c` untouched (R1's K165 area) and removes a client table. The price is up to 64 bitmap GETs per sweep, paid once per ack advance on an idle mount. One COLLECT covers up to 64 shards of one word and group (the plan said 32).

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
| this branch `665cbe66c` | 41 / 5 / 40 / 41 | **0 / 0 / 0 / 41 after 2 s** | 41 / 5 / 40 stay 10 s after the kill (LOCAL 82) |

Bytes per row in the live run are not measured (kvdigest counts rows): at one receipt a window is 69 B (OPID, WAIT) or 73 B (EDGE), the apply-level numbers above.

## 3. Evidence run

Host fstor007 (apply level, `make test`, TSan, ASan; Python 3.9.25; trees under `/tmp/efs-r2-*`, `make -j16 all efsd` with an own `EFS_FUSE_PREFIX` libfuse 3.16.2), node9900 (live runs, builds of the branch and of devel `f6704c81d`, `make -j32 all efsd tests/faults/efsd`). All exit codes 0:

| run | result |
|---|---|
| `make -j16 all efsd` (fresh `git archive` of `665cbe66c`, fstor007) | rc 0 |
| `./tests/test_session`, `./tests/test_txn`, `./tests/test_session_fence_guard` (the new cases: floor replay for probe/`opid_item`/REDUCE resolve/lease edge, collect rules, epoch, row format and the PROTO refusal, late PREPARE then resolve) | 0 failures |
| `make test` (same tree; 861 commands in the recipe) | rc 0 |
| `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check`, `py_compile` of the new Python scripts on Python 3.9 | rc 0 each |
| `bash tests/sanitizer_check.sh tsan` | PASS, 70 run, 0 failed, 848 s |
| `bash tests/sanitizer_check.sh asan` | PASS, 84 run, 0 failed, 532 s |
| `python3 tests/test_k150_live_collect.py collect` (node9900, run twice) | rc 0 both times (table above) |
| `python3 scripts/evidence/k150/mutants.py TREE` | 8 of 8 mutants killed (probe ignores the floor; `opid_item` records a covered seq; REDUCE resolve writes a covered put; lease-edge write and probe ignore the shard floor; collect deletes a window holding a reply above the ack; collect lowers a floor; collect ignores the epoch; a row of another length reads as floor 0) |

Equivalent mutant, not claimed: the floor branch in `lock_complete` is unreachable at apply level, because `lock_receipt_probe` answers STALE for a covered seq first in the same apply.

## 4. Reproduce

```
make -j16 all efsd tests/faults/efsd          # EFS_FUSE_PREFIX=<libfuse3 >= 3.16 prefix> where the system libfuse is older
./tests/test_session && ./tests/test_txn && ./tests/test_session_fence_guard
make test && python3 tests/test_make_test_recipe.py && python3 scripts/gen_settings.py --check
bash tests/sanitizer_check.sh tsan; bash tests/sanitizer_check.sh asan
LD_LIBRARY_PATH=<libfuse3 lib> python3 tests/test_k150_live_collect.py collect   # `none` on a devel tree prints the baseline
python3 scripts/evidence/k150/mutants.py <built tree>                            # edits and restores the tree; rebuild after
```

Prerequisites: FUSE for the live test (NOTRUN without). Cleanup: the live test removes its work directory; the scratch trees were deleted with `edelete`. The live numbers were identical in both live runs; raw logs were not kept in Git (they lived in `/tmp/efs-r2-*` on the hosts and are deleted). On the Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py` (13 tests OK) and `make docs-check` pass.

## 5. Tests added (all new rows in `tests/budgets.tsv` or existing rows)

`test_k150_window_growth` (converted: the collect brings the live session's rows to 0 and the other session's stay), `test_k150_floor_replay`, `test_k150_row_format`, `test_k150_edge_collect` (in the `./tests/test_session` row); `test_opid_floor_reduce` (the `./tests/test_txn` row); the 28-byte rows in `tests/test_session_fence_guard.c`; `tests/test_k150_reader_guard.py` with `tests/k150_window_sites.tsv` (every site that builds a window key is listed with its floor treatment); `tests/test_k150_live_collect.py` (test-long). Source-slicing harnesses that compile `init.c`, `lock.c` or `raft_host.c` slices got stubs for the new floor functions (K161 setattr, U4 setattr, utimens and flock, namespace admission rounds, K136, fuse lease retention, open interface) and 28-byte session-row fixtures (U4 utimens, txn batch mixed, `scripts/reviews/k05_mtime_fence_capture.py`).

## 6. Residue and limits

- A dead client's windows stay until an operator fence (K129 ruling, unchanged); a clean unmount fences and deletes them.
- The local row (28 B value) per touched shard and session is never deleted: that is the remaining O(touched shards) state.
- A mount that is never quiet is never swept (windows stay until a pause; each is bounded: one row per kind and shard, 16 receipts).
- The per-inode `APPEND_RECEIPT` and `TRUNCATE_RECEIPT` windows are not collected (out of scope, plan section 0.6).

## 7. Not verified

- The K129-style interference measurement (retries and REPORT/append BUSY per collect on a writing session) was not run; the own-row fallback of plan section 5 was therefore not triggered on evidence either.
- A sweep over thousands of touched shards (64 GETs and up to 128 COLLECTs) was measured only on 41 shards; no failover, leader change, restart or storage fault during a live sweep. Restart replay is covered only at apply level.
- The floor branches in `host_lock_receipt_proof` and the utimens replay of `raft_host.c` are executed by no test (the K161 and U4 harnesses stub `efs_session_floor_covers` to 0); the same floor is exercised through the probe and apply paths.
- The epoch test uses direct inputs (a window of epoch 2 planted, a collect for epoch 2), not a real fence and re-establish sequence.
- Sustained-load behaviour of the quiet gate and the per-pass cost of `efs_client_receipt_collect_tick` (one scan of 32 slots under `opid_mu`) were not measured.
- Not merged with R1's K165 branch or with devel (a clean `git merge-tree` against `fdc1fa9ef` only); the gates were not rerun on a merged tree. No budget row was measured in a gate (the new rows carry estimated ceilings).
