# Alpha 1.1 — compact span payload gate proposal

**Status (D169, Dec 21): not in 1.1; reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open.**

**December 6, 2026. Status: PROPOSED / OPEN. Implementation and runtime
qualification: NOTRUN.** Documentation only; no product change, build, deployment,
benchmark or failure-evidence cleanup is authorized by this page.

[Alpha 1.1 owner](alpha-1.1-consolidation.md) ·
[Source investigation and flow chart](../how-it-works/compact-span-payload-design.md) ·
[Original amplification proposal](../how-it-works/io-amplification-proposal.md)

## Release summary

Propose **A11-G: compact immutable span payloads** for Alpha 1.1. Keep the
128 KiB logical chunk and existing 2+1 protection, but encode and store only an
eligible changed byte range instead of a full chunk image. Preserve POSIX
visibility, holes, truncate semantics, retry identity, recovery and the existing
`fsync()` durability proof. Full base images and smaller span objects coexist in
one current format; this is not support for two logical chunk sizes.

This builds on EFS's existing immutable spans rather than introducing another
data log or a persistent client cache. Expected benefit is fewer network and
storage bytes for eligible small overwrites. It does not promise fewer fsync
barriers, a particular SQL speedup or proportional NVMe lifetime improvement.
Repeated overlapping writes may still fold into full images.

Add this work to Alpha 1.1's storage/client boundary work (A11-D/E), using A11-A
for authority inventory and A11-F for integration. It is a deliberate physical
representation change, not merely file reorganization. It neither waives Alpha
1.0 blockers nor replaces A11-A–F. The existing consolidation order remains;
this page does not select a new first implementation slice. Product implementation
still requires a separate instruction.

## Problem and source basis

Investigation source: `e25da8d36aed59a4dda7c6bb8a5ac35810b954a2`.
Documentation corrections: `69b129c0c` and design/diagram `e3454432f`.
No candidate source or binary exists. A future gate must pin its actual baseline
and candidate; these inspection commits are not runtime qualification.

Today `dcache_put_now_budgeted` in `src/client/write.c` encodes a full chunk even
when metadata records a smaller span. Server storage pads to the export fragment
length, and reads expect full images. Shortening a PUT message alone is therefore
insufficient. The linked investigation records the inspected functions and
limitations; recheck them against the implementation baseline.

For a span of L bytes, the proposed fragment payload is
`F = round_up(ceil(L / 2), 4096)`. Encode 2F bytes with deterministic padding;
store two data fragments and one parity fragment. Each retains the existing
4 KiB integrity tail. The file never exposes padding.

| Eligible write, contained in one logical chunk | Current full-image storage | Proposed storage | Reduction |
| --- | --- | --- | --- |
| 16 KiB | 3 × (64 + 4) = 204 KiB | 3 × (8 + 4) = 36 KiB | 82.4% |
| 23 KiB | 204 KiB | 3 × (12 + 4) = 48 KiB | 76.5% |
| 113 KiB | 204 KiB | 3 × (60 + 4) = 192 KiB | 5.9% |

These are object-layout examples, not measured device writes. They exclude
metadata, filesystem journaling, allocation, retries, folds, reclamation and
SSD-internal amplification. A boundary-crossing write is split by existing
logical chunk boundaries; each piece is evaluated independently.

## Scope and implementation boundaries

Stage A is the proposed Alpha 1.1 deliverable:

- Keep current span eligibility, dirty-range collection, base GET/merge behavior,
  eight-entry chain bound, overlap fallback and fold rules.
- Encode eligible spans compactly. Retain full images for bases and existing
  fallback paths. Do not split a multi-range publication into new operations.
- Separate logical offset/visible range from immutable original payload length,
  padded length, fragment geometry, encoding kind and object identity.
- Carry and validate that descriptor through tickets, publication metadata, wire
  messages, row/snapshot codecs, replay and authoritative read views. A compact
  first PUT must never redefine the export's logical chunk size.
- Update upload, aligned storage/integrity-tail handling, GET, overlay decoding,
  rebuild, recovery scanning and physical-byte/quota accounting together.
