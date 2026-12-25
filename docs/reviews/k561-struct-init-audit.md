# K561: struct initialisation audit, v1.0.0-alpha to f68be40ea313

Status: docs only. Mac reading, tests excluded. Read-only; no source changed.

## Verdict

- NOT SET read at once: **one site**, devel `src/client/ops.c:1234`. `struct pull_absent ab;` sets `bits`, `base`, `end` (1236-1238) and never sets `refused`, `rbase`, `rend` or `hits`. The local's address goes to `pull_groups_parallel` (ops.c:1240), and the pointer reads at ops.c:362 and 929 use those fields. At f68be40ea313 the line is `struct pull_absent ab = {.bits = absent, .base = start_ci, .end = end_ci};` (ops.c:1236), which zero-fills the rest. The fix is present there.
- Every other site in this table is safe on reading: initialised on every path that reads it, or zero-filled by `calloc`, `memset`, a designated or compound initialiser, or static storage. Nothing in the gate reads uninitialised memory: no sanitizer or tsan run reports this class of defect, and the gate has no step that checks it (K561's Owed).

## Method

1. **Structs found.** A parser reads every `struct`/`union` definition in `src` and `include` (.c and .h) at `v1.0.0-alpha` and at `f68be40ea313`, after stripping comments and preprocessor lines. It parses 782 structs at the old revision and 788 at the new. It compares field declarations by name.
2. **Changed.** Of the structs defined in both revisions, 30 gained or changed a field. 7 structs are new since v1.0.0-alpha (absent there), and `lookup_memo` disappeared. 38 entries in total.
3. **Creation sites.** `git grep -P` over `src` and `include` at f68be40 finds every declaration and allocation whose element type is a changed struct: 109 candidate lines, each classified by reading the code around it. Heap allocations are found by a textual scan of all 553 allocation lines (`calloc`, `malloc`, `realloc`): the element type comes from the `sizeof` argument, or from the declaration of the `sizeof(*x)` variable within 300 lines above. 24 resolve to a changed type (listed in the heap section). The earlier figure of 47 came from a broader pointer-name match and is retired. Embedding structs are followed up to their owning objects.
4. **New locals.** A diff of `+` lines between the two revisions finds 115 added C declarations without an initialiser. 69 are at function or block scope. Each is read on the lines that follow it at f68be40, and the ones that depend on a condition are traced to the write that guards them.

## Structs with changed fields (30), new (7), removed (1)

Changed: bench_slot, chunk_get_job, chunk_put_job, dcache_ent, dcache_init, efs_append_stage, efs_buf_pressure_waiter, efs_chunk_entry, efs_client, efs_decl_gate, efs_kv_import, efs_msg_client_hello, efs_msg_client_hello_reply, efs_raft, efs_raft_group_status, efs_raft_host, efs_raft_peer_progress, efs_raft_peer_status, efs_wb_error_state, efs_wb_job, host_group, host_outbox, host_tx_obs, imp_rd, kv_lsm, pull_absent, report_held, report_streak, unit_span, vx_src.

New since v1.0.0-alpha: efs_fragment_name, efs_fragment_split, ll_cut, ll_request, efs_request_end, read_timing, status_health. Removed: lookup_memo.


## Table

"Read-before-write" means the new field is read on some path before any write on that path.

| # | Type | Site (f68be40) | How the new field gets its value | Verdict |
|---|---|---|---|---|
| 1 | pull_absent | ops.c:1236 (`ab`) | designated initialiser | safe at f68be40. **devel ops.c:1234: NOT SET, read at 362 and 929** |
| 2 | pull_absent | ops.c:962, 980 | designated initialiser | safe |
| 3 | efs_chunk_entry | ops.c:361-975 (`old`, `ce`) | copied whole from `efs_export_get_chunk` (metadata.c:3807) on OK; new fields read only after OK | safe |
| 4 | efs_chunk_entry | read.c:2793, 3015 | `get != 0 \|\| sce.pull_first`: short circuit | safe |
| 5 | efs_chunk_entry | metadata.c:3574-3576 (row append) | `memset(ce, 0)` before fill | safe |
| 6 | efs_chunk_entry | metadata.c:3564 (realloc growth) | new slots `memset` before use | safe |
| 7 | efs_chunk_entry | read.c:3331 (`maps`) | `calloc(count + ahead, ...)` | safe |
| 8 | efs_chunk_entry | write.c:11679 (`tag`) | `calloc`; `ord` is `malloc` and written in full before use | safe |
| 9 | efs_chunk_entry | read.c:3053 (`mine[]`) | per-element `memset`; `mine` set only on hit bit | safe |
| 10 | efs_chunk_entry | read.c:818, 1845, 2991, 2992 | `mine` set by `chunk_rec_entry` (memset) or read only where `prc == OK` | safe |
| 11 | chunk_get_job | read.c:1688 `aside`, `mine` | array element memset (3056); `mine` set only when hit bit (3131) | safe |
| 12 | chunk_put_job | write.c:14050-14065 | `memset` each element, then `credit` set | safe |
| 13 | chunk_put_job | write.c:13348 | block `memset` per element | safe |
| 14 | chunk_put_job | write.c:9919, 9946 (`flush_pipe`) | `flush_pipe_init` memsets | safe |
| 15 | chunk_put_job | write.c:13927 (`job->credit`, read in `chunk_put_worker`, write.c:13900-13930) | set by `jobs[i].credit = efs_buf_credit_self();` at write.c:14065, in the same loop as `memset(&jobs[i], 0, ...)` at 14057, before `put_pool_run`. The other producers leave `credit` at the zero from `memset` (13348, flush_pipe), a defined NULL that `efs_buf_credit_borrow` stores without reading | safe |
| 16 | dcache_ent | write.c:7173 (`g_dcache.e[]`) | static storage, zero | safe |
| 17 | dcache_init | write.c: init and copy | designated or compound | safe |
| 18 | efs_fragment_name | fragment_layout.c:53, 40-75 | every field set on the only success path before `*out = name` | safe |
| 19 | efs_msg_client_hello | protocol.c:1025 (`h`) | `memcpy` whole from a length-checked payload | safe |
| 20 | efs_msg_client_hello | protocol.c:895, 915, 1022; handler.c:274 | initialiser sets `cluster`; `= {0}` | safe |
| 21 | efs_raft_group_status | raft_host.c:19525 | `memset(out, 0)` first | safe |
| 22 | efs_raft_peer_status | protocol.h:861; raft_host.c:11670 | calloc | safe |
| 23 | efs_raft_peer_progress | raft.c:3445 (`pp`), raft_host.c:10479 | `memset` and every field set on OK; read after OK only | safe |
| 24 | efs_raft_peer_progress | raft_host.c:20499, 30626 | read after `== OK`; `!= OK` continues | safe |
| 25 | efs_raft | raft.c:2560; raft_host.c:18136, 20384 | calloc | safe |
| 26 | efs_request_end | progress.h; progress.c:378 | `efs_request_end_enter` sets both unconditionally; `efs_wait_scope_enter` memsets | safe |
| 27 | ll_request | ll_run.c:37, 44 | same enter path | safe |
| 28 | ll_cut | support.c:808 | whole compound assignment | safe |
| 29 | efs_wb_error_state | write.c:173, 201 | nodes calloc | safe |
| 30 | efs_wb_job | writeback.c:90 (`g_wb`), 531-548 | static storage; `credit` set at 538 on enqueue | safe |
| 31 | host_group | raft_host.c:453 (in `efs_raft_host`), 16403 | calloc of the owner | safe |
| 32 | (not host_group) | raft_host.c:2893 (`malloc(sizeof(*s))`) | element is `struct efs_pack_switch`; the match was on the name `s` | not a host_group site |
| 33 | host_outbox | raft_host.c:561 (in `efs_raft_host`) | calloc of the owner | safe |
| 34 | host_tx_obs | raft_host.c:9660 (in `host_periodic`), 10521 | `host_periodic_capture` memsets (9844) | safe |
| 35 | imp_rd | kv_snap.c:494-509, 704 | calloc; `left` set by header read on success before use (731-732); `start` set (714) | safe |
| 36 | kv_lsm | kv_lsm_internal.h:306 `bad_seg` | snapshot is calloc (kv_lsm.c:2405 area); read only in kv_compact on the live struct | safe |
| 37 | kv_lsm / vx_src | kv_lsm.c:1129, 2866, 2405-2433 | calloc or static; fields set before read | safe |
| 38 | read_timing | read.c:767, 791 | set by `READ_TIMED` compound initialiser | safe |
| 39 | status_health | efs_mgmt.c:121, 139, 571 | `status_voter_states` memsets at 139 | safe |
| 40 | report_held, report_streak | write.c:3728 (calloc), compound sites | calloc or compound | safe |
| 41 | unit_span | compound initialisers | zero-filled | safe |
| 42 | efs_buf_pressure_waiter, efs_decl_gate | `= {0}` | zero-filled | safe |
| 43 | efs_client | global `g_client` | static storage | safe |
| 44 | efs_append_stage | write.c:11908-11930 (calloc) | calloc | safe |
| 46 | write.c `len` | write.c:9629, 9655-9661 | set on every path that reaches its use | safe |
| 47 | read.c `mark` | read.c:2834-2836 | `dcache_look` writes `*mark` on the miss path; the caller's `len` is never 0 (loop guard) | safe |
| 48 | lookup.c `scope` | lookup.c:548-562 | entered and left under the same `if (watch)` | safe |
| 49 | node_cache `idx`, `seen` | node_cache.c:1520-1521 | written inside the loop over `n` before read | safe |
| 50 | efs_mgmt `cluster_state` | efs_mgmt.c:614, 623 | assigned unconditionally before use | safe |
| 51 | metadata `pos` | metadata.c:3707, 3723 | read after `chunk_idx_get` returns 0 | safe |
| 52 | cluster `h`, `hello` | cluster.c:54, 691 | `hello_build` memsets (cluster.c:22) | safe |
| 53 | efsd `silent` | efsd.c:1014 | `join_members_silent` sets `who[0]` before any return | safe |
| 54 | delegation `after` | delegation.c:419 | `efs_client_delegation_view` writes `*v` on success | safe |
| 56 | chunk_put_job `flush_obs` | write.c:6619, 10087 | written by `j->flush_obs = *obs` before use | safe |
| 57 | efs_raft_log_progress `lp` | raft.c:3516 | `efs_raft_log_progress` memsets `*out` before any early return | safe |
| 58 | efs_kv_import | kv_snap.c:704 (`calloc`) | not a new field: `n_in` and `n_loc` widen from `uint32_t` to `uint64_t`; calloc zeroes them | safe |

Notes:
- Row 32 is a name match on `s`, not a host_group allocation. Recorded so the count is honest.
- Two conditional locals (`len`, `mark`) depend on a helper's writes. Both were checked on every path that reaches a read.
- Rows 45 and 55 of the first version were removed: `unit_sent` and `put_batch` are not in the changed set (their definitions are identical at both revisions), so they are not sites for this audit.

## Heap allocation sites (changed element type)

Resolved to a changed type (24, file:line, type):
- src/bench/bench_local.c:745 bench_slot
- src/client/efs_fuse/support.c:808 ll_cut
- src/client/read.c:2256 chunk_get_job
- src/client/read.c:2420 chunk_get_job
- src/client/read.c:3331 efs_chunk_entry
- src/client/read.c:3347 efs_chunk_entry
- src/client/read.c:3430 chunk_get_job
- src/client/write.c:2856 report_held
- src/client/write.c:2944 report_held
- src/client/write.c:3505 report_streak
- src/client/write.c:11442 unit_span
- src/client/write.c:11757 report_held
- src/client/write.c:11908 efs_append_stage
- src/client/write.c:12484 report_held
- src/kv/kv_lsm.c:1684 kv_lsm
- src/kv/kv_lsm.c:2866 vx_src
- src/kv/kv_snap.c:704 efs_kv_import
- src/meta/metadata.c:2388 efs_chunk_entry
- src/meta/metadata.c:2472 efs_chunk_entry
- src/meta/metadata.c:3564 efs_chunk_entry
- src/meta/metadata.c:3938 efs_chunk_entry
- src/meta/metadata.c:4043 efs_chunk_entry
- src/raft/raft.c:2560 efs_raft
- src/server/raft_host.c:16403 efs_raft_host


## Not covered

- Scope of the search: text on the Mac. The Mac compiled only the branches of each file that its own preprocessor selects. 12 files under `src` and `include` carry Linux-only guards (`__linux__`, 17 lines in client, server, meta, kv, raft and common). Their branches were read as text and not compiled, so a field written or read only there was checked by reading and not by a build.

- Tests, under `tests/`, excluded by the brief.

Near-miss lines: allocation lines with a changed-struct name within two lines of the call but no resolved changed element type. Each is left out for the reason given:
- read.c:3248 `struct efs_chunk_rec *wire` (efs_chunk_rec, not changed)
- read.c:3430 `job` plus `maps` (the `maps` term is efs_chunk_entry: a changed element, in the same allocation as row 11; checked by hand, zeroed by calloc)
- write.c:3062 `efs_ino_t *sized` (not changed)
- write.c:3728 `cseq` with `sizeof(*cseq) + sizeof(*judged)` (report_streak context; the second type is not resolved)
- write.c:7907 `uint8_t *a` (byte buffer)
- kv_lsm.c:439 `struct manifest_snap` (not changed)
- raft_host.c:25503 `struct host_expiry_birth` (not changed)
- raft_host.c:30650 `struct efs_txn_pending_rec` (not changed)

## Comparison with 4ec410b396

Source: `docs/status/2026-12/k561-struct-list-20261224.md` at `4ec410b396` (on `claude/k561-struct-list`). It lists 29 changed, 7 new and no removed structs. This page lists 30 changed, 7 new and 1 removed.

- Agreement: all 29 of its changed structs are among the 30 here; all 7 new structs agree.
- Only here: `efs_kv_import`. Between the revisions `n_in` and `n_loc` widen from `uint32_t` to `uint64_t` (kv_snap.c). It is calloc'd at kv_snap.c:704, the same site its imp_rd row names, so the wider counters start at zero. No field is new, so there is no unset member. Its list tracks only imp_rd's new `start` field.
- Only here: `lookup_memo`, removed between the revisions. It has no creation site at f68be40, so there is no initialisation question.
- Only there: none.
- Correction to the first draft of this page: it counted the 7 new structs as changed. They are absent from v1.0.0-alpha. Its 37 changed was 30 changed plus 7 new.

## Pattern-init sweep at f316eb243f2d (Mac)

Method: the tree at f316eb243f2d (`git archive`). 361 test files name a client or server source path (text match). Each runs plain, then with `CC` set to a wrapper that logs every compile line and runs `cc -ftrivial-auto-var-init=pattern`. 8 jobs, 240 s cap. A unit counts as having taken the flag only when its log has at least one compile line.

Proof of method: with ops.c's K561 initialiser taken back and the test's stack fill removed (a copy, `test_stale_pull_order_nofill`), the merge arm "gone" is red with the pattern (`base=? row=0`, `merge base norow`, rc 1). Plain, the same build passes. So the pattern exposes the defect without the test's own filler.

Result: 212 of 361 units took the flag. Green-to-red: 0. Red in both modes: 45, all infrastructure (no `libefs.a`, no FUSE, no `EFS_STORE_ROOT`, no built `tests/faults/efsd`, Linux-only calls, argument errors, NOTRUN). None is a product-code read.

Denominator: 149 did not take the flag. 75 are client-side units, which 92b77ff3's run covered (115 of 126 compiled, none newly red). The 74 below are the non-client units that did not take the flag:

- test_append_reservation_reply
- test_apply_unsupported
- test_code_graph
- test_declaration_gate_handler
- test_efsd_cap_refusals
- test_faults_env_ignored
- test_forward_once
- test_graph_community_labels
- test_k114_read_sites
- test_k120_flock_resend
- test_k135_refused_full_put
- test_k137_status_map
- test_k146_unlock_refused_window
- test_k161_fault_hooks
- test_k164_rmdir_order
- test_k165_pin_source
- test_k166_rename_dseq
- test_k168_hint_down
- test_k171_fixture_barrier
- test_k185_read
- test_k190_replay_busy_step
- test_k190_wave_again
- test_k236_one_request_proof
- test_k236_shared_read_growth
- test_k274_lazy_load
- test_k274_skip_flush_read
- test_k329_stat
- test_k32_entry_count
- test_k33_join_retry
- test_k34_stop_put
- test_k35_placement
- test_k363_rebuild_bad_source
- test_k367_retract
- test_k372_abandon_map
- test_k372_abandon_receipt
- test_k383c_recovery_hold
- test_k389_held_slice
- test_k423_band
- test_k457_eio_unit
- test_k474_bound_unit
- test_k474_nomem_unit
- test_k475_silent
- test_k485_late_row
- test_k497_second_copy
- test_k501_after_answer
- test_k508_putback_sites
- test_k527_refused_later
- test_lookup_parent_boundary
- test_lookup_parent_wire
- test_net_receive_deadline
- test_not_running_reply
- test_publication_writeback
- test_put_drain
- test_put_ticket_batch
- test_rdma_setup_reentry
- test_read_failure_admission
- test_read_refs_window
- test_rebuild_local_authority
- test_recovery_seal_race
- test_recovery_stream_sweep
- test_report_append_join
- test_report_inode_only
- test_resolve_diag
- test_resolver_deadline
- test_stage3_h_correlation
- test_store_tls
- test_symlink_read_rpc
- test_tests_for
- test_tmpdir_hygiene
- test_txn_apply_exact
- test_txn_batch_apply
- test_txn_batch_mixed
- test_txn_decision_sweep
- test_xattr_wire

Linux-only branches: 17 `__linux__` guards in 12 files were read, not compiled with the pattern.

For a 1.0.2 gate list: (1) a committed unit list and a runner that sets `CC` to the pattern flag and fails on any green-to-red change against the plain run; (2) the runner logs compile lines and fails a unit that logs zero, so a unit that ignores `CC` is reported as not run; (3) the 74 need a shared PATH shim for the hard-coded `cc` callers (35), and the rest (39) stay not run.

## Rebuild with the flag on fcstor009 (gcc 14.2.1, f316eb243f2d)

Trees: `t-pat` and `t-plain`, each `git archive f316eb243f2d` from the shared repo, with one added Makefile line (`CFLAGS += $(EXTRA_CF)`) in the copy only. Pattern: `EXTRA_CF="-ftrivial-auto-var-init=pattern -Wno-error"`. Plain: `EXTRA_CF=-Wno-error`. The `-Wno-error` flag is the same in both trees. Both `make -k libefs.a tests` runs returned 0 with no error lines.

The 12 files with Linux-only branches, from the build logs: 5 `.c` files were compiled with the flag in the library and test builds (`bufpool.c`, `kv_wal.c`, `query_disk.c`, `raft_disk.c`, `raft_log.c`). 4 more `.c` files were compiled with the flag by their object targets (`bench/io_bench.c`, `bench/kv_model.c`, `efs_fuse/support.c`, `server/raft_host.c`; 4 flagged compile lines, rc 0). The 3 headers (`fault_exit.h`, `metadata.h`, `sparse_metadata.h`) were not checked one by one.

Units: the 158 units from the run list ran against their own library. Plain tree: plain harness and plain `libefs.a`. Pattern tree: flagged harness and flagged `libefs.a`. All 158 compiled with the flag in the pattern run. 152 are green in both modes. Green-to-red: none. Red in both modes: six (`test_apply_ring`, `test_k160_hosted_slot`, `test_rdma_handler_alignment`, `test_readindex_pair`, `test_stage_evict_lru`, `test_tsan_tsd_destructor`).

Test binaries: 81 of the 116 `TEST_BINS` (35 left out by mount, FUSE, cluster or daemon markers). rc 0 in both trees for all 81. Green-to-red: none.

Checking the six reds with the host's own compiler, gcc 11.5.0 plain (`libefs.a` built with it): 5 pass (rc 0); `test_tsan_tsd_destructor` returns NOTRUN (rc 3, "this toolchain does not show the case"). So the six reds are a gcc-toolset-14 sanitizer or link problem, not a product failure. The earlier reading of them as infrastructure was right for the sanitizer probes but too broad: five of them pass on the other compiler. gcc 11.5 cannot take the flag (`-ftrivial-auto-var-init` arrived in GCC 12), so no pattern run exists on that compiler.

Limits: no mount, FUSE, cluster or daemon units; the 89 excluded units and 35 excluded binaries are named in the earlier section and in the run's marker lists. The 3 headers are not separately shown to be compiled with the flag. The pattern check for the six units cannot be made on gcc 14 until the toolset's sanitizer runtime works.

## Reproduce

Script output is not committed. Re-run the parser with the revisions above; the candidate list comes from `git grep -P` on the same `sizeof(*x)` and declaration patterns.
