# Status-index checkpoint before N1 restoration — Nov 29

[W171 N1 correction](../../../evidence/2026-11-29-efficiency-n1.md): **HISTORICAL CHECKPOINT, no new gate verdict**. The complete pre-correction landing page follows unchanged except rebased relative links. Its source-specific results, failures, open gates and then-current run claims are retained for discovery; they do not establish current live state. Follow the [current landing page](../../README.md) and each linked owner for later dispositions, especially [K174](../../k/K174.md), VERIFY, blocks alpha yes, candidate run owed after wave 130 gate `31cc06b36`. This archival body intentionally preserves the original formatting rather than duplicating its narratives across owner pages.

# Project status — work queue and evidence

Layout: dated pages (`*-YYYYMMDD[-suffix].md`) live in `YYYY-MM/` directories
(`scripts/status_layout.py` files a new top-level one); undated pages and the
living documents stay here, including the dated
[stage1-acceptance-matrix-20261030.md](../../archive/stage1-acceptance-matrix-20261030.md).

Latest G/H integration: [current devel and isolated xorinox checks PASS](../stage3-gh-devel-integration-20261127.md); failed evidence and remaining NOTRUN gates preserved.

Prior live G/H check: [isolated xorinox capture validation PASS](../stage3-gh-live-fixed-20261127.md); failed attempts preserved and performance acceptance gates remain NOTRUN.

Historical [four-timeout baseline controls](../../../../results/soak/four-timeout-control-20261122.md): restored exact-source unloaded/short-loaded evidence; original distributed causes remain OPEN, with no current-source rerun claim. Reproduction tools: [build](../../../../scripts/evidence/four-timeout-control/build.sh), [normal](../../../../scripts/evidence/four-timeout-control/normal.py), [loaded](../../../../scripts/evidence/four-timeout-control/loaded.py).

## Start here

[Fourth efficiency review — W173](../../../evidence/2026-11-29-efficiency-review4.md): three OPEN follow-ups: incremental directory bookkeeping, remaining simulator codecs, and W171 status-index drift. Corrected synthetic diagnostics PASS; fixes and product gates NOTRUN.

[Third efficiency fixes](../../../evidence/2026-11-29-efficiency-fixes3.md): E5/E6/D4 merged into devel at `97fdf39c0` after independent review and scoped qualification; cleanup complete. Fresh fstor007 native: 940 completed, FAIL 0, no overbudget, one hardware-RDMA host-limit NOTRUN; focused/mutant checks, TSan 84/84, ASan/UBSan 96/96 and six focused instrumented runs PASS. Original native K190 FAIL and second-host INCOMPLETE (four timing overruns, also seen serially) remain recorded. Six candidate/control invocations pass, leaving K190 attribution inconclusive. K190 remains OPEN and blocks alpha; no aggregate all-attempt PASS, live performance or broader Stage 3 acceptance is claimed.

[Third efficiency review](../../../evidence/2026-11-29-efficiency-review3.md): historical finding report for E5 ReadIndex retirement search, E6 disk-query path copying and D4 simulator codec duplication. The [implementation and qualification](../../../evidence/2026-11-29-efficiency-fixes3.md) now records their fixes, Linux gates and remaining limitations; the original review itself made no product or live-performance claim.

[Second efficiency fixes](../../../evidence/2026-11-29-efficiency-fixes2.md): E3/E4/D3/H1 qualified after independent review. Corrected Linux run completes all 938 commands with FAIL 0, no budget overruns and one explicit hardware-RDMA host-limit NOTRUN; original-source TSan 84/84, ASan/UBSan 96/96 and eight focused instrumented runs pass with unchanged product/build inputs. Original failures are retained. No live performance or broader Stage 3 acceptance is claimed.

[Four efficiency and duplication fixes](../../../evidence/2026-11-28-efficiency-review.md): merged into `devel` at `a1898c463`, with source-bound evidence retained. Owned cleanup complete after explicit approval: all five task clones, seven remote scratch trees and six remote transfer files removed; sealed evidence and shared dependencies preserved. REPORT size aggregation and the locked no-unit fast path, shared ACK refresh and bounded store-directory creation. Primary Linux full suite: 932 commands, zero failures/overruns, one declared RDMA hardware limit; 83 TSan, 96 ASan/UBSan and focused checks PASS. Secondary node9900 full run remains INCOMPLETE on one 49.3 s/35 s timing miss; three isolated same-build repetitions pass and the original record is retained. No live throughput, hardware-RDMA, broader Stage 3 or soak acceptance is claimed.

[Launcher root follow-up](../../../../results/soak/launcher-root-followup-20261127.md): full 256-operation/300 MiB workload, persistent observed-input verification, root retirement and store cleanup PASS on combined devel candidate `18fd1b417` (predecessor `40df3588f` retained separately), with exact driver bytes and the explicitly approved systemd startup trust boundary. Prior root/limit/interruption controls and every failed run remain source-bound in the ledger. Local, graph and documentation validation completed; parent runtime and integration review accepted. Merged at `f4bfa71c4`; receipt-matched disposable cleanup complete and temporary qualification VM stopped. Activation still requires separate admission. Soak VMs remain stopped.

