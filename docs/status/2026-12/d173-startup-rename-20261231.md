# D173 · Startup and rename at 500 million files

> This report describes `astra/meta-105` at `f78b666bb8` with the run order corrected in `0ce03e8615`. The IOR branch carries the report only. The KV experiments and their instrumentation remain upstream.

**Startup.** The eager filter builder scanned nearly the entire store after every restart.
Building reopened L1 filters on demand cut median filter input from 188.64 to 1.95 GiB
per voter (10 → 13). Create throughput rose 175.3%. Lookup throughput fell 5.5% and
lookup p99 rose 27.1%. Keep the faster startup under review for read-heavy workloads.

**Rename.** Comparing the same startup policy before and after the scan change (13 → 14),
the median paired change in rename throughput was **+26.3%**. It improved in
six of eight configurations. Median paired p99 fell 31.2%. With leaders together,
RDMA/TCP lost 1.2% and RDMA/RDMA lost 4.9%. All four split configurations improved.
The old 500M control with three minutes of extra settling time (90) gives a separate
comparison of +11.4% in throughput. The previous 250M series used a smaller,
changing store. These runs cannot attribute its earlier decline to a particular transport change.

## What changed

Each step used a separate build. The last column identifies the final `digest.txt` after
the TCP client / RDMA voter run. All hashes in this table are SHA-256 prefixes except the
source column, which holds abbreviated Git commits.

| Run | Change | Source | efsd / six SHA-256 prefixes | Final digest file SHA-256 prefix |
|---|---:|---:|---:|---:|
| 10 | Restart baseline | `8b3465d29ce7` | `841adf8dd179 / 8bd154fffaa9` | `e38de905ccab4cb8` |
| 11 | First L1 probe | `e4c5a7cb810c` | `ac5d6d100c5c / 07c6fcf619dd` | `3e00fd9f29036021` |
| 12 | Negative searches | `cde2e8fbd9a8` | `59626e441f99 / af1a8ac879b9` | `0fb33ceeac6e525a` |
| 13 | Negative block loads | `85d6a14effdc` | `c7ee4239a1ec / 2813fb9ccae5` | `b56f7334595206bd` |
| 14 | Rename scan | `5c54cf6243fa` | `3d014a55ebad / 279f82faa29c` | `ec8f2034fdb113d5` |

[K611](../k/K611.md) concerns work after a restart. L0 files overlap, so they still
get filters immediately. Reopened L1 files cover separate ranges. In 11 the first point
probe in range triggered a build. In 12 an N-block file needed N negative searches first.
That still let repeated misses in a cached block trigger a full scan. In 13 only a negative
search that loaded a block counts. The last such search requests the build once. Until
publication, reads still search the actual blocks. Snapshot capture pins the view without
scheduling a rebuild. New flushes and compactions keep their existing policy.

Medians below cover 12 voter observations per build. Input sums indexed block lengths of
reopened files whose filters finished. Filter MiB sums filter allocations. Neither measures
physical disk reads or peak resident memory. Times start with the first manifest open event.
L0 done is the last reopened L0 filter completion. First timed op includes formation,
orchestration and warm-up. Pending counts queued or building filters then.

| Run | Built L1 | Input GiB | Filter MiB | Peak pins | L0 done (s) | First timed op (s) | Pending then |
|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | 3364 | 188.64 | 3056.5 | 4064.5 | 75.64 | 40.61 | 2575 |
| 11 | 1680.5 | 95.33 | 1553.5 | 1350.5 | 1.41 | 32.95 | 720.5 |
| 12 | 57.5 | 4.24 | 89.8 | 408 | 1.40 | 32.28 | 0 |
| 13 | 0 | 1.95 | 54.5 | 418.5 | 1.46 | 33.01 | 0 |
| 14 | 0 | 1.90 | 56.1 | 420 | 1.46 | 32.45 | 0 |

Run 10 still had 2,575 filters outstanding at the first timed operation. Run 13 built
no reopened L1 filters during these workloads. The peak pin count is for the builder alone.
The observation itself adds work per filter and therefore costs more in the baseline.
First-operation timing includes harness overhead. Leader election and readiness need separate timers.

## Rename profile

[K275](../k/K275.md) and [K276](../k/K276.md) distinguish the RPC wait from work applying
the transaction. In 13, 987 of 2,078 voter CPU samples in the resolution scan included
`memcmp`. About 98% of the live rows presented to the callback passed its transaction-ID
test. Rejected live rows explain little. The collector does not count hidden tombstones.

Run 14 compares the three-byte shard and kind directly, with the normal ordering check
for short or unequal keys. When the second-lowest head is already outside the prefix, the
leading source can run until its first nonmatch. This still loads and validates that row.
It preserves the newest record on ties, including deletions, and keeps all four transaction
prefixes, read authority, decision, replay and durability waits.

