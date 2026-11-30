# Windows permission, store guard and REPORT corrections

Gate: the requested Windows qualification repairs and final integration checks. **Source corrections and scoped fixture repair qualified; the new devel integration requires fresh joint normal Linux and Windows gates.** Historical mtime 15-second and serving-phase stop 30-second failures remain OPEN qualification gaps. No release or 24-hour PASS, or proof that the historical Windows timeout is fixed, is claimed.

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

## Final gate and merge boundary

Mandatory: normal Linux build, open-interface and test-all; recipe/settings/guides, regenerated architecture and indexed graph; Linux guard complete-count/GNU-format checks; deterministic REPORT and affected K165/K194/atomic-append/read-proof checks; targeted ASan/UBSan wrapper/callback coverage, with TSan when shared state requires it. Broad full sanitizer/leak/RDMA campaigns are conditional on policy, change, failure or reviewer direction; otherwise report explicit NOTRUN.

Windows must build the exact final normal product and load its exact store-usage helper, rather than overlay the historical helper. Use separate fresh identities/stores for all 29 permission cases plus original timed 500-file prepare/remount verify, and for the full 601-case context. Keep original 15/60-second budgets and guards. Remove causal mtime overlays/collectors and EFS_RPC_PROF from final 601 acceptance; only the reviewed 500 timing hook belongs in its timed prepare. Require original orderly stops and independent system/user process, mount and cgroup closure between runs. A 30-second stop refusal stays FAIL even if the client later exits zero.

One exact final mandatory pass plus deterministic proofs and honest residual status is sufficient; no endless nondeterministic reruns are required. A new unexplained changed-path failure blocks merge. Root alone merges canonical devel and performs bounded owned cleanup after review. Source export is separately approval-bound: no alternate payload/transport or substitution under the old cbcc approval.

An earlier EADDRINUSE admission refusal is retained. TIME_WAIT is only a hypothesis; a future refusal needs contemporaneous listener/TIME_WAIT evidence. Never reset a used identity or weaken admission to obtain a start.

Raw evidence remains outside Git under the workspace outputs and owner receipts. Reproduction depends on committed source/tests, not private captures. Retain text/results/profiles and frozen source identities; prune only inventoried owned build/store/payload bulk after closure, record PRUNED.txt and update the citing page. Current remote cbcc scratch contains admission receipts only: no source upload/build occurred.

Final isolated indexed-candidate checks: recipe/settings/guides PASS; regenerated architecture 6/6 PASS; canonical graph build 28,715 nodes/117,255 edges and eight known-bug checks, followed by graph regression 15/15 PASS (108.273s). This was the isolated integration checkout, not a canonical checkout rebuild. Known protocol parser warning, symbol-less inputs and 4,255 unresolved call edges remain navigation coverage gaps. These are the frozen 70c1 local checks; the follow-up graph is recorded separately below.


## Frozen 70c1 normal qualification and scoped follow-up

On fcstor008 (RHEL 9, GCC 11.5, 24 CPUs, private FUSE 3.16.2, TCP loopback, nonroot erbmi1), exact normal source `70c1bfd40975ff34fa486664a11335d51b6a2252` built successfully and passed open-interface, GNU guard checks and targeted permission ASan/UBSan checks. The eight-job `make test-all` aggregate completed 971 commands in 1061 seconds: **FAIL, three failures and one hardware NOTRUN**. RDMA live hardware was NOTRUN. Four soft budget observations remain unchanged: txn_retire 10.2/10 seconds; D39 shards 56.6/45, 31.8/25 and 10.9/10 seconds. No budget was increased.

Original failures: the Current status table had 11 entries against its limit of 10; the K165 generated C stub triggered GCC misleading-indentation under `-Werror` (also the targeted sanitizer compile); and K171 expected an owed APPEND abandon after a no-quorum write, although the mandatory nonroot permission GETATTR could consume the original 30-second deadline before APPEND delivery. The last failure does not establish a REPORT defect. All original receipts remain immutable in workspace `outputs/windows-500file-fix-20261130/implementation/linux-70c1-terminal/`; all 70 manifest hashes were checked. Independent process/mount/cgroup inspection at 2026-11-30T17:03:23Z found no owned live resources. Retained scratch has not yet been pruned.