Private qualification tools: [full input controller](../../../../scripts/evidence/enomem-admission/qualify_kernel_campaign.py); [file identities](../../../../scripts/evidence/enomem-admission/external_inputs.py) and [tests](../../../../scripts/evidence/enomem-admission/test_external_inputs.py); [trace configuration](../../../../scripts/evidence/enomem-admission/qualification_trace.py); [kernel discovery](../../../../scripts/evidence/enomem-admission/kernel_input_trace.py) and [tests](../../../../scripts/evidence/enomem-admission/test_kernel_input_trace.py); [descriptor fixture](../../../../scripts/evidence/enomem-admission/kernel_input_fixture.py) and [root fixture controller](../../../../scripts/evidence/enomem-admission/qualify_kernel_input_fixture.py). Peer-view qualification uses [the source-bound peer proof](../../../../scripts/evidence/enomem-admission/peer_view_inputs.py), [the two-mount fixture](../../../../scripts/evidence/enomem-admission/qualify_peer_workload.py) and [peer controls](../../../../scripts/evidence/enomem-admission/test_peer_view_inputs.py). Frozen descriptor reuse uses [the table proof](../../../../scripts/evidence/enomem-admission/frozen_files.py), [the exact-kernel root control](../../../../scripts/evidence/enomem-admission/qualify_frozen_files.py) and [table regression tests](../../../../scripts/evidence/enomem-admission/test_frozen_files.py). Qualification is limited to the recorded source, workload, kernel and explicit trust policy; future launches still require fresh admission.

[Launcher integration review](../../../../results/soak/launcher-parent-integration-20261127.md): reviewed launcher-only integration; three review findings corrected, 108 unit tests per Python mode plus diagnostic controls PASS, graph13/docs PASS; earlier root VM PASS source-bound, [strengthened scanner root VM qualification PASS](../../../../results/soak/scanner-root-vm-20261127.md) on merged devel plus fixes at `ba8c1ce2b`: 256 operations, 300 MiB truncate, global retirement and cleanup PASS; earlier heap, range-padding and workload-timeout failures retained. Soak stays stopped.

[Append prepared-admission Linux qualification](../append-linux-qualification-20261127.md): source `65615f71e` passes focused, mounted/fault/pressure, failover and eight declared loopback Stage 2 gates. fstor007 native rerun COMPLETE: 885 commands, zero failures/overruns, three declared host-limit skips. Intel1 sanitizers PASS (86 ASan/UBSan, 72 TSan, 14 focused); two added G/H commands PASS on integrated `5a21dcca9`. Original failures and incomplete attempts retained. Node9901 also COMPLETE: 885 commands, zero failures/overruns, the same three declared limits; occupied node9900 remains NOTRUN. Scoped append qualification PASS; merged into devel at `085160d35`, owned scratch/build cleanup complete, evidence retained.

| Need | Read |
| --- | --- |
| Rare defects parked as known errors of alpha 1.0 | [Known errors](../../known-errors.md) |
| Ordered work and unresolved source findings | [Work queue](../../work-queue.md), preserving existing order and recorded verdicts |
| Execution handoff and scope caveats | [Handoff](../../archive/in-flight.md) |
| Accepted architecture and pending decisions | [Decision register](../../decisions.md), [specification/public-path review](../../archive/spec-implementation.md) |
| Find a feature, platform or dated test report | [Complete topic catalog](../../archive/catalog.md) |
| Earlier assignments, chronology and superseded captures | [Status archive](../../archive/README.md), [project archive](../../../archive/README.md) |
| Dated wave and task entries, newest first | [November ledger](../ledger.md), [October ledger](../../2026-10/ledger.md) |

## Current

