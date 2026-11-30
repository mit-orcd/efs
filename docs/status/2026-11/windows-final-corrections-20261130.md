# Windows permission, store guard and REPORT corrections

Gate: the requested Windows qualification repairs and final integration checks. **Exact 0da Windows qualification is CLOSED; its Linux aggregate is FAIL (973 PASS, one inventory FAIL, one hardware NOTRUN), with seven sanitizer gates PASS. Exact 3fd wave176 scoped qualification is CLOSED: Linux 42 gates PASS, Windows 31 supported cases PASS and two ACL cases NOTRUN.** Historical mtime15-second and serving-phase stop30-second failures remain OPEN qualification gaps. These source-bound outcomes do not qualify subsequent canonical product changes. No release,24-hour PASS or proof of historical timeout causality is claimed.

## Source and retention

The integration starts at devel `d6f4aee8e387df525a7a33feaa9f868af7b2bcce`. Permission port `f1f866d84a291273cd481b879dcdb3a3343083c6` preserves that baseline's K207 ATOMIC_O_TRUNC decline. Guard candidate `d44db8c72d15dc319ec78604a2112523b72839e1` and reviewed REPORT correction `1fb17f6a8218f49b944267199c3305b09a635784` follow it. Later documentation/test-description changes do not alter those product fixes.

Frozen Windows `4cae68b76fc0f4faeedf8708ab1f9f75de5b0fbc` is the unmerged `agent/windows-five-permissions` branch, not an ancestor of devel; common base was `48893f6a407202bb740d263f8aa942540dd6d18b`. The original branch must remain unique and unchanged. The permission end state was ported without its old generated graphs, lifecycle adapters or raw artifacts. Required permission callbacks and affected tests were included; current K201 and K207 code is retained.

Earlier Windows-tested `ddd52c8590d6b3fa8c81b1182687d905af641c06` is retained independently; its binary does not qualify the later K207/REPORT product changes. Before removing scratch clones, root must preserve qualification refs for DDD, evidence commit `3b2664f82abaf9869b945d039316f052eb17cd56` and frozen integration `cbcc43274c9c23d000092c5d1c0c739302e87c3e`, and retain the original 4ca branch and frozen archive/hash receipts. No canonical checkout or dirty helper/cache was changed here.

## Store-usage guard

The original `mtime-rpc01` controller failed at 186.599366 seconds because two `du` walks did not yield a complete measurement. Its retained error suffix names two vanished node2 data files. The old helper preserved only the last 300 characters of the second stderr and lost the first; the original failure cannot be retrospectively classified as harmless GC. Its FAIL remains, separately from eventual orderly closure.

The live helper exactly matched the canonical 21-line module (SHA256 `562c73721773802da877b25908c23afb36d199bdf4abeb0544fdb90749ce6c2e`). Reclamation legitimately unlinks descendant fragment files while a walk enumerates them, but no unlink event was joined to the original error. The correction retries only a future walk whose full stderr diagnoses vanished descendants. It admits a count only after a fresh complete successful walk of the same existing directory identity.

At most four walks share the original worst-case 20-second budget; each subprocess receives no more than ten seconds or the remaining budget. Unknown/mixed errors, timeouts, a missing/replaced/symlink root, unexpected measured roots, partial output and stderr on success refuse admission. GNU-du NUL-delimited output makes the single root/total unambiguous. Quotas, free-space/memory thresholds, leases and product deadlines are unchanged. Four failed walks still fail closed.

Local source `d44db8c72`: 13 tests PASS, also with Python `-O`; both new race controls fail the old two-walk rule. One control performs real enumeration/unlink/ENOENT and compares the eventual complete count with native du. On Linux its final walk uses the actual GNU `--null` command without adapting output; the Darwin fallback is explicitly not GNU integration proof. GNU/Linux execution on frozen `70c1bfd40975ff34fa486664a11335d51b6a2252` passed all 13 tests normally and under `-O`. Reproduce from the final source:

```sh
python3 tests/test_soak_store_usage.py
python3 -O tests/test_soak_store_usage.py
```

