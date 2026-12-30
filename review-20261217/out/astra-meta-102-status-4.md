# Metadata database · package 4 · Astra

**Ready to read — `7bda96a88c8dcd7b65858bdf031b5e9f8768fb30`.** Joined devel `51c6299e6971`, with v1.0.3-alpha included. All ten extra unit commands accounted for. **I would hold Part C for upgrades.** A full server can miss a prior directory timestamp. See step 12.

Branch tip `4f05e6a071d9479ce37d77332b3138adb110b7f4` adds only the comparison script to the checked merge. The first join passed after repairs on `b02c128d825706c97bbd117d18930684f7e4608f`. Local branch `astra/meta-102` starting at `2ec91b4421e41a91a991a85d3adfcc155fb1e349`. No release or landing is claimed.

## 1 and 9. Joins

Before the first merge, `git rev-parse devel` printed `75f2276dbc56c1b2b65310e98f8c5cccb7413c09`. The branch was 86 commits ahead and 92 behind. Only this branch is being changed.

| Join | devel commit | Commits behind before | Files that stopped | How each was settled | Commit of the join |
|---|---|---:|---|---|---|
| 1 | `75f2276dbc56c1b2b65310e98f8c5cccb7413c09` | 92 | docs/how-it-works/diagnostics.md | Started from devel's page and regenerated from the merged source. Confirmed metadata-only rows, moved functions and all 39 error codes. | `747bb2319b6d718edb27b05ecbe4eec838259ea9` |
| 2 | `51c6299e697124e937cf98f47bcf8f079265ee4e` | 88 | None | Git joined the two histories without conflicts. No tag merge. | `7bda96a88c8dcd7b65858bdf031b5e9f8768fb30` |

After steps 5 through 8, v1.0.3-alpha was an ancestor of local devel and `git rev-list --count HEAD..devel` returned 88. The second join left src/meta, src/kv, src/raft and src/server unchanged from its first parent, so the two checkers were not repeated.

## 2. Retired client and shared publication code

Done in `b1fea3191ae3d3867d263294c4059ac406a0c41f`. Reapplied the code and test changes of `68e4a39a73` and its companion `abc27dea33`, and restored devel’s two write-path pages. Verified the Makefile and budget deltas. The surviving `tests/test_publication_ack.c` is byte-identical to devel's test of the current publication code. The only extra line in client_internal.h declares the metadata-aware discovery function.

```text
git diff --stat devel astra/meta-102 -- src/client include/efs/dirty_ranges.h include/efs/writer_ranges.h include/efs/writer_state.h include/efs/publication_ack.h src/common/publication_ack.c
 src/client/bench_lat.h       |  31 +++
 src/client/client_internal.h |   1 +
 src/client/efs_bench.c       | 469 ++++++++++++++++++++++++++++++++++++++++---
 src/client/efs_fuse/main.c   |  13 +-
 src/client/node_cache.c      |  19 +-
 5 files changed, 501 insertions(+), 32 deletions(-)
```


## 3. Reading the changes

The table assigns each of the 84 original non-merge commits to one primary subject. Files may appear in several parts. Counts are cumulative first-parent changes for those commits, including checks and documentation. Git marks the generated architecture pair as binary, so its files count but its lines do not. They do not count either historical merge, this package's integration commits or the same lines as a net patch. Read the original subjects with `git log --reverse --no-merges --format='%h %s' 75f2276dbc56..2ec91b4421`.

| Part | What | Commits | Files | Lines added and removed |
|---|---|---|---:|---:|
| A | Shared server functions, archive and unit linkage | 15 | 20 | +879 / −788 |
| B | Member identity, protocol, stopped-store checks, inspection and formation | 33 | 96 | +3,056 / −244 |
| C | Directory timestamps, transaction reduction and catalogue format | 4 | 31 | +241 / −41 |
| D | Metadata-only daemon, refusals, benchmark, loader and supporting checks | 32 | 87 | +6,473 / −516 |

Net delta against the first devel parent after step 2, from `git diff --shortstat 75f2276dbc56 b1fea3191ae3` — 190 files changed, 10041 insertions(+), 938 deletions(-).

<details><summary>A · Commits and files</summary>

`313b27c176` `138ef8b29f` `248bdeee3e` `f39c3203af` `b0f6944373` `7f32974031` `356197e09b` `c4ffc4d033` `a925278d89` `602675d859` `bbe302df39` `d7a9ac32fe` `dd04c412e3` `49235589a4` `c3c51c78bd` 

```text
Makefile
docs/how-it-works/metadata-storage-boundary.md
src/server/cluster.c
src/server/cluster_nodes.c
src/server/meta_nodes.c
src/server/meta_rejoin.c
src/server/server_health.c
src/server/storage_none.c
src/server/storage_port.h
src/server/store.c
tests/live/d173_boundary.py
tests/live/d173_inspect.py
tests/test_ba_delete_accounting.c
tests/test_k340_first_write.c
tests/test_reclaim.c
tests/test_storage_root_inventory.py
tests/test_store_durability.c
tests/test_store_gc.c
tests/test_store_overwrite.c
tests/test_verification_matrix.c
```

</details>

<details><summary>B · Commits and files</summary>

`17c7057da6` `4cc7691bbc` `b13fabf598` `cb36b9edd2` `4faa64d9ab` `4b3d01ab8e` `cc88bc61ee` `e908d16247` `037c28761a` `4d62eb7c0f` `1c69d6e13c` `46a7b42369` `8621c420ba` `8857180d50` `0727645860` `515f927cef` `b00f5813be` `b36d599110` `8f5962ae5e` `df6eb24c99` `a67855509a` `7dbe0cf19d` `388701b3b4` `66764ade75` `d7aad4ed11` `0c35bcf07b` `daf72a8237` `d8f6399d32` `637ee9a902` `0c95a0a2b5` `1c4a8eab59` `e7d8bdf7e7` `51e84f9b62` 

```text
Makefile
docs/how-it-works/diagnostics.md
docs/how-it-works/metadata-storage-boundary.md
docs/how-it-works/raft-host-map.md
docs/using/metadata-only-cluster.md
include/efs/common.h
include/efs/kv_lsm.h
include/efs/protocol.h
scripts/evidence/k283/one_hop.py
scripts/evidence/txnbatch/create_batch.py
scripts/evidence/w127/w127_incompatible_entry.sh
scripts/server.sh
src/bench/meta_inspect.c
src/client/README.md
src/client/client_internal.h
src/client/efs_bench.c
src/client/efs_fuse/README.md
src/client/efs_fuse/main.c
src/client/node_cache.c
src/kv/kv_lsm.c
src/kv/kv_lsm_internal.h
src/kv/kv_wal.c
src/mgmt/efs_mgmt.c
src/server/cluster.c
src/server/efsd.c
src/server/member_store.c
src/server/member_store.h
src/server/raft_host.c
src/server/server_internal.h
tests/budgets.tsv
tests/k33_daemons.py
tests/live/d173_anchor_copy.c
tests/live/d173_cluster.py
tests/live/d173_formation_read.c
tests/live/d173_formation_sample.py
tests/live/d173_formation_stored.py
tests/live/d173_inspect.py
tests/live/d173_inspect_input.c
tests/live/d173_meta_list.py
tests/live/d173_missing_membership.py
tests/live/d173_refusal_client.c
tests/live/d173_restart_formation.py
tests/live/d173_salt_retry.py
tests/live/d173_stage_stop.py
tests/live/expiry_lifecycle.py
tests/live/fragment_integrity.py
tests/live/fragment_tail_smoke.py
tests/live/gc_reclamation.py
tests/live/io_stats_smoke.py
tests/live/query_rpc.py
tests/live/raft_read_freshness.py
tests/live/ticket_put_cluster.py
tests/measure/expiry_create_cost.py
tests/test_d173_discovery_mode.c
tests/test_d173_hello.c
tests/test_d173_identity.c
tests/test_d173_lifecycle.py
tests/test_d173_refusals.py
tests/test_d173_start_order.py
tests/test_d173_tool_refusal.c
tests/test_d173_wire.c
tests/test_declaration_gate.c
tests/test_declaration_gate_handler.py
tests/test_decoder_refusal.py
tests/test_deferred_close_route.py
tests/test_err_values.py
tests/test_expiry_policy_live.py
tests/test_gc_reap_shutdown.py
tests/test_gc_status_expiry.py
tests/test_heartbeat_shutdown.py
tests/test_host_batch_handoff.py
tests/test_k161_fault_hooks.py
tests/test_k163_stale_hint.py
tests/test_k168_hint_down.py
tests/test_k395_member_types.py
tests/test_k398_ten_store.py
tests/test_k498_init_once.py
tests/test_k498_unformed_inbox.py
tests/test_k507_damaged_apply.c
tests/test_k54_member_down_fence.py
tests/test_kv_manifest_open.c
tests/test_kv_mtab_batch.py
tests/test_live_protocol_version.py
tests/test_membership.c
tests/test_node_left_refused.py
tests/test_not_running_reply.py
tests/test_peer_pool_deadline.py
tests/test_propose_hold_ownership.py
tests/test_rdma_fork_poller.py
tests/test_reap_fairness.py
tests/test_shutdown_bounded.py
tests/test_snap_offered_unsynced.c
tests/test_status_capacity.py
tests/test_storage_fence_members.py
tests/test_w153_formation.py
tests/test_wal_failed_three.c
```

</details>

<details><summary>C · Commits and files</summary>

`8004245294` `8093bc3d3f` `4fa6019b52` `3312c96009` 

```text
Makefile
include/efs/kv_key.h
scripts/evidence/d173-night/lanes.sh
src/bench/kv_bulk.c
src/kv/kv_key.c
src/kv/kv_lsm.c
src/meta/meta_apply/append.c
src/meta/meta_apply/attr.c
src/meta/meta_apply/lanes.c
src/meta/meta_apply/lanes.h
src/meta/meta_apply/mtime.c
src/meta/meta_apply/pins.c
src/meta/meta_apply/rows.c
src/meta/query_catalog.c
src/meta/query_disk.c
src/meta/txn.c
src/mgmt/efs_mgmt.c
src/server/metadata_only.h
src/server/metadata_only_allowed.txt
src/server/raft_host.c
tests/budgets.tsv
tests/test_d173_data_gate.c
tests/test_d173_spread_dir.py
tests/test_k136_create_capture.py
tests/test_k136_create_stamp.py
tests/test_meta_apply.c
tests/test_query_disk.c
tests/test_txn_prepare_batch.py
tests/test_txn_prepare_batch_create.py
tests/test_txn_prepare_batch_link.py
tests/test_txn_prepare_batch_rename.py
```

