# D173 · Four CREATE changes on two physical hosts

**30 December 2026 · astra/meta-102**. [Previous measurements and hypotheses](d173-two-hosts-20261230.md)

**Review f1 and f4 first.** Learning the regular-file leader removed most
forwarding in the split case that needed it. Setting timeouts once reduced
socket option calls by 87%. f2 cut failed admission attempts, with little
change in throughput. **Hold f3 for further review.** Sharing persistence
worked in the tests, but reached few frames and raised pair p99 in both
first comparisons. I would not take that added Raft complexity for the
speed shown here. No change to majority, retry age or read authority.

## What each commit changed

| Case | Product commit | Change under test | Guard |
|---|---|---|---|
| f0 | `2c71d66d49a9` | Prior suffix fix, same product source as `b4c694f258` | All comparisons start here |
| f1 | `fc3d0e66f735` | Learn the voter hint from a successful ordinary file CREATE | Same group, live voter, normal routing and retry on stale hints |
| f2 | `205f7e5eb5f8` | Wake fixed-budget callers when the oldest identity no longer pins the window | Same 16 identities, contiguous receipts and append order. Scoped and request waits still see every completion |
| f3 | `c579c855d060` | Persist two adjacent, eligible follower appends with one log barrier | Same synchronous disk, separate reply queues and validated owners. No wait for another frame |
| f4 | `68e7f44d2f01` | Set private sender timeouts after connection setup and on every replacement | Discard failed setup. Keep 250 ms per TCP idle wait or RDMA reply wait |

Each row includes the previous changes. Only f3 changes the Raft receive path.
The experiments use three voters on **two failure domains**. Losing the machine
with two voters loses quorum. No throughput or recovery claim for a three-host
deployment, RDMA, FUSE or a different disk follows from this test.

## Instrumented comparison

Each cell is one fresh cluster. A single client uses 32 threads. The pair
uses two processes with 16 each. Each workload creates 10,000 empty files
in ten directories without a mount. Rates are successful creates per second.
Changes are relative to the preceding commit in the same layout. Quorum
time starts at the leader's completed log append and ends at the second
durable vote. It excludes earlier client and proposal waits.

| Leaders | Case | Single, change | Pair, change | Pair quorum mean / p99, ms | Pair entries per sync | Pair forwarded | Pair start skew, ms |
|---|---|---:|---:|---:|---:|---:|---:|
| Together | f0 | 9,745 | 16,427 | 1.184 / 2.747 | 8.12 | 0 | 3.8 |
| Together | f1 | 9,914 +1.7% | 16,884 +2.8% | 1.141 / 2.671 | 8.19 | 0 | 5.9 |
| Together | f2 | 9,699 −2.2% | 16,244 −3.8% | 1.160 / 2.553 | 7.97 | 0 | 6.0 |
| Together | f3 | 9,869 +1.7% | 16,611 +2.3% | 1.147 / 2.659 | 8.12 | 0 | 5.1 |
| Together | f4 | 9,926 +0.6% | 16,951 +2.0% | 1.149 / 2.608 | 8.24 | 0 | 4.8 |
| Split | f0 | 9,702 | 13,844 | 1.244 / 2.568 | 6.87 | 2,000 | 68.0 |
| Split | f1 | 9,869 +1.7% | 16,529 +19.4% | 1.194 / 2.366 | 8.38 | 17 | 5.2 |
| Split | f2 | 9,525 −3.5% | 15,056 −8.9% | 1.211 / 2.227 | 7.61 | 6 | 73.4 |
| Split | f3 | 9,743 +2.3% | 15,866 +5.4% | 1.196 / 2.449 | 8.19 | 17 | 7.9 |
| Split | f4 | 9,737 −0.1% | 15,889 +0.1% | 1.193 / 2.429 | 8.29 | 17 | 10.2 |

Entries per sync pool the three member journals, using recorded log offsets
and successful barrier coverage. The pair spans the first start to the last
finish. Overlap varies. For example, from f1 to f2 split the mean of the two
individual durations fell from 594 to 592 ms despite the lower combined rate.
The two additional 1,000-file, single-directory controls per case all passed.
Their short rates ranged from 7,769 to 13,388/s, including a low first control
on f3 split. Those controls do not establish a directory-speed improvement.

## Repeat runs without event dumps

Six more fresh clusters verified 960,000 creates. The first three samples
of each shape were 16,000 files each. The following are medians. Pair CPU
is member 1 process user plus system ticks across the two client commands
including setup and their internal checks, divided by 16,000. It excludes
the later independent check. It is a coarse measure on one server.