Environment: Darwin arm64, Python 3.15.2; local disposable directories, no EFS binary/cluster, transport or quota. These are guard/error-path tests, not live EFS acceptance. Local receipt and hashes: workspace `outputs/windows-500file-fix-20261130/implementation/store-usage-local-receipt.json`.

## REPORT correction

[REPORT evidence and exact reproducer](../../../results/soak/report-intent-wait-race-20261130.md) describes a proven check/view race: RESOLVE can clear an intent between the initial predicate and sampling an already advanced apply index, causing an unnecessary wait for another apply. The reviewed correction captures a view before its final same-group predicate check and resamples a changed authority group. Deadline, wait-failure, grant and no-initial-block behavior is retained. It does not prove that this race caused any historical Windows deadline failure.

The deterministic real-wrapper harness fails the old rule, passes resolve/view/wait and group-switch schedules, and kills eight mutants. K194 (ten mutants), atomic append, read-proof and apply-wait affected checks passed in the author/reviewer handback, including targeted sanitizer checks described on that page. Final source and mounted integration remain separate obligations.

## Source-bound qualification and merge boundary

The exact 0da product required the fresh Linux whole test-all and targeted sanitizer gate, plus fresh Windows identity, timed 500-file prepare/remount and full 601-case context. Those source-bound obligations and outcomes are recorded below; a later product delta is qualified by its reviewed affected-path plan, not by relabeling old receipts or automatically repeating every gate. Original deadlines, guards, orderly stop checks and independent process/mount/cgroup closure remain mandatory.

Final normal Windows runs load the exact store-usage helper, with no causal mtime overlays or EFS_RPC_PROF. The reviewed timing helper may instrument timed 500 prepare only. A30-second stop refusal stays FAIL even if the client later exits zero. Unsupported ACL and mmap/indexing skips remain explicit capability limits.

One exact final mandatory pass plus deterministic proofs and honest residual status is sufficient; no endless nondeterministic reruns are required. A new unexplained changed-path failure blocks merge. Root alone merges canonical devel and performs bounded owned cleanup after review. Source export is separately approval-bound: no alternate payload/transport or substitution under the old cbcc approval.

An earlier EADDRINUSE admission refusal is retained. TIME_WAIT is only a hypothesis; a future refusal needs contemporaneous listener/TIME_WAIT evidence. Never reset a used identity or weaken admission to obtain a start.

Raw evidence remains outside Git under the workspace outputs and owner receipts. Reproduction depends on committed source/tests, not private captures. Retain text/results/profiles and frozen source identities; prune only inventoried owned build/store/payload bulk after closure, record PRUNED.txt and update the citing page. At that qualification checkpoint, remote cbcc scratch contained admission receipts only: no source upload/build occurred. Subsequent pruning is recorded below.

Final isolated indexed-candidate checks: recipe/settings/guides PASS; regenerated architecture 6/6 PASS; canonical graph build 28,715 nodes/117,255 edges and eight known-bug checks, followed by graph regression 15/15 PASS (108.273s). This was the isolated integration checkout, not a canonical checkout rebuild. Known protocol parser warning, symbol-less inputs and 4,255 unresolved call edges remain navigation coverage gaps. These are the frozen 70c1 local checks; the follow-up graph is recorded separately below.


## Frozen 70c1 normal qualification and scoped follow-up

On fcstor008 (RHEL 9, GCC 11.5, 24 CPUs, private FUSE 3.16.2, TCP loopback, nonroot erbmi1), exact normal source `70c1bfd40975ff34fa486664a11335d51b6a2252` built successfully and passed open-interface, GNU guard checks and targeted permission ASan/UBSan checks. The eight-job `make test-all` aggregate completed 971 commands in 1061 seconds: **FAIL, three failures and one hardware NOTRUN**. RDMA live hardware was NOTRUN. Four soft budget observations remain unchanged: txn_retire 10.2/10 seconds; D39 shards 56.6/45, 31.8/25 and 10.9/10 seconds. No budget was increased.

