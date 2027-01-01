# D173 · Lookup and rename at 500 million files

> Results from `astra/meta-105` at `0ce03e8615`. The IOR branch carries this report only. The metadata changes and probes remain upstream.

**Keep run 17. Both regressions remain open.** The branch retains the two
lookup changes. Against the repeated baseline (15), lookup throughput rose
0.8% and p99 fell 10.7%. Rename rose 5.4% and its p99 fell 26.8%. Against
the earlier run 14, throughput changed only +0.5% and −0.5% respectively.
The difference between controls matters more than those small changes.

- **Lookup** still trails the eager-filter control by 4.0% with 31.4% higher
  p99. Mean client time improved from 230.3 to 209.6 µs across all calls,
  even though the median round rate declined. The slow first round in
  the eager build affects these statistics differently.
- **Rename** still trails the pre-scan control with leaders together on
  RDMA/TCP (−5.2%) and RDMA/RDMA (−2.2%). Both p99s improved against run 13. The six other
  configurations gained throughput.
- **Rollback** in `645d45ee8c36` restored the exact Git tree of run 17.
  Runs 18 and 19 remain available for review. Despite cutting L0 fold
  output from 28.09 to 4.79 GiB, 19 lost 12.5% rename throughput and
  increased rename p99 by 25.1% against 17. It improved RDMA/RDMA together
  by 26.5% but lost 24.4% with leaders split.

## Retained throughput by configuration

| Client / voters | Leaders | Lookup | Getattr | Readdir | Create | Rename | Unlink | Mkdir |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP/TCP | Together | 134,589 | 142,052 | 9,230 | 11,935 | 3,535 | 5,537 | 9,854 |
| TCP/TCP | Split | 163,085 | 206,169 | 10,013 | 12,057 | 3,558 | 5,475 | 10,359 |
| RDMA/TCP | Together | 132,872 | 173,807 | 20,488 | 16,349 | 3,009 | 5,629 | 10,600 |
| RDMA/TCP | Split | 174,417 | 246,958 | 27,263 | 16,940 | 2,722 | 5,690 | 8,968 |
| TCP/RDMA | Together | 139,651 | 176,585 | 9,828 | 12,287 | 3,153 | 5,684 | 10,167 |
| TCP/RDMA | Split | 171,006 | 225,522 | 10,201 | 16,548 | 3,052 | 5,712 | 8,566 |
| RDMA/RDMA | Together | 165,081 | 181,636 | 21,786 | 15,747 | 2,676 | 5,658 | 8,857 |
| RDMA/RDMA | Split | 197,844 | 222,950 | 27,609 | 13,320 | 2,887 | 5,440 | 9,499 |

## How to read the numbers

Each comparison pairs the same transport and leader layout. Entries are median
operations/s or the median of five round p99s in ms. The summary takes the
median of **eight paired percentage changes**. Higher throughput and lower p99
are better. Pooled rate divides the number of operations by their total timed
seconds within each configuration before comparing. This gives slow rounds more
influence. Five successive rounds on a growing store share state.

**Controls.** [Run 10](../2026-12/d173-startup-rename-20261231.md) used eager
filters. Run 13 had the startup fix, before the rename scan change. Run 14 had
that scan change. Run 15 repeated 14 with extra counters. Rename throughput
moved −9.0% and p99 +51.7% between 14 and 15 without an engine change.
Small differences need a repeat before drawing conclusions about a transport.

## Change against the preceding build and controls

Percentages compare the right run with the left. The first seven operation
columns show rates. The last two show changes in p99 latency.

