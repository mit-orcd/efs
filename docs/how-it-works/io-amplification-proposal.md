# Reducing I/O amplification without weakening durability

Date: 2026-12-06. Status: architectural proposal, not an accepted protocol or
implemented feature. Implementation and performance qualification: **NOTRUN**.
This document records the requested design discussion; it changes no EFS code,
database setting, running cluster or existing failure verdict.

## Objective and scope

Reduce bytes read, bytes written and durability barriers per logical update,
while retaining the existing acknowledged-write durability and failure contract.
These are separate metrics: fewer flushes can improve latency without reducing
bytes; a background log cleaner can increase bytes despite faster foreground I/O.
No specific speedup is promised. Format changes would use freshly formatted
clusters and fail closed on unsupported formats, per project policy; no migration
or backward-compatibility machinery is proposed.

The motivating MariaDB profile used source
`9ade1e880f5f31cc0a9ee6cf61b07ce044a9e03c`, not necessarily current devel.
The retained analysis found cross-layer proxies of 6.51 times fragment writes
versus InnoDB data writes and 20.20 times successful fragment reads versus InnoDB
data reads. Device-wide flush counts were 31.13 times InnoDB data-fsync counts.
These are not per-transaction amplification factors: counters cover different
layers, write counters include attempted operations, MariaDB data writes include
doublewrite but not all redo traffic, and device counters include other I/O.
Unclassified fragment/RPC errors remain unresolved. The profile does not prove
which mechanism accounts for the local-versus-EFS throughput gap.

This is a design note, not a replacement benchmark report or a new qualification
gate. The external motivating analysis is retained under
`/Users/mike/Documents/Codex/2026-11-29/efs-windows-24h-20261129/outputs/intel-mariadb-profile-20261205/`:

- `io-amplification-addendum.md`, SHA256
  `cb67f225821d87552fc54e5516baae93a96b40254f036a30efd90bb74d92da84`.
- `terminal-profile/manifest.json`, SHA256
  `b4aa9f0118493d12c24743fda9090de7ab943b853f5a699c35876956f98b04c6`.

Raw evidence stays outside Git and remains preserved for the investigation.
Understanding or evaluating this proposal does not require those private captures.

## Existing EFS design: this is not a blank slate