Original failures: the Current status table had 11 entries against its limit of 10; the K165 generated C stub triggered GCC misleading-indentation under `-Werror` (also the targeted sanitizer compile); and K171 expected an owed APPEND abandon after a no-quorum write, although the mandatory nonroot permission GETATTR could consume the original 30-second deadline before APPEND delivery. The last failure does not establish a REPORT defect. All original receipts remain immutable in workspace `outputs/windows-500file-fix-20261130/implementation/linux-70c1-terminal/`; all 70 manifest hashes were checked. Independent process/mount/cgroup inspection at 2026-11-30T17:03:23Z found no owned live resources. At that qualification checkpoint, retained scratch had not yet been pruned; subsequent pruning is recorded below.

The separate follow-up restores the ten-entry Current table while preserving W173 evidence routes, formats the K165 stub without changing assertions, and makes K171's fault-build-only reservation delivery precondition deterministic. See [K171 fixture evidence and reproduction](../../../results/soak/k171-delivery-fixture-20261130.md). Quorum is stopped only after the exact APPEND request reaches the selected barrier and both owned members acknowledge stopped state; the original writer and downstream bounds remain. Failure cancellation remains FAIL.

Required scoped gates: final normal build and strict normal preprocessing/object equivalence to 70c1 using identical compiler/flags/build metadata; actual GCC native and ASan/UBSan K165; nonroot live fault-build K171 with orderly resource closure; cleanup/barrier models; status bound, recipe/settings/docs and indexed graph. Windows 70c1 full context was reported as 595 PASS, zero FAIL, four SKIP and two ACL NOTRUN with original closure PASS; its exact owner receipt/independent closure binding remains authoritative. It may qualify only an explicitly proven equivalent normal product, never a new-head execution claim. Historical mtime and stop failures remain OPEN.


## Qualified follow-up and new devel union

Exact follow-up `a0f8dbd9c5dffd4fdb098b42333541a747031f02` passed the scoped Linux gates on fcstor008 (same nonroot user, compiler, FUSE and TCP environment above): normal build/open-interface; status-bound six tests; GCC K165 native and ASan/UBSan; K171 barrier/cleanup native, ASan/UBSan and TSan models; fault daemon build; and the corrected live K171 case. Its write returned EIO after 30.3 seconds including delivery handshake, the selected sequence's abandon was answered after 6.1 seconds, both 15-call probes had zero errors and maximum 6.1 seconds, and another mount read exactly 131072 bytes with no NUL run. The original 35-second write and 20-second probe limits were retained. K171's 60-second recipe observation is a soft budget; its original runner hard command envelope is 900 seconds, allowing failure cleanup without converting a failed case to PASS.

The only modified normal-product translation unit, raft_host.c, had identical full preprocessing and compiler-object bytes to 70c1 with identical production flags and build metadata. Preprocessed SHA256 `eed9bc59149072868c7a00597a25955f716ab1c4dd950142a191ed8e3dfa6301`; object SHA256 `6d6cc726ea994bd78e64daa3662f450d93943b13032f72ac5c68bbe0fd0dd280`. The fault selector was absent. This scopes reuse to that normal-product equivalence; it is not a new-head 971-command or Windows execution claim. All 72 manifest-listed receipts were verified in workspace `outputs/windows-500file-fix-20261130/implementation/linux-a0f8-terminal/`. Independent owned process/mount/cgroup checks at 2026-11-30T17:19:35Z were empty. At that qualification checkpoint, retained scratch had not been pruned; subsequent pruning is recorded below. Reproduce the corrected tests with the committed commands in the K171 and REPORT evidence pages above.

## Joint source 0da and wave 176 follow-up

Source `0da6848f1d0fb502c4378e2c1dc4b3bb69734395` (tree `d4f08df9c7a43dc56ebd297172fde93a9437276b`) merged devel `e0d74a62a63ba113efc6f83617aabc2c477c4ecd` with a0f8, retaining K205/K211 pin format3, K207 and all permission/guard/REPORT/fixture corrections. All seven independently added EOF budget rows were retained; no timing budget was enlarged.

