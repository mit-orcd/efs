# K561: struct initialisation audit, v1.0.0-alpha to f68be40ea313

Status: docs only. Mac reading, tests excluded. Read-only; no source changed.

## Verdict

- NOT SET read at once: **one site**, devel `src/client/ops.c:1234`. `struct pull_absent ab;` sets `bits`, `base`, `end` (1236-1238) and never sets `refused`, `rbase`, `rend` or `hits`. The local's address goes to `pull_groups_parallel` (ops.c:1240), and the pointer reads at ops.c:362 and 929 use those fields. At f68be40ea313 the line is `struct pull_absent ab = {.bits = absent, .base = start_ci, .end = end_ci};` (ops.c:1236), which zero-fills the rest. The fix is present there.
- Every other site in this table is safe on reading: initialised on every path that reads it, or zero-filled by `calloc`, `memset`, a designated or compound initialiser, or static storage.

## Method

1. **Structs found.** A parser reads every `struct`/`union` definition in `src` and `include` (.c and .h) at `v1.0.0-alpha` and at `f68be40ea313`, after stripping comments and preprocessor lines. It parses 782 structs at the old revision and 788 at the new. It compares field declarations by name.
2. **Changed.** 38 structs gained or changed a field. `lookup_memo` disappeared. Names are listed below.
3. **Creation sites.** `git grep -P` over `src` and `include` at f68be40 finds every declaration and allocation whose element type is a changed struct: 109 candidate lines. Each is classified by reading the code around it. 47 are heap allocations (`calloc`, `malloc`, `realloc`) by the `sizeof(*x)` pattern. Embedding structs are followed up to their owning objects.
4. **New locals.** A diff of `+` lines between the two revisions finds 115 added C declarations without an initialiser. 69 are at function or block scope. Each is read on the lines that follow it at f68be40, and the ones that depend on a condition are traced to the write that guards them.

## Structs with changed fields (38, plus 1 removed)

bench_slot, chunk_get_job, chunk_put_job, dcache_ent, dcache_init, efs_append_stage, efs_buf_pressure_waiter, efs_chunk_entry, efs_client, efs_decl_gate, efs_fragment_name, efs_fragment_split, efs_kv_import, efs_msg_client_hello, efs_msg_client_hello_reply, efs_raft, efs_raft_group_status, efs_raft_host, efs_raft_peer_progress, efs_raft_peer_status, efs_request_end, efs_wb_error_state, efs_wb_job, host_group, host_outbox, host_tx_obs, imp_rd, kv_lsm, ll_cut, ll_request, pull_absent, read_timing, report_held, report_streak, status_health, unit_span, vx_src. Removed: `lookup_memo`.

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
| 15 | chunk_put_job | write.c:13927 | read on assigned elements only | safe |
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
| 45 | unit_sent | write.c:11730 (`realloc`) | the new slot is set by the caller before use | safe; checked by hand |
| 46 | write.c `len` | write.c:9629, 9655-9661 | set on every path that reaches its use | safe |
| 47 | read.c `mark` | read.c:2834-2836 | `dcache_look` writes `*mark` on the miss path; the caller's `len` is never 0 (loop guard) | safe |
| 48 | lookup.c `scope` | lookup.c:548-562 | entered and left under the same `if (watch)` | safe |
| 49 | node_cache `idx`, `seen` | node_cache.c:1520-1521 | written inside the loop over `n` before read | safe |
| 50 | efs_mgmt `cluster_state` | efs_mgmt.c:614, 623 | assigned unconditionally before use | safe |
| 51 | metadata `pos` | metadata.c:3707, 3723 | read after `chunk_idx_get` returns 0 | safe |
| 52 | cluster `h`, `hello` | cluster.c:54, 691 | `hello_build` memsets (cluster.c:22) | safe |
| 53 | efsd `silent` | efsd.c:1014 | `join_members_silent` sets `who[0]` before any return | safe |
| 54 | delegation `after` | delegation.c:419 | `efs_client_delegation_view` writes `*v` on success | safe |
| 55 | struct put_batch `bp` | write.c:13836 | every field set in `put_pool_run` | safe |
| 56 | chunk_put_job `flush_obs` | write.c:6619, 10087 | written by `j->flush_obs = *obs` before use | safe |
| 57 | efs_raft_log_progress `lp` | raft.c:3516 | `efs_raft_log_progress` memsets `*out` before any early return | safe |

Notes:
- Row 32 is a name match on `s`, not a host_group allocation. Recorded so the count is honest.
- Row 45: `realloc` does not zero the new tail. Its slots are assigned by the caller before any read, checked by hand.
- Two conditional locals (`len`, `mark`) depend on a helper's writes. Both were checked on every path that reaches a read.

## Not covered

- Tests, under `tests/`, excluded by the brief.
- Linux-only paths compiled out on the Mac. The sanitizer and tsan runs are the existing gate for runtime uninitialised reads.
- The 47 heap hits are not all listed as rows. The table covers each one that writes a changed struct's new field; the rest are pointer-name matches of other types.

## Reproduce

Script output is not committed. Re-run the parser with the revisions above; the candidate list comes from `git grep -P` on the same `sizeof(*x)` and declaration patterns.
