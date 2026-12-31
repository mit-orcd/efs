# Current-design EFS performance investigation

Date: 2026-12-06. Status: **PROPOSED; investigation authorized; implementation
and new runtime/performance qualification NOTRUN.** The user requires review of
findings before changing product code. This campaign is for generally useful
filesystem improvements, not database-specific optimization.

## December 7 disposition of the write-publication review

The user made [K257](../k/K257.md), [K258](../k/K258.md) and [K259](../k/K259.md)
blocking requirements for Alpha 1.2 (D123; was 1.1): rolling uploads, per-inode dirty discovery
and shorter publication-snapshot locks. Their implementation instructions and
[shared evidence contract](../alpha-1.1-consolidation.md#k257k259-write-publication-blockers)
are authoritative. This release assignment does not import compact spans or
other format changes into these local improvements. All three are OPEN;
individual benefit remains unmeasured and product implementation NOTRUN.

## Objective and release boundary

Target better performance than the measured synchronous NFS baseline while
preserving current POSIX semantics, 2+1 protection, durability and failure
handling. MariaDB is a motivating workload and regression case, not a special
product path or the only acceptance workload. Success is an objective, not a
forecast or existing release verdict. Alpha 1.0 blockers remain unchanged.

Keep current chunk geometry, full-image storage, publication and durability
proofs. Exclude Alpha 1.1 compact spans (A11-G), new data logs or client caches,
storage/wire format changes, and A11-B–F subsystem consolidation. A candidate
requiring those changes is reported as out of scope, never silently imported.
See [Alpha 1.1 boundaries](../alpha-1.1-consolidation.md) and the separate
[compact-span proposal](../alpha-1.1-compact-span-gate.md).

No application-name, executable, file-extension, SQL/redo/page-format detection;
no database-specific bypass, preferred queue or hidden tuning preset. Do not move
redo or doublewrite files to local storage, change database buffering/durability,
reduce protection, extend deadlines, suppress failures or acknowledge fsync early.
A valid optimization follows generic properties such as immutable object identity,
dirty ranges, concurrency, ordering and already-established durability.

## Existing evidence and its limits

Historical database benchmark/profile source:
`9ade1e880f5f31cc0a9ee6cf61b07ce044a9e03c`. Proposal source review baseline:
`86a7ac37a993ec0e2d424e28ba1ba256a6113115` (includes documentation commits).
This document introduces no new build or runtime result. Re-pin current source
and actual binaries before any later experiment; do not ascribe the older profile
to current code. Client wait/publication fixes have landed since that profile.

| Historical metric | EFS | NFS 4.2 | NFS / EFS throughput |
| --- | ---: | ---: | ---: |
| HammerDB NOPM | 1,065 | 4,336 | 4.07x |
| sysbench TPS | 73.30 | 199.54 | 2.72x |
| sysbench p95 milliseconds | 147.61 | 99.33 | Not a throughput ratio |

EFS used four members on intel1/intel2 with 2+1 protection; the NFS baseline used
intel2 XFS/NVMe and intel1's existing synchronous NFS 4.2 mount, hard/TCP,
nconnect=16 (16 transports verified), 1 MiB rsize/wsize. Both NFS databases and
drivers ran on intel1; historical EFS/local runs split them across both hosts.
These are single runs at different times, with different backing paths and
protection. They are not an isolated storage-only or equivalent-resilience test.

Both database settings retained flush-at-commit=1, doublewrite=ON, O_DIRECT,
binlog off and 128 MiB buffer pools. Workloads were HammerDB 6.1.1 with four
warehouses/four active users and sysbench 1.0.20 with four 25,000-row tables/four
threads, five-minute warmup and seventeen-minute driver reporting windows with
about fifteen minutes of common measured overlap. NFS consistency and same-datadir
reopen passed. Historical local checker FAIL and one unclassified ignored SQL
error remain failures; no comparison may erase them. NFS has no node-loss or
power-loss qualification from this baseline.

The aligned EFS profile reported cross-layer proxies of 6.51x fragment-write
bytes versus InnoDB data writes, 20.20x fragment-read bytes versus InnoDB data
reads and 31.13x device-wide flush counts versus InnoDB data fsyncs. Requested
write lengths include errors; SQL counters omit some I/O; block counters include
other activity. Overlapping layers must not be added. These are neither physical
NVMe wear nor attributable per-commit amplification factors. Dirty-cache pressure
and slow flush samples motivate investigation; sampled waits and thresholded
slow logs are not a complete critical-path census. Fragment/RPC errors remain
unclassified. NFS server during-run telemetry was unavailable.

## Protection versus small-write amplification

A full 128 KiB logical image produces 192 KiB of 2+1 payload plus three 4 KiB
integrity tails: 204 KiB, before metadata, filesystem and device overhead.
Parity alone adds 50% payload bytes, not a known 50% latency cost. Fragment
parallelism, publication and durable completion also matter. No measured percentage
of the SQL throughput gap can currently be assigned to protection.

A 16 KiB overwrite represented as that full image still produces 204 KiB. The
separate compact-span design proposes 36 KiB for an eligible span, about 82%
fewer object bytes, not 82% less transaction time. If the accelerated fraction f
of elapsed work became 204/36 times faster, the illustrative speedup would be
1 / (1 - f + f * 36/204): 1.26x at f=25%, 1.70x at 50%, 2.62x at 75%.
Matching the historical gaps would require roughly 92% (HammerDB) or 77%
(sysbench) affected time in this optimistic model. Eligibility/folds and those
fractions are unmeasured; base reads and barriers remain. Compact spans are
excluded from this campaign, not counted as expected gains.

## Investigation sequence and review checkpoint

1. Start from retained source-bound evidence and graph-guided source inspection.
   Compare the profiled source with current devel and identify already-fixed paths.
   Preserve all raw evidence and fixtures; no pruning or rewriting old verdicts.
2. Trace generic write/pwrite, flush, fsync/fdatasync and close obligations through
   dirty-slot selection, old-data reads, fragment PUT, REPORT, DATA_COMMIT,
   server persistence and completion. Record lock/queue owners, wake conditions,
   budgets, error retention, object generation, root sequence and member incarnation.
3. Inspect dirty-cache pressure, unrelated-slot waiting, repeated preparation or
   reads of the same immutable version, cache eviction, retries, and serialization.
   Separate waiting required for coherence from unnecessary waiting; distinguish
   a whole-operation barrier from a per-object dependency.
4. Inspect existing persistence batching, barriers, directory ancestry caching,
   WAL/KV/marker ordering and background reclaim interference. Client COMMIT
   requests already run in parallel; existing batching and durability hints must
   be understood before suggesting replacements. Never delete a barrier merely
   because a neighboring fsync returned or a directory name was seen previously.
5. Return a ranked evidence report and STOP for parent review before product code
   changes. For every candidate state: observed fact versus hypothesis, exact
   source lines/path, generic mechanism, safety proof, measurable expected benefit,
   counterexample, affected tests, and the smallest discriminating experiment.
   Include a counter-evidence section and explain why each candidate benefits
   non-database workloads. If nothing is demonstrated, say so.

This stage permits source/evidence analysis and bounded read-only checks. It does
not launch new workloads, modify/deploy EFS or shared services, remount NFS, enable
faults, install packages, or tune durability. If retained evidence is insufficient,
prepare a concrete bounded capture plan with source/build, topology, commands,
resource/log caps, overhead control, deadlines and exact cleanup for review.
No speculative benchmark repetition. Diagnostic scripts are separate artifacts;
any required product instrumentation also waits for review.

## Candidate priorities, conditional on evidence

| Priority | Candidate | Non-negotiable boundary |
| --- | --- | --- |
| 1 | Remove unnecessary dirty-cache waits or repeated preparation | Exact version, concurrent-writer ordering, errors and pending ownership retained |
| 2 | Improve use of existing durability batching; remove proven duplicate work | Every acknowledged fsync retains exact data and metadata durability proof |
| 3 | Avoid duplicate reads using existing operation/cache state | Generation, truncate, fence and peer-writer checks retained; no new cache authority |
| 4 | Remove measured serialization in existing worker/RPC queues | Bounded memory/queues, unchanged deadlines, no starvation or early ACK |
| 5 | Reduce foreground interference from existing background work | Safe reclamation, bounded backlog, sustained accounting including final drain |

A new general mechanism or major ownership refactor is not a small optimization
merely because its motivating benchmark is slow. Review release scope explicitly.
Preserve K35/K110 exact-object/member-incarnation/root/barrier proof, current
publication ordering and degraded-mark obligations. Keep both data and namespace
crash durability and all error propagation; O_DIRECT is not fsync completion.

## General-usability acceptance and future measurement

For each candidate select the relevant generic tests before coding: small-file
create/write/fsync/rename/unlink; sequential append with sync; aligned/unaligned
4/16/64/128 KiB random overwrite of ordinary files; larger sequential reads/writes;
concurrent disjoint and overlapping writers; read-after-fsync; sparse/truncate;
and mixed foreground/background traffic. Include one and multiple clients,
low/high concurrency and cache-fitting versus cache-exceeding working sets.
Actual recipes must name size, quota, concurrency, sync cadence, duration and
oracles. Do not equate a single fsync microbenchmark with a general improvement.

Run matched current EFS/NFS database comparisons with identical driver placement,
workload, memory, warmup and timing; at least three paired runs in alternating
order. Use unprofiled acceptance runs, retain all trials and report variation.
The proposed database target is >=10% better median throughput than matched NFS
on BOTH workloads, with no worse measured p95/p99 latency. Historical reference
numbers imply about 4,770 NOPM and 219.5 TPS; matched new runs set the real targets.
Missing latency data makes the latency gate NOTRUN, never assumed PASS.

General-use acceptance also requires a demonstrated improvement outside databases
and no material regression across affected generic workloads. Proposed bounds
are no >5% throughput or >10% p99 regression, with repeat/noise criteria agreed
before each experiment. A narrow benefit must be described narrowly; no blanket
faster-filesystem claim. Report physical/network bytes, barriers, CPU, memory,
queue/backlog peaks, foreground latency and post-run drain, not only SQL rates.

Correctness gates include exact acknowledged-byte reconciliation, fsync failures,
lost replies, concurrent writers/truncate, node loss/restore, recovery and
same-store reopen, applicable sanitizer/native tests and complete owned-resource
closure. Preserve unknown operations until reconciled. Process kill does not
prove host/power-loss durability. Existing broader release gates remain owed.
If measured removable costs cannot plausibly close the gap, report that outcome;
do not weaken the contract or quietly import Alpha 1.1 work.

## Evidence locations and reproducibility

Raw evidence remains outside Git and retained for this open investigation:

- Comparison: `/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efs-vs-local-mariadb-20261205/comparison.json`.
- EFS profile: `/Users/mike/Documents/Codex/2026-11-29/efs-windows-24h-20261129/outputs/intel-mariadb-profile-20261205/`; `io-amplification-addendum.md` SHA256 `cb67f225821d87552fc54e5516baae93a96b40254f036a30efd90bb74d92da84`, `terminal-profile/manifest.json` SHA256 `b4aa9f0118493d12c24743fda9090de7ab943b853f5a699c35876956f98b04c6`.
- NFS: `/Users/mike/Documents/Codex/2026-11-29/efs-windows-24h-20261129/outputs/intel-mariadb-nfs42-20261206-01/`; owner/measurement scripts, effective settings, original logs, receipts, hashes and closure retained there.

The comparison manifest pins original benchmark inputs. These are context for a
proposal, not a newly reproduced experiment. Before a future runtime result is
committed, publish a self-contained reproduction recipe with exact source/build,
commands, prerequisites, topology, bounds, validation and cleanup under the
repository evidence policy. All new performance/implementation gates here are
NOTRUN. [Amplification design background](../../how-it-works/io-amplification-proposal.md).