</details>

<details><summary>D · Commits and files</summary>

`7fe32a8e8c` `c12d058bd3` `9a659be23d` `ffe1df1954` `039fcc1bff` `5897e012b4` `2492491c82` `90e2a176c0` `00a1464c90` `57d41d48ce` `6da38b7218` `9de6968fe3` `22db682c35` `9fdfd96010` `114fb09171` `94161d81f6` `c57d65cef7` `e22a6d9707` `1275a6a29a` `21c518af2d` `326c0fa4fa` `f0481fb991` `cd83a7c66b` `b7b741d491` `ec6444f3b3` `95be64e1d2` `5ce165c91c` `96652ad089` `20a044de3d` `fd56ad67c7` `50c3616d14` `2ec91b4421` 

```text
Makefile
docs/how-it-works/architecture-full.md
docs/how-it-works/architecture.html
docs/how-it-works/diagnostics.md
docs/how-it-works/metadata-storage-boundary.md
docs/using/metadata-only-cluster.md
include/efs/cli_help.h
include/efs/delegation.h
include/efs/kv_snap.h
review-20261217/out/astra-meta-102-merge-20261229.md
scripts/evidence/d173-bench/bench.py
scripts/evidence/d173-night/checks.py
scripts/evidence/d173-night/cycle.sh
scripts/evidence/d173-night/direct.sh
scripts/evidence/d173-night/interrupt.sh
scripts/evidence/d173-night/part2.sh
scripts/server.sh
scripts/server_processes.py
scripts/stage2_helpers.py
src/client/bench_lat.h
src/client/efs_bench.c
src/kv/kv_snap.c
src/meta/delegation.c
src/mgmt/efs_mgmt.c
src/server/cluster.c
src/server/efsd.c
src/server/handler.c
src/server/member_store.c
src/server/member_store.h
src/server/metadata_only.h
src/server/metadata_only_allowed.txt
src/server/put_fence.c
src/server/raft_host.c
src/server/storage_none.c
src/server/storage_port.h
src/server/store.c
tests/budgets.tsv
tests/decoders/apply.c
tests/fixture_work.py
tests/live/client_retained_create.c
tests/live/create_lease.c
tests/live/d173_boundary.c
tests/live/d173_boundary.py
tests/live/d173_copy_rows.c
tests/live/d173_fast.py
tests/live/d173_fill_run.py
tests/live/d173_formation_sample.py
tests/live/d173_gate_scope.py
tests/live/d173_inspect.py
tests/live/d173_inspect_input.c
tests/live/d173_meta_client.c
tests/live/d173_meta_close.py
tests/live/d173_meta_list.py
tests/live/d173_meta_lock.c
tests/live/d173_meta_mgmt.py
tests/live/d173_meta_scan.c
tests/live/d173_missing_membership.py
tests/live/d173_salt_retry.py
tests/live/d173_stage_stop.py
tests/live/server_wrapper_start.py
tests/sanitizer_check.sh
tests/sanitizer_run.py
tests/test_apply_unsupported.py
tests/test_d173_cycle.py
tests/test_d173_data_gate.c
tests/test_d173_delegation.c
tests/test_d173_direct.py
tests/test_d173_full_member_only.py
tests/test_d173_identity.c
tests/test_d173_interrupt.py
tests/test_d173_lifecycle.py
tests/test_d173_refusal_table.py
tests/test_d173_refusals.py
tests/test_d173_shutdown_barrier.py
tests/test_d173_spread_dir.py
tests/test_d173_start_order.py
tests/test_declaration_gate.c
tests/test_deferred_close_route.py
tests/test_env_inventory.py
tests/test_heartbeat_shutdown.py
tests/test_k398_ten_store.py
tests/test_live_protocol_version.py
tests/test_server_processes.py
tests/test_snap_import_host.c
tests/test_snap_import_pump.c
tests/test_storage_fence_members.py
tests/test_tmpdir.h
```

</details>

The two older merges were `a5ad710c49` and `6adc146a2d`. B includes test coverage for the protocol contract. In particular `b13fabf598`, `c12d058bd3`, `515f927cef` and `51e84f9b62` touch the identity or start code in member_store.c. These are changes in behavior. The fact that this file links into the library does not make those edits pure moves.

Part A moved code out of store.c, then repackaged functions already split out. Linkage, new headers, build rules, test includes and the implementation of reclaim status in metadata-only mode are separate changes. The step 11 comparison below uses the actual parent and child at each move. It also records changes outside the moved bodies.

Before step 4, `git merge-base --is-ancestor v1.0.3-alpha devel` returned no, and `git rev-list --count HEAD..devel` returned 0. Local devel remained at `75f2276dbc56`. No second join at this check.

## 4. Joined checks

Started on `b1fea3191ae3`. Final comparison after two test and documentation repairs passed.

| Check | Host and revision | Outcome |
|---|---|---|
| gen_diagnostics.py --check, gen_settings.py --check, test_env_inventory.py | Mac, `b1fea3191ae3` | Passed |
| make docs-check | Mac, `b1fea3191ae3` → `778daed32181` | Initially two guides said 163. The discovery and refusal tests add two rows in tests/budgets.tsv. Corrected the counts at src/client/README.md:79 and src/client/efs_fuse/README.md:89. All checks then passed. |
| sh scripts/rebuild-code-graph.sh | Mac, joined source | Passed. 43,744 nodes, 172,918 edges. |
| make -j8 test-meta-only | shared fstor007, `778daed32181` | 11 of 11 passed in a fresh tree before any full build. libefs.a and efs-fuse absent. |

Run folders including source, commands in run.sh, logs, private stores and temporary files retained so far. Linux builds use the matching tree from send-src.sh, checked by tree ID, with TCP loopback and no mount.

* fstor007, plain devel `75f2276dbc56` — `/data1/efs/runs/astra102-base4-20261230`
* fstor007, joined `778daed32181` — `/data1/efs/runs/astra102-head4-20261230`
* fcstor012, live `778daed32181` — `/data1/09/astra102-live4-20261230`


The generated graph passed all 15 tests (`python3 tests/test_code_graph.py`). Shared fcstor012 completed all 14 live-list rows once. The original commands, loopback ports, time limits and retained paths are in `/data1/09/astra102-live4-20261230/stores/meta-list-a9ctj0sa/results.tsv`. Two inspection cases were offline. The live build hold was released.

```text
case	binary	elapsed_s	result	reason
cycle	efsd	7.325	PASS	-
cycle	efsd-meta	6.723	PASS	-
kill	efsd	27.699	PASS	-
kill	efsd-meta	27.649	PASS	-
transfer	efsd	27.950	PASS	-
transfer	efsd-meta	27.749	PASS	-
image	efsd	81.868	PASS	-
image	efsd-meta	81.816	PASS	-
spread	efsd	3.519	PASS	-
spread	efsd-meta	4.570	PASS	-
membership	efsd	16.235	PASS	-
membership	efsd-meta	16.235	PASS	-
inspect	efsd	16.085	PASS	-
inspect	efsd-meta	16.085	PASS	-
status=0
```


Shared fcstor012, TCP loopback where applicable, joined `778daed32181`. Ran the same entries as package 3 with GCC, eight build jobs, one checker entry at a time, no mount. The checker hold was released. These results cover only the selected entries.

| Checker | Result | Seconds | Folder with run.sh, logs, stores and build |
|---|---|---:|---|
| Address and undefined behavior | 23 passed, 0 failed | 63 | `/data1/09/astra102-asan4-20261230` |
| Thread | 20 passed, 0 failed | 127 | `/data1/09/astra102-tsan4-20261230` |

<details><summary>Selections in run order</summary>

Address — `k383_recovery_forward`, `deferred_close_route`, `d173_salt`, `d173_status`, `k546_hidden_row`, `k546_row_serve`, `k546_resolve_between`, `k546_hidden_store`, `k545_attach_fail_reader`, `k211_turn`, `report_resolve`, `put_ticket_batch`, `membership`, `k165_report_wait`, `k171_fixture_barrier`, `snap_import_host`, `snap_cut_unsynced`, `snap_import_pump`, `raft`, `wal_failed_halt`, `wal_failed_three`, `append_transaction`, `k190_cut`

Thread — `k383_recovery_forward`, `deferred_close_route`, `wal_failed_halt`, `wal_failed_three`, `append_transaction`, `k546_hidden_row`, `k546_row_serve`, `k546_resolve_between`, `k546_hidden_store`, `k545_attach_fail_reader`, `apply_ring`, `k165_report_wait`, `k171_fixture_barrier`, `d173_salt`, `d173_status`, `put_ticket_batch`, `k211_turn`, `snap_import_host`, `snap_cut_unsynced`, `snap_import_pump`

</details>

The first joined `make -i test` found a real difference at Makefile:793. The option `--metadata-only` occurred in command blocks but had no inline entry in the guide. The test reads inline spans (tests/test_cli_docs.py, quoted and documented, lines 68–100). Fixed in `aaf726ee61cb76bb66cc9e0af42c887e32b333c6`. Also corrected the restart rule to match src/server/member_store.c, stopped_anchors, lines 496–562. The guide test and docs-check passed locally. The repair changes only docs/using/metadata-only-cluster.md. The shared-host repair check uses `/data1/efs/runs/astra102-guide4-20261230` on fstor007.

The complete first comparison on fstor007 reported 969 commands on the base and 980 on the joined head. In addition to the guide test, K507's extracted C harness failed to compile and the D173 full-member check test reported a NOTRUN for the absent K476 call. The eight lifecycle tests passed. One count was unexplained because both parents scheduled test_err_values.py.

Second repair `b02c128d825706c97bbd117d18930684f7e4608f` keeps one copy of the error check, adds the missing test field and checks that a covering image cannot clear a mode refusal (src/server/raft_host.c, import completion, lines 5092–5107). The full-member test now also checks the actual recovery start at src/server/efsd.c:2468. On this base it exercises the checker on a passing and a failing example for the absent server_read_repair_start. **K476 itself was not run.** The focused checks passed on the Mac. No product code changed in either repair. Second repair comparison on fstor007 — `/data1/efs/runs/astra102-fix4-20261230`.

