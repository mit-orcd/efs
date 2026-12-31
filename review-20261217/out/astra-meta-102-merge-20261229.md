# Phase 0 · release 1.0.2 into astra/meta-102

Parents in order are astra/meta-seam at a67855509a4ada99b5ddc235f4132d886bf6decb and the requested release at 7c714eee8060a759e9699ed679a08a9d766c07ec. The merge base is 156e831bb7bd. Work is in a new local worktree.

## Scope declared before resolving the merge

The explicit Phase 0 rule also requires resolutions outside the later file list. These are the 42 files below, including include/efs/cli_help.h, include/efs/protocol.h, script declarations, generated client guides, test fixtures, budgets and release documents. Restore docs/status/ and docs/release-notes/ exactly from the pinned release, including files Git had combined automatically. Keep full-server identity 16 and metadata-only identity 18, with mode and version checked together. Keep the D173 protocol 31 declarations on this development branch and the released message numbers for K546. Do not add a mixed-build path. Reconcile the PUT durability API declarations with the new release and regenerate the documentation counts affected by the merge. These decisions apply only to the worktree. No change to devel or to the release.

The plain release has no efsd-meta target. The seam still has its intentional unresolved references until Phase 2. Build both targets at each step and preserve link failures. The release-only formation sample can run on its own. The efsd-meta formation sample needs the extraction, so take it immediately after the link succeeds and before any formation repair.

The unmodified fast target includes tests/test_direct_io_required.py, tests/test_k293_rename_cells.py and tests/test_transport_select.py. These can mount or choose ports outside the grant. Use reviewed commands in the Make environment on both versions and keep exclusions explicit. A limited comparison cannot certify the entire fast list.

## Conflicts

Line ranges are inclusive in the initial merge output, including conflict markers.

| File with conflict | Lines in conflict | How resolved |
|---|---|---|
| `Makefile` | 2513–2517 | Both. Link the pump test with the union of test-hook wrappers. |
| `docs/how-it-works/diagnostics.md` | 8–12, 55–59, 121–125, 196–207 | Both. Generate diagnostics and retain both sets of functions. |
| `docs/how-it-works/raft-host-map.md` | 211–215 | Both. Generate diagnostics and retain both sets of functions. |
| `docs/status/k/K395.md` | 25–50 | 1.0.2. Use the complete release row. |
| `docs/status/k/K507.md` | 21–253 | 1.0.2. Use the complete release row. |
| `docs/status/k/K510.md` | 23–29 | 1.0.2. Use the complete release row. |
| `docs/status/k/K531.md` | 24–43 | 1.0.2. Use the complete release row. |
| `include/efs/cli_help.h` | 40–46 | Both. Document rebuild and metadata-only switches. |
| `include/efs/protocol.h` | 324–331, 519–523, 864–871 | Both. Preserve halt diagnostics, message 251 and K546 messages 252–253 on protocol 31. |
| `scripts/evidence/gate101/p1b.sh` | 29–37 | 1.0.2. Keep the unique gate run name. |
| `scripts/evidence/k283/one_hop.py` | 48–52 | Astra. Use protocol 31 for this hand-built declaration. |
| `scripts/evidence/txnbatch/create_batch.py` | 80–84 | Astra. Use protocol 31 for this hand-built declaration. |
| `scripts/evidence/w127/w127_incompatible_entry.sh` | 48–58 | Astra. Use protocol 31 for this hand-built declaration. |
| `scripts/stage2_helpers.py` | 35–39 | Astra. Use protocol 31 for this hand-built declaration. |
| `src/client/README.md` | 79–83 | Both. Refresh the combined test counts. |
| `src/client/efs_fuse/README.md` | 89–93 | Both. Refresh the combined test counts. |
| `src/mgmt/efs_mgmt.c` | 1437–1444 | Both. Report both halt and mode refusal details. |
| `src/server/efsd.c` | 1733–1739, 2147–2186, 2462–2472 | Both. Require the rebuild check under the lock and verify PUT startup on full servers only. |
| `src/server/member_store.c` | 30–37 | Both. Keep the full record at 16 and reserve 18 for metadata-only stores. |
| `src/server/raft_host.c` | 9–14, 5091–5100 | Both. Snapshot import cannot clear a failed store or a mode refusal. |
| `tests/budgets.tsv` | 1394–1435 | Both. Keep release rows and append only separate D173 cases. |
| `tests/live/expiry_lifecycle.py` | 25–35 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/fragment_integrity.py` | 43–53 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/fragment_tail_smoke.py` | 36–46 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/gc_reclamation.py` | 664–674 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/io_stats_smoke.py` | 41–51 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/query_rpc.py` | 102–112 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/raft_read_freshness.py` | 130–134, 221–233 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/live/ticket_put_cluster.py` | 27–31, 41–45 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/measure/expiry_create_cost.py` | 29–33 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_apply_unsupported.py` | 427–435 | Both. Keep retained fixture work and the sanitizer compiler options. |
| `tests/test_declaration_gate_handler.py` | 16–20, 74–78, 86–90 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_decoder_refusal.py` | 35–39, 44–48 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_expiry_policy_live.py` | 58–62 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_gc_status_expiry.py` | 24–30 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_k163_stale_hint.py` | 25–29 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_k168_hint_down.py` | 48–52 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_k398_ten_store.py` | 2–6, 14–30 | Both. Exercise the released full seed with the new declaration. |
| `tests/test_k498_init_once.py` | 15–19, 138–150 | Both. Keep the release startup fixtures and the linked-directory refusal. |
| `tests/test_k498_unformed_inbox.py` | 18–22 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_k54_member_down_fence.py` | 29–33 | Astra. Use protocol 31 for this hand-built declaration. |
| `tests/test_w153_formation.py` | 87–91 | Astra. Use protocol 31 for this hand-built declaration. |