- Preserve geometry when truncate clips visible length. Preserve exact observed
  base/span proof for folds and durable authority for object retirement/GC.
- Remove superseded assumptions and temporary development selectors after review;
  document the one shipped representation and its full-image/compact object kinds.

Stage B, **outside this gate**, is avoiding base reads when a compact span can be
selected safely before merge. Also excluded: a new data log, client-SSD authority,
in-place parity updates, new span-overlap rules, new caches, new protection schemes,
larger deadlines, relaxed database durability or unrelated scheduler rewrites.

Use freshly formatted qualification clusters. No old-format migration,
mixed-version operation, downgrade or legacy decoder work. Unsupported formats
must fail clearly. This does not authorize deleting retained test fixtures.

## Non-negotiable durability and correctness contract

`write()` acceptance, fragment PUT, REPORT publication and successful `fsync()`
are distinct facts. Preserve their existing contracts:

1. Immutable admission, file/object identity, generation and checksums bind both
   the logical range and physical payload. Retries cannot change an object's bytes.
2. Publication retains ordering, atomic visibility, epochs, session fencing and
   exact retry/receipt authority; a missing reply is not proof of abort.
3. `fsync()` succeeds only after the existing fragment COMMIT proof for the correct
   member incarnations and sequence/root/barrier positions. PUT or `O_DIRECT`
   success alone is insufficient.
4. Retain the existing degraded policy: at least two proven durable fragments
   plus the required durable mark for the non-durable third. If proof cannot be
   established, return the existing error and retain unresolved obligations.
5. Missing/corrupt live data is an error, never a manufactured hole. Real holes
   read as zeros; truncation/extension cannot resurrect masked bytes or expose padding.
6. Rebuild and reopen preserve exact contents. Old objects are reclaimed only
   through existing retirement/liveness authority, not because a new PUT finished.

## Proposed acceptance gates

Every row is **NOTRUN**. Gate design completion is not a runtime PASS. Exact
commands, test selectors, fixture recipes and evidence destinations must be
committed before execution; the following is a required campaign, not a claim
that a runnable campaign already exists.

| Gate | Required evidence and pass condition |
| --- | --- |
| G0 — design and baseline freeze | Reviewed field/authority inventory across all producers, consumers, codecs, recovery and simulator equivalents; current/proposed flow charts; exact baseline/candidate source and builds; agreed measurement bounds and supported matrix. No unresolved geometry or durability ownership question. |
| G1 — object geometry and I/O | Round-trip 1/4095/4096/4097 bytes, 16/23/113 KiB and near-boundary ranges; nonzero logical offsets; all fragment pairs; full images and compact spans in the same file; exact padded length/tail/hash. Reject overflow, wrong profile/identity/length, truncated records and corrupt padding. Actual server path must demonstrate compact stored bytes without redefining export geometry. |
| G2 — POSIX and publication | Same-file disjoint/overlapping writers, own pending writes, lost PUT/REPORT replies, duplicate replay, stale generations, whole-image plus patch, full chains and packed transitions. Sparse files, boundary crossings, truncate clipping, shrink/extend, tombstones and read-after-fsync match an independent byte model. No torn publication or fabricated zeros. |
| G3 — durability and recovery | Applicable K35/K110 and retained publication/fencing failure oracles; crash before/after PUT, REPORT and COMMIT, member reboot, leader change, one/two unavailable members and crash during fold/retirement. Every acknowledged durable write survives permitted recovery. Unprovable outcomes remain explicit errors/UNKNOWN; no loss relabeled as a timeout. Power-loss claims require power-loss evidence. |
| G4 — bounds, repair and lifecycle | Reopen stores/snapshots, repair every fragment role, preserve clipped-span geometry, safe orphan/GC and accurate physical accounting. Exercise ENOSPC, quota/memory pressure, cancellation and shutdown in flight. No leaked owned processes, mounts or unbounded queues; pre/post independent closure. |
| G5 — amplification and regression | Matched baseline/candidate trials with identical durable workload/configuration, capacity headroom and real network placement. Measure eligible spans/folds, logical bytes, payload/tail bytes, network/base GETs, metadata/device writes, flushes, throughput and p95/p99 latency. Meet predeclared bounds; include drain and background work rather than stopping accounting at foreground completion. |
| G6 — database and integrated release | Matched MariaDB HammerDB and sysbench workloads with unchanged durable settings, concurrency and database size. Separate baseline, steady-state and fault runs; one-hour rotation with one node down 5 minutes then restored/up at least 5 minutes and catch-up/full protection before another kill. Track attempts/commit/ACK/outcomes, reconcile, reopen the same datadir and verify contents; no unresolved ACK loss or unexplained consistency mismatch. Then complete inherited Alpha 1.1 integrated support matrix, sanitizers and endurance gates on the final source. |

