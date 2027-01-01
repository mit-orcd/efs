# Consolidation review, round 2

**Tested source head `5182807b6c67` on `astra/consolidate-105`.** The final head is the report-only commit directly above this revision (`HEAD` at handoff). All builds and runs below used the tested source unless a measurement explicitly identifies a different revision. The branch started round 2 at `e475ab9e3fa9`, with no merges or pushes.

## Item results

Paths in the unit column are under `tests/`. The files column lists production paths and any additional edited tests. R7 used an existing test unchanged.

| Item | Commit | Files | Unit case or measurement | Result |
|---|---|---|---|---|
| R1 K413 | `6a2b2fdae727` | src/client/write.c, tests/test_k35_placement.py, tests/test_k595_send_poll.py, tests/test_put_retry_budget.py | test_k147_placement_cap.py, fresh=2 | PASS. Silent member 1 with a prior full verdict, no fresh reply, no renewed mark. Second admission stored on 4,2,3. |
| R2 K683 | `d9524b085074` | src/client/node_cache.c | k683_commit_wait.py, slow | PASS. Proof at 40,000 ms. Unanswered waits kept both 60,000 and 9,500 ms caller limits. |
| R3 K683 | `f83c4303ef6c` | src/client/node_cache.c | k683_commit_wait.py, refused and queued | PASS. Reply at 1,500 ms succeeded. Two refusals and no reply caused one cut at 2,000 ms. Both queued controls passed. |
| R4 K677 | `59ad3a3a7928` | src/server/store.c | test_k677_fragment_read_error.c | PASS. Two EIOs, two read errors, two lost finds and one log line. One later miss raised only lost finds to three. |
| R5 K355 | `dc6958ce73db` | src/server/store.c | test_k355_delete_root.c, duplicate restart | PASS. Both physical copies removed in one debit, unrelated charge intact after retry. |
| R6 K592 | `793d33af22cc` | src/server/store.c | test_store_gc.c, test_identity and test_root_probe, default and unlimited. Also test_k592_fragment_longer.c | PASS. Correct data and digest, single report, no refusal. 260 over-length reads, 256 reports, no repeat of the first. |
| R7 K670 | `0811bc3a082a` | src/client/efs_bench.c | test_k670_bench_ok.py | PASS by name. Closed port emitted BENCH_FAIL and exit 1. |
| R8 K391 | `3eb5a2c2e4c1` | src/server/store.c | test_k391_restart_upload.c | PASS. Rejected write left both indexes empty. Repeated uploads found home and displaced fragments in one probe. |
| Q1 K435 | `26bf711a5e9f` | src/server/raft_host.c | test_k435_ended_sessions.py | PASS after all three restarts. |
| Q2 K638 | `929ece6ccb63` | src/server/raft_host.c | k638_names.c via k638_names.py | PASS. One parent read on a stable row, transaction reread on split, removal and replacement for each operation. |
| Q3 K391, K505 | `04a00afb3f5e` | round2.md | One million keys, four paths then five | Measured below. Proposal only. |
| Q4 K429 | `143ed9ba5dc6` | src/client/write.c, tests/test_k171_reclaim_count.py, tests/test_put_window_callers.py | K429=1 test_k176_flush_park.py and default | PASS. One retry on success during or after a failed walk. Quota and ticket parks passed. |
| Q5 K481 | `5182807b6c67` | src/client/write.c, src/client/put_window.c and .h, tests/test_k585_replace_below_quorum.py, tests/test_k595_send_poll.py | test_put_retry_budget.py, test_k481_flush_quota.py | PASS. Recovery after a transient refusal, confirmed full with a flush waiting, 800 refusals followed by recovery without a waiter, unrelated windows and close race. |
| 3 Verification | `HEAD` | round2.md, paths.md | Full lists, sanitizer builds, mounts and docs | Results and exceptions below. |

### Repair details

- **R3.** In src/server/efsd.c, `main` closes the listener at 2634–2635 before calling `shutdown_bounded` at 2642. That function starts handler shutdown, wakes readers and calls `shutdown_drain` (700–712, 448). A new dial can therefore be refused while a handler still owes a reply. In src/client/node_cache.c, `conn_await` (1445–1530) requires consecutive refusals separated by the ordinary poll interval and checks for a pending reply. `efs_client_conn_await_commit` (1574) retains the parent deadline.
- **R4.** `read_fragment_verified` increments the K490 proof counter on either failure. `fragment_read_error` (store.c 1147–1161) adds the error count and uses its accessor for the log, throttled per root for ten seconds.
- **R5.** `server_delete_fragment_if_sum` (1185 onward) needs a positive unique inventory entry before taking the shortcut. The startup count includes both files, so the one usage adjustment sums both removed payloads. A missing or duplicate entry requires scanning all roots. In `shard_io_thread` (3370–3433), fallback EEXIST follows the existing-file path on that root.
- **R6 and R8.** `read_file_bytes` (1936–1991) requests one additional page and stops at the expected length. The normal-path probe recorded one read and zero fstats. Only excess bytes can trigger an identity and size check while the first 256 reports fill. K391 publishes state atomically and protects table contents and growth with its lock. `fragment_write_note` (910–918, callers 4268 and 4303) records locations after successful writes.