| Plain devel | Joined arm | Test commands | New failures or NOTRUN | Unexplained count |
|---|---|---|---|---:|
| 75f2276dbc56 | 778daed32181 | 969 / 980 | CLI docs, K507 harness, D173 check | 1 |
| 75f2276dbc56 | aaf726ee61cb | 969 / 980 | K507 harness, D173 check | 1 |
| 75f2276dbc56 | b02c128d8257 | 969 / 979 | None | 0 |

**Step 4 passed.** Same shared fstor007. Ran `make -j8 test-bins`, then `make -i test >../test.log 2>&1`, then `python3 scripts/test_compare.py BASE/test.log ../test.log --host fstor007`. All ten new commands are accounted for. The eleven shared NOTRUNs were eight RDMA transport checks with TCP selected, the cluster stop script, RDMA Memcheck and the huge-page negative case. The other suites tested the same product source, before test and guide repairs. No mounted gate claimed. Released the build hold. The shared staging repository is `~/orcd/scratch/efs/efs-src.git`, refs `src/75f2276dbc56-tree`, `src/778daed32181-tree`, `src/aaf726ee61cb-tree`, `src/b02c128d8257-tree`.

## 5. Cluster B

[Count and exact-name check](astra-meta-102-count-b.md). All six directories matched on their retained stores. No rebuild of the namespace. The corrected benchmark is `a781aa891e2e7ad015021b857a3f3fa9cbf520e2`. Staging ref `src/a781aa891e2e-tree` in the shared source repository.

## 6. First answer from a follower at 67,108,864 files

**Measured 155.105 s under strace**, within the 300 s limit. Package 3's 25.213 s was a separate untraced observation on the older build. The trace adds stops at millions of system calls, so subtracting those times would not measure a change in EFS performance. The response reported FOLLOWER in both groups, leader −1 in both. It measured a successful status reply, not settled leadership. All three members were checked again after the reply and stopped normally.

Shared fcstor011, TCP loopback. One restart of n1 with no writers and one status client, `a781aa891e2e7ad015021b857a3f3fa9cbf520e2`. Before restart n2 led both groups. Store paths `/data1/07/astra102-measure3-20261229/A/n1`, `/data1/08/astra102-measure3-20261229/A/n2`, `/data1/09/astra102-measure3-20261229/A/n3`. Kept `/data1/09/astra102-startup4-20261230` with run.sh and retained.py. See A/restart.log, A/startup.tsv, A/trace-errors.log, A/startup.strace and A/reply.txt. The controller waited for the observer before exec, sampled the member's /proc/PID/io every 50 ms and detached the observer at the first answer.

| Phase | Seconds | Bytes read | Source function |
|---|---:|---:|---|
| Start to identity and peer list | 0.429 | ≈279 million | src/server/efsd.c main:2145, src/server/member_store.c member_store_open_mode:654 and stopped_anchors:496–555 inspect the stopped KV and two membership keys |
| KV open and Raft start, read-heavy interval to sample at 70.004 s | 69.575 | ≈32.41 billion | src/server/raft_host.c server_raft_host_start:16895–16927 opens KV, opens log and attaches groups |
| Remaining initialization to Raft up | 85.069 | ≈23.7 million | Includes work of attach_replica in src/server/raft_host.c:11232–11313 and efs_raft_new in src/raft/raft.c:2684–2710. Function times unresolved |
| Raft up to first answer, including peer rejoin | 0.032 | ≈8,176 | src/server/meta_rejoin.c server_rejoin_cluster:6–27 and src/server/efsd.c main:2485–2627 |

Phase bytes are approximate differences of process-wide rchar at nearby samples. The 70 s boundary is a change in read activity. The log has no marker separating segment open, log replay and index work. No exact time or byte count for any of those individual functions can be recovered from this trace.

At the reply, /proc/4177830/io showed rchar 32,711,059,279, up **32,710,882,731** bytes from the waiting launcher, read_bytes **411,619,328**, wchar 5,414,017,237 and write_bytes 7,674,032,128. These counters include all threads. The two read counts distinguish bytes delivered to calls and bytes fetched from storage. A single `strace -c -f` counted 11,916,342 calls, including 8,443,819 madvise, 3,422,142 pread64, 5,164 pwrite64, 330 futex and 3 fdatasync. Summed syscall time across threads is not elapsed time.

**What scales.** KV manifest_load opens the listed segments (src/kv/kv_lsm.c:785–875), including each index and last key (src/kv/kv_seg.c, kv_seg_open:495–611). open_store replays the outstanding KV log into memory (src/kv/kv_lsm.c:1858–1904). Raft replay reads the retained log and writes back validated blocks in synchronous mode (src/raft/raft_disk.c, efs_raft_disk_open:690–736 and src/raft/raft_log.c, raft_log_replay:541 onward, back_put/back_flush:420–444). The member's raft.log was 5,406,777,180 bytes. The two groups' last minus snapshot indices in reply.txt total 8,523,527 entries. reload_cfg_from_log visits each retained index (src/raft/raft.c:464–487). disk_get calls index_cold_read even after a short buffer, which can issue MADV_DONTNEED per cold entry (src/raft/raft_disk.c:424–469, 64–72). That is a concrete explanation for the order of magnitude of the madvise count. The aggregate trace cannot attribute every call to a line. For a start independent of total files, the number of segment indexes opened and the amount of log, index and outstanding state replayed at start would have to stay bounded.

<details><summary>All startup messages through the reply, UTC. Repeated health lines had no completed pass.</summary>

| Phase | UTC | Message |
|---|---|---|
| Open | 05:04:14.940 | efsd: transport tcp (EFS_TRANSPORT=tcp) |
| Open | 05:04:15.366 | node 1: store /data1/07/astra102-measure3-20261229/A/n1/mdraft, 127.0.0.1:24200, cluster c7cbc4c2c341c677, incarnation 17968127393550721, formed (3 committed members) |
| Open | 05:04:15.367 | Loaded 3 persisted cluster node(s) from /data1/07/astra102-measure3-20261229/A/n1/mdraft/cluster_nodes.bin |
| Open | 05:04:15.367 | persisted node 1: 127.0.0.1:24200 |
| Open | 05:04:15.367 | persisted node 2: 127.0.0.1:24201 |
| Open | 05:04:15.367 | persisted node 3: 127.0.0.1:24202 |
| Open | 05:04:15.367 | heartbeat: enabled (2000 ms interval) |
| Initialization | 05:04:17.367 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:04:33.372 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:04:49.376 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:05:05.383 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:05:21.389 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:05:37.395 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:05:53.400 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:06:09.405 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:06:25.409 | gc-health stage 0, passes 0, all work counters 0 |
| Initialization | 05:06:41.414 | gc-health stage 0, passes 0, all work counters 0 |
| Raft up | 05:06:50.011 | kv-obs: mt_bytes=3729378 l0_bytes=821374295 l0=108 l1=301 |
| Raft up | 05:06:50.011 | raft-host: up raft_id=0 n=3 formed boot=17968127393550721 g0=hosted g2=hosted |
| Raft up | 05:06:50.011 | efsd a781aa891e2e (branch astra/meta-102, built 2026-12-30T05:03:29Z on fcstor011), build=a781aa891e2e: node 1 listening on 127.0.0.1:24200, metadata-only control=/data1/07/astra102-measure3-20261229/A/n1 |
| Rejoin | 05:06:50.012 | Trying to rejoin via persisted peer 127.0.0.1:24201 (node 2)... |
| Rejoin | 05:06:50.013 | Joined cluster with 3 nodes |
| Rejoin | 05:06:50.013 | Rejoined cluster via 127.0.0.1:24201 |
| Rejoin | 05:06:50.042 | member 1: formation_complete=1, both membership records stored |

</details>

Released the cluster hold after the two checks.

## 7 and 10. Fill and read measurements

[Second fill and read tables](astra-meta-102-fill-3.md). A verified 134,217,728 files and B verified 4,194,304. Both stopped at the requested checkpoints. The two part D benchmark commits after the checked source are `a781aa891e2e` and `fc0d21c1cb7a`. Five larger-directory listings exceeded the planned count by one before repeated names were removed. No name outside the plan in either fill.

## 8. Directory size and replicated records

Started on shared fcstor012, TCP loopback, `fc0d21c1cb7a3b22af024b3b432b2aaf24cea161`, private run `/data1/09/astra102-counts4-20261230`, no mount.

**Completed.** A directory grown through the split cost 2.06–2.12 replicated entries per create against 1.00 for two 50,000-file directories. About 17.2% of the first 100,000 creates in the growing directory took a transaction across both groups. After 30 minutes without client calls, both directories were still migrating. Exactly 1,000 of the next 2,000 creates in each case used a transaction. The data do not establish the steady cost after spreading finishes.

| Case | Workers | Replicated records/create | pwrite64/create | fdatasync/create | Direct file creates | Two-group file creates |
|---|---:|---:|---|---|---:|---:|
| 2 × 50k | 1 | 1.00021 | 2.00049 / 2.00049 / 2.00049 | 2.00043 / 2.00042 / 2.00038 | 100000 | 0 |
| 1 × 100k | 1 | 2.11647 | 4.23305 / 4.23305 / 4.23305 | 3.74896 / 3.62714 / 3.50266 | 82768 | 17232 |
| 2 × 50k | 32 | 1.00024 | 2.00055 / 2.00055 / 2.00055 | 0.49284 / 0.56615 / 0.51808 | 100000 | 0 |
| 1 × 100k | 32 | 2.06489 | 4.12989 / 4.12989 / 4.12989 | 1.02990 / 1.02659 / 1.00775 | 82772 | 17228 |
| 100k → 102k | 1 | 4.36500 | 8.73000 / 8.73000 / 8.73000 | 7.27150 / 6.89050 / 6.33550 | 1000 | 1000 |
| 100k → 102k | 32 | 4.17600 | 8.35000 / 8.34950 / 8.34950 | 2.68000 / 2.54050 / 2.57100 | 1000 | 1000 |