[K152 test: a staged row after the EIO](../k152-stage-after-eio-20261127.md): test race (the test's own child processes sent the third REPORT), not a product defect; fixed test (no clock; the decision sweeper now logs each takeover) PASS 30 of 30 on intel1 on `claude/pk-k152-stage`; full gate NOTRUN, not merged.

[R3 renamed-file stale attributes](../r3-renamed-file-stale-attrs-20261127.md): reproduced on devel (FAIL) and fixed on `claude/r3-stale-attrs` `acc5047f0` (same table fresh on nuc and node9900, PASS): data-affecting: a renamed file kept the renaming mount's old size and mtime, and its 1-byte write put the old length back on disk with zeros past another mount's truncate (byte check on a fresh mount, no client setting: before FAIL, after PASS 6 of 6); reviewed (merge with nits, applied; new two-mount test in test-long), not merged, no gate run; row K174 (blocks alpha yes).
[Candidate dry run, Nov 26](../candidate-dry-run-20261126.md): FAIL on devel `6ede10a1e`: 29 K rows FAIL, 101 PASS, 7 NOTRUN (TCP and RDMA hosts, soaks and stalled-follower runs left out). Most failures are two batch groups (a ceiling, one failed repetition); no row moves state. K017 rerun (Nov 27): harness PASS; reclaim no finding under a rule changed after the run (at most 0.60 GB garbage per member, ratio to the tree not rising); K017 cell PASS under a criterion changed after the run (no unconverged publication line; n1 67 `pub-stale`). One 150 s xorinox run (devel `19bdc27db`, other host and build) FAILed on 2 bad reads in client B's final pass; a race in the check or a product read error, not shown by that run. Nov 27 on node9900: `DC` alone PASS 26 of 26; both xorinox files, replayed from its stores, hold a version; [40 runs on two sources](../candidate-run-driver-20261124.md) all harness PASS, the failure not reproduced; reads with the pre-truncate length and zeros from after it seen on both sources, whether the product may show them open. A second batch attempt owed. Nov 27 on amd: the per-member RDMA proof, live on soft RoCE, refused a passing repetition with one mount on tcp; `make test` (gcc 15.2) at `5a206397a` FAILs one of 696 command lines, stack-frame limits (five functions over), after two test fixes on the branch. [K106's 30-run test](../candidate-run-driver-20261124.md) on devel `e712d5127` there passed 30 of 30 (no call returned an error with one of three members frozen); the row's late-halt case is not in that test.
[P3-J private leader-window producer](../p3j-leader-producer-20261126.md) and [Linux live evidence](../p3j-linux-live-20261127.md): Linux controls, mounted capture and ordinary/private K13 PASS on intel1. K13 crash capture incomplete/refused; frozen P1, optimization A/B and full affected Stage2 remain NOTRUN. Soak remains stopped. [K14 follow-up](../p3j-k14-live-20261127.md): all seven ordinary/private phases PASS on xorinox; capture overflow refused. P1 and optimization A/B remain explicitly NOTRUN.
[4 h soak rehearsal on amd, Nov 27](../soak-rehearsal-amd-20261127.md): TCP 4 h **FAIL** on `ced200c52`, only the RSS plateau rule (18 of 97 windows); 33/33 events and 17/17 verifies passed. 15 min TCP and soft-RoCE RDMA PASS; 4 h RDMA NOTRUN. A diagnostic second 4 h run on `0b2c6c583` **FAIL**s the same rule (10 of 105 windows); by its pre-registered rules neither a leak nor a faulty rule is shown. K183 (Nov 27): a 65 min heap profile of one server showed no growth; a 12.5 h no-stop run on `42923e467` is judged **BOUNDED** for all five servers (steady load with no server stopped only; mount memory not shown bounded). Post hoc split of the 4 h runs: growth both around other members' stops and between them. A second 12.5 h run on intel1, rule fixed before it, stopped members 1 and 4 in turn (37 stops): members 2, 3 and 5 judged **BOUNDED**; no election happened in it, and mount memory is not shown bounded.

[K198: mount 0 memory, Nov 28](../k198-fuse-memory-20261128.md): staging-table array, buffer pool and `g_dcache`, each bounded; no unbounded growth found; the 12.5 h fall not reproduced. Not a gate.

[Soak memory rule replaced, Nov 28](../soak-memory-rule-20261128.md): one slope rule for members and mounts plus a mount cap; fails no saved run, one mount of each 12.5 h run NOTRUN; under the endurance schedule no trend can be judged. 15 min live soak on intel1 rc 0, memory NOTRUN; K183 and K198 will read NOTRUN in the candidate run, accepted by the user Nov 28: the 12.5 h runs are their evidence, a 12 h soak is owed after alpha. Not a gate.

[T1/T4 final qualification](../t1-t4-final-qualification-20261128.md): exact `5c8975062` passes both 923-command Linux gates without failures or budget overruns, full TSan 83/83 and ASan 96/96, and native RDMA identity/soak/end-identity. K178/K197 VERIFY; full candidate cells, hardware lane, endurance/memory and unrelated open defects remain explicit. Original failures and interrupted attempts are preserved.

[K170 Linux qualification — scoped PASS](../k170-linux-qualification-20261125.md): product, mounted, sanitizer and corrected latch/reclaim gates qualified; original full-suite incomplete/failure receipts retained. Append reservation-tail, historical EIO and host-limited gates remain open; soak stopped.

[K170 nonappend acceptance-gate refusal](../k170-acceptance-refusal-20261125.md): production-extracted deadline-to-EIO defect reproduced; nonappend explicit refusal/exact-prefix fix passes local native and ASan/UBSan controls. Append matches frozen baseline in 13 parity cases; the separate preexisting reservation-tail regression remains FAIL/OPEN. Targeted Linux and mounted controls PASS on 7aed3306; full runtime had zero correctness failures but remains INCOMPLETE; full ASan passed, TSan reclaim failure corrected and all affected native/ASan/TSan fixtures passed. Historical intermittent32-writer EIO remains unproven; soak stopped.

[K170 Linux fixture correction](../k170-linux-fixture-correction-20261125.md): parent reported full normal/fault links and core fixtures PASS, followed by GCC rejection of a branch fixture before execution. Formatting/archive-identity correction passed Linux retest per parent; PUT-pool GCC TSan fence-warning build correction passes local native/ASan controls, GCC TSan retest passed on Linux. Final scoped qualification is recorded above; unrelated open gates and stopped soak remain unchanged.
[AO readdir and u4 wait-queue test time](../ao-readdir-u4-test-time-20261125.md): AO's 400 ms windows traced in one sampled run: a LOOKUP waits for the Raft pump inside a KV scan whose lock the pump needs ([K175](../../k/K175.md); fixed on a branch Nov 27, [page](../k175-scan-wait-20261127.md)); a u4 witness race abort is fixed (55 of 55 on Linux under light load); the reported u4 failure exited 1 after 0.3 s, not a timeout.