## Source answers

### Q1 · K435

`sc_collect` (src/server/reclaim.c 1510–1538) removes the certificate, so after collection `storage_fence_read` and `storage_fence_begin` (put_fence.c 96–100, 160–169) return a zero floor and every check used to say BUSY, even for the exact ACTIVE epoch accepted by `server_raft_host_submit` (raft_host.c 19742–19764, `host_storage_fence_members` 19010–19068). The check in `server_raft_host_storage_session_fence` (20460–20476) now accepts an exact ACTIVE replay without a local rejection if a ReadIndex confirms the preceding epoch finished (20124–20141, `finish_fence` in src/meta/session.c 381–419). After three restarts and collection on every member, FINISH at 2 succeeded after one redirect, epoch 3 failed with −14 and the old upload was refused on all three members.

### Q2 · Shared directory

`ino_slot` and `ino_dirty` (src/kv/kv_lsm.c 1381–1401) share 4,096 counters, so a parent edit or slot collision can invalidate a saved row. CREATE exceeded 1% in both cohorts even though `rpc_send_recv_shard_once` (src/client/inode_rpc.c 1615–1727) recovered every call. In src/server/raft_host.c, `host_lookup_once` (22770–22786) and `host_create_ex` (23658–23675) now repeat the read through `efs_meta_apply_lookup_tx` when the revision changed, retaining the single read on a stable local parent.

| Clients | Request | BUSY replies per 100,000 calls | All replies incl. retries | BUSY per 100,000 replies | Program errors |
|---:|---|---:|---:|---:|---:|
| 16 | LOOKUP | 4 | 100,004 | 4.0 | 0 |
| 16 | CREATE | 2,549 | 103,840 | 2,454.7 | 0 |
| 64 | LOOKUP | 154 | 100,154 | 153.8 | 0 |
| 64 | CREATE | 6,873 | 110,754 | 6,205.6 | 0 |

One run before the change at `26bf711a5e9f`, three voters on fcstor012 over TCP, clients on fcstor003. The measurement build of efs-bench started independent clients behind a barrier, each calling `bench_create_empty` on disjoint names in the same new directory (1408 or 3869), then issuing an uncached inode LOOKUP and comparing the inode. Counts at reply decode include all BUSY causes, including after the directory split. They measure what a client saw and cannot isolate revision conflicts. Scripts and totals are in `26bf711a5e9f/q2bat.sh` and `q2bat.summary`.

### Q3 · Storage indexes

A single fcstor003 probe at `26bf711a5e9f` exercised the real note functions on 1,000,000 synthetic regular fragments (member 1, consecutive inodes from 2, chunk and fragment 0, generation 1, export 1). Each key stayed on its original four-path hash home when path five was added. A competing thread called the same note function on an existing entry as the grower acquired its write lock at 786,432 entries. Times cover that part of a PUT alone. See `26bf711a5e9f/resizes.sh` and `resizes.summary`.

| Table | Entries / allocated slots | Allocated bytes / stored fragment | Bytes / indexed key | Exclusive rehash | Competing PUT wait including note |
|---|---:|---:|---:|---:|---:|
| K391 | 1,000,000 / 2,097,152 | 83.89 | 83.89 | 48.590 ms | 48.600 ms |
| K505, four paths | 0 / 0 | 0 | — | — | — |
| K505, five paths | 799,818 / 2,097,152 | 83.89 | 104.88 | 40.452 ms | 40.460 ms |

**K391.** In src/server/store.c, `frag_idx_entry` (477–480) costs 40 bytes per slot, so doubling at 75% occupancy costs about 53–107 bytes per indexed key between grows, plus the old array during rehash. With inventory enabled, `fragment_write_note` and `up_note` (910–918, 702–741) take the read lock for a matching root and the write lock for new or changed entries, blocking other users throughout growth. Proposal only — cap the array, stop inserting new keys at the load limit, preserve duplicate tracking on hits and disable absence proofs on overflow so `up_lookup` (775–805) falls back to the ordinary scan on misses.

**K505.** `compute_dir_usage` (3923–3970) calls `frag_idx_note` (550–574), which skips home paths, uses a read lock for matching hints and takes its own write lock for insertions and changes, including `frag_idx_resize` (517–532) with the same slot cost and growth policy. The fifth path displaced 79.9818% into this table, consistent with only one in five hash homes staying put. Proposal only — cap the array, keep updating existing hints, skip new ones at 75% and let `read_fragment_verified` (3721–3778) use its existing home-first scan.