| Case | Workers | Replicated records per create, by type |
|---|---:|---|
| 2 × 50k | 1 | 5 × 0.00006, 6 × 0.00001, 7 × 0.00002, 9 × 0.00010, 83 × 0.00001, 1-directory × 0.00001, 1-file × 1.00000 |
| 1 × 100k | 1 | 5 × 0.37693, 6 × 0.18308, 7 × 0.36616, 9 × 0.00227, 83 × 0.18248, 1-directory × 0.00001, 1-file × 0.82768, 11-2 × 0.00524, 88-83 × 0.00030, 88-5 × 0.17232 |
| 2 × 50k | 32 | 5 × 0.00002, 6 × 0.00001, 7 × 0.00002, 9 × 0.00016, 83 × 0.00001, 88-5 × 0.00001, 1-directory × 0.00001, 1-file × 1.00000 |
| 1 × 100k | 32 | 5 × 0.38797, 6 × 0.17736, 7 × 0.35472, 8 × 0.02416, 9 × 0.00177, 83 × 0.06525, 88-5 × 0.18438, 88-83 × 0.03909, 1-file × 0.82772, 11-2 × 0.00247 |
| 100k → 102k | 1 | 5 × 1.10350, 6 × 0.53450, 7 × 1.06900, 9 × 0.11350, 83 × 0.52500, 11-2 × 0.01750, 1-file × 0.50000, 88-83 × 0.00200, 88-5 × 0.50000 |
| 100k → 102k | 32 | 5 × 1.12200, 6 × 0.51800, 7 × 1.03600, 8 × 0.06200, 9 × 0.08800, 83 × 0.20150, 88-5 × 0.53100, 88-83 × 0.10900, 11-2 × 0.00850, 1-file × 0.50000 |

Types in include/efs/meta_cmd.h:111–117,125,150–157,177,232,296–299 are 1 CREATE (file or directory), 5 PREPARE, 6 DECIDE, 7 RESOLVE, 8 DROP, 9 SESSION, 11-2 DIR MIGRATE, 83 TXN_RETIRE. 88-5 and 88-83 are batches of PREPARE and TXN_RETIRE. A batch counts as one Raft entry. Attribution counts tag 1 regular files by mode in src/server/raft_host.c, pack_create_cmd:8569–8601. The two-group column is derived by subtracting those from successful distinct planned files. The workload has no file data, pending open or symlink. In host_create_ex:22917–23006 a split or first use of a lane in the opposite group takes host_hashed_create_txn. Otherwise the direct proposal can carry the parent information. Background migration and directory setup also use transactions, so counting DECIDE alone would overstate transactional file creates.

| Window | Group 0 (start, end] | Group 2 (start, end] | Entries | pwrite64 | fdatasync |
|---|---|---|---:|---|---|
| w1-50000/main | 2–50016 | 3–50010 | 100021 | 200049 / 200049 / 200049 | 200043 / 200042 / 200038 |
| w1-200000/main | 2–155759 | 3–55893 | 211647 | 423305 / 423305 / 423305 | 374896 / 362714 / 350266 |
| w32-50000/main | 2–50009 | 3–50020 | 100024 | 200055 / 200055 / 200055 | 49284 / 56615 / 51808 |
| w32-200000/main | 2–52890 | 3–153604 | 206489 | 412989 / 412989 / 412989 | 102990 / 102659 / 100775 |
| w1-200000/after | 187243–192582 | 92109–95500 | 8730 | 17460 / 17460 / 17460 | 14543 / 13781 / 12671 |
| w32-200000/after | 89273–92468 | 185451–190608 | 8352 | 16700 / 16699 / 16699 | 5360 / 5081 / 5142 |

Counts use all applied indices once. Slash-separated syscall values are **per member**, n1 / n2 / n3. They cover client startup, session work, parent creation or checks, file creation, verification, shutdown and concurrent server work. No rates on this shared host. Both 30-minute idle intervals showed migration without foreground calls. For one writer there were 67,700 records including 4,378 migrations, and for 32 writers 68,230 including 4,411 migrations. No DIR FINISH (11-3) in either idle or follow-up window. Afterward 35 and 17 migration entries respectively still occurred. The 32-writer listing returned 100,002 entries for 100,000 distinct planned files. The follow-up with one writer returned 102,003 for 102,000.

**Reproduction.** The saved run.sh builds the named tree. records.py starts four fresh clusters sequentially for the foreground runs, with separate ports and stores. Use efs-bench --meta-fill with capacity 50000 or 200000, offset 0, count 100000, workers 1 or 32. In the large case retain the members for 1,800 s with no calls before offset 100000, count 2000. Saved strace summaries for pwrite64 and fdatasync on each of three members, with raft-status applied indices on member 1 before and after each window. All four clusters stopped normally. Released the hold.

**Evidence correction.** The live reader treated the zero-filled preallocated tail as a record. Ignore its incomplete counts in events.jsonl and initial .tsv files. No workload was repeated. verify-records.py then read the stopped logs to the first zero length (src/raft/raft_log.c, raft_log_replay:541–604 and replay_one:446–484). For every applied index it required matching term, type and batch count on all three members. There were no gaps. See *.verified.tsv and *.verified.jsonl. Run script, source, commands, exit records and trace files are under `/data1/09/astra102-counts4-20261230`. The private store top directories are

* `/data1/09/astra102-counts4-20261230/stores/w1-50000/n1`, `/data1/09/astra102-counts4-20261230/stores/w1-50000/n2`, `/data1/09/astra102-counts4-20261230/stores/w1-50000/n3`
* `/data1/09/astra102-counts4-20261230/stores/w32-50000/n1`, `/data1/09/astra102-counts4-20261230/stores/w32-50000/n2`, `/data1/09/astra102-counts4-20261230/stores/w32-50000/n3`
* `/data1/09/astra102-counts4-20261230/stores/w1-200000/n1`, `/data1/09/astra102-counts4-20261230/stores/w1-200000/n2`, `/data1/09/astra102-counts4-20261230/stores/w1-200000/n3`
* `/data1/09/astra102-counts4-20261230/stores/w32-200000/n1`, `/data1/09/astra102-counts4-20261230/stores/w32-200000/n2`, `/data1/09/astra102-counts4-20261230/stores/w32-200000/n3`


## 9c. Final comparison

Checked `7bda96a88c8d` against `51c6299e6971`. On the Mac the diagnostics and settings checks, environment inventory, docs-check and graph rebuild passed. The new graph has 43,831 nodes and 173,224 edges. Shared fstor007, TCP, no mount. All 11 offline metadata units passed before the ordinary build. Kept `/data1/efs/runs/astra102-base9-20261230` for devel and `/data1/efs/runs/astra102-head9-20261230` for the joined build, with source refs `src/51c6299e6971-tree` and `src/7bda96a88c8d-tree` in the same staging repository. All 15 graph tests passed. The new comparison used the same test-bins, make -i test and test_compare.py procedure as step 4. It passed with 969 commands on devel and 979 on the joined build. Each had the same 11 NOTRUN results listed in step 4. Zero new failures, zero additional NOTRUN and zero unexplained commands. No second-join checker rerun required. The final tracker read showed no holds for this session.


## 11. Function-by-function comparison

Run `python3 scripts/compare_meta_moves.py` in this repository with the original history. The script alone is commit `4f05e6a071d9479ce37d77332b3138adb110b7f4`. Compared each of the 15 Part A commits with its own parent. The table follows 15 distinct functions through 26 moves, including the intermediate header. Leading indentation and wrapping are ignored. All 26 bodies matched. Of 26 whole definitions, 22 matched and four had different signatures.

* `138ef8b29f` dropped static on make_dir_for_file and make_dir_for_file_hint so other files could use them. The exact old and new lines appear below.
* `bbe302df39` put nodes_path_at in storage_port.h as static inline. `d7a9ac32fe` moved it into meta_nodes.c, restoring static. Its body matched on both moves.
* `f39c3203af` added a zeroed server_reclaim_status in storage_none.c:8–12. That is new metadata-only behavior, separate from moving server_gc_status. The archive and test targets changed too. The text comparison does not prove that linkage and runtime behavior are identical.
* No incoming whole-function move to member_store.c was found. The additional five commits examined there are listed in the script's MEMBER list. The file already existed. Its identity, validation, locking and startup changes belong in the behavior review.

The detail below retains all 331 changed lines outside the matching text, including declarations, includes, comments, build rules, fixture changes and blank lines. Minus lines refer to the first parent and plus lines to the named commit.

| Function | From | To | Same text |
|---|---|---|---|
| server_dedupe_nodes_locked | 313b27c176^:src/server/store.c:3537 | 313b27c176:src/server/cluster_nodes.c:56 | yes |
| server_format_storage_paths | 313b27c176^:src/server/store.c:3489 | 313b27c176:src/server/cluster_nodes.c:8 | yes |
| server_local_node | 313b27c176^:src/server/store.c:3514 | 313b27c176:src/server/cluster_nodes.c:33 | yes |
| server_sync_local_membership | 313b27c176^:src/server/store.c:3564 | 313b27c176:src/server/cluster_nodes.c:83 | yes |
| make_dir | 138ef8b29f^:src/server/store.c:157 | 138ef8b29f:src/server/cluster_nodes.c:145 | yes |
| make_dir_for_file | 138ef8b29f^:src/server/store.c:200 | 138ef8b29f:src/server/cluster_nodes.c:188 | no |
| make_dir_for_file_hint | 138ef8b29f^:src/server/store.c:168 | 138ef8b29f:src/server/cluster_nodes.c:156 | no |
| make_dir_up | 138ef8b29f^:src/server/store.c:140 | 138ef8b29f:src/server/cluster_nodes.c:128 | yes |
| nodes_path_at | 138ef8b29f^:src/server/store.c:3745 | 138ef8b29f:src/server/cluster_nodes.c:197 | yes |
| server_load_nodes | 138ef8b29f^:src/server/store.c:3817 | 138ef8b29f:src/server/cluster_nodes.c:269 | yes |
| server_nodes_flush_dirty | 138ef8b29f^:src/server/store.c:3760 | 138ef8b29f:src/server/cluster_nodes.c:212 | yes |
| server_nodes_mark_dirty | 138ef8b29f^:src/server/store.c:3755 | 138ef8b29f:src/server/cluster_nodes.c:207 | yes |
| server_save_nodes | 138ef8b29f^:src/server/store.c:3770 | 138ef8b29f:src/server/cluster_nodes.c:222 | yes |
| server_rejoin_cluster | 248bdeee3e^:src/server/store.c:3672 | 248bdeee3e:src/server/cluster.c:209 | yes |
| server_gc_status | f39c3203af^:src/server/store.c:492 | f39c3203af:src/server/server_health.c:8 | yes |
| server_format_storage_paths | b0f6944373^:src/server/cluster_nodes.c:12 | b0f6944373:src/server/meta_nodes.c:11 | yes |
| server_local_node | 7f32974031^:src/server/cluster_nodes.c:12 | 7f32974031:src/server/meta_nodes.c:36 | yes |
| server_dedupe_nodes_locked | 356197e09b^:src/server/cluster_nodes.c:12 | 356197e09b:src/server/meta_nodes.c:59 | yes |
| server_sync_local_membership | c4ffc4d033^:src/server/cluster_nodes.c:12 | c4ffc4d033:src/server/meta_nodes.c:86 | yes |
| server_nodes_mark_dirty | a925278d89^:src/server/cluster_nodes.c:96 | a925278d89:src/server/meta_nodes.c:122 | yes |
| server_nodes_flush_dirty | 602675d859^:src/server/cluster_nodes.c:96 | 602675d859:src/server/meta_nodes.c:127 | yes |
| nodes_path_at | bbe302df39^:src/server/cluster_nodes.c:86 | bbe302df39:src/server/storage_port.h:14 | no |
| server_save_nodes | bbe302df39^:src/server/cluster_nodes.c:96 | bbe302df39:src/server/meta_nodes.c:137 | yes |
| nodes_path_at | d7a9ac32fe^:src/server/storage_port.h:14 | d7a9ac32fe:src/server/meta_nodes.c:141 | no |
| server_load_nodes | d7a9ac32fe^:src/server/cluster_nodes.c:82 | d7a9ac32fe:src/server/meta_nodes.c:198 | yes |
| server_rejoin_cluster | dd04c412e3^:src/server/cluster.c:209 | dd04c412e3:src/server/meta_rejoin.c:6 | yes |