| Leaders | Case | Single/s | Pair/s | Start gap, ms | Mean of client durations, ms | Pair CPU, µs/file |
|---|---|---:|---:|---:|---:|---:|
| Together | f2 | 9,905 | 17,110 | 2.0 | 933 | 131 |
| Together | f3 | 10,025 | 17,184 | 0.3 | 927 | 131 |
| Together | f4 | 10,002 | 17,250 | 3.0 | 918 | 131 |
| Split | f2 | 9,640 | 16,490 | 6.7 | 963 | 80 |
| Split | f3 | 9,653 | 16,013 | 50.9 | 946 | 80 |
| Split | f4 | 9,579 | 15,720 | 77.7 | 939 | 79 |

The clients start their timers after creating parent directories
(`src/client/efs_bench.c:1585–1610`). The gap is real. Removing it
arithmetically would assume identical contention during unequal overlap.
The last two changes gained 0.4% each together. Split, the combined rate
fell 2.9% and 1.8% while the mean individual duration shortened.

On each running f2 cluster we also ran the three client binaries forward
then backward. Each cell below is the mean of the two rates. Their server
code is identical.

| Leaders | Client | Single/s | Pair/s | Sampled refused attempts per take, single |
|---|---|---:|---:|---:|
| Together | f0 | 9,736 | 16,735 | 8.16 |
| Together | f1 | 9,882 | 16,867 | 8.14 |
| Together | f2 | 9,876 | 17,067 | 4.91 |
| Split | f0 | 9,018 | 14,825 | 6.90 |
| Split | f1 | 9,627 | 15,752 | 6.59 |
| Split | f2 | 9,636 | 15,927 | 3.93 |

The two f0 split pair samples were 16,135 and 13,515/s. The later one
used 206 CPU ticks on member 1 versus 135 earlier. The reason is unknown.
Both remain in the table. The forwarding count is stronger evidence for
f1 than a specific throughput percentage. For f2, the lower refusal rate
repeats, with little difference in the single-client rate.

## What the profiles explain

**Routing.** Split f0 forwarded 2,000 regular CREATEs in the pair and
zero in the single run. Split f1 forwarded 17 and 9 respectively. In f0
the split group 2 path through member 1 averaged 2.245 ms from entry through
verdict, versus 1.608 ms via member 3. Learning a hint avoids a detour
when there is one. It does not change authority, quorum or retry identity.

**Admission.** On one client, failed takes per successful take fell from
8.11 to 4.82 together and from 6.61 to 4.11 split between f1 and f2.
These are cumulative samples at the last `opid-stats` line, at 9,936,
9,729, 9,896 and 9,533 takes respectively. Counts combine window and slot
refusals. They measure internal attempts, not failed creates or time asleep.
The instrumented pair runs finished before a second sample. This benchmark
uses fixed deadlines. FUSE request waits keep their progress notifications.

**Shared disk.** The pump only combines two already decoded neighbours.
In f3, 27 and 31 barriers on members 2 and 3 covered both groups together.
With leaders split, only member 2 followed both groups and had 93 such
barriers. Corresponding f4 counts were 25 + 39 and 106. These counts cover
the complete trace, including controls and setup. Each shared `P` event
identifies the other group plus one. It is not a count of syncs saved.
A different ordering could also have batched frames within one group.

Pair mean quorum from f2 to f3 fell by 13 µs together and 15 µs split.
Pair p99 **rose** by 106 and 222 µs. In f4, the mean path to the first
peer vote was 1.129 ms together and 1.184 ms split. Of that, append to
outbox took 285 / 373 µs, follower wait 348 / 127 µs and disk sync
327 / 324 µs. Use the [stage definitions](../../../scripts/evidence/d173-batch/README.md)
before adding timings. Pump overlap is a subset of the wait. The leader's
own disk runs concurrently.

**Sender.** Two fresh grouped runs under `strace -qq -f -c` on member 1
each verified 4,000 files. From f3 to f4, `setsockopt` fell from 11,322
to 1,453 (−87.2%). Counts include all sockets, formation, checks and
shutdown. `writev` also varied, from 20,243 to 18,877. These counts
include unrelated traffic and cannot be converted into CPU time saved.
Untraced member 1 CPU per file was nearly unchanged. The timeout is per
wait. The timer for Raft retransmission did not change.

## Checks and stopping conditions

- All ten instrumented clusters completed. Three members agreed on the
  leaders and voter masks before and after load. Separate directory checks
  verified all 220,000 files. Group digests matched on all members. All 30
  member exits reported orderly completion and metadata persistence.