### Q4 · K429

When all writers are inside `efs_buf_pressure_wait` (src/client/bufpool.c 332–367), none can reach the ordinary post-write kicks (src/client/efs_fuse/write.c 266, 459, 996), and a pressure flush can finish independently (189–249). In src/client/write.c, `dcache_put_now` (7738–7754) now signals successful storage through `reclaim_kick` (13537–13553), while `dcache_reclaim_main` (13259–13312, 13490–13509) arms the wake and rechecks a success count to cover progress during a failed batch. No timer was added and a failed PUT cannot wake itself.

### Q5 · K481

Previously ENOSPC ended the waiting flush while the owner kept the snapshot and could still store it for REPORT, or restore dirty state after failure (`dcache_flush_owned_pass`, `dcache_flush_keep` and `dcache_flush_complete`, src/client/write.c 10387–10456, 9490–9523, 9561–9582). Now `put_win_quota` and `put_win_wait_marked` (src/client/put_window.c 284–348) only publish quota when `dcache_put_now` returns a final QUOTA (write.c 7738–7754), so a later attempt to store dirty bytes is separate. In `put_fragments_parallel_run` (6224–6260, 6350–6366), when a flush owns or awaits the exact snapshot and no spare is available, the same two members must explicitly refuse again after the regular retry before that placement ends early.

Simply delaying the mark produced four 30 s fsync failures, one EIO. Checking only sleeping waiters fixed fsync but left two 30 s closes when close owned the retry. The final full-store run (1 GiB per member, 2,148,270,080 bytes issued, 72 quota refusals) gave ENOSPC on all four fsync calls in 58.6–59.6 ms and all four closes in 0.047–52.530 ms. The one-second assertion is unchanged. K423 stored 1,536 files without refusal. K176 returned ENOSPC on a full store and succeeded after space returned.

## Part 3 · Verification

The comparison is against the joined column of `b-lists.md` (`581d3499c3b3`) and its completed sanitizer follow-up (`5c21e478512e`). The two make lists ran once each, with combined logs on fcstor003. The counts use the same command parser as part B. Each make line marked `(ignored)` was checked separately because `-i` returns zero despite failures. The prior parallel link diagnostic attributed to test_kv_bench_smoke is excluded as in part B.

| List | Part B passed / commands | Round 2 passed / commands | Result |
|---|---:|---:|---|
| `make -i test` | 1,013 / 1,034 | 1,025 / 1,035 | No ignored lines. Same ten NOTRUN entries. |
| `make -i test-long` | 335 / 342 | 336 / 341 | Five ignored lines. Three errors and two NOTRUN exits, all present in part B. |
| `make tsan-check` | 204 / 206 | 205 / 206 | d173_store_gc PASS, no abort. Target exited 2 for the single NOTRUN below. |
| `make asan-check` | 212 / 213 | 213 / 213 | PASS. d173_store_gc passed, no abort. |

### Differences from part B

| List | Part B line or entry | Part B | Round 2 |
|---|---|---|---|
| Both | 1641, 1644, 1896 | Link failures in K355, K505, K391 | All built. |
| Fast | 794 test_env_inventory.py | Error 1 | PASS |
| Fast | 925 test_concurrent_create_observer.py | Error 1 | PASS |
| Fast | 1075 test_k466_release_log.py | Error 1 | PASS |
| Fast | 1097 test_tmpdir_hygiene.py | Error 1 | PASS |
| Fast, recursive | 533 test_k676_fallocate_size.py | Error 1 | PASS |
| Fast, recursive | 469 test_k604_fetch_spread.py | Error 1 | PASS |
| Fast | 1271–1272 test_store_gc, default and unlimited | Both aborted | Both PASS |
| Fast | 1273–1275 test_k355_delete_root, test_k505_read_root, test_k391_restart_upload | All missing, exit 127 | All PASS |
| Fast | test_k279_message_pause.py | Absent | Added at 440, PASS |
| Long | 2241 test_k670_bench_ok.py | Error 1 | Removed from the timed list in round 1. PASS by name at this head. |
| Long | 2528 test_make_test_recipe.py | Error 1 | PASS at 2533. The recipe reports 1,036 fast commands. The log comparison counts 1,035 using the same parser as part B. |
| TSan and ASan | d173_store_gc | Aborted in both follow-ups | PASS in both |
| Worktree | docs-check | No Git index in the joined archive | PASS with Git index |

### Long-list exceptions