| Runs | lookup | getattr | readdir | create | rename | unlink | mkdir | Lookup p99 | Rename p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 14 → 15 | +1.2% | -1.4% | +0.9% | +2.0% | -9.0% | +0.5% | +7.9% | +14.4% | +51.7% |
| 15 → 16 | +1.8% | +1.0% | -0.4% | -3.0% | -3.7% | -1.1% | -1.2% | +3.1% | +33.4% |
| 16 → 17 | +0.2% | +4.1% | +1.1% | -0.2% | +14.3% | +0.1% | -6.9% | -9.8% | -15.9% |
| 17 → 18 | +6.2% | +2.4% | -0.9% | -8.6% | -11.4% | -1.0% | +1.8% | -8.8% | +50.1% |
| 18 → 19 | -5.0% | -1.0% | +0.9% | +3.6% | +0.7% | +1.7% | +17.7% | +9.0% | -0.4% |
| 17 → 19 | +0.5% | +2.7% | +0.6% | -4.6% | -12.5% | +1.2% | +18.7% | +6.5% | +25.1% |
| 15 → 17 | +0.8% | +6.0% | +0.3% | -0.8% | +5.4% | -0.8% | -7.5% | -10.7% | -26.8% |
| 14 → 17 | +0.5% | +2.9% | +1.9% | +0.6% | -0.5% | -0.9% | +2.5% | +0.3% | +4.9% |
| 10 → 17 | -4.0% | +1.0% | +4.2% | +221.8% | +85.9% | +86.2% | +76.3% | +31.4% | -60.6% |
| 13 → 17 | +4.2% | +2.7% | +3.1% | +11.1% | +23.5% | +0.5% | -1.3% | -6.0% | -24.5% |

## Lookup

Run 16 compares the first eight bytes of each block's first key as a
zero-padded big-endian integer. Equal prefixes fall back to full byte and
length comparison. The block index still uses 32 bytes per slot on the
measured 64-bit build. Run 17 uses the first shard and kind to narrow L1
searches. Ties, short keys and unknown bounds retain full comparisons.
Neither shortcut changes the key format, read authority or fallback to disk.

The number of voter stacks containing `memcmp` fell from 4,651 to 2,748
for the same 2,621,440 timed lookups per build. The immediate caller was
`lookup` in 3,542 and 857 of those samples, respectively. From 15 to 17
the median rate rose 0.8%, pooled rate rose 5.0% and p99 fell 10.7%.
Against 10, however, 17 was 4.0% slower by median rate and p99 was 31.4%
higher. Round one was 43.8% faster while rounds two to five were 5.6% slower.
The index savings alone did not restore the earlier steady read rate.

Quorum waits still matter. For run 17, requests averaged 237.7 µs
with leaders together and 181.5 µs split. The corresponding sums of quorum
wait counters divided by lookups were 127.1 and 87.0 µs. A single round
does not separate queueing, read barriers and network time. To isolate
the tail, join each slow lookup to its read barrier, queue and block misses.

Run numbers below identify rate columns. The comparisons and p99 use run 17.

| Client / voters | Leaders | 10 | 15 | 16 | 17 | 18 | 19 | 17 vs 10 | 17 vs 15 | 10 p99 | 17 p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP/TCP | Together | 120,173 | 138,331 | 109,287 | 134,589 | 141,522 | 134,949 | +12.0% | -2.7% | 0.837 | 0.428 |
| TCP/TCP | Split | 179,951 | 160,124 | 146,970 | 163,085 | 170,101 | 165,691 | -9.4% | +1.8% | 0.617 | 0.603 |
| RDMA/TCP | Together | 144,479 | 141,033 | 142,631 | 132,872 | 152,210 | 133,790 | -8.0% | -5.8% | 0.546 | 0.798 |
| RDMA/TCP | Split | 200,091 | 168,035 | 177,398 | 174,417 | 190,031 | 202,569 | -12.8% | +3.8% | 0.262 | 0.666 |
| TCP/RDMA | Together | 132,397 | 142,614 | 156,209 | 139,651 | 140,930 | 139,431 | +5.5% | -2.1% | 0.779 | 0.491 |
| TCP/RDMA | Split | 190,372 | 171,535 | 175,618 | 171,006 | 187,683 | 177,797 | -10.2% | -0.3% | 0.542 | 0.633 |
| RDMA/RDMA | Together | 154,030 | 159,931 | 143,254 | 165,081 | 160,946 | 135,251 | +7.2% | +3.2% | 0.326 | 0.709 |
| RDMA/RDMA | Split | 197,838 | 172,875 | 193,861 | 197,844 | 212,099 | 194,823 | 0.0% | +14.4% | 0.237 | 0.558 |