The separate follow-up restores the ten-entry Current table while preserving W173 evidence routes, formats the K165 stub without changing assertions, and makes K171's fault-build-only reservation delivery precondition deterministic. See [K171 fixture evidence and reproduction](../../../results/soak/k171-delivery-fixture-20261130.md). Quorum is stopped only after the exact APPEND request reaches the selected barrier and both owned members acknowledge stopped state; the original writer and downstream bounds remain. Failure cancellation remains FAIL.

Required scoped gates: final normal build and strict normal preprocessing/object equivalence to 70c1 using identical compiler/flags/build metadata; actual GCC native and ASan/UBSan K165; nonroot live fault-build K171 with orderly resource closure; cleanup/barrier models; status bound, recipe/settings/docs and indexed graph. Windows 70c1 full context was reported as 595 PASS, zero FAIL, four SKIP and two ACL NOTRUN with original closure PASS; its exact owner receipt/independent closure binding remains authoritative. It may qualify only an explicitly proven equivalent normal product, never a new-head execution claim. Historical mtime and stop failures remain OPEN.


## Qualified follow-up and new devel union

Exact follow-up `a0f8dbd9c5dffd4fdb098b42333541a747031f02` passed the scoped Linux gates on fcstor008 (same nonroot user, compiler, FUSE and TCP environment above): normal build/open-interface; status-bound six tests; GCC K165 native and ASan/UBSan; K171 barrier/cleanup native, ASan/UBSan and TSan models; fault daemon build; and the corrected live K171 case. Its write returned EIO after 30.3 seconds including delivery handshake, the selected sequence's abandon was answered after 6.1 seconds, both 15-call probes had zero errors and maximum 6.1 seconds, and another mount read exactly 131072 bytes with no NUL run. The original 35-second write and 20-second probe limits were retained. K171's 60-second recipe observation is a soft budget; its original runner hard command envelope is 900 seconds, allowing failure cleanup without converting a failed case to PASS.

The only modified normal-product translation unit, raft_host.c, had identical full preprocessing and compiler-object bytes to 70c1 with identical production flags and build metadata. Preprocessed SHA256 `eed9bc59149072868c7a00597a25955f716ab1c4dd950142a191ed8e3dfa6301`; object SHA256 `6d6cc726ea994bd78e64daa3662f450d93943b13032f72ac5c68bbe0fd0dd280`. The fault selector was absent. This scopes reuse to that normal-product equivalence; it is not a new-head 971-command or Windows execution claim. All 72 manifest-listed receipts were verified in workspace `outputs/windows-500file-fix-20261130/implementation/linux-a0f8-terminal/`. Independent owned process/mount/cgroup checks at 2026-11-30T17:19:35Z were empty; retained scratch has not been pruned. Reproduce the corrected tests with the committed commands in the K171 and REPORT evidence pages above.

The current integration is a real merge of devel `e0d74a62a63ba113efc6f83617aabc2c477c4ecd` and a0f8. It retains devel's newer K205/K211 transaction/publication/append changes, K207 and all permission/guard/REPORT/fixture corrections. All seven independently added EOF budget rows are retained as a union; no timing budget is enlarged. The prior normal equivalence does **not** qualify these additional product changes.

Before merge, require an exact committed joint source/build/archive, a fresh normal Linux build/open-interface and whole test-all, plus fresh Windows normal 29-case identity, original timed 500-file prepare/remount verify and full 601 context with the same deadlines, guards, orderly stops and independent closure. Reuse prior model/sanitizer receipts only where their exact tested source and extracted scope are unchanged; the source review must bind that comparison. Windows 70c1 supported-suite PASS remains evidence for 70c1, not this union. The original Linux three failures and four soft-budget measurements, historical Windows failures and hardware NOTRUN remain preserved. No canonical checkout or graph was rebuilt here; graph/document generation is confined to the isolated merged candidate.

Joint Linux reproduction uses the final exact source with pinned FUSE 3.16.2 and Valgrind headers, eight build/test workers, fresh owned TMPDIR, and exact EFS_GIT_ID/branch/build timestamp recorded with binary hashes:

```sh
make -j8 all
make tests/test_open_interface && ./tests/test_open_interface
EFS_BUILD_JOBS=8 EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh
```

Record every original command exit and NOTRUN reason; do not rerun or raise budgets to obtain a pass. Preserve text evidence, independently check owned process/mount/cgroup closure, and only then prune inventoried task-owned build/store/payload bulk under root's reviewed cleanup plan. Raw captures remain outside Git.