[K175 measurement and fix](../k175-scan-wait-20261127.md): on nuc a stress shape (not the AO gate) shows the stall; with the decision asked after the scan (on devel since wave 131; reviewed, merge with nits, answered at `c73fe30cc`; how an append treats a reclaimed record is on the page from the code) no run stalled while clients ran (14 of 8+8, 10 of 32+32, 5 of them in the lookup layout where all 7 unfixed runs stalled). One written criterion is not met: LOOKUP and CREATE maxima 620 and 392 ms against 251 and 217 (cause of the 620 ms not established). One create in a fixed run returned EIO, a separate defect also seen unfixed.

[K185 read racing a truncate](../k185-read-truncate-20261127.md): fix on devel since wave 137 (gate `cba13e1e4`), K185 is VERIFY. Earlier: base fix built on `claude/r5-k185-read-truncate`, reviewed (merge with fixes) and the fixes made; its gate is owed to the merger. Two clients: B's `read()` across A's truncate or rewrite, or on a descriptor opened before it, got the old length with zeros past the new end (a held descriptor for 30 s measured, until `fstat` or open; local file systems never do; nothing wrong on disk). With the fix on nuc: no such answer in the two-mount gate, reproducer and race (devel fails at once); `make test` passes but for four mount tests that need to run outside the namespace used, and pass there. Still unmet, with and without the fix, and changing data on disk: a client holding unpublished data below the old size shows the old length, and its publication undoes another client's `ftruncate`. Still wrong (K187 cause, not changed): a held descriptor that read while A's rewrite had the file empty returns 0 bytes after A's `close()`, 30 s measured, until `fstat` or open. B can also read the new length with zeros inside while A is still writing (never on a local file system; devel too, not introduced by this fix; cause in unforced runs open, the candidate by reading is in `write.c`). K186 (one `read()` over 512 KiB cut short, same page) is parked, D67.

[K41 test step 1 placement chance](../k41-step1-placement-chance-20261126.md): one batch could miss node 6 (1 to 3 %); fixed in the test in wave 153 (spare batches held open; step 2 releases the spares left over, proved by a forced miss), 20 of 20 on amd over `rxe0`. Was: one batch can miss node 6 (1 to 3 %); the packer's ring keeps it and placement is not skewed; a step-1 retry failed 4 of 4 when forced and is backed out, so a rare miss still fails the test.

[TCP own-run files in two lanes](../ot-rerun-20261128.md): every command that failed in the two-lane run passed alone 3 of 3; the runner takes two lanes only when the batch list holds the second lane's label.

[T4 OR rehearsal](../t4-or-rerun-20261128.md): the OR group failed as a rehearsal on soft RoCE (70 of 80 repetitions exit 0); the K41 sampling flaw reproduced once in twenty; the run used a local port patch that is not in the tree.

[K017 writer barrier](../k017-writer-barrier-20261128.md): PASS, ten of ten strict runs on efs3.

[T8 test disk cost](../t8-test-disk-cost-20261128.md): the barrier-history test runs under its 10 s limit with its proof restored (4.2 s alone on node9900); the query-delta test is correct and slow on a loaded disk (11,255 `fsync()` calls per run), accepted; the cost of the catalog build is a product question.

[Formation salt race](../mkfs-salt-race-20261128.md): a format request and a member's own formation wrote and read the cluster salt and the group-2 copy count without order (found by the thread sanitizer in the wave 151 gate, exposed by the reworked barrier-history test); both are atomic since wave 153 (gate `fd0576c81`). No application saw a wrong value: both writers store the same salt.

[P3-C private rehabilitation](../../../../results/stage3/p3c-rehabilitation-20261125.md): local correctness and mutation controls PASS; [mutation tool](../../../../scripts/evidence/p3c/mutations.py) and tests separable from the private optimization. Frozen P1, end-to-end A/B, Linux and affected Stage 2 remain NOTRUN. No performance acceptance or soak restart.
[Proof experiment rehabilitation](../stage3-proof-rehabilitation-20261125.md): portable GETCHUNKS safety oracle and bounded negative controls PASS locally on current scalar code and a private overlap candidate. Test/tool subset only; failed-first helper drain remains a product limitation. P1, real A/B and affected Stage 2 gates NOTRUN; P3-E/F remain OPEN.
[Stage 3 H full-file correlation](../stage3-h-correlation-20261127.md): private lifecycle and actual writer-wait instrumentation implemented; local causal controls only. Linux full build, live P1/A-B/Stage2 and acceptance remain NOTRUN.

[Stage 3 G/H private server capture](../stage3-gh-server-capture-20261126.md): Historical server-only preparation, continued by the full-file instrumentation above; all live gates remain NOTRUN.