## Rename

A rename's transaction resolution scans four prefixes. Run 15 visited about
1,241 tombstones per resolution for roughly seven live rows. Removing those
tombstones without checking older values can expose deleted data. Instead,
we tested reducing concurrent compaction work. Of 28.09 GiB emitted by L0-only
merges in 17, 25.35 GiB came from folds starting with at least 512 L0 files.

Run 18 allowed such folds to leave the oldest file in place when it was at
least 1 MiB and the updates together were at most one eighth of its size.
Each fold still removed at least one file. But equal input counts favored
the largest range, even if that meant copying its whole base. Two-input
pressure folds alone wrote 33.72 GiB. Rename rate fell 11.4% against 17.

Run 19 keeps the largest file-count reduction first. When two folds would
remove the same number of files under pressure, it prefers fewer selected
bytes. It excludes a skipped base from that comparison. Both changes apply
only to ordinary background compaction with the default file limit. L1
promotion, the byte cap, explicit drains, configured limits, tombstones,
manifest order and durability waits retain their existing rules.

In run 17 the 34 rename rounds overlapping any compaction had a median
p99 of 20.95 ms, versus 12.44 ms for the other six. This is an association.
A slower round has more opportunity for overlap. In 19 the compactor
appeared in fewer samples, but the average resolver traversed more
tombstones and segments. That does not establish which work caused the
extra time. The next trace should join per-rename resolution, sync, apply
and reply times, with the concurrent snapshot and compaction intervals.

| Client / voters | Leaders | 13 | 15 | 16 | 17 | 18 | 19 | 17 vs 13 | 17 vs 15 | 13 p99 | 17 p99 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP/TCP | Together | 2,620 | 2,869 | 3,217 | 3,535 | 3,031 | 3,089 | +34.9% | +23.2% | 23.515 | 12.599 |
| TCP/TCP | Split | 2,532 | 2,759 | 2,815 | 3,558 | 2,915 | 2,879 | +40.5% | +29.0% | 27.724 | 13.870 |
| RDMA/TCP | Together | 3,176 | 2,284 | 3,040 | 3,009 | 3,043 | 3,057 | -5.2% | +31.7% | 19.492 | 15.792 |
| RDMA/TCP | Split | 2,638 | 3,178 | 2,313 | 2,722 | 2,294 | 2,946 | +3.2% | -14.3% | 27.627 | 29.769 |
| TCP/RDMA | Together | 2,570 | 3,205 | 2,487 | 3,153 | 2,740 | 2,765 | +22.7% | -1.6% | 20.492 | 14.351 |
| TCP/RDMA | Split | 2,193 | 2,801 | 2,755 | 3,052 | 2,825 | 2,665 | +39.2% | +9.0% | 30.770 | 14.765 |
| RDMA/RDMA | Together | 2,737 | 3,336 | 3,141 | 2,676 | 3,023 | 3,384 | -2.2% | -19.8% | 26.031 | 25.276 |
| RDMA/RDMA | Split | 2,323 | 2,836 | 2,377 | 2,887 | 2,608 | 2,182 | +24.3% | +1.8% | 26.382 | 28.652 |

## What the profiles measured

The first three numeric columns count user CPU samples during lookup, summed
across voters. Quorum time sums sampled read-quorum wait deltas inside lookup
intervals and divides by timed lookups. Boundary gaps and concurrent work
prevent a per-request attribution. The remaining columns are weighted means
across layout windows, including warm-up and other operations. Resolution
uses per-thread scan counter deltas. Sync wait covers the same windows.