<details><summary>All 331 unmatched lines, including additions outside moved definitions</summary>

Unmatched edits, with parent (−) and child (+) line numbers. Blank edits count.

```text
313b27c176 Makefile -219               src/server/cluster.c \
313b27c176 Makefile +219               src/server/cluster.c src/server/cluster_nodes.c \
313b27c176 Makefile -251 BENCH_STORE_OBJS = src/bench/store.o src/bench/store_nvme.o src/bench/storage_roots.o \
313b27c176 Makefile +251 BENCH_STORE_OBJS = src/bench/store.o src/bench/cluster_nodes.o src/bench/store_nvme.o src/bench/storage_roots.o \
313b27c176 Makefile -1559 tests/test_store_durability: tests/test_store_durability.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile +1559 tests/test_store_durability: tests/test_store_durability.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile -1562 tests/test_verification_matrix: tests/test_verification_matrix.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile +1562 tests/test_verification_matrix: tests/test_verification_matrix.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile -1569 tests/test_store_overwrite: tests/test_store_overwrite.c tests/k598_dispatch.inc src/common/rdma_message.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
313b27c176 Makefile +1569 tests/test_store_overwrite: tests/test_store_overwrite.c tests/k598_dispatch.inc src/common/rdma_message.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
313b27c176 Makefile -1573 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 Makefile +1573 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 Makefile -1576 tests/test_reclaim: tests/test_reclaim.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
313b27c176 Makefile +1576 tests/test_reclaim: tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
313b27c176 Makefile -1579 tests/test_ba_delete_accounting: tests/test_ba_delete_accounting.c src/server/store.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile +1579 tests/test_ba_delete_accounting: tests/test_ba_delete_accounting.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o $(LIB)
313b27c176 Makefile -1582 tests/test_ba_upload_retire: tests/test_ba_upload_retire.c tests/test_reclaim.c src/server/store.c src/server/store_nvme.c src/server/put_upload.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 Makefile +1582 tests/test_ba_upload_retire: tests/test_ba_upload_retire.c tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/store_nvme.c src/server/put_upload.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 Makefile -1806 tests/test_k340_first_write: tests/test_k340_first_write.c src/server/store.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 Makefile +1806 tests/test_k340_first_write: tests/test_k340_first_write.c src/server/store.c src/server/cluster_nodes.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
313b27c176 src/server/cluster_nodes.c +1 /* Peer identities and addresses are shared by both server modes. */
313b27c176 src/server/cluster_nodes.c +2 #include "server_internal.h"
313b27c176 src/server/cluster_nodes.c +3 #include "storage_port.h"
313b27c176 src/server/cluster_nodes.c +4 #include <stdio.h>
313b27c176 src/server/cluster_nodes.c +5 #include <stdlib.h>
313b27c176 src/server/cluster_nodes.c +6 #include <string.h>
313b27c176 src/server/cluster_nodes.c +7 
313b27c176 src/server/cluster_nodes.c +32 
313b27c176 src/server/cluster_nodes.c +55 
313b27c176 src/server/cluster_nodes.c +82 
313b27c176 src/server/storage_port.h -11 void server_dedupe_nodes_locked(struct efsd_server *s);
313b27c176 src/server/storage_port.h -15 void server_format_storage_paths(const struct efsd_server *s, char *buf, size_t buflen);
313b27c176 src/server/storage_port.h -18 struct efs_node *server_local_node(struct efsd_server *s);
313b27c176 src/server/storage_port.h -33 void server_sync_local_membership(struct efsd_server *s);
313b27c176 src/server/store.c -3513 
313b27c176 src/server/store.c -3536 
313b27c176 src/server/store.c -3563 
313b27c176 src/server/store.c -3599 
313b27c176 tests/test_ba_delete_accounting.c +12 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_k340_first_write.c +27 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_reclaim.c +26 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_storage_root_inventory.py -6 s=(root/'src/server/store.c').read_text();a=s.index('struct usage_scan_batch {');b=s.index('\nvoid server_format_storage_paths',a)
313b27c176 tests/test_storage_root_inventory.py +6 s=(root/'src/server/store.c').read_text();a=s.index('struct usage_scan_batch {');b=s.index('\nint server_write_fragment_with_sum_sync(',a)
313b27c176 tests/test_store_durability.c +53 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_store_gc.c +29 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_store_overwrite.c +81 #include "../src/server/cluster_nodes.c"
313b27c176 tests/test_verification_matrix.c +36 #include "../src/server/cluster_nodes.c"
138ef8b29f src/server/cluster_nodes.c +4 #include "efs/telemetry.h"
138ef8b29f src/server/cluster_nodes.c +5 #include <errno.h>
138ef8b29f src/server/cluster_nodes.c +6 #include <sys/stat.h>
138ef8b29f src/server/cluster_nodes.c +7 #include <unistd.h>
138ef8b29f src/server/cluster_nodes.c +122 
138ef8b29f src/server/cluster_nodes.c +123 /* mkdir -p, leaf first. `path` is writable and is restored before return.
138ef8b29f src/server/cluster_nodes.c +124  * The top-down walk did mkdir("/data1"), mkdir("/data1/06"), ... on every
138ef8b29f src/server/cluster_nodes.c +125  * new fragment directory: 9 304 mkdir for 2 360 fragment writes in one
138ef8b29f src/server/cluster_nodes.c +126  * 120 s window, 8 176 of them EEXIST (Sep 29, fcstor003). An existing
138ef8b29f src/server/cluster_nodes.c +127  * tree now costs one mkdir; only a missing parent recurses. */
138ef8b29f src/server/cluster_nodes.c +144 
138ef8b29f src/server/cluster_nodes.c +155 
138ef8b29f src/server/cluster_nodes.c +156 void make_dir_for_file_hint(const char *path, int force)
138ef8b29f src/server/cluster_nodes.c +187 
138ef8b29f src/server/cluster_nodes.c +188 void make_dir_for_file(const char *path)
138ef8b29f src/server/cluster_nodes.c +192 
138ef8b29f src/server/cluster_nodes.c +193 #define EFS_NODES_MAGIC "EFSN"
138ef8b29f src/server/cluster_nodes.c +194 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
138ef8b29f src/server/cluster_nodes.c +195 
138ef8b29f src/server/cluster_nodes.c +196 #ifndef EFS_BENCH_BUILD
138ef8b29f src/server/cluster_nodes.c +205 #endif
138ef8b29f src/server/cluster_nodes.c +206 
138ef8b29f src/server/cluster_nodes.c +211 
138ef8b29f src/server/cluster_nodes.c +221 
138ef8b29f src/server/cluster_nodes.c +268 
138ef8b29f src/server/storage_port.h +8 /* Directory creation shared by the peer table and fragment writers. */
138ef8b29f src/server/storage_port.h +9 void make_dir_for_file_hint(const char *path, int force);
138ef8b29f src/server/storage_port.h +10 void make_dir_for_file(const char *path);
138ef8b29f src/server/storage_port.h +11 
138ef8b29f src/server/storage_port.h -15 void server_load_nodes(struct efsd_server *s);
138ef8b29f src/server/storage_port.h -16 void server_nodes_flush_dirty(struct efsd_server *s);
138ef8b29f src/server/storage_port.h -17 void server_nodes_mark_dirty(struct efsd_server *s);
138ef8b29f src/server/storage_port.h -28 void server_save_nodes(struct efsd_server *s);
138ef8b29f src/server/store.c +3 #include "storage_port.h"
138ef8b29f src/server/store.c -135 /* mkdir -p, leaf first. `path` is writable and is restored before return.
138ef8b29f src/server/store.c -136  * The top-down walk did mkdir("/data1"), mkdir("/data1/06"), ... on every
138ef8b29f src/server/store.c -137  * new fragment directory: 9 304 mkdir for 2 360 fragment writes in one
138ef8b29f src/server/store.c -138  * 120 s window, 8 176 of them EEXIST (Sep 29, fcstor003). An existing
138ef8b29f src/server/store.c -139  * tree now costs one mkdir; only a missing parent recurses. */
138ef8b29f src/server/store.c -156 
138ef8b29f src/server/store.c -167 
138ef8b29f src/server/store.c -168 static void make_dir_for_file_hint(const char *path, int force)
138ef8b29f src/server/store.c -199 
138ef8b29f src/server/store.c -200 static void make_dir_for_file(const char *path)
138ef8b29f src/server/store.c -204 
138ef8b29f src/server/store.c -3741 #define EFS_NODES_MAGIC "EFSN"
138ef8b29f src/server/store.c -3742 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
138ef8b29f src/server/store.c -3743 
138ef8b29f src/server/store.c -3744 #ifndef EFS_BENCH_BUILD
138ef8b29f src/server/store.c -3753 #endif
138ef8b29f src/server/store.c -3754 
138ef8b29f src/server/store.c -3759 
138ef8b29f src/server/store.c -3769 
138ef8b29f src/server/store.c -3816 
138ef8b29f src/server/store.c -3887 
248bdeee3e src/server/cluster.c +238 
248bdeee3e src/server/storage_port.h -28 int server_rejoin_cluster(struct efsd_server *s);
248bdeee3e src/server/store.c -3671 
f39c3203af Makefile -219               src/server/cluster.c src/server/cluster_nodes.c \
f39c3203af Makefile +219               src/server/cluster.c src/server/cluster_nodes.c src/server/server_health.c \
f39c3203af Makefile -1459 # D173 link proof only. No target in the normal build depends on this.
f39c3203af Makefile +1459 # D173 metadata-only daemon. No target in the normal build depends on this.
f39c3203af Makefile -1573 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
f39c3203af Makefile +1573 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/server_health.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
f39c3203af docs/how-it-works/metadata-storage-boundary.md -29 definitions in `store.c` need a common home before the file can be omitted.
f39c3203af docs/how-it-works/metadata-storage-boundary.md +29 definitions were in `store.c` at the wire revision.
f39c3203af docs/how-it-works/metadata-storage-boundary.md -42 The probe target `make efsd-meta` deliberately leaves those symbols
f39c3203af docs/how-it-works/metadata-storage-boundary.md -43 unresolved. A no-op for any of them would change the running mode.
f39c3203af docs/how-it-works/metadata-storage-boundary.md -44 `storage_none.c` keeps the UUID and epoch validation from
f39c3203af docs/how-it-works/metadata-storage-boundary.md -45 `put_fence.c:323–328` for local session revocation. There is no fragment
f39c3203af docs/how-it-works/metadata-storage-boundary.md -46 certificate to write. An unexpected file operation reports its function
f39c3203af docs/how-it-works/metadata-storage-boundary.md -47 and stops. The regular `efsd` target still uses its original objects.
f39c3203af docs/how-it-works/metadata-storage-boundary.md +42 ## Shared code on the 1.0.2 branch
f39c3203af docs/how-it-works/metadata-storage-boundary.md +43 
f39c3203af docs/how-it-works/metadata-storage-boundary.md +44 Both targets link the node and peer table routines in `cluster_nodes.c`,
f39c3203af docs/how-it-works/metadata-storage-boundary.md +45 the background rejoin in `cluster.c` and the heartbeat in `server_health.c`.
f39c3203af docs/how-it-works/metadata-storage-boundary.md +46 The heartbeat always samples expiry. Its storage call reads the live
f39c3203af docs/how-it-works/metadata-storage-boundary.md +47 reclaim journal in `efsd`. In `efsd-meta`, `storage_none.c` returns zero
f39c3203af docs/how-it-works/metadata-storage-boundary.md +48 reclaim counters because this mode has no fragment journal.
f39c3203af docs/how-it-works/metadata-storage-boundary.md +49 
f39c3203af docs/how-it-works/metadata-storage-boundary.md +50 The reduced daemon keeps the UUID and epoch check for local revocation.
f39c3203af docs/how-it-works/metadata-storage-boundary.md +51 There is no fragment certificate to write. File operations must be
f39c3203af docs/how-it-works/metadata-storage-boundary.md +52 refused before dispatch. An unexpected storage call reports its function
f39c3203af docs/how-it-works/metadata-storage-boundary.md +53 and stops. The tables below describe the original wire revision.
f39c3203af src/server/server_health.c +1 /* Shared heartbeat. Both modes have metadata expiry. Only the full
f39c3203af src/server/server_health.c +2  * server has a fragment reclaim journal to sample. */
f39c3203af src/server/server_health.c +3 #include "server_internal.h"
f39c3203af src/server/server_health.c +4 #include "storage_port.h"
f39c3203af src/server/server_health.c +5 #include <string.h>
f39c3203af src/server/server_health.c +6 #include <time.h>
f39c3203af src/server/server_health.c +7 
f39c3203af src/server/storage_none.c -1 /* Link probe only. File requests must have been refused before dispatch.
f39c3203af src/server/storage_none.c -2  * Keep the real member-table and GC health dependencies visible at link time.
f39c3203af src/server/storage_none.c -3  * In particular do not turn loading membership into a successful empty read. */
f39c3203af src/server/storage_none.c +1 /* Metadata-only daemon. Reject file requests before dispatch. */
f39c3203af src/server/storage_none.c +5 #include <string.h>
f39c3203af src/server/storage_none.c +6 
f39c3203af src/server/storage_none.c +7 /* There is no fragment journal. Expiry still comes from the Raft host. */
f39c3203af src/server/storage_none.c +8 void server_reclaim_status(struct efsd_server *s, struct efs_reclaim_status *out)
f39c3203af src/server/storage_none.c +9 {
f39c3203af src/server/storage_none.c +10     (void)s;
f39c3203af src/server/storage_none.c +11     memset(out, 0, sizeof(*out));
f39c3203af src/server/storage_none.c +12 }
f39c3203af src/server/storage_port.h -18 void server_gc_status(struct efsd_server *s, struct efs_msg_gc_status_reply *out);
f39c3203af src/server/storage_port.h +57 void server_reclaim_status(struct efsd_server *s, struct efs_reclaim_status *out);
f39c3203af src/server/store.c -549 
f39c3203af tests/test_store_gc.c +30 #include "../src/server/server_health.c"
b0f6944373 Makefile -219               src/server/cluster.c src/server/cluster_nodes.c src/server/server_health.c \
b0f6944373 Makefile +219               src/server/cluster.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c \
b0f6944373 Makefile -251 BENCH_STORE_OBJS = src/bench/store.o src/bench/cluster_nodes.o src/bench/store_nvme.o src/bench/storage_roots.o \
b0f6944373 Makefile +251 BENCH_STORE_OBJS = src/bench/store.o src/bench/cluster_nodes.o src/bench/meta_nodes.o src/bench/store_nvme.o src/bench/storage_roots.o \
b0f6944373 Makefile -1455 efsd: $(SERVER_OBJS) $(LIB)
b0f6944373 Makefile -1456 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(SERVER_OBJS) $(LIB) $(LDFLAGS)
b0f6944373 Makefile +1455 # Shared metadata code is linkable without building client or FUSE objects.
b0f6944373 Makefile +1456 META_LIB = libefs-meta.a
b0f6944373 Makefile +1457 META_MEMBER_OBJS = src/server/meta_nodes.o
b0f6944373 Makefile +1458 META_CORE_OBJS = $(filter-out src/client/%,$(COMMON_OBJS))
b0f6944373 Makefile +1459 $(META_LIB): $(META_MEMBER_OBJS) $(META_CORE_OBJS)
b0f6944373 Makefile +1460 	$(AR) rcs $@ $^
b0f6944373 Makefile +1462 FULL_SERVER_OBJS = $(filter-out $(META_MEMBER_OBJS),$(SERVER_OBJS))
b0f6944373 Makefile +1463 efsd: $(FULL_SERVER_OBJS) $(META_LIB) $(LIB)
b0f6944373 Makefile +1464 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(FULL_SERVER_OBJS) $(META_LIB) $(LIB) $(LDFLAGS)
b0f6944373 Makefile -1471 META_SERVER_OBJS = $(filter-out $(META_EXCLUDED),$(SERVER_OBJS)) src/server/storage_none.o
b0f6944373 Makefile -1472 efsd-meta: $(META_SERVER_OBJS) $(LIB)
b0f6944373 Makefile -1473 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(META_SERVER_OBJS) $(LIB) $(LDFLAGS)
b0f6944373 Makefile +1478 META_SERVER_OBJS = $(filter-out $(META_EXCLUDED) $(META_MEMBER_OBJS),$(SERVER_OBJS)) src/server/storage_none.o
b0f6944373 Makefile +1479 efsd-meta: $(META_SERVER_OBJS) $(META_LIB)
b0f6944373 Makefile +1480 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $(META_SERVER_OBJS) $(META_LIB) $(LDFLAGS)
b0f6944373 Makefile -1559 tests/test_store_durability: tests/test_store_durability.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile +1566 tests/test_store_durability: tests/test_store_durability.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile -1562 tests/test_verification_matrix: tests/test_verification_matrix.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile +1569 tests/test_verification_matrix: tests/test_verification_matrix.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/storage_roots.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile -1569 tests/test_store_overwrite: tests/test_store_overwrite.c tests/k598_dispatch.inc src/common/rdma_message.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
b0f6944373 Makefile +1576 tests/test_store_overwrite: tests/test_store_overwrite.c tests/k598_dispatch.inc src/common/rdma_message.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
b0f6944373 Makefile -1573 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/server_health.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 Makefile +1580 tests/test_store_gc: tests/test_store_gc.c src/server/store.c src/server/server_health.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 Makefile -1576 tests/test_reclaim: tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
b0f6944373 Makefile +1583 tests/test_reclaim: tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o src/bench/storage_roots.o $(LIB)
b0f6944373 Makefile -1579 tests/test_ba_delete_accounting: tests/test_ba_delete_accounting.c src/server/store.c src/server/cluster_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile +1586 tests/test_ba_delete_accounting: tests/test_ba_delete_accounting.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/bench/writer.o $(LIB)
b0f6944373 Makefile -1582 tests/test_ba_upload_retire: tests/test_ba_upload_retire.c tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/store_nvme.c src/server/put_upload.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 Makefile +1589 tests/test_ba_upload_retire: tests/test_ba_upload_retire.c tests/test_reclaim.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/store_nvme.c src/server/put_upload.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 Makefile -1735 	rm -f $(LIB) efsd efs-fuse efs-bench efs-kv-bench efs-mgmt blake3-bench
b0f6944373 Makefile +1742 	rm -f $(LIB) $(META_LIB) efsd efsd-meta efs-fuse efs-bench efs-kv-bench efs-mgmt blake3-bench
b0f6944373 Makefile -1806 tests/test_k340_first_write: tests/test_k340_first_write.c src/server/store.c src/server/cluster_nodes.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 Makefile +1813 tests/test_k340_first_write: tests/test_k340_first_write.c src/server/store.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/store_nvme.c src/server/put_fence.c src/server/reclaim.c src/server/segment_store.c src/server/server_internal.h src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o $(LIB)
b0f6944373 src/server/cluster_nodes.c -36 
b0f6944373 src/server/meta_nodes.c +1 /* Peer identities and addresses are shared by both server modes. */
b0f6944373 src/server/meta_nodes.c +2 #include "server_internal.h"
b0f6944373 src/server/meta_nodes.c +3 #include "storage_port.h"
b0f6944373 src/server/meta_nodes.c +4 #include "efs/telemetry.h"
b0f6944373 src/server/meta_nodes.c +5 #include <errno.h>
b0f6944373 src/server/meta_nodes.c +6 #include <unistd.h>
b0f6944373 src/server/meta_nodes.c +7 #include <stdio.h>
b0f6944373 src/server/meta_nodes.c +8 #include <stdlib.h>
b0f6944373 src/server/meta_nodes.c +9 #include <string.h>
b0f6944373 src/server/meta_nodes.c +10 
b0f6944373 tests/live/d173_boundary.py -24                ('cluster_nodes', 'cluster', 'server_health', 'storage_none')]
b0f6944373 tests/live/d173_boundary.py +24                ('cluster_nodes', 'meta_nodes', 'cluster', 'server_health', 'storage_none')]
b0f6944373 tests/test_ba_delete_accounting.c +13 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_k340_first_write.c +28 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_reclaim.c +27 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_store_durability.c +54 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_store_gc.c +30 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_store_overwrite.c +82 #include "../src/server/meta_nodes.c"
b0f6944373 tests/test_verification_matrix.c +37 #include "../src/server/meta_nodes.c"
7f32974031 src/server/cluster_nodes.c -34 
7f32974031 src/server/meta_nodes.c +35 
356197e09b src/server/cluster_nodes.c -38 
356197e09b src/server/meta_nodes.c +58 
c4ffc4d033 src/server/cluster_nodes.c -47 
c4ffc4d033 src/server/meta_nodes.c +85 
a925278d89 src/server/cluster_nodes.c -100 
a925278d89 src/server/meta_nodes.c +121 
602675d859 src/server/cluster_nodes.c -105 
602675d859 src/server/meta_nodes.c +126 
bbe302df39 src/server/cluster_nodes.c -82 #define EFS_NODES_MAGIC "EFSN"
bbe302df39 src/server/cluster_nodes.c -83 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
bbe302df39 src/server/cluster_nodes.c -84 
bbe302df39 src/server/cluster_nodes.c -85 #ifndef EFS_BENCH_BUILD
bbe302df39 src/server/cluster_nodes.c -86 static void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
bbe302df39 src/server/cluster_nodes.c -94 #endif
bbe302df39 src/server/cluster_nodes.c -95 
bbe302df39 src/server/cluster_nodes.c -142 
bbe302df39 src/server/meta_nodes.c +136 
bbe302df39 src/server/storage_port.h +8 #include <stdio.h>
bbe302df39 src/server/storage_port.h +9 
bbe302df39 src/server/storage_port.h +10 #define EFS_NODES_MAGIC "EFSN"
bbe302df39 src/server/storage_port.h +11 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
bbe302df39 src/server/storage_port.h +12 
bbe302df39 src/server/storage_port.h +13 #ifndef EFS_BENCH_BUILD
bbe302df39 src/server/storage_port.h +14 static inline void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
bbe302df39 src/server/storage_port.h +22 #endif
bbe302df39 src/server/storage_port.h +23 
d7a9ac32fe Makefile -1457 META_MEMBER_OBJS = src/server/meta_nodes.o
d7a9ac32fe Makefile +1457 META_MEMBER_OBJS = src/server/meta_nodes.o src/server/cluster_nodes.o
d7a9ac32fe src/server/cluster_nodes.c -1 /* Peer identities and addresses are shared by both server modes. */
d7a9ac32fe src/server/cluster_nodes.c +1 /* Directory helpers for peer tables and full-server fragment paths. */
d7a9ac32fe src/server/cluster_nodes.c -81 
d7a9ac32fe src/server/meta_nodes.c +137 #define EFS_NODES_MAGIC "EFSN"
d7a9ac32fe src/server/meta_nodes.c +138 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
d7a9ac32fe src/server/meta_nodes.c +139 
d7a9ac32fe src/server/meta_nodes.c +140 #ifndef EFS_BENCH_BUILD
d7a9ac32fe src/server/meta_nodes.c +141 static void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
d7a9ac32fe src/server/meta_nodes.c +149 #endif
d7a9ac32fe src/server/meta_nodes.c +150 
d7a9ac32fe src/server/meta_nodes.c +197 
d7a9ac32fe src/server/storage_port.h -8 #include <stdio.h>
d7a9ac32fe src/server/storage_port.h -9 
d7a9ac32fe src/server/storage_port.h -10 #define EFS_NODES_MAGIC "EFSN"
d7a9ac32fe src/server/storage_port.h -11 #define EFS_NODES_VERSION 2 /* K33: struct efs_node carries the store token */
d7a9ac32fe src/server/storage_port.h -12 
d7a9ac32fe src/server/storage_port.h -13 #ifndef EFS_BENCH_BUILD
d7a9ac32fe src/server/storage_port.h -14 static inline void nodes_path_at(struct efsd_server *s, uint32_t root_idx,
d7a9ac32fe src/server/storage_port.h -22 #endif
d7a9ac32fe src/server/storage_port.h -23 
dd04c412e3 Makefile -219               src/server/cluster.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c \
dd04c412e3 Makefile +219               src/server/cluster.c src/server/meta_rejoin.c src/server/cluster_nodes.c src/server/meta_nodes.c src/server/server_health.c \
dd04c412e3 Makefile -1457 META_MEMBER_OBJS = src/server/meta_nodes.o src/server/cluster_nodes.o
dd04c412e3 Makefile +1457 META_MEMBER_OBJS = src/server/meta_rejoin.o src/server/meta_nodes.o src/server/cluster_nodes.o
dd04c412e3 src/server/cluster.c -238 
dd04c412e3 src/server/meta_rejoin.c +1 /* Rejoin uses the persisted peers in either server mode. */
dd04c412e3 src/server/meta_rejoin.c +2 #include "server_internal.h"
dd04c412e3 src/server/meta_rejoin.c +3 #include <stdio.h>
dd04c412e3 src/server/meta_rejoin.c +4 #include <string.h>
dd04c412e3 src/server/meta_rejoin.c +5 
dd04c412e3 tests/live/d173_boundary.py -24                ('cluster_nodes', 'meta_nodes', 'cluster', 'server_health', 'storage_none')]
dd04c412e3 tests/live/d173_boundary.py +24                ('cluster_nodes', 'meta_nodes', 'meta_rejoin', 'cluster', 'server_health', 'storage_none')]
49235589a4 Makefile -1457 META_MEMBER_OBJS = src/server/meta_rejoin.o src/server/meta_nodes.o src/server/cluster_nodes.o
49235589a4 Makefile +1457 META_MEMBER_OBJS = src/server/server_health.o src/server/meta_rejoin.o src/server/meta_nodes.o src/server/cluster_nodes.o
49235589a4 docs/how-it-works/metadata-storage-boundary.md -44 Both targets link the node and peer table routines in `cluster_nodes.c`,
49235589a4 docs/how-it-works/metadata-storage-boundary.md -45 the background rejoin in `cluster.c` and the heartbeat in `server_health.c`.
49235589a4 docs/how-it-works/metadata-storage-boundary.md +44 Both targets link `libefs-meta.a`. It contains the node and peer table
49235589a4 docs/how-it-works/metadata-storage-boundary.md +45 routines in `meta_nodes.c`, directory helpers in `cluster_nodes.c`,
49235589a4 docs/how-it-works/metadata-storage-boundary.md +46 background rejoin in `meta_rejoin.c` and heartbeat in `server_health.c`.
49235589a4 docs/how-it-works/metadata-storage-boundary.md +47 The archive excludes client objects. The caller supplies storage hooks.
c3c51c78bd Makefile -1660 tests/test_d173_identity: tests/test_d173_identity.c src/server/member_store.c src/server/member_store.h $(LIB)
c3c51c78bd Makefile -1661 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/server/member_store.c $(LIB) $(LDFLAGS)
c3c51c78bd Makefile +1660 tests/test_d173_identity: tests/test_d173_identity.c src/server/member_store.c src/server/member_store.h $(META_LIB)
c3c51c78bd Makefile +1661 	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $< src/server/member_store.c $(META_LIB) $(LDFLAGS)
c3c51c78bd Makefile +1662 
c3c51c78bd Makefile +1663 tests/test_d173_wire tests/test_d173_delegation: %: %.c src/server/metadata_only.h $(META_LIB)
c3c51c78bd Makefile +1664 	$(CC) $(CFLAGS) $(INCLUDES) -I. -o $@ $< $(META_LIB) $(LDFLAGS)
c3c51c78bd Makefile +1986 META_UNIT_BINS = tests/test_d173_identity tests/test_d173_wire tests/test_d173_data_gate \
c3c51c78bd Makefile +1987                  tests/test_d173_delegation tests/test_d173_discovery_mode \
c3c51c78bd Makefile +1988                  tests/test_d173_tool_refusal tests/test_d173_hello
c3c51c78bd Makefile +1990 # Run only these offline units. No client, daemon, socket listener or mount.
c3c51c78bd Makefile +1991 # Do not expand the live list, a wrapper or another suite from this target.
c3c51c78bd Makefile +1992 # Stop on the first failure. A missing test must fail the target.
c3c51c78bd Makefile +1993 test-meta-only: $(META_LIB) $(META_UNIT_BINS)
c3c51c78bd Makefile +1994 	@set -e; for unit in $(META_UNIT_BINS); do echo "Running $$unit"; ./$$unit; done
c3c51c78bd Makefile +1995 	python3 -B tests/test_d173_refusal_table.py
c3c51c78bd Makefile +1996 	python3 -B tests/live/d173_salt_retry.py
c3c51c78bd Makefile +1997 	python3 -B tests/live/d173_boundary.py --library $(META_LIB)
c3c51c78bd Makefile +1998 	EFS_TEST_LIBEFS=$(META_LIB) python3 -B tests/live/d173_inspect.py --check-reader
c3c51c78bd Makefile +1999 	@echo 'PASS 11 offline metadata units'
c3c51c78bd Makefile +2000 
c3c51c78bd Makefile +2001 # The cluster matrix also exercises the ordinary client. Keep it separate.
c3c51c78bd Makefile +2002 .PHONY: test-meta-live
c3c51c78bd Makefile -1987 test-meta-only: efsd efsd-meta tests/faults/efsd tests/faults/efsd-meta efs-mgmt efs-bench efs-meta-inspect
c3c51c78bd Makefile +2006 test-meta-live: efsd efsd-meta tests/faults/efsd tests/faults/efsd-meta efs-mgmt efs-bench efs-meta-inspect
c3c51c78bd tests/live/d173_boundary.py -3 One Linux x86 test host, no daemon, port or mount. Keep the executable,
c3c51c78bd tests/live/d173_boundary.py -4 tables and transcript under EFS_STORE_ROOT/d173-boundary-*. Limit 180 s.
c3c51c78bd tests/live/d173_boundary.py +3 One Linux build host, no daemon, port or mount. Keep the executable,
c3c51c78bd tests/live/d173_boundary.py +4 tables and transcript under EFS_STORE_ROOT or TMPDIR. Limit 180 s.
c3c51c78bd tests/live/d173_boundary.py +6 import argparse
c3c51c78bd tests/live/d173_boundary.py -20     work = Path(tempfile.mkdtemp(prefix='d173-boundary-', dir=store_root()))
c3c51c78bd tests/live/d173_boundary.py +21     parser = argparse.ArgumentParser()
c3c51c78bd tests/live/d173_boundary.py +22     parser.add_argument('--library', type=Path, help='unit build of the shared member routines')
c3c51c78bd tests/live/d173_boundary.py +23     args = parser.parse_args()
c3c51c78bd tests/live/d173_boundary.py +24     # These are synthetic node-table files. No daemon or backing store.
c3c51c78bd tests/live/d173_boundary.py +25     parent = store_root() if os.environ.get('EFS_STORE_ROOT') else None
c3c51c78bd tests/live/d173_boundary.py +26     work = Path(tempfile.mkdtemp(prefix='d173-boundary-', dir=parent))
c3c51c78bd tests/live/d173_boundary.py -25     # Link the product translation units with only the test's transport
c3c51c78bd tests/live/d173_boundary.py -26     # and Raft endpoints. Never link any networking or file-store library.
c3c51c78bd tests/live/d173_boundary.py +31     # The sanitizer entries compile the sources directly with their own flags.
c3c51c78bd tests/live/d173_boundary.py +32     # The offline Make target checks the actual archive with fixed peer inputs.
c3c51c78bd tests/live/d173_boundary.py +33     if args.library:
c3c51c78bd tests/live/d173_boundary.py +34         sources = ['src/server/cluster.c', 'src/server/storage_none.c', str(args.library.resolve(strict=True))]
c3c51c78bd tests/live/d173_inspect.py +3 import os
c3c51c78bd tests/live/d173_inspect.py -16 work = Path(tempfile.mkdtemp(prefix='inspect-', dir=store_root()))
c3c51c78bd tests/live/d173_inspect.py +17 # The offline reader test creates synthetic inputs. A live run always requires its store root.
c3c51c78bd tests/live/d173_inspect.py +18 parent = store_root() if not args.check_reader or os.environ.get('EFS_STORE_ROOT') else None
c3c51c78bd tests/live/d173_inspect.py +19 work = Path(tempfile.mkdtemp(prefix='inspect-', dir=parent))
```