[Stage 3 measurement preparation](../stage3-measurement-20261125.md): local source-bound G/H/J fixture and loss controls; live P1, private A/B, affected Stage 2 and P3/P4 remain NOTRUN. No product behavior change or soak restart.

[Historical ENOMEM launcher contract review](../../../../results/soak/enomem-contract-review-20261124.md): that review selected nonexecuting contracts and excluded executable launch/cleanup. The later launcher integration above adds reviewed tooling; fresh Linux qualification remains OPEN. Soak stays stopped; K170 is not closed by diagnostic controls.

[Ready diagnostic integration](../../../../results/soak/ready-integration-20261124.md): EBUSY, unlock, coverage, and bounded ENOMEM capture controls selected; no natural cause or product fix claimed. ENOMEM launcher remains OPEN. Soak stays stopped, interrupted before 24h with failures.

[Unlock selective diagnostics](../../../../results/soak/unlock-selective-integration-20261123.md): local controls PASS, natural cause OPEN, no product fix; stopped soak remains INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES. Standalone [classifier and workload](../../../../scripts/evidence/unlock-refusal/diagnostic.py), [classifier regression](../../../../scripts/evidence/unlock-refusal/test_classification.py), and [refusal controls](../../../../scripts/evidence/unlock-refusal/check.py) exclude the unqualified launcher. Producer completion timestamps and full-client capture/lifecycle qualification remain NOTRUN.
[Coverage selective integration](../../../../results/soak/coverage-phase-readiness-20261123.md):
bounded roundtrip instrumentation and 38 local marker/collector tests PASS;
six native controls PASS at original 15s/75s deadlines. Current-source EFS
reproduction and shared Linux launcher qualification NOTRUN; natural causes
OPEN. Stopped soak outcome remains INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES;
no restart authorized. Candidate is diagnostic preparation, not a product fix.

[Stage 3 experiment review](../stage3-experiment-review-20261123.md): nine archived experiment branches of Nov 22 reviewed against current code. No product change qualifies; six are taken as documentation and tools after edits (data, commit, rounds, admission, barrier, leases), three are parked (baseline, tickets, proofs). Nothing ran on Linux; Stage 3 acceptance stays OPEN.

[Fresh latest-devel VM soak](../../../../results/soak/devel-24h-redeployment-20261122.md): startup/progress PASS on normal08f70f629 product/harness, equal to merged devel7bed2d6c8; planned24h window Nov22–23 22:56:23 Bogotá. Stopped at user request before24h with failures: INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES. No restart authorized; previous failures preserved and unresolved causes remain OPEN. Build/gate reproducer: [latest-devel-build.py](../../../../scripts/evidence/cgroup-budget/latest-devel-build.py).

[Dispatch stack-frame repair](../../../../results/soak/dispatch-stack-frame-20261122.md): isolated GCC 11.5.0 baseline 8536 >8192 reproduced; extracted SETTLE helper and dispatcher pass unchanged limits, targeted native and graph checks PASS. Full-suite/distributed qualification pending; active soak unchanged.

[Mtime close attribution](../../../../results/soak/mtime-close-profile-20261122.md): diagnostic80/80 complete;69 sampled slow closes attribute10.261s to REPORT and5.532s to PUT, no measured wb/append-lock wait. Synthetic/profiling limits retained; original timeout OPEN, no active-soak change.

[Cgroup integration](../../../../results/soak/cgroup-integration-20261122.md): scoped memory/live and all8 targeted sanitizer follow-ups PASS on pinned source. Original817-command aggregate preserved; reconciled same-source evidence covers814 PASS IDs,3 external/RDMA NOTRUN, with four timing overruns retained. All owned units closed. Latest wave116 reconciliation08f70f629: efs3 normal build and affected gates PASS after a retained GCC clone-name test failure and narrow test correction; not a new full-suite or soak acceptance. Deployment belongs to the soak coordinator. Batch [controller](../../../../scripts/evidence/cgroup-budget/catalogue_batches.py) and [controls](../../../../scripts/evidence/cgroup-budget/test_catalogue_batches.py).

Integration guard reproducer: `scripts/evidence/cgroup-budget/integration-scanfix-full.py`, with `scripts/evidence/cgroup-budget/store_inspection.py`; see the linked integration evidence for retained failures and bounds. Earlier source-bound runs use
`scripts/evidence/cgroup-budget/integration-history.py`,
`scripts/evidence/cgroup-budget/integration-memory.py`,
`scripts/evidence/cgroup-budget/integration-full.py`,
`scripts/evidence/cgroup-budget/integration-hygiene-memory.py` and
`scripts/evidence/cgroup-budget/integration-hygiene-full.py`.
The separate phase diagnostic uses
`scripts/evidence/cgroup-budget/measure-mtime-close-profile.py` and
`scripts/evidence/cgroup-budget/mtime-close-profile.py`.


[Concurrent-create provenance repair](../../../evidence/concurrent-create-provenance-20261122.md): reviewed suite hash and negative controls preserve fail-closed validation; native regression PASS, no product or live-soak fix claim.

[Listing timeout attribution](../../../../results/readdir-listing-phase-20261122.md): native diagnostic controls PASS; repeated EFS timeout cause OPEN, live attribution NOTRUN. No product fix or deployment.

