# Alpha 1.1 — architectural consolidation

**User-directed scope and approach, October 28, 2026. Status: OPEN;
implementation and qualification NOTRUN.** Based on the graph/source review at
`09d515675`; this page records a plan, not an implemented architecture or a
performance result. No product binary, cluster or release was changed.

[Status index](README.md) · [Alpha 1.0 gates](alpha-1.0-2plus1-checklist.md) ·
[Distributed roadmap](2026-10/distributed-cluster-roadmap-20261022.md) ·
[Release placement ladder D38](decisions.md#d38--metadata-placement-ladder-across-the-alpha-releases-accepted-oct-22)

## December 20 performance design

[Client I/O, storage and metadata](alpha-1.1-performance-design.md) brings together
Grok’s measurements, Fable’s candidate rulings and the D166 layout decision.
It identifies the unresolved copy regression, the fragment split question
and the qualification still owed on the release tree.

## December 6 proposal: compact span payloads

**Status (wave 1243, fable's review of Astra's second scope review, Dec 21): A11-G is not in 1.1 by D169 (b); reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open. The proposal below is kept as history.**

[Proposed A11-G gate and release summary](alpha-1.1-compact-span-gate.md) adds
compact physical payloads for existing immutable spans to the Alpha 1.1 plan.
It preserves 128 KiB logical chunks, 2+1 protection and fsync durability; it
changes representation, not the POSIX contract. Status: PROPOSED, implementation
and runtime gates NOTRUN. A11-A–F and Alpha 1.0 blockers remain unchanged;
implementation order and the proposed performance bounds require design review.

## Alpha 1.1 profiling follow-up

[December 8 hot-path register and evidence](../../results/stage3/orcd-latency-20261208.md) covers [K275 rename reply](k/K275.md), [K276 resolver scan](k/K276.md), [K277 attribute updates](k/K277.md), [K278 read map](k/K278.md), [K279 RDMA wakeup](k/K279.md), and the existing read/write owners.

[K269 server GETATTR lookup](k/K269.md), [K270 client fragment receive/decode](k/K270.md) and [K271 server publication and sync attribution](k/K271.md) are OPEN investigations. The [ORCD read and write profile](../../results/stage3/orcd-read-write-profile-20261207.md) gives the measured intervals, CPU shares, reproduction steps and limits. Existing release decisions for K257–K267 still apply. Performance changes and qualification are NOTRUN.

## K257–K259 write-publication blockers

**Superseded in part (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21):** K258 and K259 are alpha 1.3 since wave 535 (D89 and D95 carry that note); K260 is alpha 1.1, measured first (D169, wave 1241); K257 stays 1.1; K261 and K274 are not 1.1 exit items. The text below is kept as history.

Under [D89](decisions.md#d89--three-write-publication-improvements-block-alpha-11-user-dec-7),
these three current-design improvements **block Alpha 1.1**, independently of the proposed compact-span
feature. They do not add Alpha 1.0 blockers or authorize a product change in this
planning update. Each row is OPEN; implementation and new qualification NOTRUN.

| Required work | Canonical implementation instructions |
| --- | --- |
| Bounded rolling dirty-chunk uploads instead of whole-batch retirement | [K257](k/K257.md) |
| Per-inode dirty discovery without scanning unrelated files | [K258](k/K258.md) |
| Shorter shared publication-snapshot critical sections | [K259](k/K259.md) |

### Shared implementation and evidence contract

The graph/source review was at `8760a809093dbfaf1336d3ef82b27d595f618a68`;
client write/append/writeback files remain identical at
`fe838a50dcf1987e172418322ef70f66c71f885c`. The preceding paired measurement
used `c788b978057efb7d016b896a0dbe7e092b0fa6a7`; those client paths were also
unchanged, but current server code is not claimed identical. In its 15-second
capture, 28 complete intel1 and 86 complete intel2 fsync handlers spent about
72% in flush/publication and 28% in DATA_COMMIT. One further intel2 handler
was censored. Sampling was every eighth entry per thread, capped at 32 entries
per thread. This is neither a full-window census nor a syscall-to-handler join.
The 72% includes queue drain, per-file lock, PUT and REPORT; it does not establish
which of the three proposals will help or how much time can be removed.

Historical measurement summary (not a gate for these three items):

| Host | Complete handlers | Handler p50/p95 ms | Flush+REPORT mean/p95 ms | DATA_COMMIT mean/p95 ms |
| --- | ---: | ---: | ---: | ---: |
| intel1 | 28 | 15.77 / 46.88 | 15.24 / 36.19 | 5.86 / 10.33 |
| intel2 | 86 | 18.73 / 32.96 | 14.98 / 27.99 | 5.71 / 9.43 |

Four TCP EFS members on intel1/intel2, 2+1, stock O3 source above; MariaDB
10.11.19, O_DIRECT, flush-at-commit=1, doublewrite ON, binlog OFF, 128 MiB
buffer pool. HammerDB on intel1 and sysbench on intel2 ran concurrently.
The shared workload lasted 904.172 s; the table covers only its bounded capture.
Purpose: locate fsync-handler time, not prove a proposed optimization. The
paired-capture analysis completed; all three new optimization gates are NOTRUN.

Procedure to repeat that attribution, with fresh actual PID/start/executable
hash verification before and after capture: use source and disassembly to
locate `efs_fuse_fsync_ino` entry/return and the entry/return (or validated call
sites for an inlined build) of `efs_append_flush_report` and DATA_COMMIT.
Pair monotonic timestamps within each handler by TID and invocation sequence;
reject unmatched/nested-invalid boundaries, retain censored counts. Calibrate
5 s, then capture 15 s, admit every eighth entry per TID with at most 32 admits
per TID. The original bpftrace invocation used `-p <actual-fuse-pid>` and a
27 s outer timeout with a 4 s kill grace; output was bounded to approximately
1 MiB. A separate 15 s `perf record --clockid mono --max-size 2M -p <db-pid>
-e syscalls:sys_enter_fdatasync -e syscalls:sys_exit_fdatasync -- sleep 15`
capture does not establish a syscall-to-handler join. Check probe placement,
return matching and output loss before using any timing. Commit the new
source-bound probe generator, parser and exact reproduction commands with the
measurement summary; this procedure alone is not a ready-to-run current probe.
Do not depend on private retained captures or old PIDs/offsets. Keep concise
summaries and reproduction steps under the current evidence policy, not raw
captures or copied stores as a permanent requirement of these rows. No evidence
is deleted by this documentation change.

### D88 benchmark and ownership dependency

December 7 follow-up review: the user's coordinator reports the `efs-bench`
D88 fix is awaiting handoff on `claude/k236-bench`. Source reviewed at branch
head `3c85ad9bebc3a80d5be9023c5a7365e83b4f3af7` (fix `7a5bd7417`): the
branch diff changes the bench, its test and its evidence page, not the mount's
write path. This is not a claim that the fix or the outstanding review points
are accepted or landed. The amd figures supplied by the fork are reported
results, not independently rerun here. No new host test was run for this review.

Coordinator, December 7: the fix landed as wave 307 (branch head `93384dbd5`, merge `659727270`). Since `3c85ad9be` the
branch removed the test's fixed sleep, releases on every held path (two leaks), checks the `--meta` creates with a
failing case, and prints the bench's session uuid. The baseline for K257 to K259 is the `efs-bench` of that merge.
A killed bench now keeps an unlinked file's space until its session is fenced (limits page).

The branch creates written files with a pending open, uploads/publishes them,
then releases that hold. This prevents a mount receiving cache rights while
the bench writes; it does not mean the bench itself acquired exclusive cache
rights. Required ownership work must survive all three optimizations.

- **Wait and rebaseline.** The existing K236/K171/K252 landing prerequisite
  includes the D88 bench disposition and its pending review. After landing,
  identify the actual bench/client binaries and repeat the baseline on the same
  corrected semantics as the candidate. The reported 4 KiB create ranges
  (2,620–3,053 versus 2,234–2,590 files/s) include an additional commit per file;
  they cannot be credited/debited to K257–K259. Record actual create, ownership,
  publication and release commit counts separately. Do not delete necessary
  ownership work to recover an unsafe earlier rate, or infer disk/fsync cost
  from amd's memory-backed-store comparison.
- **Choose the actual path.** `efs-bench` calls the client library directly;
  it is not a substitute for mounted POSIX writes/fsync/close. Use mounted
  ordinary-file drivers as the primary oracle for K257–K259; an optional bench
  comparison must state which functions it exercises. Count chunks per flush
  and per-file commits. A 4 KiB create shape cannot establish a K257 multi-batch
  win, and a create-rate drop does not establish a mount regression.
- **Explicit asynchronous states.** For every changed path, distinguish an
  unstarted request, active/unknown completion, confirmed create/PUT, publication
  and confirmed release. A timeout alone proves none of the later states.
  Cleanup must not use an inode/generation from an unfinished create, free state
  still referenced by a worker, release protection before publication, or lose
  the primary error when cleanup fails. These requirements complement the K-row
  tests; they do not direct these agents to fix `efs-bench` themselves.
- **Cover every changed caller and abnormal exit.** K236 owns the reported
  incomplete-create release and metadata-path hold leaks, the killed-bench
  question and the missing metadata-path failing case. Before using that bench,
  require its final source-bound disposition. No automatic session expiry is
  assumed: a killed bench may leave a hold. Observe a mount's `open`, `pread`,
  `pwrite` and `unlink`, and record actual returns/bytes and any operational
  recovery requirement rather than assume the file is inaccessible or add
  expiry inside an optimization. For each K, independently test its changed
  data/metadata and timeout/error callers, including ownership after failures.
- **State-based test synchronization.** Replace fixed-start sleeps in new K
  tests with observed ownership/phase transitions or deterministic latches and
  bounded waits. A sleep is neither proof that a hold exists nor proof of safe
  cleanup. Preserve existing test budgets; keep setup failures separate from
  the operation verdict. The fork's 0.7 s test sleep remains its review issue.

Shared step 0 owner: **unassigned; the coordinator assigns a session after the
Alpha 1.0 prerequisites land.** These documentation additions do not assign a
session, start a measurement, fix the bench or change release verdicts.

Implementation procedure for the assigned agent:

0. **One shared measurement before any optimization.** Wait until the
   coordinator confirms K236, K171 and K252 Alpha 1.0 work on `write.c` has
   landed; pin that integrated source and repeat the source review. Agree one
   bounded instrumentation run (including controlled ordinary-file phases)
   splitting dirty discovery, append/publication lock wait, worker queue wait,
   preparation/encoding, PUT and REPORT, with DATA_COMMIT separately retained.
   Count dirty chunks per flush, batches, entries examined, submitted/completed
   jobs and lock hold times. Separate wall-clock critical-path intervals from
   parallel job totals; do not sum overlapping waits or assume all 72% is
   removable. Inspect ordinary single-chunk, multi-batch and many-file shapes.
   Submit measurements and the count-based failing oracle for review before
   a source-work go for any of K257–K259. If an intervening Alpha 1.0 fix removed
   a proposed cost, record that finding instead of implementing it again.

1. Re-pin current devel and actual build identity; inspect the graph routes in
   the K row and actual source. Read AGENTS.md, the write-path/PUT lifecycle
   guides and applicable K171/K249 ownership contracts. Do not implement an
   already-landed optimization or infer runtime order from an absent graph edge.
2. Work on one K at a time in an isolated branch. All three touch `write.c`;
   coordinate ownership instead of editing it concurrently. Sequence (wave 1243, fable's review of Astra's second scope review, Dec 21):
   K257 rolling pipeline in 1.1; K258 discovery and K259 snapshot locks follow in 1.3 (D89, kept by D169); rebase and rerun
   affected gates after each integration. Keep independent baseline evidence.
3. After step 0 and source-work review, retain a baseline summary and write the ownership/lock/budget
   contract and deterministic failing performance oracle specified in the row.
   Distinguish queue wait, lock wait, preparation, PUT, REPORT and DATA_COMMIT;
   retain nested intervals without double counting. Instrumentation must be
   bounded, independently checked and absent/disabled in stock release builds.
4. Preserve current chunk geometry, encoding, wire/storage formats, deadlines,
   progress rules, 2+1, fsync/close errors and durability proofs. No new log,
   client data cache, compact spans, database detection or priority, larger
   queues, weakened sync settings or suppressed failures. Existing fragment
   parallelism, idle-first dispatch, per-inode locks and clean-file fast paths
   are already present. Do not remove the second flush pass without preserving
   its exact concurrent-write entry obligations. These are local changes to the
   existing design, not authorization to start A11-G (not in 1.1 by D169 (b); reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open) or broad consolidation.
5. Add a committed standalone ordinary-file reproducer using explicit
   `pwrite`/`fsync`/`close`/reopen/readback, controlled concurrency and seeded byte
   patterns. Cover single 4 KiB write+fsync; sequential multi-chunk writes;
   many files; same-file concurrent rewrites; bounded pressure/reclaim. Choose
   fixture sizes from actual capacity, keep below resource guards and record
   all parameters. Record metadata-group leader placement and mount location.
6. Compare stock baseline/candidate with identical compiler/options, topology,
   protection, filesystem, quota, cache limits and workloads on fresh fixtures.
   Run at least three matched repetitions per relevant shape; summarize every run.
   Predeclare duration, warmup, noise/regression bounds before candidate results;
   if baseline variance is too high, mark the conclusion inconclusive. Report
   throughput, fsync p50/p95/p99, CPU, memory, queue/lock waits, bytes/RPCs and
   error counts as applicable. A mechanism improvement alone is not a claim
   about MariaDB, NFS or release-wide speedup. No arbitrary promised percentage.
7. Discover current test commands with `python3 scripts/tests_for.py client/write`
   and `python3 scripts/tests_for.py client/efs_fuse.writeback`; build their
   prerequisites and run the affected commands, existing fault gates, new
   production-path regression tests and applicable ASan/UBSan/TSan checks.
   Use the repository test/sanitizer instructions, not invented target names.
   Graph/catalogue edges select tests, not proof that coverage exists.
8. Run mounted durability/recovery tests on distinct-host storage: acknowledge
   writes, restart/crash under existing supported fault methods, reopen and
   verify acknowledged contents plus correct failed/unknown outcomes. Keep
   partial-upload, overwrite/truncate, lost-reply and resource-error cases.
   Follow dependency-ordered client drain, unmount and owned-member shutdown;
   retain concise evidence summaries and reproduction steps under the current
   cleanup policy, with any temporary investigation hold explicitly assigned.
   No power-loss claim from a process-crash test. Missing coverage is NOTRUN.
9. Seek independent source/evidence review before closure. Commit concise
   source-bound results and runnable reproduction scripts, not raw captures.
   Record original failures, exact commands/config/binaries and remaining gates.
   Update the K row and status index, regenerate the K table, refresh/validate
   the canonical code graph for the implemented boundaries. Requalify the final
   combined candidate; per-branch PASS does not close the integrated release.

If an item cannot show safe, generally useful benefit, it stays OPEN for an
explicit release-scope decision. An agent cannot silently waive a user blocker,
convert a measurement gap to PASS or combine these with compact-span work.

## Purpose and release boundary

Alpha 1.1 makes the qualified alpha 1.0 behavior easier to understand, maintain
and extend. Its goal is fewer independently managed states and clearer ownership
at subsystem boundaries, while preserving correctness, durability, bounded
progress and simple operation. File splitting and reduced line counts alone do
not establish success.

Sequence: alpha 1.0 acceptance → alpha 1.1 consolidation and requalification →
alpha 1.2, 1.3 and 1.4 → alpha 2.0, then 3.0 and 4.0 under D38 (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21). This adds an intermediate release; it does
not redefine that ladder. Retain 2+1 data on 3, 4 and >4 nodes, the alpha 1.0
metadata placement/protection contract, simple startup and supported node addition,
and the alpha 1.0 feature/support matrix as actually released. No central service,
mandatory tuning file or new user-visible behavior selector is introduced.

The alpha 1.0 Stage 1 tasks AB–AX and Stage 3 P3-A–P3-F keep their present scope
and gates until the 1.0 cut. At the cut each gets one of three dispositions,
recorded on its checkbox: **closed** (measured, no change needed, or fixed and
gated in 1.0); **1.1 input** (a measured cost that was not fixed in 1.0 and
touches a boundary this plan consolidates — it enters the A11-A inventory as a
requirement on that slice, not as 1.0 debt); or **1.0 blocker** (it
demonstrated a correctness failure: it gets its K row and is fixed before the
cut). Nothing is deferred silently, and nothing is done twice: an AB–AX fix
that reshapes `write.c` publication, `raft_host.c` status or the buffer pool
before 1.1 consolidates those same paths is work paid for twice, so unmeasured
items in those paths wait for their measurement, and measured ones are fixed
where the fix is local and otherwise become 1.1 input. Any newly demonstrated
in-scope correctness bug is handled in its owning release gate, not postponed
because this plan prefers architectural cleanup.

The same rule applies to `agent/task-h-repair` (214 commits, +1,987/−404 lines
across 30 source files at this writing, IN PROGRESS, unmerged): it is
consolidation-shaped work (receipt replay, allocator reservation, finisher
batching, resync image requests, packed-read re-probe) grown out of one
finding. It is split, not merged whole: each correctness fix with a retained
failure lands in 1.0 on its own branch under the K rule; the refactors become
A11-B/A11-C input with their evidence pages, and the branch is retired once
both halves are accounted for.

Stage 1 cross-path due-diligence audits AY–BB retain their correctness-audit
acceptance gates in alpha 1.0; they are not unmeasured performance items that
automatically become 1.1 input. Broad restructuring discovered by those audits
belongs here, while demonstrated correctness defects remain 1.0 blockers.

## Why this work is needed

The graph identifies heavily connected paths, and source inspection shows that
`server_raft_host_report` and `report_dirty_ino_run` coordinate routing, sessions,
lane state, publication, receipts, storage authority and recovery. At the reviewed
source, `raft_host.c` is about 25,600 lines and `write.c` about 9,400. These sizes
are indicators of concentrated responsibility, not a complexity score or proof
that functions should move arbitrarily.

One write has several distinct facts: bytes accepted locally, an admitted upload,
fragments stored, metadata published, durability proven and cleanup permitted.
They need not become true at the same time. Several structures represent these
facts, and callers currently participate in transitions across subsystem boundaries.
Repairs have added valuable guards; consolidation must preserve those guards'
proofs while reducing duplicated coordination. Ordinary and packed data also have
separate implementations of similar buffer, I/O and durability work.

**Baseline at `cb1a6a434` (A11-A refines these; every slice is judged against
them).** `raft_host.c` 25,580 lines with 60 `h->mu` acquisition sites;
`write.c` 9,445, `inode_rpc.c` 3,832, `meta_apply.c` 10,862. Nine register
rows since Oct 23 are repairs to one surface, the client publication/REPORT/
receipt path and its server side (K13, K14, K38, K39, K40, K43, K47, W166, and
K32 as its performance face); that surface is where the alpha fixes landed and
where the next consolidation pays off first. A11-A records, for each operation
family: the number of call sites that decide completion or retry, the locks a
REPORT or a read takes end to end, and the number of distinct identities a
write carries (ticket, publication id, receipt, span base, epoch). Success is
those counts going down with the failure oracles unchanged.

The graph is navigation evidence only. It does not establish lock ownership,
happens-before, persistence ordering or complete callback coverage. Every proposed
boundary must be checked in source and exercised by tests.

## Scope and work packages

| ID | Work | Required artifact / acceptance |
| --- | --- | --- |
| A11-A | Inventory operation lifecycles and authority | Current-state diagrams and ownership tables for write/flush/fsync, read/visibility, truncate, packing/reclaim and shutdown/recovery; each linked to code and tests |
| A11-B | Consolidate write/publication ownership | One explicit coordinator contract per operation family, with immutable identities, transitions and completion obligations; callers stop duplicating retry/cleanup decisions |
| A11-C | Separate consensus hosting from operation orchestration | Reviewed interfaces between Raft admission/proof/persistence, metadata operations and background work; `raft_host.c` no longer acts as the implicit owner of every concern |
| A11-D | Consolidate equivalent storage mechanisms | Ordinary/packed I/O and durability responsibilities compared; shared primitives only where identity, ordering and failure guarantees match; differences explicitly retained |
| A11-E | Simplify client state and scheduling boundaries | Cache versus authority rules, buffer/index lifetime, publication ownership and wait/budget ownership explicit; remove duplicated state only with a replacement invariant |
| A11-F | Remove superseded machinery and qualify the integrated result | Obsolete paths/configuration removed, current-format docs/tests reconciled, graph rebuilt, full acceptance evidence retained |

### A11-A: establish the model before changing the implementation

For each operation record: who owns its memory, who may advance its state, what
identifier survives retries, which metadata group or storage fact is authoritative,
what locks and ordering are required, when a reply may be sent, and who completes
or cleans up after interruption. Include cross-group operations and all failure
exits, not only the successful path.

The write model must distinguish at least these facts; they are not one global
linear sequence shared by every path:

| Fact | Authority that the model must name |
| --- | --- |
| Local bytes accepted / dirty | Client operation and buffer owner; not durable publication |
| Upload admitted | Exact ticket and live session authority |
| Fragment stored | Exact object, holder and storage completion state |
| Metadata published / visible | Committed publication and its identity/receipt semantics |
| fsync satisfied | Required fragment durability proofs and matching boot/epoch authority |
| Retired / reclaimable | Terminal metadata/session/ledger authority; not an absent reply |

Packing, partial writes, failed replies, truncation and recovery can create branches
or obligations between these facts. Keep their necessary identities distinct; a
single lifecycle model does not mean replacing all epochs/tickets with one counter.
Choose the first bounded slice from this inventory, with a retained failure oracle
and measurable ownership reduction. No whole-system rewrite is prescribed.

### A11-B/C: define interfaces around authority and completion

A metadata operation should request a proof or proposal through a narrow contract,
not reproduce Raft routing, persistence and apply-wait rules. The contract names
what it proves, its lifetime and invalidation conditions. Raft continues to own
term/log/configuration rules and durability ordering. Operation modules own their
business state machines and immutable retry identities.

A client publication coordinator should own the outcome and remaining obligations
of that publication. Cache eviction, timers, RPC wrappers and callers must not each
infer whether the same operation is complete. An ambiguous result remains
ambiguous until its authority resolves it; a missing receipt is not an abort.
Separate bytes stored, visibility, durability and cleanup in the API results.

Start with behavior-preserving boundaries and executable contracts. Remove a
redundant check only after demonstrating that another proof covers the same scope,
term, identity and ordering. Moving code without changing ownership is an
intermediate mechanical step, not completion of A11-B or A11-C.

### A11-D/E: share mechanisms without erasing distinct guarantees

Compare ordinary and packed storage paths for identity validation, aligned I/O,
namespace durability, retry handling, quota and reclamation. Reuse validated
primitives where the contracts match. Do not force segment publication/ledger
semantics into ordinary ticket semantics simply to share code.

For the client, inventory authoritative records versus reproducible caches and
indexes. Each buffer, cache entry, ticket and pending completion needs one explicit
lifetime owner, with documented transfer rules. Preserve aggregate memory bounds,
read/drain headroom, fairness and per-operation deadlines across handoffs. Prefer
one completion mechanism per equivalent wait condition; no universal queue or
mount-wide lock that serializes unrelated operations.

### A11-F: delete replaced paths and reconcile documentation

Land one current behavior for each supported operation. Remove obsolete adapters,
state fields, flags and test branches after their replacements pass the gates.
Temporary development scaffolding must have a removal condition and cannot become
a shipped A/B mode. Tests for real historical failures remain as regression tests
against the current implementation; do not delete them merely because the old
function or field has gone away.

No backwards compatibility work: no old format decoders, retained-store migration,
mixed-build clusters or downgrade matrix. If a format change is justified, use a
fresh-format qualification cluster and fail closed on unsupported data. This plan
authorizes neither destruction of a particular cluster nor erasure of failed
investigation evidence.

## Proposed first slices (the user picks the order; record it as a D row)

1. **Client publication coordinator** (A11-B, A11-E): one owner for a REPORT's
   outcome and remaining obligations — retry identity, receipt resolution,
   stale-span replay, unit abort, degraded marks — where today `write.c`,
   `inode_rpc.c`, the dcache and the K38/K39/K40/K43 repairs each infer
   completion. Oracles that must keep failing on the old code and passing on
   the new: `test_k38_shared_chunk_pressure.py`, `test_pub_unit_forward_abort.py`,
   `test_k43_coordinator_kill.py`, `test_get_integrity.py`, `test_report_stepdown.py`,
   the K35 fsync-degraded and W166 tests. AM, AN, AV and the receipt half of
   `task-h-repair` are inputs.
2. **Management and status off the consensus path** (A11-C): `server_raft_host_status`,
   the retired-replica routing of K44, `raft-mkfs`/`raft-resync` handling and the
   W130/W165 halt behavior behind one narrow interface, with AF's published
   snapshot as the mechanism if its measurement justifies it. Oracles: the K44
   sweep test, `test_w130_dir_fault.py`, `test_k33_*`, `leader_placement.py`.
3. **Storage path unification** (A11-D): ordinary and packed fragment I/O,
   tails, directory barriers and placement (K37, K41, AP, AQ, AR inputs) over
   one validated primitive set, differences kept explicit.
4. **Client buffer and wait ownership** (A11-E): bufpool, chunk map, demand-read
   and PUT-window waits (AG, AH, AS, AT inputs) with one lifetime owner per
   object and one completion mechanism per wait condition.

Slice 1 first: it is the surface with the most repairs and the most retained
failure oracles, so its before/after is the most measurable.

## Qualification cost per slice

A slice that changes no wire or on-disk format is qualified by the loopback gate
(`make test-all`, sanitizers) plus the live gates its oracles name; the full
support matrix (D45 topologies: orcd-test in the 3/4/5/13-storage-host shapes,
TCP and RDMA) runs **once**, on the integrated 1.1 candidate, with the alpha 1.0
qualification driver and matrix unchanged. A slice that does change a format
adds a fresh-format run of the affected gates on one real-host shape before it
merges. This keeps 1.1 at one campaign, not one per slice.

## Execution and validation

1. **Freeze the baseline.** Record the released alpha 1.0 source/build, support
   matrix, effective settings, known limitations, test results and reproducible
   representative workloads. Record earlier failures separately from later PASS.
2. **Review one boundary.** Supply before/after ownership and state diagrams,
   API contracts, affected callers, lock/persistence ordering and failure cases.
   Select metrics and acceptance bounds before implementation or timing.
3. **Change one coherent slice.** Preserve external semantics, add focused
   regression/interleaving tests, and remove the superseded mechanism when safe.
   Avoid simultaneous unrelated protocol, scheduler and storage rewrites.
4. **Qualify the slice and integration.** Run relevant native and sanitizer tests,
   deterministic faults and live gates, then the full released support matrix.
   A model or extracted-C test does not substitute for transport/cluster evidence.
5. **Measure and record.** Compare matching workloads, load and hardware; retain
   raw logs/captures externally with manifests, hashes and commands. Rebuild and
   validate the graph, update architecture and status, and identify remaining
   responsibilities before selecting the next slice.

Required failure cases include lost replies before/after acceptance, duplicate
requests, leader change, session revoke, partial publication, timeout during
persistence, process crash/restart, truncated/corrupt records, quota/memory
pressure and shutdown with work in flight. Preserve existing recovery/protection
limits: process-crash qualification does not establish power-loss acceptance.
Do not manufacture PASS by changing timeouts, weakening workloads or dropping
failed cases. Old/new code comparisons use separate suitable fixtures; no
mixed-build running cluster is required.

## Alpha 1.1 exit checklist

- [ ] User-blocking K257 (K258 and K259 are 1.3 since wave 535, (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21)) meets its implementation, safety,
  before/after and independent-review gates on the final integrated source.
  Each remains OPEN until its evidence is accepted; explicit scope decisions
  are required for any deferral. These are separate from compact-span A11-G, which is not in 1.1 by D169 (b); reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open (wave 1243, fable's review of Astra's second scope review, Dec 21).

- [ ] [K260](k/K260.md), measured first (D169, wave 1241): a write-speed gain beyond the spread with its red-before, or a recorded scope decision. ~~[K261](k/K261.md) and [K274](k/K274.md)~~ are not 1.1 exit items (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21). Were moved here by
  [D95](decisions.md#d95--k260-k261-and-k274-move-to-alpha-11-user-dec-9): each shows a write-speed gain beyond the
  spread with its red-before, or gets a recorded scope decision.

- [ ] ~~Automatic fencing of a silent session~~: alpha 1.2 by D157 ([K402](k/K402.md) says so) (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21). Was: automatic fencing of a silent session (design at tag `archive/k129-auto-fence`), the fix
  [D103](decisions.md#d103--k294-is-the-published-limit-p25-kept-d102-withdrawn-automatic-fencing-goes-to-alpha-11-delegated-by-the-user-to-fable-questions-dec-10) defers for [K294](k/K294.md), P25 and [K129](k/K129.md): built, or a recorded scope decision.

- [ ] ~~Proposed A11-G compact-span work~~: not in 1.1 by D169 (b); reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open (wave 1243, fable's review of Astra's second scope review, Dec 21). Was: proposed A11-G compact-span work has an explicit scope decision and, if
  included, satisfies its [G0–G6 gates](alpha-1.1-compact-span-gate.md). Deferral
  requires a recorded release-scope decision; it is not a PASS or waiver of A11-A–F.
- [ ] A11-A through A11-F complete, with every listed lifecycle and authority
  boundary documented and linked to executable coverage.
- [ ] Before/after review shows removed duplicate ownership/transitions, not just
  fewer lines or moved files. Remaining cross-boundary dependencies are explained.
- [ ] Current-format code has no superseded production path or new A/B selector;
  fresh-format changes and operational instructions are explicit where applicable.
- [ ] Alpha 1.0 behavior/support matrix requalified on the final integrated
  candidate, including 3, 4 and >4 nodes and the supported transports/features.
  Known limitations and unresolved failures retain their actual status.
- [ ] Full test suite and applicable sanitizers pass; live exact-payload,
  publication/durability, recovery, degraded operation and clean-stop gates meet
  the released contracts. Missing environment coverage is NOTRUN, not PASS.
- [ ] Matched baseline comparisons cover throughput, p95/p99 latency, CPU,
  memory, RPC/proof counts, disk bytes/barriers and wakeups where affected.
  Bounds agreed before each change are met; no unexamined small-workload regression.
- [ ] Every AB–AX and P3 item carries its 1.0-cut disposition (closed, 1.1 input,
  or 1.0 blocker) and every 1.1 input is traceable to the slice that consumed it;
  `agent/task-h-repair` is split and retired as described above.
- [ ] Each new boundary has its contract and oracle links in the code graph
  (`sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`), and
  A11-A's diagrams cite `graphify path` output plus source lines, so the model
  is reproducible from the tree.
- [ ] Architecture, runbooks, status and graph describe the final implementation;
  retained evidence supports an explicit release decision. Tag/merge/push and
  deployment are separate actions, not outcomes of this planning document.

Broader metadata distribution, 2+2 protection, new removal/rebalancing features
and new storage/transport backends are outside this consolidation scope. They
remain in their existing roadmap/decision items. Alpha 1.1 prepares clearer
extension points for them without implementing speculative compatibility layers.

## Candidates from 1.0 decisions

- K256 measurement (fable, Dec 20, wave 1233): create rate by metadata-leader placement over RDMA, without other runs on the hosts; physical hosts only, both leaders and the mount's member recorded per run. Not a gate test; the fix is VERIFIED on test_raft at d6c2a095ec2a.
- K106 / K401: hedge reads to the other fragments before the 5 s mark a stopped member gets, so a read() does not pause about 5 s once when one of three members stops answering without closing its connections. Starting data: Astra's K401 run, about 4.9 s (instrumented build on devel eb34b7428), 2.4 s with the K401 hint. A candidate, not a commitment.
- (alpha 1.2 by D157, (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21)) K388 range layer (claude/k388-1.0, 6f51890cf; bundle efs-bundles/k388-1.0-6f51890cf.bundle, branch kept): moved from 1.0 by fable's ruling (wave 1059). It lands with P.1 and P.2 as one feature, after these review findings are resolved (answers on claude/k388-design-20261217, 769e0df34). Claim 2 is a design defect to resolve first: a publication applied in the lane group is validated against inode-group state, with nothing ordering the two, so replicas and replay can disagree. Claims to fix first: 1 (a second TAKE fails PROTO, inode_rpc.c:2569), 3 (STATUS/RETIRE with nspan), 4 (a span read before the length check; branch only), 5 (range keys never purged), 6 (release_asked releases i+1 times), 7 (a process-wide sequence), 9 (overflow in efs_publication_file_span), 10 (nspan 0 skips the range check). Claim 8 (SESS_RANGE group check) is unverified. The client write path must call it, which is not on the branch; about 12 working days to a merge request was estimated in 1.0 terms.
- (alpha 1.2 by D157, (wave 1239, fable's review of Astra's 1.1-1.4 scope feedback, Dec 21)) K388 P.2 / [D154](decisions.md): first-share ordering of overlapping writes from two mounts, by option B (reply dispatcher with a deadline, deferred completion in the recall watcher, quiesce() bounded by the per-call budget). A commitment for 1.2. Depends on K329 (a)+(b) landing first and on K417's outcome for the wait budget; conditions on K388's row (wave 1048).
- K414 / [D153](decisions.md): a mount option to keep retrying start-up past the 35 s bound when no member is ready. A candidate, not a commitment.