</details>

## 12. What changes on a full server

### B. Shared numbers and the stored directory kind from C

Checked the source of the final join against its devel parent `51c6299e6971`. “Free” means no competing definition in that parent, with the [number allocations](../../docs/status/2026-12/alpha-1.0.2-plan-20261224.md) at lines 105–121 taken into account. A number assigned to D173 is available for this work only. This check says nothing about unrelated unmerged branches.

| Kind | Value | File and line on joined source | Free on joined devel |
|---|---|---|---|
| Protocol version | 31 | include/efs/protocol.h:516 | Yes for D173 alone. Parent uses 28 at line 500. The allocation at lines 118–119 reserves 32 for 1.0.4 and requires a higher number for later work. |
| Message, MODE_REFUSED | 251 | include/efs/protocol.h:324 | Yes for D173. Parent line 326 skips 251 explicitly. |
| Reason in new two-byte refusal body | 1 | include/efs/protocol.h:331–332 | Yes, new message-local list. 2 is its length. |
| HELLO rejection for a mode mismatch | 6 | include/efs/protocol.h:964 | Yes. Parent lines 939–952 use 0 through 4. |
| Full and metadata member modes, greeting and member list | 0 and 1 | src/server/member_store.h:45–46 and include/efs/protocol.h:930,954,1037,1040–1041 | Yes, new fields. The value 0 denotes full in this list. |
| Identity, metadata only | 18 | src/server/member_store.c:30–31 | Yes. The parent actually writes version 16 (line 26). Full identity stays 16. |
| Stored directory lane | 70 | include/efs/kv_key.h:49–50 | Yes. The existing file lane remains 5. See the risk below. |
| Catalogue disk format | 8 | src/meta/query_disk.c:34–35,49–51 and src/meta/query_catalog.c:177 | Yes. Parent format 7. Seven is now the number of included kinds. |
| Error, EFS_ERR_METADATA_ONLY | −39 | include/efs/common.h:180 | Yes for D173. Parent ends at EFS_ERR_STORE, −38, line 177. |
| Raft command or subcommand tag | None added | include/efs/meta_cmd.h unchanged. src/server/metadata_only.h:46–70 checks existing tags. | No number taken. Local result 2 means undecodable, not a new log tag. |