[Phase-trace test repair](../../../../results/phase-trace-oracle-20261122/summary.txt): native regression PASS, including independent validation after mtime integration; no product or live soak fix claimed.

[Mtime timeout attribution](../../../../results/soak/mtime-timeout-20261122.md): native phase controls PASS at unchanged15s gate; current EFS cause OPEN, live attribution NOTRUN. No product fix or deployment.

[Concurrent-create timeout](../../../../results/soak/concurrent-create-timeout-20261122.md): native bounded observer PASS; six recorded15s timeouts remain OPEN, live phase attribution NOTRUN. No product fix or deployment.

[K153 local notification candidate](../../k/K153.md): deterministic/native regression PASS; independent review, Linux build and live acceptance pending. No active run changed.
[Client cgroup budget candidate](../../../../results/soak/cgroup-buffer-budget-20261122.md): isolated baseline large-file OOM reproduced; a4a43451b native/live and scoped Memcheck PASS; full Linux suite stopped on inherited K136 harness compile failure. Original four soak timeouts remain OPEN.
Replay scripts: [history](../../../../scripts/evidence/cgroup-budget/frozen-history.py),
[memory gates](../../../../scripts/evidence/cgroup-budget/memory-gates.py),
[full suite](../../../../scripts/evidence/cgroup-budget/full-suite.py),
[latency control](../../../../scripts/evidence/cgroup-budget/latency-control.py),
[mtime attribution](../../../../scripts/evidence/cgroup-budget/mtime-attribution.py),
[diagnostic sync shim](../../../../scripts/evidence/cgroup-budget/sync-delay.c).


[Normal09 deployed candidate](../../../../results/soak/qualification09-deployment-20261121.md): exact48300a2bc, Linux build and15regression scriptsPASS; first loaded round216PASS4FAIL3SKIP/223 with bothdeepcasesPASS; remainingtimeoutsOPEN. Prior diagnostic CLOSED/PRUNED4205/4205workloadPASS.

[Deep phase diagnostic](../../../../results/soak/deep-phase-live-20261121.md): full suite214PASS7FAIL2SKIP/223; measured directory creation14.246s within15s timeout. Root cause remains OPEN; no product fix claimed.

Mac soak normal08 CLOSED/PRUNED with 3428PASS1FAIL/3429 and coverage215PASS5FAIL3SKIP/223; [final evidence and fresh phase-only diagnostic boundary](../../../../results/soak/qualification08-final-20261121.md). Diagnostic uses unchanged52 product binaries and separately pinned38829 harness; timeout and natural fsync cause remain OPEN.

Metrics integrated locally into `devel`: [review, functional coverage and host limitations](../metrics-merge-20261114.md).
Bounded thread-local phase metrics and batched I/O statistics are described in
[the operator guide](../../../how-it-works/metrics.md) and
[implementation evidence](../metrics-20261113.md).
The [bounded overhead comparison](../metrics-bounded-20261113.md) passed
32/32 runs with no repeatable >5% overhead observed on its tested source;
raw fixtures and temporary VM files were removed. This is not a distributed
trace, universal overhead bound, or whole-release performance acceptance.

One row per active effort; the linked page states the exact source, verdict, remaining failures, active run and next action.