Source inspection: `e25da8d36aed59a4dda7c6bb8a5ac35810b954a2` (the
previous documentation commit; no new runtime test). EFS already has client
read caching, a dirty-write cache, immutable delta spans, base-plus-span reads,
folding, and sparse/truncate validity rules. D1/W17's partial-span work dates to
September; see [the historical design](../backlog/work-items.md#w17--nine-writers-on-one-file-publish-stale-storm-fsync-eio-and-a-fuse-request-that-outlives-its-process).
Historical gate results are not qualification of a proposed payload format.

| Existing mechanism | Purpose | Remaining distinction |
| --- | --- | --- |
| Dirty ranges and `delta_off` / `delta_len` | Describe a logical subrange update and preserve other writers' bytes | A logical span is not yet a compact physical payload |
| Base plus immutable spans; bounded folding | Readers assemble versions, and folds consolidate span history | Reading/folding still costs I/O and must retain exact publication identities |
| Holes, content epochs and truncate fences | Absent/fenced bytes read as zeros; shrink/extend does not resurrect old data | Sparse-file semantics do not shrink the stored object for every small overwrite |
| Client read and dirty caches | Reuse reads and accumulate pending writes | Cache pressure and fsync boundaries limit coalescing |

The current [chunk upload path](../../src/client/write.c),
`dcache_put_now_budgeted`, explicitly describes a span as a distinct generation
of a **full chunk image**. It encodes `chunk_size` bytes, creates fragments of
`chunk_size / 2`, and carries the logical span offset/length separately. The
[architecture scaling table](architecture.md) states the same limitation for
4 KiB updates in 128 KiB chunks. The partial-update merge path can fetch the old
base; `span_of` permits a span only for eligible ranges and otherwise falls back
to full-image publication. This is source inspection, not a measurement of the
frequency of each path in the MariaDB run.

The preferred next investigation is **compact payloads for existing spans**:
retain the logical 128 KiB chunk and existing publication semantics, but encode
and store only the changed subrange when eligible. This is different from both
shrinking every logical chunk and overwriting parity in place. It also avoids
assuming that EFS needs a second data log. The wire/store format, aligned length,
checksum scope, read overlay, repair and reclamation implications still require
review. Existing durability, retry/fencing, hole masking and fold rules remain
requirements; a byte saving is not permission to weaken them.

The [source investigation and now → proposed flow chart](compact-span-payload-design.md)
now detail the candidate layout, unchanged durability boundary, required code
surfaces and remaining validation. Implementation and runtime gates are NOTRUN.

## Alternative: protected delta log, then coalesced encoding

This was the initial architectural suggestion. It is now an alternative to
compare only after the existing compact-span opportunity is understood, not the
selected implementation direction. EFS's existing immutable spans must not be
confused with a proposed additional replicated log.

For small overwrites, first persist the changed byte ranges and their identity,
ordering and checksums in an append-only log. Once the required replicas and
commit metadata are durable, the operation can satisfy its durability boundary.
Later, combine changes into complete erasure-coded chunks. Multiple updates of
the same bytes can collapse into one eventual chunk rewrite, subject to snapshots
and concurrent-reader visibility. A full-stripe write need not fetch old contents
merely to compute parity.

This is a filesystem data log, separate from MariaDB's redo log. It must serve
ordinary filesystem clients, not depend on knowing SQL transactions. Existing
Raft ordering could potentially commit references to durable payload records;
putting every payload into the existing Raft WAL is not an assumed requirement.
The integration and exact commit protocol still need design and review.

### Where the log would live

On the **EFS storage members' local persistent storage**, managed by `efsd`, in a
dedicated area of each member's store. It would use the member's native backing
filesystem/device, never an EFS-mounted file (which would recurse through the
same storage path). It would not be a client-only cache or a MariaDB-local file.
No concrete directory, file format or configuration option exists yet.

A candidate placement is a replicated hot log on the applicable protection-group
members, with three full copies in the healthy 2+1-group case, followed by 2+1
encoding for settled data. That uses more temporary capacity than encoded data,
but can write far fewer bytes than repeatedly rewriting whole encoded chunks.
Replica count alone is not a commit protocol: required durable acknowledgments,
membership epochs, leader fencing and degraded-mode admission must preserve the
existing failure contract. No reduced-acknowledgment policy is approved here.

Copies must span the intended failure domains. Distinct processes on one host
are not independent host failures. In a four-member/two-host deployment, placement
and group quorum must be evaluated explicitly; this proposal does not promise
survival of either complete host loss.

The same local NVMe can hold the log and encoded store initially; a separate
power-loss-protected device is optional, not a correctness shortcut. A single
shared or client-local SSD cannot be the only durable copy. Log bytes, replicas,
metadata and compaction reserve all count against real capacity and quotas.

### Required ordering and recovery properties

1. Records identify file incarnation, range, version/order, payload checksum and
   membership epoch; retries must be idempotent and conflicting writers fenced.
2. Durable data protection precedes durable publication of a reference to that
   data. A successful fsync covers all prior writes required by its contract.
3. Reads see the committed combination of base chunks and pending deltas,
   including after failover. Uncommitted tail records are not made visible.
4. Compaction writes and protects a new base, then durably publishes its version.
   Only afterward, and after reader/snapshot/replay obligations are satisfied,
   may superseded log records be reclaimed. A crash at any step must recover.
5. Log growth, lookup-chain depth and recovery time are bounded. Reserve space
   for compaction; apply backpressure or explicit errors before exhaustion,
   rather than acknowledging data that cannot be durably retained.

The log adds an initial write and later cleaning work. It wins when coalescing,
sequential placement and avoided base reads outweigh that extra work. Full-chunk
streaming writes should have a direct encoded path; routing everything through
the log could make already efficient workloads worse.

## Complementary options

| Option | Expected effect | Required safeguards or limitations |
| --- | --- | --- |
| Smaller encoded update units or subchunk parity deltas | Less data/parity read and rewritten per page | Subchunk checksums, versions and transactional protection against torn data/parity updates |
| Group commit and shared flush barriers | Fewer flush operations and less waiting | Each caller waits for its own durability dependencies; no early RAM-only acknowledgment |
| Full-overwrite detection and valid base caching | Avoid old-data fetches; combine adjacent writes | Correct partial-range, truncate, incarnation and concurrent-writer handling |
| Compact metadata logging and batching | Reduce repeated index/manifest persistence | Preserve ordering; identify redundant work with traces before removing it |
| Efficient compaction and reclamation | Avoid repeatedly moving cold/live bytes | Account for total background traffic and reserve space under sustained load |

Illustrative arithmetic, not an observed per-commit measurement: a 16 KiB update
that fetches a complete 128 KiB base and rewrites three 64 KiB fragments incurs
128 KiB of reads and 192 KiB of writes (12 times the updated bytes in writes).
For a suitably aligned range in a simple 2+1 parity code, updating only the data
range and parity range could instead read 32 KiB and write 32 KiB. Such a design
requires atomic version publication or a recovery log; independently overwriting
data and parity in place is unsafe. Full-stripe 2+1 encoding has 1.5 times payload
storage overhead, not a promise of 1.5 times total database I/O after logs,
metadata, cleaning and failures.

InnoDB doublewrite remains enabled. Eliminating it would require a documented,
verified atomic-page-write guarantee end to end that MariaDB actually uses.
Replication by itself does not supply that guarantee.

## Other workloads

| Workload | Potential benefit | Caveat |
| --- | --- | --- |
| VM disk images and block-like random overwrites | High: small writes into larger allocation/encoding units; repeated hot blocks | Guest barriers, discard/zeroing and host crash recovery must remain correct |
| SQLite, mail stores and small-record transactional files | High for frequent small durable updates | A lone serial writer offers little group-commit concurrency |
| Small append records and application journals | Moderate to high: pack small writes and share barriers | Every requested sync remains durable; low-rate writers cannot rely on future traffic |
| Builds, package installation and small-file creation | Possible from metadata batching and small-file packing | Namespace/locking/Raft serialization may dominate instead of data amplification |
| Large sequential backups, media and bulk exports | Limited if already writing full stripes | An extra log can add amplification; prefer a direct path |
| Read-only analytics or large scans | Little direct benefit | Delta chains can worsen reads; compaction and read layout matter |

These are workload hypotheses, not measured EFS gains. Benefit depends on write
size, alignment, locality, overwrite frequency, sync rate and concurrency, not
the application name alone.

## Evaluation before implementation acceptance

First trace one logical update through base fetch, encoding, fragment persistence,
metadata publication and durable completion. Record byte counts, flush counts,
retries, wait times and identities without double-counting overlapping counters.
Separate foreground and background work; report both steady-state traffic and
the traffic required to drain the log completely after writers stop.

A future comparison should pin source/binaries and geometry, keep durability
settings unchanged, and test aligned/unaligned 4/16/64/128 KiB writes, hot/cold
random overwrites, sequential traffic and metadata-heavy workloads. Include
per-write sync and batched sync at low and high concurrency. Use workloads larger
than cache and log capacity to expose cleaning costs, not just an empty-log burst.
Measure total host/network bytes, flushes, throughput, p50/p95/p99 latency,
recovery time and space peaks on identical hardware.

Required correctness gates include interrupted log appends, data durable before
commit, commit before compaction, interrupted publication/reclamation, leader
change, one member loss, recovery while writes continue, stale retries, torn
records, checksum failures and space exhaustion. Reconcile acknowledged writes,
classify unresolved operations, reopen the same stores and verify bounded closure.
Fault models must distinguish process kill from host/power loss. These gates are
**NOTRUN**; this document authorizes no experiment or source implementation.

## References

- [USENIX FAST: parity logging and update/recovery tradeoffs](https://www.usenix.org/conference/fast14/technical-sessions/presentation/chan).
- [MariaDB doublewrite protection](https://mariadb.com/docs/server/server-usage/storage-engines/innodb/innodb-doublewrite-buffer).
- [MariaDB atomic write support](https://mariadb.com/docs/server/server-management/install-and-upgrade-mariadb/configuring-mariadb/mariadb-performance-advanced-configurations/atomic-write-support).
- [Current architecture](architecture.md) and [project rules](../../AGENTS.md).