| Run | Voter samples | memcmp | Direct caller lookup | Quorum µs/op | Resolve µs | Tombstones/resolve | Segments/resolve | Sync wait µs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 15 | 26,347 | 4,651 | 3,542 | 111.5 | 48.8 | 1,240.8 | 13.0 | 405.3 |
| 16 | 24,925 | 3,200 | 1,377 | 118.8 | 55.6 | 1,540.4 | 13.6 | 430.6 |
| 17 | 24,480 | 2,748 | 857 | 107.1 | 47.9 | 1,347.6 | 13.0 | 410.8 |
| 18 | 24,938 | 3,156 | 806 | 101.6 | 52.4 | 1,488.3 | 12.4 | 456.9 |
| 19 | 24,052 | 2,599 | 800 | 114.8 | 55.2 | 1,551.0 | 13.8 | 374.5 |

The first columns below cover full member logs, including startup and shutdown.
GiB counts logical compaction output across voters, excluding WAL, snapshots
and device amplification. Pressure is the subset of L0 folds starting at
512 files or more. Other GiB covers merges into L1. Peak L0 is sampled at merge
start. The final three columns count voter CPU samples during timed renames.
Seek with copy includes a segment iterator seek and a memory copy on one stack.

| Run | Folds | Output GiB | Pressure folds | Pressure GiB | Other GiB | Peak L0 at start | Rename samples | Compactor | Seek with copy |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 15 | 10,493 | 28.95 | 1,517 | 26.27 | 18.33 | 706 | 14,053 | 1,658 | 493 |
| 16 | 10,004 | 29.52 | 1,461 | 26.93 | 17.19 | 754 | 14,917 | 2,030 | 451 |
| 17 | 10,126 | 28.09 | 1,462 | 25.35 | 0.15 | 593 | 12,793 | 1,423 | 455 |
| 18 | 11,276 | 37.11 | 4,137 | 34.48 | 17.54 | 799 | 17,065 | 2,479 | 405 |
| 19 | 11,159 | 4.79 | 4,086 | 1.77 | 18.58 | 787 | 13,479 | 980 | 486 |

## Reproduction and checks