The first four numeric columns cover all operations in each layout window, including
warm-up, across voters. A scan is one timed call covering all four prefixes. Scan µs
is the median of eight layout means. ID matches count the matching-ID branches in the
resolver before subsequent validation. The last three columns **only** count user CPU
samples in timed rename intervals, covering 81,920 renames per build. Resolve scan
requires both `efs_txn_resolve` and `lsm_scan_prefix` on the stack. The last column
is a subset. Clock alignment and frame-pointer unwinding are approximate.

| Run | Scans | Live rows | ID matches | Scan µs | Voter samples | Resolve scan | Of which memcmp |
|---|---:|---:|---:|---:|---:|---:|---:|
| 10 | 253,440 | 1,843,587 | 1,757,952 | 37.79 | 25,076 | 1,530 | 646 |
| 11 | 260,210 | 1,805,430 | 1,769,268 | 44.30 | 22,425 | 1,743 | 777 |
| 12 | 259,776 | 1,804,611 | 1,768,608 | 46.75 | 14,820 | 1,858 | 870 |
| 13 | 259,596 | 1,802,769 | 1,768,338 | 52.05 | 15,181 | 2,078 | 987 |
| 14 | 259,334 | 1,803,456 | 1,767,936 | 43.47 | 12,803 | 1,873 | 679 |

Across layouts, the median of the mean sync waits fell from 530 to 367 µs. Scan time and CPU samples isolate one source of work.
The throughput change also includes storage and queue variation. We did not join a
specific rename to its quorum, apply and reply intervals.

## Rename results by configuration

Throughput is operations/s. Each entry is a median of five rounds. Latency is the
median of five round p99s. The percentage compares the last build with 13.

| Client / voters | Leaders | 10 ops/s | 13 ops/s | 14 ops/s | vs 13 | 13 p99 ms | 14 p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| TCP/TCP | Together | 1,760 | 2,620 | 3,352 | +27.9% | 23.52 | 13.06 |
| TCP/TCP | Split | 1,745 | 2,532 | 3,396 | +34.1% | 27.72 | 13.34 |
| RDMA/TCP | Together | 1,663 | 3,176 | 3,137 | -1.2% | 19.49 | 21.78 |
| RDMA/TCP | Split | 1,363 | 2,638 | 3,288 | +24.7% | 27.63 | 21.29 |
| TCP/RDMA | Together | 2,008 | 2,570 | 3,445 | +34.0% | 20.49 | 12.98 |
| TCP/RDMA | Split | 1,600 | 2,193 | 3,152 | +43.7% | 30.77 | 13.97 |
| RDMA/RDMA | Together | 1,502 | 2,737 | 2,603 | -4.9% | 26.03 | 27.53 |
| RDMA/RDMA | Split | 1,758 | 2,323 | 2,824 | +21.6% | 26.38 | 19.57 |

## All operations

Each cell is the median of eight paired percentage changes in throughput. A positive value
is faster. Run 10 is the restart baseline with the same probes. Run 90 is an earlier
settled control with fewer probes.

| Run vs control | Lookup | Getattr | Readdir | Create | Rename | Unlink | Mkdir |
|---|---:|---:|---:|---:|---:|---:|---:|
| 11 vs 10 | -7.6% | +1.1% | +0.6% | +98.5% | +30.0% | +20.5% | +7.5% |
| 12 vs 11 | -1.5% | -1.6% | +0.7% | +44.8% | +26.7% | +21.5% | +49.2% |
| 13 vs 12 | +3.4% | +2.6% | +1.9% | -5.0% | -10.8% | +9.8% | +3.9% |
| 14 vs 13 | -0.5% | -0.3% | -0.4% | +23.0% | +26.3% | +1.1% | -1.2% |
| 13 vs 10 | -5.5% | -1.8% | +1.0% | +175.3% | +47.0% | +86.0% | +78.6% |
| 14 vs 10 | -4.3% | -1.7% | +0.2% | +210.2% | +89.6% | +90.0% | +70.0% |
| 14 vs 90 | -7.0% | -1.2% | -0.7% | +29.4% | +11.4% | +1.0% | -28.8% |

Against 10, the final build raised create throughput 210.2% and rename throughput 89.6%.
The main costs were reads. Lookup and getattr p99 rose 10.3% and 21.8%, respectively.
Use a paired read-heavy workload before deciding whether to keep the threshold.

### Final rates in operations/s