| Effort | Verdict | State page |
| --- | --- | --- |
| Mac continuous soak repair | OPEN: original, qualification01–06, and profiled diagnostic closed/pruned. Diagnostic3117/3117 transactions PASS; coverage215PASS6FAIL2SKIP/223, independent many-file timeout75s. Normal run07 closed/pruned with1986/1986 workload PASS; profiling off, guards unchanged. Full coverage214PASS7FAIL2SKIP/223; many75s and other deadlines remain. STATUS proof candidate52c5c54a6 passed five parent checks; Linux build and five Linux checks PASS; normal08 RUNNING on52c5c54a6; full215PASS5FAIL3SKIP/223; one unlink-open fsync EIO at append-lock preparation, exact retry passed, root cause open. Sparse/overwrite short-write diagnostics validated locally for a future harness revision; original sparse cause remains open. | [Close attribution and boundary](../../../../results/soak/many-close-profile-20261121.md), [candidate evidence](../../../../results/soak/many-files-timeout-20261120.md) |
| Mac run08 final fsync append-lock refusal | OPEN: natural cause unproven. Failure-only phase/deadline/first-attempt attribution and compact retention implemented; deterministic controls PASS, Linux/live attribution pending. | [Diagnostic evidence](../../../../results/soak/fsync-append-lock-diagnostic-20261120.md) |
| Mac write-buffer admission pressure | Scoped loaded PASS on7b22f9969:1423/1423 transactions, both large-truncate cases PASS; exact Linux build and regressions PASS. One window only; broader continuous validation pending. Earlier failures preserved. | [Recurrence evidence](../../../../results/soak/write-pressure-wait-20261120.md), [run05](../../../../results/soak/qualification05-final-20261120.md) |
| Diagnostic harness provenance | Local tests PASS; explicit diagnostic-only harness revision can accompany unchanged normal product hashes. Linux/live preparation NOTRUN. | [Evidence](../../../../results/soak/diagnostic-harness-provenance-20261120.md) |
| Growing-path creation attribution | OPEN: normal09 exact48300a2bc passes both deep cases in rounds0–9, then base case times out15s in round10; beyond64 still PASS. Prior regression passes preserved; recurrence phase unknown. Further attribution awaits parent diagnostic approval. | [Recurrence and bounded proposal](../../../../results/soak/deep-normal09-recurrence-20261121.md), [candidate](../../../../results/soak/deep-lookup-parent-candidate-20261120.md) |
| Deep phase-only attribution | Harness unit/integration PASS; bounded one-round collector and explicitly scoped startup marker gap/unknown reasons tested. Linux/live attribution NOTRUN; no active fixture changes. | [Evidence](../../../../results/soak/deep-phase-only-20261120.md) |
| Mac deep-directory timeout | OPEN: base deep timeout recurs through normal qualification07 while beyond-64 passes; phase/cause unproven. Prior passes preserved; exact-source regressions PASS. Bounded phase-only attribution plan prepared, not launched. | [Investigation](../mac-deep-nesting-20261120.md) |
| Alpha 1.0 Stage 1 acceptance | OPEN. Prior candidate `9bb50fe79` is superseded; its scoped passes and failures remain evidence for that build. Batch R on `60c9fcdad` failed the halted-member gate (K106); its K110 failure was a missing settle flag in the run, and the settled rerun is owed. No new candidate is qualified. | [Acceptance matrix](../../archive/stage1-acceptance-matrix-20261030.md), [batch R](../batch-r-rdma-reruns-20261111.md), [K110 diagnosis](../k110-rdma-kill-20261112.md) |
| Alpha 1.0 known defects | OPEN. Current counts, blocking flags and owed gates live in the generated register; do not duplicate them here. | [K register](../../alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope), [row format](../../k/README.md) |
| W123 crash recovery | Not accepted. The last recorded runtime and performance evidence is dated; it is not a live process inventory. Standalone ports do not qualify or merge the whole feature. | [W123 state and dated checkpoint](../../archive/w123-current.md) |
| W172 apply-abort counter ownership | Abort fix and clean-source Linux `test-all` PASS on `babf0ec0f` (48m51s); distinct-host/RDMA NOTRUN. | [Trial and failure evidence](../apply-abort-ownership-20261112.md) |
| W171 less context per change | In progress. Latest full-source `b3dadd800` failed a stale settings-header gate, fixed in `31d9f8201`; the long branch was then stopped for the new host limit, so full requalification remains owed. Real read-proof daemon shutdown schedules pass on Linux with ASan/UBSan and TSan ([evidence](../read-proof-live-shutdown-20261113.md)); clean-source Linux `test-all` PASS on `000aa73c6` with explicit RDMA/script skips; PUT settlement race tests now link the real owner ([transfer evidence](../put-report-transfer-20261113.md)). PUT-window, group-view and read-proof owners are extracted; all three focused tasks and clean-source Linux `test-all` pass within recorded host limits. PUT completion is simplified; reader trials remain mixed. | [Structure plan](../structure-plan-20261102.md), [reader trials](../reader-trials-20261111.md), [read-proof owner](../read-proof-ownership-20261111.md), [three-task validation](../structure-validation-20261112.md) |

## Maintaining this index

Keep this page short. Wave and task entries go to the current month's ledger ([2026-11](../ledger.md)), one file per entry under `2026-11/ledger/` as its [README](README.md) says (`ledger.md` is the generated index; K rows are one file each under [k/](../../k/README.md)). Never add them here. The Current table changes only when an effort starts, changes verdict or closes; the linked page carries the detail.