**Windows 0da: scoped supported qualification PASS and CLOSED, with unsupported cases retained.** Linux under WSL2/AlmaLinux, TCP, three members on one host, four normal FUSE clients and the accepted background-session context; UID1000 and exact normal source/binary/helper identities were retained. The 27 supported identity checks passed; two ACL checks were NOTRUN errno95, so the strict29-case aggregate remains FAIL solely for unsupported ACL. Timed 500-file prepare8.884367 s and clean-remount verification4.926941 s passed the unchanged 60-second bounds; all 500 operations completed without trace overflow or survivors. Independent closure found13 units exited0 and no owned process/mount/cgroup. Full uninstrumented first cycle across 601 receipts:594 PASS, 0 FAIL, 5 SKIP, 2 ACL NOTRUN, 635 successful cleaned background transactions; COMPLETE_WITH_UNSUPPORTED and original closed=true. mmap cases skipped ENODEV19 and virtual indexing cases skipped their unchanged indexing bounds. Independent 16-unit closure found inactive/MainPID0/exit 0 and no owned resources. This is neither24-hour nor universal POSIX PASS, and proves no cause of the historical timeout. Raw source-bound receipts are in workspace `outputs/windows-500file-fix-20261130/measurement/final-0da6848/`; reviewer closure/bundles in `review/joint-windows-review-and-resume.md` (focused bundle `c1c7fd6b4a3c59a2b5239a5d32f80741173060576021a371f89e1a2889df545a`, full bundle `5629dec9a1583d4cf1fc3a3ebc9c914461911dc18e28965c35952b6019253c5e`). No repeat of that full Windows gate is owed for unchanged 0da.

**Linux 0da: aggregate FAIL and CLOSED; original inventory failure retained.** The fresh normal build/open-interface/GNU-guard gates passed. The eight-worker test-all completed 975 commands in 1064 seconds:973 PASS, one FAIL (`test_env_inventory.py`, missing fault-only APPEND delivery inventory row) and one RDMA host-hardware-limit NOTRUN. Four soft overruns remain: txn_retire10.2/10 seconds; D39 shards56.8/45,32.1/25 and10.6/10 seconds. No bounds changed. All seven targeted ASan/UBSan gates passed, with eight instrumented binaries. All 92 manifest hashes were verified and independent closure at 2026-11-30T18:33:14Z found zero owned processes/mounts/cgroups. The original failure and logs remain in workspace `outputs/windows-500file-fix-20261130/implementation/linux-0da-terminal/`; concise assessment `implementation/linux-0da-terminal-assessment.json`. Reproduction uses the [exact retained driver](../../../results/soak/windows-final-20261130/repro/linux/driver-0da.sh), pinned FUSE3.16.2/Valgrind headers, fresh owned TMPDIR, recorded build metadata and binary hashes:
```sh
make -j8 all
make tests/test_open_interface && ./tests/test_open_interface
EFS_BUILD_JOBS=8 EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh
```

The frozen 3fd candidate joins canonical `0ab43251a4bbc20321c5cc8b22e9c49a68b3c071` (wave 176) with exact 0da. Read-only source preview found no product/build/test conflicts: only four generated graph artifacts need rebuilding. Relative to 0da the product delta is exactly `src/client/efs_fuse/write.c` and `src/client/write.c`, both identical to 0ab. This preserves the new bounded retry of an unknown pressure drain, failed upload/REPORT re-asking, and K208 baseline epoch capture before replay PUT. The permission preflight, source headers/pin 3, all server/REPORT code, K171 delivered-identity fixture/cleanup, guard, Makefile and975-row budget catalogue are unchanged. No normal-product equivalence with0da is claimed for the two changed client files.

**Wave176 join gate scope (executed on3fd below); no blanket975/601 repeat.** Fresh exact normal/fault builds; fourteen changed native client harnesses plus recipe and preflight/deadline checks; focused actual ASan/TSan instrumentation of pressure admission, reclaim accounting, failed-REPORT scheduling, REPORT pressure and stale replay, plus ASan client-memory. Required nonroot mounted composition: committed `lost_take.py`/`lost_report.py` using established fault clients (no source patch), shared-chunk pressure, one full-store boundary run, K211 prepare/commit holds, K207 truncation/write ordering and corrected live K171 halted-leader abandon. Preserve original bounds and exact reader bytes. The more invasive `unknown_drain.py` diagnostic copy is optional only after a demonstrated coverage gap/new review, not a speculative campaign. Unchanged K165/server/FIFO/guard model receipts may carry only by actual source/include/test hash proofs; those are not final-head runtime receipts.

