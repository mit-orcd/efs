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
