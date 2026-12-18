# Exemption lists, devel 89ab72c70 (Dec 18, 2026)

Scope: every list in `tests/`, `scripts/` and the `Makefile` that keeps a test or result out of a gate, lets a result pass, or allows a pattern. Found by grep (NOT_WIRED, NOT_WIRED_MODES, EXEMPT, ALLOWED, SKIP, known-failure, skipIf, allowlist, `(ignored)`), then the sets read with `ast`. "Last touched" is the commit that last changed the entry's line (`git blame`), not necessarily the one that added it. Verdicts: RUN = run on a host (run dir named), TREE = the cited route exists in devel, CHECK = checked in the tree, BYHAND = documented manual run, not run here; STALE = the stated premise is false on devel; RED = the exempted test fails on devel.

## 1. tests/test_make_test_recipe.py NOT_WIRED (46 entries, lines 20-65)

| line | entry | stated reason (short) | last touched | verdict |
|---|---|---|---|---|
| 20 | test_k001_mounted_forced_stop.py | K001 mounted cell, by hand on a mount host | fc249a210 (Dec 18) | BYHAND (K001 VERIFIED) |
| 21 | test_k397_fsync_budget.py | K397 red cell, expected FAIL until K397 | 464097b29 (Dec 18) | RED as stated: `sixfsync` FAIL, fsync held 31.2 s, budget 30 s (efs1, run /data1/efs/runs/exempt-efs1/k397); K397 OPEN |
| 22 | test_k414_boot_bound.py | K414 start-up bound, about 12 min | b2aec3e56 (Dec 18) | BYHAND (K414 OPEN) |
| 23 | test_k414_held_status.py | K414 held status, by hand | b2aec3e56 | BYHAND |
| 24 | test_k414_unformed_status.py | K414 arm (b), by hand | b2aec3e56 | BYHAND |
| 25 | test_k389_held_slice.py | K389 held slice, run by hand | 7994fcf9b (Dec 18) | BYHAND (K389 OPEN) |
| 26 | test_k384c_report_race.py | K384C: reds are D150 EIO, not a verdict | 353fa9f50 (Dec 18) | RED, as the reason says: `FAIL: fsync(2) returned 0 and the peer read fails (Input/output error)` (efs1, /data1/efs/runs/exempt-efs1/k384c). The reason's "OPEN" for K384 is now VERIFY |
| 27 | test_k388_split.py | red on devel (7 of 7) until the write turn | b5fa32c80 (Dec 14) | RED, as the reason says: 7 of 7 FAIL (first-share, append, overwrite, truncate, unaligned, segments, appenders); K388 OPEN |
| 28 | test_k329_stat.py | K329 cases; "candidate group K329 runs them" | 8f58238de (Dec 11) | **RED and STALE.** lag, busy, signal PASS (efs1). silent FAIL at test_k329_stat.py:208, `ValueError: max() iterable argument is empty`: the parse at :201 expects `session ask group=0 rc=N ms=M`, but raft_host.c:6457 prints `kind=… sessions=… bytes=… rc=N ms=M` since a3c2cb1f5 (Dec 11). The group-0 asks in the log max at 406 ms (<1000), so the arm would pass with the parse fixed. The candidate claim is false: candidate_plan.tsv row K329 lists test_k329_resume, not test_k329_stat.py |
| 29 | test_k268_stop_forward.py | candidate group K268 | a45c4bb40 (Dec 11) | TREE (candidate_groups.tsv) |
| 30 | test_k296_rights_holder.py | by hand; gate "full at 1750 of 1750 s" | 7d6e4bbf3 (Dec 10) | TREE (candidate_groups.tsv); "full" is STALE: budgeted gate 1679 of 1750 s |
| 31 | test_k298_trunc_leader_stop.py | candidate group K298; gate full | 8dc0d5d41 (Dec 10) | TREE (candidate_groups.tsv); "full" STALE |
| 32 | test_k255_packer_full.py | by hand; 72-81 s; gate full | 7e39eaf43 (Dec 10) | TREE (candidate_groups.tsv); "full" STALE; 72-81 s would not fit the 71 s of room alone |
| 33 | test_k269_two_mounts.py | qualification gate k269-getattr-reuse | f515989a5 (Dec 8) | TREE (scripts/qualify.py:2822) |
| 34 | test_k257_rolling_flush.py | run by test_put_pool_budget.py | 7d073fdf8 (Dec 8) | TREE (Makefile:398 runs test_put_pool_budget.py, which names this file); "full" STALE |
| 35 | test_k274_two_mounts.py | by hand, 1000 rounds; gate full | 255928706 (Dec 8) | BYHAND; "full" STALE |
| 36 | test_k274_lazy_two_mounts.py | by hand, 200 rounds; gate full | cb739e18d (Dec 9) | BYHAND; "full" STALE |
| 37 | test_k274_lazy_load.py | run by test_writer_fence_merge.py | dd02c3e0a (Dec 9) | TREE (Makefile:453) |
| 38 | test_k274_skip_flush_read.py | run by test_writer_fence_merge.py | e4314ab91 (Dec 8) | TREE (Makefile:453) |
| 39 | test_k272_append_second_fd.py | by hand or candidate K272; gate full | 4cbdad8b4 (Dec 7) | TREE (candidate_groups.tsv, 7 rows); "full" STALE |
| 40 | test_k280_same_size_truncate.py | candidate live group K280 | 94a50d8ac (Dec 9) | TREE (candidate_groups.tsv, 3 rows) |
| 41 | test_k289_first_mount.py | candidate group K289 | e13fece2e (Dec 9) | TREE (candidate_groups.tsv, 2 rows) |
| 42 | test_symlink_unlink_after_rename.py | candidate group K293 | fffc89637 (Dec 10) | TREE (candidate_groups.tsv, 2 rows) |
| 43 | test_k273_write_past_append.py | by hand or candidate K273 | d25015d85 (Dec 8) | TREE (candidate_groups.tsv, 2 rows) |
| 44 | test_k262_same_mount.py | by hand; k14 phase 9 in qualification | 9a967453f (Dec 7) | TREE (qualify.py:2824 k14-torn-read) |
| 45 | test_k122_retained.py | separate gate make k122-retained-check | 9b9ae3d86 (Dec 3) | TREE (Makefile:1795-1806 targets) |
| 46 | test_k122_retained_cleanup.py | separate gate make k122-retained-cleanup-check | 9b9ae3d86 (Dec 3) | TREE (Makefile target) |
| 47 | test_k237_report_inflight.py | by-hand probe; guard is test_k237_again_wait.py | 5e0ea3a87 (Dec 2) | TREE (guard file named) |
| 48 | test_resolve_diag.py | RESOLVE timing diagnostic, by hand on the Mac | fa4d7e751 (Dec 2) | BYHAND (EFS_RESOLVE_DIAG blocks still in raft_host.c) |
| 49 | test_k249_slot_put_mounted.py | by hand, FUSE + EFS_FAULTS build | e4fe48cce (Dec 4) | BYHAND |
| 50 | test_u1_flush_direct_mounted.py | approved gate, unqualified | 17aeed805 (Nov 18) | BYHAND |
| 51 | test_xattr_replay_live.py | manual FUSE regression | a1beae97f (Nov 20) | BYHAND |
| 52 | test_code_graph.py | developer gate make code-graph-check | f1062b969 (Oct 28) | TREE (Makefile code-graph-check) |
| 53 | test_k106_halt_fsync_live.py | "fails 4 of 30 on the fixed tree" | 2fdf2b21a (Nov 12) | BYHAND; the figure is from Nov 12 and not rechecked (K106 VERIFY) |
| 54 | test_k121_dirop.py | cannot produce its order reliably | 79e13ecfd (Nov 13) | BYHAND (K126 OPEN; reason not rechecked) |
| 55 | test_k208_shrink_beside_fsync.py | "fails 10 of 18 under load" | bcfe352a5 (Nov 30) | **STALE evidence**: K208 is FIXED (Dec 17 by-hand timing exists); the 10-of-18 figure is Nov 30 and not run here |
| 56 | test_k128_writer_stall.py | "writer under 0.02 of alone rate, open" | ef8f09fb2 (Nov 13) | **STALE and PASSES**: efs1 run (/data1/efs/runs/exempt-efs1/k128-stall): fraction of alone 0.59 (need >= 0.02), K128 PASS. No red hidden; the entry describes a past state |
| 57 | test_k338_hidden_write.py | "no room left in the gate (4 s)" | 3b6c71d42 (Dec 11) | **STALE premise**: budgeted gate is 71 s under 1750 s, not 4 s. Run on efs1: PASS (3 s pause, returned 131072). Sanitizer entry exists |
| 58 | test_k211_pack_apply_race.py | budget row waits for room in the gate | b825dc7bb (Dec 1) | CHECK: no budget row exists for it; reason is literal |
| 59 | test_k_repeat_shrink.py | K282 mounted; "gate full" | 1b25e8f9b (Dec 9) | BYHAND; "full" STALE; figures are load-dependent |
| 60 | test_k062_shrink_regrow.py | new cell, not wired until a budget row | 862f74c93 (Dec 18) | CHECK: no budget row (literal) |
| 61 | test_k174_renamed_rewrite.py | same reason | 862f74c93 | CHECK: no budget row; K174 is VERIFIED, reason says "new" |
| 62 | test_k273_load.py | same reason | 862f74c93 | CHECK: no budget row |
| 63 | test_k338_strict.py | same reason | 862f74c93 | CHECK: no budget row |
| 64 | test_tsan_tsd_destructor.py | run by the tsan_tsd_destructor entry of sanitizer_check.sh | 317d1aa53 (Dec 11) | TREE (sanitizer_check.sh:278) |
| 65 | test_soak.py | own gate make test-soak | 1263e86ee (Oct 25) | TREE (Makefile:2201) |