Windows on the final joined normal build required a new focused original500-file and80-write mtime/remount check in the same accepted background context, plus the supported identity/permission subset and cold/remount exact content. It does not need another full 601 case run solely for this delta. Original 15/60-second deadlines, helper/guard identity, orderly stops and independent closure stand. Canonical wave 176 ledger 970-command/ASan 107/TSan 95 outcomes are reported source-bound ledger evidence, not independently verified final-join receipts. The branch pressure/failed-publication archives were independently hash-checked in the read-only audit; they do not qualify the permission join.

A follow-up after frozen `e370c2db92ba8dd44cced2191b02d1746f59b6da` corrects that inventory omission without changing hook logic. The exact inventory test fails on e370 and passes after the accurate fault-build-only row, including its negative controls. The required generated `EFS_SETTINGS_FAULT_HOOKS` count changes122 to123; `src/common/settings.c` is unchanged and its sole product consumer uses the count only in the informational settings-listing header. This is a settings metadata/header delta, not literally documentation-only or an unchanged-header claim. Fresh final normal builds must run `test_settings_listing.py`; filesystem, permissions, deadlines and fault matching are unchanged. Source/include carry-forward proofs must exclude/rebind this one generated constant. No975/601 repeat is required for the count alone. The settings document and header are indexed graph inputs, so their graph manifest is regenerated; the original0da aggregate FAIL remains separate from targeted corrected-tree PASS.

Metadata preparation is confined to this isolated merged checkout: sequential status writers, architecture/docs/recipe/settings checks, then a rebuilt indexed graph and its15 regression checks. Do not query a graph while it is being rebuilt. Root alone freezes/commits the reviewed merge and authorizes exact source export and remote qualification. Keep original 70c1 three failures/four soft-budget observations, historical Windows failures, canonical known failures and hardware NOTRUN source-labeled; a changed-path failure blocks acceptance. Record closure before pruning only inventoried owned bulk. Raw evidence remains outside Git, and reproduction must not depend on private captures.


## Terminal 3fd scoped qualification and reproducible source

Frozen tested source **3fdce1ddb9d44f0496484e509d740a6465beddcd**, tree
`846582446d311ead86d51066127ab95833c5f4a7`, follows e370 with the accurate
fault-hook inventory row, generated count122→123 and associated metadata.
Normal runtime semantics of the hook are unchanged. The exact archive SHA256
is `e3a999b451c634c40c010634bbf86867a438c8bbcce4210a1ab34dee37e43b3d`;
raw Git tar SHA256 `c4361633a1b846ddbf81ca6c9c272e68307c4602e48a77da3355ea3d17cf1d3c`.

**Linux 3fd: all 42 scoped gates PASS and CLOSED.** Same fcstor008/nonroot
GCC11.5/FUSE3.16.2/TCP environment, fresh normal/fault builds and pin3 stores.
The approved native, actual sanitizer and mounted composition selectors above
passed, including actual settings listing and corrected live K171. All 325
receipt hashes and 14 actual instrumented compiler proofs were verified;
no sanitizer diagnostic or unexpected skip was observed. Independent closure
at 2026-11-30T18:46:02Z found no owned processes, mounts or named cgroups.
Assessment and receipts remain outside Git at workspace
`outputs/windows-500file-fix-20261130/implementation/linux-3fd-terminal-assessment.json`
and `implementation/linux-3fd-terminal/`. This is42 focused gates, not a new
975-command aggregate; original0da FAIL remains FAIL.

