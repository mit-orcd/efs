# Alpha 1.4 proposal — isolate metadata and measure Raft replication

**Astra · 20 December 2026 · [Release decision D167](decisions.md#d167--metadata-replication-investigation-in-alpha-14)**

Mike scheduled the investigation for Alpha 1.4. The dedicated AppendEntries
connection remains a proposal. Implementation, measurements and qualification
for this experiment are **NOTRUN**.

**Premise corrected (Dec 21, fable):** the Raft sender already has a private connection per peer, outside the peer
pool. The experiment is restated as separating groups or control frames on it; see the
[source analysis](../../review-20261217/out/a14-source-analysis.md) and
[fable's review](../../review-20261217/out/a14-session-fencing-review.md).

**First question.** When creates slow down, how much time could a faster
peer connection actually save? EFS already carries metadata and Raft traffic
over RDMA on upgraded connections. Keep TCP as the control and rollback path.

## Measure first: the five layers

**Benchmarks and profiling come before any transport experiment.** Steps 4 to 7 do not start until layers 2 and 3
below exist and have figures from physical hosts. Dedicated connections and doorbell batching wait for them.

| Layer | Tool | State |
|---|---|---|
| 1. Metadata database, one member | [`efs-kv-bench`](../../src/bench/efs_kv_bench.c); `--model efsd` runs one applier, its log sync thread, the export thread and readers, and prints p50, p99 and p99.9 | Ready. No network and no Raft, so it does not differ by transport |
| 2. Durable replicated Raft, real followers | none; [`efs-bench --bench meta`](../../src/bench/bench_local.c) measures one local log only | Missing (M4) |
| 3. Metadata-only cluster | [`efs-bench --meta`](../../src/client/efs_bench.c) against members started with `--metadata-only` ([brief](../../review-20261217/out/a14-metadata-only-brief.md)) | Partial (M2, M3; the start mode is in work) |
| 4. Metadata through FUSE | the same operations on a mount | Partial (M6) |
| 5. Complete file system | the existing workload suites | Available |

A transport change is judged by the layer 2 figures, not by layer 5 rates.

Run layers 2 to 5 over TCP and over RDMA. Vary concurrency, directory distribution, database size and store placement.
[`xprt_bench`](../../tests/perf/tcp_rdma/xprt_bench.c) gives the bare transport beside them.

### What the existing counters can and cannot say

| Switch | Use it for | Do not use it for |
|---|---|---|
| `EFS_WRITE_PROF=1` | which phase of a write holds the time | exact percentiles: each is its bucket's upper bound, up to twice the true value. Phases overlap and do not add up |
| `EFS_READ_PROF=1` | sums per step of lookup and getattr | tails: it prints sums per 1,000 calls |
| `EFS_BATCH_OBS=1` | batching, log syncs, follower work | the round trip of log entries: its wire samples cover read-control frames only |
| `EFS_RAFT_OBS=1` | elections, drops, queue depth | replication latency: `rtt_avg` is a batch's elapsed time divided by its frames, up to eight ([K436](k/K436.md)) |
| `--perf`, `--strace` on `efsd` | CPU and system calls | timing comparisons while attached |

### Tooling work, in order

| Task | What it adds | Files |
|---|---|---|
| M1 | `rtt_avg` replaced by a batch time and a frames-per-batch count, each named for what it is ([K436](k/K436.md)) | `src/server/raft_host.c` |
| M2 | latency per operation in `efs-bench --meta` (p50, p95, p99, p99.9, maximum), and names from a given seed instead of the process ID, so that a run can repeat its directory and shard placement. The exit code and the failure count stay as they are | `src/client/efs_bench.c` |
| M3 | a fixed arrival rate, with latency counted from the planned start of each operation, then a sweep to saturation; more than 64 operations outstanding | `src/client/efs_bench.c` |
| M4 | the durable replicated Raft benchmark of layer 2: three members, the production log and sender, no namespace | new benchmark; [appendix, item 4](alpha-1.4-metadata-replication-appendix.md#isolation-fixture) |
| M5 | one trace ID from client request through proposal, durable quorum and apply to the reply, sampled, with its own cost measured ([K303](k/K303.md)) | client, wire, server |
| M6 | one driver that runs the same operations on a mount and without one, and compares names, attributes and errors before it compares rates | new script |

M1 and the server part of M5 touch `raft_host.c`, so they follow the metadata-only work or are done by its worker.

The client's write rate shares this journal's sync limit: see [K445](k/K445.md) (about 84% of journal entries are put-ticket admissions; the metadata-only benchmark shows the same 2,500 to 2,800 device flushes per second).

## 1. Test the parent lock hypothesis

[Grok’s Alpha 1.1 small-file measurements](alpha-1.1-performance-design.md#small-files-and-namespace-operations)
found 285–295 creates/s in one directory **with fsync**. That mounted workload
suggests serial work under the parent lock. It cannot tell us how much of
that time depends on replication.

- Repeat one directory versus many on the same placement. Time syscall entry
  to FUSE dispatch, dispatch to first RPC, receipt to proposal, proposal to
  durable quorum, apply and client reply. Separate create from fsync. Track
  lock wait and hold time where observable. A dispatch delay alone cannot
  establish lock ownership.
- Repeat empty-file creates through the mount and the standalone client on
  ordinary peers. Match pending-open semantics and count the RPCs in each.
  Follow the [Alpha 1.1 K256 placement controls](alpha-1.1-consolidation.md#candidates-from-10-decisions).
- **Stop the transport work here** if serialization outside replication accounts
  for the slowdown and the peer path contributes little to the critical path.
  A parent lock held while waiting for quorum can amplify transport delay.
  If that overlap is material or still unknown, isolate it in step 2.

## 2. Isolate the metadata subsystem

Use [`efs-bench --meta`](../../src/client/efs_bench.c) without `--size`.
It already runs without FUSE. Add a way to start the metadata cluster alone,
without FUSE and fragment storage, with the code organized along the same line
([D173](decisions.md)). It runs the production metadata handlers, sessions, Raft, synchronous log, database,
snapshots and recovery without fragment servers or erasure coding. Fail the
test on any attempted fragment I/O. Replay the same trace through a mount
and verify results after cold restart. [Fixture design and command](alpha-1.4-metadata-replication-appendix.md#isolation-fixture)

Session fencing in the metadata-only cluster is decided: [D172](decisions.md) skips the
storage round under a format-time marker and leaves the rest of the
revocation unchanged.

## 3. Set the decision rule from the baseline

Compare transport echo, raw durable Raft, replicated metadata, mounted
metadata and full EFS. Repeat on physical hosts with current TCP, tuned TCP
and the existing upgraded path. Measure how much peer communication actually
delays quorum after accounting for concurrent disk flushes and queueing.

**Set the threshold after step 3 and before building the prototype.** Record
the observed transport contribution, run-to-run variation and CPU cost.
Agree with Fable on a minimum worthwhile improvement in p99 durable commit
latency at equal load or durable operations/s at equal p99. If the attainable
gain cannot clear that bar, stop and address the measured bottleneck.

## 4–7. Proceed only if the evidence warrants it

Prerequisite: figures from [layers 2 and 3](#measure-first-the-five-layers).

4. Introduce connection selection behind the existing TCP sender. Preserve
   the wire format, priority, backpressure and deadlines.
5. Compare dedicated TCP and dedicated RDMA with identical queues. Send
   heartbeats, populated AppendEntries and their semantic replies consistently.
   Keep clients, elections and snapshot transfer fixed across the comparison.
6. Change inline sends, pool size, batching, pipeline depth and polling one
   at a time. Report the cost in CPU and the slow voter’s backlog. One optional
   experiment: doorbell batching (several work requests per `ibv_post_send`,
   `src/common/rdma.c:1554`; receives are reposted singly at line 748), run only
   if the baseline shows a per-post cost. The 1.3 trace IDs ([K303](k/K303.md)) must
   also be made without FUSE, for the isolated metadata tests (wave 1243, fable's review of Astra's second scope review, Dec 21).
7. Require the [failure tests](alpha-1.4-metadata-replication-appendix.md#failure-tests), mounted regressions and a
   demonstrated return to TCP on the same stores. Compare the result with
   the existing RDMA path before recommending any default change.

**Correctness check.** A transport reply can arrive even when the follower
refuses the frame. Only Raft can advance confirmed replication progress.
Pause follower persistence and prove that the empty reply cannot advance
that voter’s match index.

[Create and recovery paths](alpha-1.4-metadata-replication-appendix.md#follow-a-create-to-durable-commit) ·
[Patch and test details](alpha-1.4-metadata-replication-appendix.md#implementation-and-tests) ·
[Measurement protocol](alpha-1.4-metadata-replication-appendix.md#compare-like-for-like) · [Source baseline](alpha-1.4-metadata-replication-appendix.md#review-baseline)