Totals: 46 entries. RED on devel: K397 (expected), K384C (as stated), K388 split (as stated), K329 silent (not stated; a parse break). STALE premise: "gate full 1750 of 1750 s" (rows 30-39, 55, 57, 59 and NOT_WIRED_MODES below): the devel budget is 1679 s of 1750 s at 8 jobs (`make test_make_test_recipe.py`), so 71 s of room, not zero. A "no room" claim now needs each test's cost against 71 s, which none of the entries state.

## 2. tests/test_k236_cross_mount.py NOT_WIRED_MODES (6 modes, lines 2139-2151)

| line | mode | stated reason | last touched | verdict |
|---|---|---|---|---|
| 2139 | --silent-holder | K329 red arm, run by hand in cells-k329 | 862f74c93 (Dec 18) | BYHAND |
| 2141 | --fenced-resume-late | waits out 30 s; "gate has no room (1750 of 1750 s)" | f1b12ad74 (Dec 7) | STALE premise (71 s room); cost not stated |
| 2143 | --cancel-regrant | passes with the cancel removed | 9a8b5648f (Dec 5) | BYHAND (mutants claimed; not run) |
| 2146 | --lost-owner-replies | passes with b3e5aac65 undone | 57a733de6 (Dec 5) | BYHAND |
| 2149 | --directory-pressure | 47 of 48 at eight copies on amd | 2eca29a46 (Dec 5) | BYHAND; Dec 5 figures, not rechecked |
| 2151 | --quota-observation | "a 60 s row at two slots does not fit (1750 of 1750 s)" | 7b67892aa (Dec 9) | STALE premise (room 71 s; the row's fit depends on slots, not stated) |

## 3. tests/test_not_running_reply.py EXEMPT (38 names in 6 groups, lines 35-53)

| line | group | stated reason | last touched | verdict |
|---|---|---|---|---|
| 37 | process or connection state (12 names) | "no host" | 2451da63c (Nov 22) | RUN-CHECKED: the test passes on devel (25 hosted, 38 exempt, 12 mutants refused) |
| 41 | chunk and segment store (13 names) | "no host" | 2451da63c | RUN-CHECKED (same run) |
| 43-47 | server to server (PACK_OBJECT_READ, RECOVERY_SCAN, STORAGE_SESSION_FENCE) | the entry answers for itself | dba778d5d (Nov 23) | RUN-CHECKED (same run) |
| 49 | management or status (8 names) | answers its own state | 2451da63c | RUN-CHECKED (same run) |
| 51 | DATA_PROVE | fragment not proven while the host is not running | 7e5394694 (Dec 11) | RUN-CHECKED (same run) |
| 53 | RAFT | transport only | 2451da63c | RUN-CHECKED (same run) |

## 4. Known-failure rows: tests/known_env_failures.tsv (5 rows, lines 2-6)

Read by scripts/test_compare.py: a matching row prints KNOWN; the log still shows the test.

| line | host | test | stated reason | last touched | verdict |
|---|---|---|---|---|---|
| 2 | xefs* | test_k160_hosted_slot | no ThreadSanitizer runtime on the VM | 0724b3949 (Dec 13) | **STALE on xefs2**: plain run PASS (rc 0, /data1/efs/runs/exempt-xefs2/plain-test_k160_hosted_slot.log). libtsan present (links and runs). The row still hides xefs2 |
| 3 | xefs[23] | test_host_outbox | no ASan/UBSan runtime | a60b3142e (Dec 13) | **STALE on xefs2**: plain PASS; asan gate entry PASS (3 of 3 with readindex_pair and rdma_handler_alignment, /data1/efs/runs/exempt-xefs2/san-asan.out) |
| 4 | xefs[23] | test_kv_key_prefix | no ASan/UBSan runtime | a60b3142e | **STALE on xefs2**: plain PASS |
| 5 | xefs[23] | test_readindex_pair | no ASan/UBSan runtime | a60b3142e | **STALE on xefs2**: plain PASS; asan PASS |
| 6 | xefs[23] | test_rdma_handler_alignment | no UBSan runtime | a60b3142e | **STALE on xefs2**: plain PASS; asan PASS |

xefs3 was not run; its rows are unverified.

## 5. Other exemptions and skips

| file:line | entry | stated reason | last touched | verdict |
|---|---|---|---|---|
| tests/test_fault_linked.py:13 | SKIP test_faults_env_ignored.py | asserts plain-build behaviour; the fault build is the wrong library | 5bde32e1f (Dec 18) | CHECK: the harness reports `1 skipped` on the fault build; reason is in the file |
| tests/test_soak_symlink_probe.py:67 | skipIf: host cannot store a 4095-byte symlink target (APFS, XFS) | 4aab4151e (Nov 21) | TREE: the Mac skips this test; reason holds for APFS |
| tests/test_tmpdir_hygiene.py:27-29 | ALLOWED literal paths: test_stop_control.c "/tmp" (asserted fallback), src/client/write.c and src/kv/kv_compact.c "/tmp/efs/fault" (fault trigger file) | cac172b6b (Nov 5) | RUN-CHECKED (test PASS on devel) |
| scripts/check_include_boundary.py:16-30 | ALLOWED: 10 (from, to) include pairs with counts | 049abd6db (Dec 12), d65842498 (Nov 4) | RUN-CHECKED (PASS: 24 includes, 10 pairs; a count above or below fails) |
| tests/test_rdma_trace.py:18 | ALLOWED_CALLS (16) for trace blocks | 291f17aa0 (Oct 31) | RUN-CHECKED (PASS) |
| tests/test_k168_hint_writers.py:27-34 | allowlists of sinks, sources, functions | 098dd7321 (Nov 24) | RUN-CHECKED (PASS, 246 sinks) |
| tests/test_make_test_recipe.py:237-240 | LIBEFS_LITERAL_OK (3) | 5bde32e1f (Dec 18) | TREE (test PASS on devel) |
| tests/test_declaration_gate.c:78-88 | two exempt message types from the declaration gate | 543255776 (Oct 22) | BYHAND (C; not run) |
| tests/test_k211_turn.py:137 | comment only: rows do not exempt | - | not an exemption |
| scripts/test_compare.py | `(ignored)` lines from make -i: KNOWN rows (above) print; new reds fail | 0724b3949 (Dec 13) | mechanism, not a list |

Not exemptions: tests/d39_model.py allowlists (a model's peer and client message sets), test_k236 CREATED / IN_SERIES / SIDE_BY_SIDE (grouping of modes), budgets.tsv rows.

## 6. Runs (run dirs are kept and named)

Host efs1 (tree /tmp/exempt-tree, build `make -j8 EFS_FAULTS=1 all tests/faults/efsd efs-fuse`, then `efs-mgmt tests/faults/fullwait-client`; stores under /data1/efs/runs/exempt-efs1/<name>):
- test_k329_stat.py lag: PASS; busy: PASS; signal: PASS
- test_k329_stat.py silent: rc 1, ValueError at line 208 (parse, see row 28)
- test_k338_hidden_write.py 3: PASS
- test_k128_writer_stall.py: PASS, fraction 0.59
- test_k384c_report_race.py: rc 1, `FAIL: fsync(2) returned 0 and the peer read fails (Input/output error)`
- test_k388_split.py: rc 1, 7 of 7 FAIL
- test_k397_fsync_budget.py sixfsync: rc 1, `FAIL K397: fsync() held 31.2 s`

Host xefs2 (tree /tmp/exempt-tree, build plain `make -j8 all tests`, runs under /data1/efs/runs/exempt-xefs2):
- five known-row tests: PASS (rc 0 each)
- sanitizer_check.sh asan, `readindex_pair host_outbox rdma_handler_alignment`: VERDICT PASS (3 run, 0 failed)
- test_k160_hosted_slot has no sanitizer entry; the plain run passes, and its output says "clean under TSan"

Mac (devel archive, local): test_make_test_recipe PASS; check_include_boundary PASS; test_tmpdir_hygiene PASS; test_not_running_reply PASS; test_rdma_trace PASS; test_k168_hint_writers PASS. Removing the K329 entry from NOT_WIRED in a scratch copy makes test_make_test_recipe fail: `Python tests never run by make test-all ... ['tests/test_k329_stat.py']`.

Not run: test_k414_* (by hand, 12 min), test_k208, test_k106, test_k121, test_k249, test_u1, test_xattr_replay_live, test_k274 mounted cases (1000 rounds), test_k_repeat_shrink (load-dependent), test_resolve_diag (Mac by hand), test_declaration_gate.c.

## 7. Reds found (first failing line, reason)

1. **test_k329_stat.py silent** (devel 89ab72c70, not in any gate): line 208 `assert max(took) < 1000` raises ValueError because `took` is empty. Cause: line 201 expects `session ask group=0 rc=N ms=M`; raft_host.c:6457 prints `kind=… sessions=… bytes=… rc=N ms=M` (a3c2cb1f5, Dec 11). Harness parse break, not a product result. Group-0 asks max at 406 ms. Entry 28 says "candidate group K329 runs them": candidate_plan.tsv does not run this file.
2. **test_k384c_report_race.py** (entry 26, as stated): FAIL, fsync returned 0 and the peer read EIO; the reason calls this D150 EIO, not a defect verdict. The cell still reports FAIL, and the NOT_WIRED entry is what keeps it out of the gate.
3. **test_k388_split.py** (entry 27, as stated): 7 of 7 FAIL.
4. **test_k397_fsync_budget.py** (entry 21, as stated): FAIL, fsync held 31.2 s.

## 8. Recommendations (not done; test code only)

- K329 silent: fix the parse at test_k329_stat.py:201 (the log format changed at a3c2cb1f5), and correct the candidate claim at entry 28 or add the file to candidate_plan.tsv.
- K128 stall (row 56) passes now (0.59): update the entry or wire it.
- K338 (row 57): the "no room" premise is wrong (71 s). Wire it or state its cost.
- Replace "gate full at 1750 of 1750 s" with the real room (71 s on devel) and each test's cost.
- known_env_failures.tsv rows 2-6: drop the xefs2 rows (runtimes now present); keep xefs3 until it is run.
- Not identified: which list hid K398's finding 3. K398.md on devel has no finding list. Please give the text and I will trace it.