**Windows 3fd: all 31 supported selected cases PASS, zero FAIL, two ACL NOTRUN;
CLOSED.** Fresh normal stock-GCC build on AlmaLinux WSL2, UID/GID1000, TCP,
three same-host members, four normal FUSE clients and the accepted background
context. Original29 identity rows yielded27 PASS and two ACL NOTRUN errno95;
strict aggregate remains FAIL solely because those unsupported rows are not
PASS. Timed 500 prepare7.9299 seconds and clean-remount verify4.727 seconds
passed original60-second limits. Two concurrently released original80-write
mtime cases each completed about2.57 seconds under original15-second limits,
both UID1000; shared release, overlapping suite intervals and reap were
verified. Exact case-body overlap is not claimed. Admission explicitly
required≥20 successes per group and observed20/20. Original controller
closed=true/issues=[]; independent inspection found all 15 exact owned units
exit0 and zero owned resources. No deadline, permission or guard was relaxed.

The actual scope is **33 selected cases** (29 identity, two persistence phases,
two mtime cases), as bound by COMPOSITION33/selected_case_count33 and individual
receipts. The inherited controller `self.m.scope` text describes29+500 with
other cases NOTRUN; it is an inherited descriptive string, not a full account
of the mtime adapter. Its exact source remains unchanged. This is neither
full601,24-hour nor universal POSIX qualification. Exact0da Windows594 PASS,
five SKIP and two ACL NOTRUN remains a separate full-cycle receipt.

[Committed reproduction source and invocation instructions](../../../results/soak/windows-final-20261130/repro/README.md)
retain exact executed Windows lifecycle/admission/reap adapters, timing helper,
overlay generator/decoder/analyzer and Linux drivers/compiler-proof wrapper,
with source SHA manifests and historical4ca blob bindings. They replace a
private-workspace-only reproduction dependency. The scripts intentionally
retain lab paths; fresh independently reviewed source/path/hash/identity
binding is required before execution. No raw captures, stores, generated SSH
payloads, binary dependencies or generated workload data are committed.
Windows source-package manifest SHA256 is
`903bf0e879678a08b409540529172db7f454304723ab06a65d2b0ff1d8d12a21`;
original owner source and raw receipts remain under
`/Users/mike/Documents/Codex/2026-11-29/efs-windows-24h-20261129/outputs/w176-composition/`.

Canonical wave177 server-finisher changes are a separate source composition
review. This evidence-only follow-up does not alter or qualify that product
delta; subsequent reuse must prove unchanged affected source identities and
complete its independently reviewed narrow gates. Retained historical70c1,
0da, mtime/stop failures and RDMA/ACL limits are not erased by scoped PASS.


## Wave177 final source composition

The final isolated merge has exact parents
`19229fbd37f2b475c6e840f5b71cf64e6a3aa9a2` (canonical wave177) and
`46e2d6fd287a98906f0fde14c8a1304c23d21495` (3fd-based evidence finalization).
Product/build/test source merged cleanly; only four generated graph conflicts
required regeneration. All source/build/test/script files in the actual union
match the reviewed disposable preview byte for byte. Independent actual-union review confirmed all nine wave177 functions and
four qualified REPORT/K171 functions, plus unchanged qualified client/header/
guard/fixture paths. This is a source-preservation proof, not a runtime run.

The preview preserves all nine wave177 finisher/recovery functions exactly
and the qualified3fd REPORT predicate/wrapper, permission preflight, K171
fault selector/fixture and guard paths. On local Darwin arm64, exact preview
`python3 tests/test_fin_abort_handoff.py`, `python3 tests/test_unlink_verdict.py`
and `python3 tests/test_k165_report_wait.py` passed (the latter real wrapper
and eight mutants). `test_txn_decision_sweep.py` was NOTRUN locally because
its `libefs.a` prerequisite uses existing Linux-only fopencookie interfaces;
that prerequisite build failure is retained, not counted as a test PASS.
No remote or broad runtime campaign was requested for this clean composition.

