# U1 completion audit, November 19 — local follow-up; Linux/live NOTRUN

This follows [the November 18 candidate](u1-flush-direct-order-20261118.md).
**The candidate has an additional local ownership fix; mounted replacement proof
and full Linux/product sanitizer qualification are still NOTRUN.** No K row,
status index or ledger disposition is changed. No merge or push.

## Identity and fresh connectivity

Branch `u1-report-publication-order`, original base
`00d306feaf35400913ce9c24749470b11b858164`.
Prior candidate: `4b7dcec08454028ae3a72939f588ce574e405979`.
New product/test checkpoint: `809d8c4b2c335d941d2f58c2f8a403e486fe1df3`.
Exact `src/client/write.c` SHA256:
`989aa0a9004f5b08df49f7b3eb6edc597038bd04d9c70e7c966fe913ff58ad31`.
The final evidence/graph commit leaves this product source unchanged.

Three fresh bounded, approved, read-only AMD attempts on November 19 returned
exit 255, `Network is unreachable`, before and after independent local work, including final validation. No remote command executed, so no all-user workload/mount/listener/gate
inventory or quiet-host determination was possible. No host gate was acquired;
U1 owns no reservation for U5 to wait on. No source transfer, remote fixture,
process, cluster, mount or remote evidence directory was created. ORCD wave101
exclusions remain unchanged; no ORCD access or alternative-host work attempted.
Raw diagnostics and SHA256 identities: `work/20261119/connectivity.json`.

## Failure-path findings and repair

The earlier U1 candidate retained metadata across detached copies but left four
legacy/completion gaps:

1. The legacy flusher decremented a snapshot through `dcache_find`, which omits
   a body-less entry. A newer REPORT can free that body before old completion;
   its remaining detached reference and pin were then stranded. The two locked
   legacy retirement sites now use `dcache_find_meta`.
2. A successful legacy PUT still released its pin before REPORT and could clear
   a body-less entry's identity. Those obsolete actions are removed. The normal
   snapshot retirement helper releases a pin only for an acknowledged owner;
   bounded metadata reclamation handles the body-less node later.
3. An older successful completion could restore its stale CAS base while newer
   accepted bytes remained in the body. Legacy base/image installation now
   requires that its snapshot has not been superseded.
4. An old PUT error was returned even after a newer publication had already
   acknowledged the accepted bytes. Pipeline and legacy PUT completion now
   check `dcache_snapshot_committed_after`: nonzero order, a recorded committed
   object, and strictly later committed snapshot sequence. Only that newer ACK
   supersedes the old PUT failure. A newer dirty/unacknowledged snapshot does
   **not** qualify; its error remains visible and its body remains retryable.

The exception applies to obsolete **PUT-completion** errors. Pre-PUT allocation
and merge-fetch errors retain their conservative existing error behavior; no
claim is made that every concurrent failure returns success. No new session
fencing or REPORT reply-cut, wire/log/store encoding, server apply, receipt or
durability rule is introduced. This remains the retained-snapshot approach,
not the rejected guard-only refusal design.

Symbols changed: `dcache_flush_complete`, `dcache_flush_slot_inner_budgeted`;
new query `dcache_snapshot_committed_after`. The test adapter now distinguishes
body-bearing lookup from metadata lookup, matching production. Failure-path
changes and the earlier removal of the direct bypass still need independent
review and Linux pressure/performance qualification.

## Local evidence and reproduction

Run from the isolated checkout, using a fresh external directory:

```
python3 scripts/evidence/u1/qualify_local.py --out ../work/U1-audit-replay --sanitizers
```

The committed runner retains exact sources, complete generated C, binaries,
commands/environments, exit records and full hashes. It requires compilation
success and SIGABRT at the intended assertion for a negative control; no hang,
compile failure, unrelated crash or setup error counts as a kill.

`work/20261119/repro-audit/`: **14 checks PASS**:

- Candidate owned-worker/completion fixture, local ASan/UBSan fixture and local
  TSan fixture compile/run with rc 0.