The status reply reports the refused tag, subtype and kind and uses a former padding word for formation_complete (include/efs/protocol.h:860,889). These are fields, not new commands. Sharing identifiers safely does not imply that an existing store can be opened without changing what programs see.

### C. Directory timestamps

**Release concern.** The branch uses kind 70 on full servers too. A fresh, consistently written store can avoid the K553 length mismatch. A full server reading an existing kind-5 directory lane can instead report an older directory timestamp. This is a source finding. No upgrade or mounted experiment was run for this table.

| Call | Condition | devel returns | This branch returns |
|---|---|---|---|
| `stat()`, `lstat()`, `fstatat()` or `fstat()` of an affected directory | Fresh attribute read of a spread directory whose newest valid modification or change time exists only in a kind-5 lane of an existing store | 0, including that lane in st_mtim and st_ctim | Can return 0 with an older st_mtim or st_ctim. A missing kind-70 key contributes no stamp. |
| `utimensat()` or `futimens()` setting directory modification time | Access allowed, a transaction created the first stamp on a spread lane, and the operation checks the old lane image. Each server uses its own newly written store. | Can return −1 with errno EINVAL inferred from the 48-byte old image where 96 is required | The kind-70 transaction writes 96 bytes. That rejection is removed, so the same operation can return 0. |
| A following `stat()` after that time-setting call | No intervening update and a fresh attribute read | On failure the requested mtime did not take effect | On success the requested mtime is observable. Earlier generations do not override it. |