[Wave177 source-scoped qualification](k209-recovery-past-refusal-20261130.md)
records its own native/sanitizer/mounted outcomes and explicit limits. Those
upstream receipts and3fd's closed scoped gates remain separately source bound;
none is relabeled as a new-union runtime execution. The actual final union
requires regenerated metadata/graph and its mandatory regression checks.
Preview assessment and exact source hashes remain outside Git at workspace
`outputs/windows-500file-fix-20261130/implementation/wave177-merge-safety.md`
and `implementation/wave177-preview-assessment.json`.

**K217 remains OPEN and blocks alpha:** failed-fsync client cache can expose
given-up bytes. This composition does not repair or close that baseline
finding. K171's existing OPEN record is also retained. Historical Windows
mtime/stop and original70c1/0da aggregate failures,
ACL/RDMA limits and unmeasured latency causes remain explicit. No24-hour,
universal release or historical-timeout-fixed verdict follows. At that composition checkpoint, bulk pruning
and its receipt update were pending; subsequent completed cleanup is recorded below.


Final actual-union metadata checks PASS: architecture6/6, documentation links
zero dangling/zero orphan, status6/6, settings generation check and Makefile
recipe/budget checks. Canonical graph regeneration produced28913 nodes and
118087 edges with eight known-bug navigation checks PASS; exact
`python3 tests/test_code_graph.py` passed15/15 in107.069 seconds. Protocol
partial parsing,101 symbol-less inputs and4319 unresolved call edges remain
navigation coverage gaps. The archived reproduction copies are outside active
graph code roots; their source bytes are unchanged. The graph input manifest
binds the real merged source, not either temporary conflict placeholder.
Concise actual-union receipt is workspace
`outputs/windows-500file-fix-20261130/report-latency-audit/final-w177-actual-union-checks.json`.


### Merge and bounded cleanup

Root merged the reviewed source as `f1d2ead3fa7d7cc7c5ad5716597a7536bb76caaf` on Nov30. Its wave177 source composition and the original42 canonical dirty/untracked entries were independently verified; cleanup did not modify canonical source or dirt. Qualification tags retain exact DDD,3b,cbcc and original914 objects; the original unmerged `agent/windows-five-permissions` branch remains at4ca. The final merge retains70/a0/0da/3fd and evidence commit46e2 ancestry.

After merge, source-retention/owner/closure guards and explicit failed-fixture release,13 enumerated task clones/previews were removed (about19GiB). The active final-w177 integration clone was retained for this evidence follow-up. Its unversioned report-analysis copy was first proved identical to DDD outside generated graph artifacts; no unique authored source was discarded.

On fcstor008, only these five reconstructible scratch roots were removed: `/tmp/efs-winperm-final-{cbcc43274c9c,70c1bfd40975,a0f8dbd9c5df,0da6848f1d0f}-fcstor008-a1` and `/tmp/efs-winperm-w176-3fdce1ddb9d4-fcstor008-a1` (about10.6GiB). The braces describe the four exact allowlisted paths, not a wildcard cleanup command. Each OWNER_SOURCE/UID/no-symlink check passed; fresh owned process/mount/named-cgroup checks were empty. Persistent evidence directories under `/home/erbmi1/efs-artifacts/windows-permission-final-20261130/` were retained and received per-root PRUNED.txt/cleanup receipts. A postcheck at2026-11-30T19:12:57Z verified all five scratch paths absent and all original70/a0/0da/3fd evidence manifests unchanged (70/72/92/325 files). Dependency originals, shared SSH state, foreign jobs/paths, local outputs/source archives/text/profiles and Windows-owner assets were not removed by this cleanup.

Exact allowlists, before/after inventories and execution results remain in workspace `outputs/windows-500file-fix-20261130/implementation/cleanup-ready-plan-20261130.md`, `cleanup-local-results.json`, `cleanup-fcstor008-execution.json` and `cleanup-postcheck.json`. No raw logs or runtime stores were added to Git. Cleanup closes no historical failure or release gate; source-specific FAIL/NOTRUN and K217 OPEN remain as above.

### Retained reproduction file catalogue

These are source/provenance files, not run artifacts. The reproduction README
above describes their roles, immutable identities and invocation limits.