- The original pinned worker still fails the byte-order/ownership assertion.
  It is a worker substitution in the same boundary fixture, not a full baseline
  daemon. Its original full source and worker identity remain retained.
- Four prior-candidate function substitutions compile and fail at the intended
  body-less reference, early pin release, stale base, or obsolete-error oracle.
  These are local baseline-function regressions, not mounted replacement proof.
- Six focused mutants compile and fail at their intended runtime assertions:
  the original zero-order, pin release, failed-body and late-export mutants,
  plus body-only retirement lookup and treating a dirty snapshot as an ACK.

The fixture covers full/partial legacy images, ACK with a freed body, ACK with
newer dirty bytes still retained, obsolete late PUT success/failure, failure
without an ACK, and dirty-only negative controls. Condition variables retain
and release the old copy; no sleeps order the schedule. The ACK/network/cache
boundaries remain explicit fixtures. This is not Raft, mounted-file, stage,
receipt or durability qualification.

Local environment: Darwin 25.6.0 arm64, Apple clang and pthreads. Source/driver
bytes tested immediately before commit are verified identical to the checkpoint
above by `work/20261119/source-witness.json`; their original recorded pre-commit
HEAD/status is retained rather than relabeled.

Reproducible-run SHA256SUMS SHA256:
`49ff1f64526ccdc4f36d6b652a7e444c4f9fb74c793f9e64329d267d47e4de08`.
Raw source snapshot: `work/20261119/pre-audit-write.c` (prior candidate).
All red regression runs remain in separate `red-*` directories. The initial
lookup adapter was too permissive; its failure is retained, and the corrected
adapter reproduces the body-less-reference failure directly. One subsequent
PUT-window harness compile failure (unused old pin stub after removing early
release) is preserved with its driver snapshot and log. The fixture now uses
the production retirement helper; corrected PUT-window scenarios pass. No
compiler flag or test timeout was weakened.

Other relevant local results: client memory/pressure, fold/replay observation,
writeback runtime and all PUT-window scenarios PASS; recipe/settings/docs checks
PASS. Normal/fault whole-file syntax checks pass with the previously documented
external declaration-only macOS shim. That is not a linked product build or
Linux qualification. Known unsupported Mac full builds were not repeated.
Final canonical graph rebuild rc 0: 21,020 nodes, 88,866 edges and eight known-bug navigation checks. Thirteen graph tests and four label tests pass. The protocol parser warning, 83 files without modeled symbols and 2,330 unresolved calls remain navigation limits, not correctness proof. The large graph is exported as a community overview.

## Outstanding gates and checked cleanup

Still NOTRUN on AMD: deterministic mounted old-flush/newer-publication proof,
original late first REPORT-copy modes, same-chunk liveness, stage no-mutation
checks, restart/replay, full Linux make test/build, product ASan/TSan lanes,
durability and performance/pressure comparisons. The mounted driver and its
normal/zero/restart commands are retained on the November 18 page; they were
not relabeled as passing after this local repair.

When connectivity returns, inspect all-user workload/mount/listener/resource
state and all existing gates, acquire the existing five-task host gate
atomically with exact ownership identity, and recheck. Lock absence alone is
not reservation. Keep U1's stated priority over U5 through that shared gate.
Use only fresh owned maik `~/efs-U1` and `~/efs-artifacts/U1-20261118`, TMPDIR
outside Git, no protected data roots/ports or foreign tree/process cleanup.
Long host work requires detached bounded controllers and retained exit records.
Do not move to wave101 ORCD hosts; shared-socket inspection rules remain in force.

No remote cleanup is required: no remote resources exist. Successful local
fixture threads, FDs and temporary gate trees were closed/removed by assertions;
failed binaries, generated sources and all old evidence/manifests remain
retained outside Git. Final raw manifest: `work/20261119/U1-audit-SHA256SUMS`.
Only the navigation cache stamp remains unstaged in the isolated checkout.
The shared checkout and sibling repositories were not changed. No reset,
recursive/wildcard deletion, merge or push. Tech lead owns independent review
and K-row/ledger status; no sibling branch was imported.