| Makefile line | Entry | Result |
|---|---|---|
| 2639 | test_fault_linked.py | Error 1, 45 of 47 passed. test_d173_cycle.py requested 24640–24642 outside the assigned 26400–26469 range. test_d173_start_order.py expected exit 86 and got 1 for .efs-durable-epoch. Both match part B. |
| 2215 | test_k102_join_rebuild_refused.py | Error 1 as in part B. The member refused identity.bin with Permission denied and no rename. The test expects the word errno. |
| 2284 | test_k252_mounted.py | NOTRUN, exit 77, plain efs-fuse lacks EFS_FAULT_U1_HOLD. Same as part B. |
| 2285 | test_k249_close_slot_put.py | NOTRUN, exit 77, same missing hook as part B. |
| 2420 | test_k211_turn_content.py | Error 1 in the past case. f0 had 141,360 bytes of B for 147,456 expected, 0 unknown. Part B had 372,176 for 376,832, 0 unknown. |

### Member waits, transport and mounts

| Check | Result |
|---|---|
| test_k106_commit_cut.py | PASS, four scenarios |
| test_k106_poke_wait.py | PASS, short-lived flag and prior scenario control |
| test_k106_backlog_full.py | PASS, full, open, held, allmarked, late, clear, give, twice, slow, again, again-rdma, twice-rdma |
| test_k106_halt_fsync_live.py | PASS. Three private loopback members on fcstor003. Four writers, node 3 stopped at 5 s for 20 s, then resumed. 10,720 operations, zero errors, longest fsync 7.112 s, no window or REPORT failures. |
| test_k106_inflight_live.py commit | PASS, 6.09 s |
| test_k106_inflight_live.py report | PASS, 6.14 s |
| test_k106_inflight_live.py reportrewrite | PASS, 6.19 s, late copy refused |
| test_k106_accept_starved.py handover | PASS, handed over in 0.1 s and led again |
| test_k109_stalled_member_unmount.py | PASS, 4/4 ordinary and refused, 2/2 parked, 2/2 stopped, 1/1 two silent |

Fresh ordinary members ran on fcstor012, with libfuse 3.18.3 on fcstor003. The TCP seed used port 26441. The RDMA seed used 26451, and the client logged segmented-v1 on mlx5_2. The POSIX totals count the 27 persistence cases once, after prepare and verification on a new mount.

| Transport | Core | Extras | Two clients | Persist prepare / verify | Passed | Skipped | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|
| TCP | 218 | 5 | 72 | 27 / 27 | 322 | 1 | 0 |
| RDMA | 218 | 5 | 72 | 27 / 27 | 322 | 1 | 0 |

Both transports skipped `mmap_write_read` because the mount returned ENODEV for mmap. All six member processes exited 0 and the mounts detached normally.

### Worktree checks

| Command | Result |
|---|---|
| `python3 scripts/gen_settings.py --check` | PASS |
| `python3 tests/test_env_inventory.py` | PASS, including rejection controls |
| `make docs-check` | PASS, both concern maps, diagnostics, failure routes and PUT lifecycle included |

### NOTRUN and skipped controls

| Entry | Reason |
|---|---|
| Fast, test_cluster_stop.py | The cluster stop/remount scripts were absent at /home/erbmi1/git/cluster. |
| Fast, test_rdma_memcheck.py | valgrind/memcheck.h was unavailable. |
| Fast, test_rdma_xprt and test_rdma_segmented normal, interrupt, tcp-violation, deadline, burst, burst-asym, churn | Eight entries had no enabled IB device in the TCP list environment. The RDMA frame subcase of test_declaration_gate also skipped, while its TCP case passed. The separate RDMA POSIX run used mlx5_2. |
| Fast, test_efs_build.py | Reported SKIP because the archive has no Git checkout. This is outside the ten explicit NOTRUN lines. |
| Long, test_k252_mounted.py and test_k249_close_slot_put.py | Both need the EFS_FAULT_U1_HOLD hook absent from the production mount, exit 77. |
| Long, fault-linked exclusions | test_faults_env_ignored.py checks the plain build. k102_cluster.py and k548_cut.py are helpers with no standalone test. |
| TSan, tsan_tsd_destructor | Exit 3. The toolchain produced no report even without the credit_destroy suppression, so this control could not demonstrate the case. |
| POSIX, mmap_write_read | Both mounts returned ENODEV for mmap. |

### Evidence and handoff

The named checks and mounted controls are in `focus.summary` with one log per command. List logs are `fast.log`, `long.log`, `tsan.log` and `asan.log`. POSIX results are in `postcp/` and `posrdma/`. All paths are relative to `$HOME/orcd/scratch/efs/astra-cons-20261231/5182807b6c67/` except where stated. See [paths.md](paths.md) for retained stores, measurements and earlier diagnostic builds. Both tracker releases returned HTTP 200. No Astra screen or active mount remained.

The new head is `refs/heads/astra/consolidate-105` at the **3 (verification)** report commit. Its only parent is `5182807b6c67`. The report commit changes only round2.md and paths.md, so its source, tests and build inputs match the verified revision.