- [`README.md`](../../../results/soak/windows-final-20261130/repro/README.md)
- [`SHA256SUMS`](../../../results/soak/windows-final-20261130/repro/SHA256SUMS)
- [`historical-4ca/extended_coverage.py`](../../../results/soak/windows-final-20261130/repro/historical-4ca/extended_coverage.py)
- [`historical-4ca/posix_persist.py`](../../../results/soak/windows-final-20261130/repro/historical-4ca/posix_persist.py)
- [`historical-4ca/posix_suite.py`](../../../results/soak/windows-final-20261130/repro/historical-4ca/posix_suite.py)
- [`linux/cc-proof-3fd.py`](../../../results/soak/windows-final-20261130/repro/linux/cc-proof-3fd.py)
- [`linux/driver-0da.sh`](../../../results/soak/windows-final-20261130/repro/linux/driver-0da.sh)
- [`linux/driver-3fd.sh`](../../../results/soak/windows-final-20261130/repro/linux/driver-3fd.sh)
- [`retained-source-manifest.json`](../../../results/soak/windows-final-20261130/repro/retained-source-manifest.json)
- [`timing500/analyze_measurement.py`](../../../results/soak/windows-final-20261130/repro/timing500/analyze_measurement.py)
- [`timing500/compare_final.py`](../../../results/soak/windows-final-20261130/repro/timing500/compare_final.py)
- [`timing500/decode_timing.py`](../../../results/soak/windows-final-20261130/repro/timing500/decode_timing.py)
- [`timing500/native_check.py`](../../../results/soak/windows-final-20261130/repro/timing500/native_check.py)
- [`timing500/prepare_overlay.py`](../../../results/soak/windows-final-20261130/repro/timing500/prepare_overlay.py)
- [`timing500/timing500.py`](../../../results/soak/windows-final-20261130/repro/timing500/timing500.py)
- [`windows33/INVOCATION.txt`](../../../results/soak/windows-final-20261130/repro/windows33/INVOCATION.txt)
- [`windows33/build/build.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/build.py)
- [`windows33/build/collect.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/collect.py)
- [`windows33/build/launch.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/launch.py)
- [`windows33/build/prepare-stage.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/prepare-stage.py)
- [`windows33/build/prepare.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/prepare.py)
- [`windows33/build/stage.py`](../../../results/soak/windows-final-20261130/repro/windows33/build/stage.py)
- [`windows33/checks/bind-plan.py`](../../../results/soak/windows-final-20261130/repro/windows33/checks/bind-plan.py)
- [`windows33/checks/check-dispatch.py`](../../../results/soak/windows-final-20261130/repro/windows33/checks/check-dispatch.py)
- [`windows33/gate/admission_counts.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/admission_counts.py)
- [`windows33/gate/cases.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/cases.py)
- [`windows33/gate/check-local.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/check-local.py)
- [`windows33/gate/collect.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/collect.py)
- [`windows33/gate/control.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/control.py)
- [`windows33/gate/mtime.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/mtime.py)
- [`windows33/gate/overlay/posix_persist.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/overlay/posix_persist.py)
- [`windows33/gate/overlay/posix_suite.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/overlay/posix_suite.py)
- [`windows33/gate/overlay/timing500.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/overlay/timing500.py)
- [`windows33/gate/port_admission.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/port_admission.py)
- [`windows33/gate/stage.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/stage.py)
- [`windows33/gate/start.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/start.py)
- [`windows33/gate/terminal.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/terminal.py)
- [`windows33/gate/windows_controller.py`](../../../results/soak/windows-final-20261130/repro/windows33/gate/windows_controller.py)
- [`windows33/historical/expanded_controller.py`](../../../results/soak/windows-final-20261130/repro/windows33/historical/expanded_controller.py)
- [`windows33/historical-to-executed-controller.diff`](../../../results/soak/windows-final-20261130/repro/windows33/historical-to-executed-controller.diff)
- [`windows33/package-inventory.json`](../../../results/soak/windows-final-20261130/repro/windows33/package-inventory.json)
- [`windows33/source-manifest.json`](../../../results/soak/windows-final-20261130/repro/windows33/source-manifest.json)