Put exact source/build, feature flags, environment, commands,
PASS/FAIL/NOTRUN, limitations and remaining gates in the evidence page, following
[the project evidence rule](../../../../AGENTS.md#evidence-and-reproducibility).
Raw captures stay outside Git; existing evidence is not deleted before an
adequate summary and reproduction instructions exist.

Add each new finding under an unused W identity in the [queue](../../work-queue.md),
with class, state, evidence, next action and acceptance gate. Check the queue,
[work-item details](../../../backlog/work-items.md) and decision register for collisions.
Keep supporting pages discoverable in the [catalog](../../archive/catalog.md). Accepted design
is not completed implementation; close only against the named acceptance gates.

Archive only superseded records, preserve their findings and source-specific
verdicts, and update incoming links. Archiving does not close an item, cancel a
gate or authorize deployment. Keep unresolved work linked from its queue/ledger.

## Mac deleting-soak repair branch

[Harness groundwork and unresolved product findings](../../../../results/soak/mac-20261120-repair.md): original functional gate FAIL; replacement continuous run NOTRUN. Harness regressions pass; xattr lost-reply defect reproduced on the frozen original and repaired in live validation. Xattr repair committed as a1beae97f; distributed validation reproduced all four recurring POSIX deadlines; diagnostic timing is dominated by close; attempt04 phase samples show persistence and commit/apply waits, with no performance fix yet. Remaining write/namespace/timeout causes are under investigation. Continuous workload drain and bounded service groundwork tested; no continuous redeployment claimed.

Mac soak repair: same-group publication experiment withdrawn; single-map
REPORTs bypass that transaction path, so no original timeout fix is claimed.
See [repair evidence](../../../../results/soak/mac-20261120-repair.md).

REPORT diagnostics now separate admission, sync, apply wait and append
completion. Attempt 06 passed 195/195 functional transactions and closed
cleanly; 80 appends still took 32.23 s. Slow single-record REPORT samples
were dominated by apply wait, sync and append completion; timeouts remain open.

A real-disk regression reproduced a redundant Raft sync for an already
durable waiting prefix. The captured-prefix repair passes durability and
rotation checks; distributed performance qualification is pending.

Captured-prefix repair `4d4062bb9` passed attempt 07 (192/192 functional,
clean closure), but 80 appends still took 32.66 s: no deadline improvement
claimed, and continuous deployment remains pending.

Continuous coverage retention and shutdown runner now passes six lifecycle
regressions; it is not deployed. Owned deployment/revision orchestration
and unresolved original repairs remain pending.

Future monitor shutdown now records per-host lease revocation and a
persisted expiry bound, with eight passing tests. No fixture closure or
continuous deployment is inferred from monitor shutdown alone.

Loaded deep-directory diagnostic01 is CLOSED/PRUNED:198/198 background transactions PASS, both original15s deep cases FAIL; callback attribution collected, product cause/fix still OPEN. See [repair evidence](../../../../results/soak/mac-20261120-repair.md).

Initial-write None failures remain OPEN; failure-only entry/report/buffer admission attribution is prepared for the next validated build, not deployed. See repair evidence above.

Continuous qualification02 (fdafd8248) remains active: first full coverage214PASS6FAIL3SKIP/223;10-minute transactions956PASS5FAIL/961. Many-file timeout independently reproduced; write buffer deadline failure includes one failed exact retry. Dedicated fix chats active; see repair evidence.

Write-pressure contention candidate4f7bef20e reviewed and integrated as289e247c6; targeted admission/background/cohort/budget and contention regressions PASS. Linux exact build and loaded natural-failure attribution remain OPEN. [Evidence](../../../../results/soak/write-pressure-contention-20261120.md). Many-file phase diagnostic integrated as651d71bef; attribution-only private run pending, unchanged frozen continuous workload.

- [Filename directory diagnostic](../../../../results/soak/names-crazy-dirs-diagnostic-20261122.md): bounded native controls PASS; live EFS attribution and original latency acceptance NOTRUN.

Combined integration full-gate controller: `scripts/evidence/cgroup-budget/combined-full.py`.

Private mount-inspection/live control: `scripts/evidence/cgroup-budget/mountguard-live.py`; original-source initial-fsync reproduction: `scripts/evidence/cgroup-budget/initial-fsync.py`.

ENOMEM diagnostic-only tools: [enomem-admission/README.md](../../../../scripts/evidence/enomem-admission/README.md) [enomem-admission/capture.h](../../../../scripts/evidence/enomem-admission/capture.h) [enomem-admission/discriminator.py](../../../../scripts/evidence/enomem-admission/discriminator.py) [enomem-admission/terminal.h](../../../../scripts/evidence/enomem-admission/terminal.h) [enomem-admission/test_capture.py](../../../../scripts/evidence/enomem-admission/test_capture.py) [enomem-admission/test_discriminator.py](../../../../scripts/evidence/enomem-admission/test_discriminator.py) [enomem-branches/run.py](../../../../scripts/evidence/enomem-branches/run.py) remain local controls; launcher and mounted qualification OPEN.

- [P1 tooling integration](../p1-tooling-integration-20261125.md): local accounting, bounded closure and scratch ownership controls PASS; live qualification and Stage 3 remain OPEN.
- [K173 d4 drain criterion](../k173-d4-drain-20261126.md): the drain now holds under idle pack compaction (pack backlog 0; pending 0 twice or, while compaction moves, two publishes; holed segments falling by at least 10 per 150 s or compaction still for over 150 s, both pack groups led; bound 450 s); driver test and replay of both runs PASS; live on fstor007 (3 members): gate PASS 3 of 3 (drains 120.1, 119.9, 133.4 s), loopback progress, plateau and in-window PASS; a loopback drain ending through compaction (`EFS_D4_COMPACT=drain`, node9900) PASS 2 of 2; way (c), a leader change and 6/9 members not run.
- [K106 halt waits](../k106-halt-waits-20261127.md): K106 is VERIFY since wave 135 (0 of 30 runs failed on amd; the late-halt case is owed with K171). Earlier: with fixes for the REPORT and dial waits the live series passed 30 of 30 on xorinox (unfixed 29 of 30, longest operation 6.2 s against 18.1 s); a member halting 3.5 s into a synchronous REPORT still fails the `fsync`, and the fragment-reply wait and D64 progress waits are open.
- [Packer compaction findings](../packer-compaction-findings-20261127.md): starvation, pending records and rising dead bytes shown live at `ced200c52` (defects); fix on `claude/pk-packer-compaction-10d2c6` measured PASS, full gate NOTRUN, not merged.