* **Where the old stamp is lost.** In src/meta/meta_apply/attr.c, efs_meta_apply_getattr_rev:158–179,191–205,222–245,326–327 starts with the inode times, then folds the used lanes for non-local directories. The parent used efs_kv_key_lane on lines 179 and 245. The branch selects by directory type, without a server-mode test. src/kv/kv_key.c, efs_kv_key_lane and efs_kv_key_dir_lane:152–171 change byte 2 of the key. Missing values become zero. The separate stamp writer in src/meta/meta_apply/rows.c, dir_lane_stamp:200–240 also selects kind 70. The lookup of both kinds in attr.c:403–421 is in a different update path. It does not restore the original getattr read. src/client/efs_fuse/support.c, fill_stat_from_inode:1123–1137 supplies the program's timestamps.
* **Where K553 differs.** src/meta/txn.c, fold_reduce:2341–2354 uses a 96-byte minimum only for the new kind (include/efs/meta_apply.h:28). src/meta/meta_apply/mtime.c, efs_meta_capture_mtime:32–57 and efs_meta_execute_mtime:94–122 use the selected key and check the expected length. src/meta/meta_apply/lanes.c, resize_lane_read:399–415 treats an absent stamp as empty. src/client/efs_fuse/lookup.c:500–521, namespace.c, efs_fuse_utimens_ino:723–804 and efs_rc_to_errno:516–523 show the error path. The mounted errno is inferred, as in [K553](../../docs/status/k/K553.md). The existing mount-free check tests/test_d173_spread_dir.py:127–143 verifies the resulting mtime. It does not exercise a full store written by the prior version.
* No separate syscall return change found for the namespace mutation itself. A create or removal may succeed while a later stat exposes the difference. Local directories have no spread-lane reduction. Regular files still use kind 5 (attr.c:158–179, txn.c:2341–2354).


The second join brought in [a separate Part C brief](../in/astra-meta-102-partc-20261230.md). Its concern about full servers is consistent with the code above. Its proposed release changes and upgrade test remain separate work. The benchmark checks exact planned membership and prints a match verdict, not a separate count of unexpected names. No full-server timestamp format change was made during this review.

**Handoff.** The checked merge `7bda96a88c8dcd7b65858bdf031b5e9f8768fb30` is ready for code review. I would take the shared-function moves and isolated benchmark work forward for integration review, with the linkage changes and new reclaim stub called out in step 11. I would hold the complete branch for an existing-cluster release because Part C can hide directory times from an older full store and the protocol version needs coordination. The mounted POSIX suites over TCP and RDMA, stopped-member mounted cases, full-store upgrade and a 1,000-name listing were not run. Neither 30-minute idle interval reached the end of directory spreading. The same 11 host-dependent checks remained NOTRUN on both final arms. No tool refusal stopped a step. All test members stopped normally after the requested cases, all holds were released, and nothing was pushed or merged into devel.