| Client / voters | Leaders | Lookup | Getattr | Readdir | Create | Rename | Unlink | Mkdir |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP/TCP | Together | 111,605 | 134,257 | 9,270 | 15,874 | 3,352 | 5,679 | 10,239 |
| TCP/TCP | Split | 148,057 | 179,702 | 10,189 | 14,987 | 3,396 | 5,571 | 9,868 |
| RDMA/TCP | Together | 139,152 | 172,150 | 19,616 | 13,814 | 3,137 | 5,693 | 8,539 |
| RDMA/TCP | Split | 195,663 | 219,148 | 23,735 | 16,644 | 3,288 | 5,686 | 7,765 |
| TCP/RDMA | Together | 141,206 | 176,597 | 9,675 | 15,473 | 3,445 | 5,704 | 9,992 |
| TCP/RDMA | Split | 167,515 | 215,065 | 10,171 | 16,162 | 3,152 | 5,692 | 8,302 |
| RDMA/RDMA | Together | 170,979 | 189,965 | 21,299 | 15,834 | 2,603 | 5,692 | 11,130 |
| RDMA/RDMA | Split | 188,026 | 226,665 | 25,841 | 10,678 | 2,824 | 5,673 | 11,735 |

## Branch and roadmap review

- **IOR.** Reviewed `astra/ior-write-path-20261231` through `b342fb51b2`. No merge.
  Its `8b9ea68025` duplicates `8d69a3adb7`. The RDMA ownership fixes are present.
  The extra ownership test in `730dbaaa22` belongs with fragment tests. The single
  registration proof in `8e1d213b45` serves PUT ticket batches. A batch of rename
  transactions has different preconditions.
- **[1.1](../alpha-1.1-performance-design.md).** Separate leader placement
  ([K256](../k/K256.md)) from shared transaction-ID cost ([K326](../k/K326.md)).
  Measure contention before changing allocation.
- **[1.2](../alpha-1.2-checklist.md).** Keep late-execution and rename/unlink
  checks ([K126](../k/K126.md), [K293](../k/K293.md)). The earlier
  [K681](../k/K681.md) directory witness repair is on this branch and remains intact.
- **[1.3](../alpha-1.3-checklist.md).** K302–K308 supply the next measurement design.
  Carry an operation ID from the standalone client, join queue and apply spans,
  count lost events and avoid a global lock on the request path.
- **[1.4](../alpha-1.4-metadata-replication.md).** Join the resolution scan,
  hidden tombstones and commit wait to each rename before assigning a delay to the
  network ([K279](../k/K279.md)). Keep the two transport choices independent.
  [K357](../k/K357.md) is a reason to separate shared-device queueing from
  quorum time. [K244](../k/K244.md) moved to 1.5. Repeatedly renaming one name
  is a different workload from moving a fresh batch of names in each round.

## Reproduction and checks

Follow the [earlier procedure](d173-transport-20261231.md#how-to-repeat) on the
retained store. Reserve three voters and one separate client through the tracker.
Voters in order were fcstor004, fcstor009 and fcstor011. The client was fcstor006.
Use `send-src.sh` once per revision. In each unpacked build apply
[observe.py](../../../scripts/evidence/rdma-staging/observe.py) then the
filter and resolver probes from `git show f78b666bb8:scripts/evidence/rdma-staging/observe108.py` before building `six`. Apply `instrument.py --reap` before building
the servers. Use at most four jobs. Record user CPU stacks at 199 Hz on all four hosts.
Correlate open, queue and finish records by voter and segment within one open lifetime.

Each build ran TCP/TCP, RDMA/TCP, RDMA/RDMA and TCP/RDMA in that order. TCP used
25 Gb Ethernet and RDMA used 200 Gb InfiniBand. Restart once per pair. Both
leaders ran on voter 1 together, or groups 0 and 2 ran on voters 1 and 3 when split.
TCP/TCP and RDMA/RDMA ran together first. Mixed pairs ran split first. Use 32
client threads, one warm-up and five timed rounds per layout. Per round run 65,536 lookups,
65,536 getattr calls, 128 listings of 1,000 names and 2,048 each of create, rename,
unlink and mkdir. Reads sample a fixed ten-million-file subset. These are repeated
rounds on a changing store. Cache state, compaction and the fixed order can bias results.

**Checks passed across 200 timed rounds and 27,878,400 timed operations.**
Every pair passed operation checks, transport checks, both groups' three-way digest
comparison, zero reported sync errors and three orderly persistence receipts.
The store went from 502,229,739 to 502,652,139 inode rows including directories, gaining
21,120 per pair. Final allocated size across voters was 575.30 GiB. Local evidence
is under `artifacts/meta107` on `astra/meta-105`. The host run names are
`j107` plus `a`, `b`, `d` or `c` and the two-digit run ID. Stores and logs were retained.

**Tests.** The repeated cached-miss case failed on 12 and passed on 13. Local checks
included address, undefined-behaviour and thread checkers for the filter and address
and undefined-behaviour checks on the focused scan cases. Linux builds passed
`test-meta-only`, segment filter and index tests, the LSM suite and its four-thread
test. Run 14 also passed K506/K507 fault cases, transaction and insertion-buffer
tests, the orphan and truncate cursors, rename budget and L1 range checks.
Mounted POSIX, fragment I/O, power loss and the full release gate were outside this run.