- Event count and SHA-256 matched the shutdown receipts. The analyzer
  checked the written index against the captured sync prefix before each
  reply, and reconstructed the quorum from local and peer votes. No
  partial, timer or other duplicate data sends appeared in the measured
  windows. Whole-process counters include setup and idle traffic.
- f1 passed six Linux checks for routing and retries. f2 passed 13 for
  admission, lock waits, renewal, append ordering and retries. The first
  K518 fixture timed out. Its stepped clock used a wall-clock deadline on
  a monotonic condition and woke only the old queue. It now uses the
  condition's clock and advances both wait queues.
- f3 passed 14 targeted checks including stalled persistence, overlap,
  sync versus rotation, ACK windows, replay and read authority. f4 passed
  ten including sender replacement, setup failures, bounded shutdown and
  read deadlines, plus the real TCP receive-timeout test. Both passed
  `test_raft_store` and `test_raft` normally and the latter with
  `EFS_TEST_EARLY_READ_ACK=1`.
- The new real-disk case checks both stable commit frontiers at handoff,
  ordered replies and apply, one shared sync despite an unrelated hold,
  cold reopen after exit at first ACK, an allocation failure on one group
  and a failed shared sync. A shared failure fences both. A private failure
  leaves the other durable prefix usable. A process exit is not a physical
  power cut. The sender harness tests replacement and the receive field
  without live RDMA. It does not stall a live peer.
- Twelve local analyzer tests passed, including group zero in either
  order. The report commit also accepts older four-field test intervals.
  Hardware records already carry all seven fields.
- On f4, `make -j4 test-meta-only` passed all 11 offline units. Across all
  18 clusters we verified 1,188,000 creates, both groups' replica digests,
  54 orderly member exits and zero recorded sync errors. These are tests
  of the paths exercised, not a proof for every crash or fault.

## Reproduce and audit

Use the [two-host setup](d173-two-hosts-20261230.md#reproduction-and-retained-evidence)
with fcstor011 for both clients and member 1, fcstor009 for members 2 and 3.
Stores used separate NVMe slots 03, 07 and 09 respectively. Use tracker
performance holds, the shared connection lock, `send-src.sh` per tree and
a four-job Linux build with `EXTRA_DEFS=-march=x86-64-v3`. Reuse the original
f0 observation build. Run tests before applying `instrument.py --follower`
to a clean extracted tree. Match the server executable on both hosts. For
f0 through f4 the SHA-256 prefixes were `9306fe73015e`, `c94176bf032f`,
`0c112818fc80`, `c8ea4109dec4` and `cdf139a5e9b1`.

The fresh TCP metadata-only clusters used ports 24381–24383. Group 0 had
leader 1 and group 2 had 1 or 3. Check those leaders and voter mask 7
on all members before and after. Run `efs-bench --meta-fill SEED 1000
OFFSET COUNT THREADS`. For the instrumented run use offsets 0, then
10,000 and 15,000 concurrently, then 20,000 and 21,000 separately.
Run a separate zero-thread check after each workload and compare both
group digests after 30 seconds idle. Follow the linked analysis commands.
Count paired barriers as `sum(row[4] != 0 for row in ev["P"])` per member.

For repeat runs omit `D173_EVENTS`, set `EFS_BATCH_OBS=1` on servers and
`EFS_OPID_STATS=1` on clients. Use consecutive disjoint 16,000-file ranges,
split evenly for two clients. Advance the offset after each workload.
Run single then pair in waves a and c, reversing b. Check leaders after
each wave, repeat the zero-thread check and compare digests after eight
seconds idle. On f2 only, continue with client versions f0, f1, f2, f2,
f1, f0 in waves d through i. Reverse the workload order in g through i.
`arms.txt` records wave, client shape, executable, member 1 CPU ticks and
offset. Trace runs use the [same syscall recipe](d173-two-hosts-20261230.md#reproduction-and-retained-evidence)
with tracker profiling holds.

Kept in `~/orcd/scratch/efs/astra102-d173-pair-20261230/CASE`. Instrumented
cases use f0 through f4 plus `grouped` or `split`. Repeats use f2 through f4
plus `again` or `apart` respectively. Counted runs are `f3calls` and `f4calls`.
The linked setup gives the matching stores, logs and local run paths.
Linux source trees remain at `~/efs/src/S`, binaries at `/tmp/efs/bin/S`
and unit logs at `/tmp/efs/logs/S/astra102-d173-fN-20261230`. S is the
12-digit tested revision plus `-d173obs`. The first f2 attempt
`b69adf9ab42e-d173obs` left its extracted tree and test logs. No benchmark
store or log was removed.