Use the [four-host procedure](../2026-12/d173-startup-rename-20261231.md#reproduction-and-checks).
Reserve fcstor004, fcstor009 and fcstor011 as voters 1–3 and fcstor006 as client.
Use the retained metadata-only store. Send each revision once via `send-src.sh`.
In the unpacked tree apply `observe.py`, then `observe108.py` and the
resolution counters (`scripts/evidence/rdma-staging/observe109.py` on `astra/meta-105`, not in this tree)
from this report. Build `six` with `scripts/evidence/d173-batch/six.mk`,
apply `instrument.py --reap` and build the servers with at most four jobs.
Collect user stacks with `perf record -e cpu-clock:u -F 199 --call-graph fp --clockid mono`
on all four hosts. Match sample times to the client windows using each host's
realtime minus monotonic clock readings. The binary and digest identifiers
below are SHA-256 prefixes. Digest refers to the final TCP/RDMA comparison file.

| Run | Change | Git | efsd / six SHA-256 | Final digest SHA-256 |
|---|---:|---:|---:|---:|
| 15 | Repeat with scan counters | `f78b666bb888` | `88ff1cc7be4d / b8e9a56548f3` | `8c7d38c88b1546e7` |
| 16 | Block key prefix | `1c201747e395` | `e06c076c2b8e / f7273801d919` | `10335569db08f3ab` |
| 17 | L1 shard and kind | `5a11361f1656` | `a9969da73e0f / e3a15f41ac23` | `95d71584188a75cb` |
| 18 | L0 file pressure | `4d08fd3ac9a0` | `ed5c589d992a / a1a55a5efdc4` | `b505baca0d20eaf8` |
| 19 | Smaller equal-count folds | `f91e9a928d3f` | `ea0c2682b806 / 4d4881295d39` | `be1e9ddcaeb52b9e` |

Run A TCP/TCP, B RDMA/TCP, D RDMA/RDMA and C TCP/RDMA in that order,
client first. TCP used 25 Gb Ethernet and RDMA used 200 Gb InfiniBand.
This comparison includes hardware and fabric differences. A and D ran both
leaders on voter 1 first. B and C started with groups 0 and 2 on voters 1 and 3.
Normally each pair used one restart, one warm-up per layout and five measured rounds
per layout with 32 client threads. A round ran 65,536 lookups, 65,536 getattr
calls, 128 full listings of 1,000 names, and 2,048 each of create, rename,
unlink and mkdir. Reads sampled the same ten-million-file subset.

**Exceptions.** In C16 voter 2's final counters read 464,711 total sends and
464,712 RDMA sends. The counters are read separately. The previous sample,
248 s after timing ended, read 464,062 for both. All logged channels agreed
and no Raft sends over TCP or sync errors appeared. We used the prior consistent pair
and retained the discrepancy. In C18 the first voter profiler exited 255
before any workload. The three servers stopped normally. We kept the failed
attempt, restarted all three and waited three extra seconds before profiling.

In D17 one split transport counter window on voter 2 extended to the next
complete sample. In B19 Raft refused a leadership transfer after the five
split rounds. The tool reported that the target was behind or the
group was frozen. It did not distinguish those causes. The harness stopped the servers normally. The voter profilers
exited 143. All four traces span the five measured rounds, decode cleanly
and show no reported sample loss. Only the missing together layout ran on
restart. We checked both sets of exit receipts and both application traces,
then checked the full digest across the pair. The restart confounds the
comparison. Excluding B19 and any configurations with snapshot overlap in
17 or 19 still leaves two declines (12.6% and 12.7%) and one gain (26.5%)
in rename throughput.

**Snapshot overlap.** Exports overlapped 0, 0, 2, 33 and 9 of the 80 timed
lookup or rename windows per run (15–19). This compares wall-clock log
timestamps and client windows. Shifting by 250 ms in either direction
did not change those classifications. That tolerance is a sensitivity
check. Actual clock skew is unknown. All rounds remain in the tables. Dropping
just round five of C17 together changes its lookup and rename medians
by −1.55% and +0.35%, respectively.

**Cleanup.** Snapshot export runs on the same thread as reclamation in
`src/server/raft_host.c` (`host_snap_export_pass`). The original check for
20,736 completed items per voter failed in C17 and A18. We checked each
group on all three voters against its kind-22 rows (dead inodes awaiting
cleanup). C17 completed 16,640 and left 4,096. A18 cleared those at least
13 s before warm-up, then left 8,391 of its own. B18 cleared those at least
16 s before warm-up. Each group balanced exactly against 10,368 new items
plus its opening balance. The names were already unlinked.

**Totals.** Five builds × four transport pairs × two layouts × five timed
rounds gave 200 rounds and 27,878,400 operations. The operation checks and
both groups' three-way digests agreed. No sync error was reported. Every
voter stopped normally. The store grew from 502,652,139 to 503,074,539
inode rows per voter, including directories. No kind-22 rows remained in
the last digest. Final allocated space totaled 574.16 GiB across voters.

**Evidence.** On the measurement worktree see `artifacts/meta107`, including
`NN-matrix-samples.tsv`, `NN-matrix-medians.tsv` and the per-arm profiles.
On shared scratch the parent is
`~/orcd/scratch/efs/astra102-d173-three-20261230/`. Names are `j107`,
the lowercase arm letter and run number. C18 used `j107c18r`. The two B19
captures are `j107b19` and `j107b19t`. The combined local analysis names
both input directories in `j107b19t/paired-layouts.txt`. Stores, builds,
logs and traces were retained.

**Coverage.** Local focused cases ran normally and with address and undefined
behaviour checks. Linux checks included `test-meta-only`, segment indexes and
filters, LSM and concurrent LSM, transaction resolution, insertion buffers,
K506/K507 and rename budget. Runs 18–19 also exercised fold and reopen,
manifest order, compaction views, K503 and K549. This run bypassed FUSE and
fragment storage. It did not test power loss or run the full release gate.