A second comparison against the first metadata parent 65d8e5211578 exposed inherited differences in the client publication, dirty-range and writer paths that Git merged silently. Before completing the merge, restore those unrelated release sources, headers, associated tests and guide text. Apply only the D173 additions to the release Makefile, client declarations and budgets. K546's read-only inode-row request and reply need listing in src/server/metadata_only_allowed.txt. The new release tests tests/k102_cluster.py, tests/test_k395_busy_uploads.py and tests/test_k395_member_allowance.py need current protocol declarations. The release document tree remains pinned.

The release lacks K571 and the evidence pages for 89 retained development scripts. Restore docs/using/alpha-1.0-guide.md from the release to avoid the dangling K571 link. Add docs/how-it-works/development-evidence-index.md with the original page locations and retained scripts, without editing the release status tree.

The 1.0.2 source-including fixture tests/test_kv_manifest_open.c defined open_store(void). The inspector now defines a different static open_store in kv_lsm.c. Its first Linux compile failed at line 112. Name the fixture helper open_fixture_store and retain every assertion and production call.

## Linux comparison

| Check | Plain 7c714eee80 | astra/meta-102 |
|---|---|---|
| efsd | PASS | PASS |
| efsd-meta | NOTRUN, no release target | FAIL, ten unresolved store functions at a5ad710c49 |
| make test unfiltered | NOTRUN, mount and port restrictions | NOTRUN, same |
| Reviewed fast lines | 250 PASS, 0 FAIL, 11 NOTRUN, 725 excluded | 251 PASS, 6 FAIL, 4 NOTRUN, 726 excluded initially. Combined with the named reruns, 258 PASS, 0 FAIL, 3 NOTRUN |
| Two additional split checks | PASS | PASS |
| test_d173_cycle.py | NOTRUN, no metadata mode | FAIL, after orderly stops, member 1 refused restart because group 2 membership was missing. Final assertion used the previous PID's exit record |
| test_d173_cycle.py --wrapper | NOTRUN, no metadata mode | PASS, eight stable names and detected 42 vs 41 rows on the altered copy |
| make docs-check | NOTRUN on plain | PASS on Mac |

Both fast runs use tests/live/d173_fast.py under Make's libfuse environment. See fast/results.tsv and fast/excluded.tsv. Both had skipped cases in test_raft and test_b_geometry. Nine D173 commands are absent on release. The merged full-member check found read-repair absent. The seven follow-ups below were individual reruns.

| Initial red line | Plain | Merged finding and repair |
|---|---|---|
| test_kv_manifest_open | PASS | Compile failure, naming collision. PASS 7dbe0cf19d |
| test_snap_offered_unsynced | PASS | SIGSEGV, inbox fixture lacked the server context |
| test_k507_damaged_apply | PASS | SIGSEGV, apply fixture lacked the server context |
| test_wal_failed_three | PASS | SIGSEGV, simulated replicas lacked server mode |
| test_membership | PASS | Full identity version 16 is valid. Test inconsistent mode and version |
| test_kv_mtab_batch.py | PASS | Stop the replay slice before the new private opener |
| test_k395_member_types.py | PASS | The terminal handler refusal is a reply |

The last six passed on 66764ade75, see mergechecks/build.log. The direct lifecycle failure remains a separate Phase 1 finding.

## Other branches

| Branch | Commits outside the merge | Files | Purpose |
|---|---:|---:|---|
| astra/meta-base 4debade01c | 220 | 96 | D184 leveled KV, manifest and recovery checks, snapshot counts, census and benchmark phases. Retain |
| astra/meta-identity cb36b9edd2 | 0 | 0 | All four identity and fixture commits are ancestors. The full-mode version was reconciled in the merge |

Counts use rev-list HEAD..branch and the branch diff from its common base. astra/meta-wire is already in astra/meta-seam and astra/meta-start is on devel. Both will be redundant after verification. Fable handles deletion. Merge devel later only when it contains 1.0.2.

## Commits, omissions and retained directories

- a5ad710c497cd974d572c603223026856d84de3e, merge
- 7dbe0cf19df7e21e2ca998dc784d2cf7a8321d51, manifest fixture
- 326c0fa4fa1b9bc52cfcf8fc339b8267dff4e504, fast selection
- 388701b3b4a2df82734895b5e76101ad6b1325ae, server fixtures
- 66764ade7573de6d9da323aaa2c785b2dc689beb, identity, replay and reply fixtures

Unfiltered and POSIX suites outstanding. The tech lead schedules release coverage. Read-only shared sources, no push. Private run directories retained on fcstor012 in /data1/09/ are astra102-plain-20261229 and astra102-merge-20261229. On fstor007 in /data1/efs/runs/ they are astra102-fastplain-20261229, astra102-fastmerge-20261229, astra102-units0-20261229 and astra102-mergechecks-20261229.