For G6, run across physical hosts (including the existing four-member Intel
network topology where available), not solely loopback. A one-node process kill
is not a whole-host failure test. Supported 3/4/>4-member and transport coverage
remains owned by the existing Alpha 1.1 matrix. Record resource/unsupported gaps
as NOTRUN or SKIP, never silently count them as PASS.

### Proposed measurement bounds for G0 review

These are proposed release criteria, not measured results or approved performance
promises. Freeze them before coding/timing; do not relax them after seeing a run.

- Deterministic eligible-span cases must produce the calculated object lengths
  above, including all three tails. Large/fallback writes retain full-image semantics.
- On a preselected sustained small-overwrite workload, reduce aggregate server
  block-device write bytes per acknowledged logical byte by **at least 20%** versus
  baseline, including a common drain/reclamation window. Report workload logical
  bytes separately from SQL transaction counts and preserve raw counter definitions.
- For the selected database, full-chunk sequential and read-heavy workloads,
  propose no more than **5% throughput regression** or **10% p99 latency regression**,
  at equal concurrency/durability and with CPU, memory, flushes and all failures shown.
- Use at least three matched trials per performance workload with controlled
  starting state and declared cache conditions; report every trial and variability.
  Inconclusive noise requires more evidence or an explicit release decision, not
  cherry-picking. Fault-run latency is reported separately from steady-state bounds.
- Durability and integrity have **zero tolerance** for acknowledged data loss,
  silent corruption or successful fsync without proof. A faster failed run does
  not pass. Existing unresolved failures stay visible even if the candidate passes.

These thresholds test whether the added representation complexity buys material
benefit. Compact object geometry alone cannot demonstrate the 20% device-write
target: repeated page overwrites may fold, and flush/metadata costs may dominate.
If the gain is absent, defer or redesign A11-G rather than declaring the arithmetic
a benchmark result. No fixed SQL speedup or SSD wear reduction is a release promise.

## Delivery sequence and evidence

1. Review G0 and inventory current fixed-length assumptions against a frozen source.
2. Implement one coherent format/storage/read/repair slice in an isolated branch,
   with focused regression tests and no unrelated behavior changes.
3. Pass G1–G4 and code review before performance claims; satisfy the existing
   fresh-format real-host pre-merge requirement.
4. Run G5/G6 against exact builds. Keep fail/timeout/unknown records, database
   reconciliations, reopen receipts, source/config/build hashes, resource closures
   and raw captures outside Git with manifests. Commit concise reproducible summaries.
5. Review final integrated source, update architecture/runbooks/status and graph,
   and make an explicit Alpha 1.1 release decision. Merge/tag/deployment are separate
   actions; none is implied by this proposal.

Planning estimate only: 2–4 working days for a reviewable first implementation and
another 2–4 for validation, potentially longer when failure testing exposes defects.
This is not a delivery guarantee; long-running gates and required environments
control the actual acceptance date.

## Exit decision

- **Accept A11-G:** all mandatory gates satisfy the reviewed criteria on the exact
  integrated source, all failures have dispositions, and evidence supports the
  measured benefit without weakening durability or support requirements.
- **Hold:** any missing gate, unresolved correctness result or unreliable comparison.
- **Defer:** compact geometry works but material benefit is not established, or
  required complexity is not justified. Record an explicit scope decision; do not
  silently waive the proposed Alpha 1.1 gate or relabel it PASS.

Current decision: **PROPOSAL ONLY; implementation and all runtime gates NOTRUN.**
