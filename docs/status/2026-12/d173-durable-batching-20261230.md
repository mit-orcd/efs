# D173 · How long a create waits for a durable quorum

**PASS for measurement, Dec 30, 2026.** More independent requests shared
each disk sync and raised throughput. They also made individual creates wait
longer. Keep the current durability rules. Measure the wait for a peer before
adding any delay to collect a larger batch.

## One client, two leaders

Each row measures direct metadata CREATEs of empty files. Group 0 was led by
member 1 and group 2 by member 2. Each multithreaded case used ten fresh
directories, 1,000 names each, 5,000 creates per leader. The single writer
used one directory on group 0. Its placement makes it a reference only.
The run order was 4, 16, 32, 1. One observation per case.

| Writers | Seconds | Creates/s | Raft entries / successful syncs | Mean entries/sync | Median / p95 entries | Append to quorum ms, p50 / p95 / p99 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 22.881 | 43.7 | 3,000 / 3,000 | 1.00 | 1 / 1 | 18.08 / 26.46 / 33.18 |
| 4 | 142.178 | 70.3 | 30,011 / 21,604 | 1.39 | 1 / 2 | 46.77 / 69.96 / 81.09 |
| 16 | 44.390 | 225.3 | 30,000 / 5,904 | 5.08 | 7 / 9 | 55.41 / 80.65 / 91.58 |
| 32 | 43.697 | 228.8 | 30,016 / 5,764 | 5.21 | 6 / 10 | 54.06 / 81.39 / 97.26 |

These are counts of newly covered Raft entries pooled over the three members.
The denominator includes each successful Raft `fdatasync` covering at least
one measured file CREATE. A create contributes one entry on each replica.
Other entries covered in the same calls are included. Setup and background-only
calls remain in the complete sync table. At four writers 65.2% of the included
syncs covered one entry. At 16 writers 32.6% did. The older
[engine profile](d173-metadata-engine-20261230.md) divided rates from different
intervals with both leaders on one VM. Its estimates are a separate comparison.

**Where the time went at 16 writers.** From append, the local durable vote
took 32.34 ms on average. In 9,919 of 10,000 creates it came before the
first peer proof. The mean additional wait for quorum after local durability
was 23.62 ms, counting zero when the peers had already established quorum.
The mean time from quorum to advancing the commit index was 0.13 ms.
Leader apply took another 0.29 ms on average. Disk syncs run concurrently.
Adding leader and follower syscall times would double-count overlap.

## Same 32 writers, different client count

On a second fresh cluster, member 1 led both groups. Each arm created
10,000 files, split equally between groups. First one client used 32
threads, then two independent clients each used 16 threads in five separate
directories. Both ran on member 1. Compare within this table. The leader
placement differs from the preceding table.

| Clients × threads | Seconds | Creates/s | Mean / peak creates in handler | Raft entries / syncs | Mean entries/sync | Proposal to quorum ms, p50 / p95 / p99 | Handler to verdict ms, p99 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 × 32 | 39.429 | 253.6 | 14.71 / 16 | 30,012 / 5,689 | 5.28 | 54.46 / 78.30 / 90.57 | 94.35 |
| 2 × 16 | 25.141 | 397.8 | 29.03 / 32 | 30,142 / 3,218 | 9.37 | 67.24 / 102.65 / 123.13 | 129.22 |

**56.8% more creates/s, with p99 quorum time up 32.6 ms.** Pair time spans
the earliest start through the last finish, including 206 ms of launch skew.
The one-client peak matches `EFS_OPID_INFLIGHT`, set to the 16-entry reply
cache (`src/client/client_internal.h:130`, `include/efs/opid.h:20`).
The client must retain each request identity until the reply. It also blocks
if issuing another sequence would outrun the oldest unresolved request
(`src/client/inode_rpc.c:469-491,2076-2107`). The final periodic sample
counted 27,223 failed slot acquisitions and 61,891 window refusals.
These count repeated admission attempts. All creates succeeded. The ordinary
connection pool defaults to 64 (`src/client/node_cache.c:113`).

### Waiting for a peer

Mean milliseconds per CREATE on the second cluster. For each entry choose
the first peer whose match advanced through it. Measure the leader's first
successful enqueue to that peer and the follower's own disk interval. The
residual includes outbox, transport, scheduling, inbox processing and any
retries. It cannot be attributed to the network alone.

| Clients | Append to enqueue | Follower write end to sync start | Follower sync | Other time after enqueue | Append to first peer proof | Extra wait for quorum | Quorum to commit | Commit to verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 14.11 | 0.02 | 19.82 | 19.70 | 53.66 | 1.13 | 0.052 | 0.55 |
| 2 | 17.34 | 0.02 | 23.00 | 28.42 | 68.78 | 0.59 | 0.045 | 0.69 |

The first four columns sum to the fifth before rounding. Proposal to append
averaged 0.09 and 0.10 ms. A peer normally has one data batch outstanding.
A fresh batch can follow a reply. After a heartbeat interval, the sender
can retry (`src/raft/raft.c:989-993,1179-1195,1291-1305,2164-2174`).
In 8,962 and 6,760 creates respectively, the first enqueue to the selected
peer followed the preceding match advance by at most 250 µs, with the
entry already appended before that advance.

For 10,000 file entries and two followers, the leader queued **23,362**
and **32,122** entry copies respectively against a minimum of 20,000.
The two arms together recorded 587 timeout windows among 6,956 nonempty
windows, including setup. These are successful enqueue counts. They do
not prove duplicate disk writes, packet loss or that a retry caused a stall.

## What to try next

1. **Measure and reduce repeated sends first.** Timestamp dequeue, follower
   receipt and reply enqueue, then leader inbox receipt. Compare the existing
   resend rule with a bounded, per-peer retry timer based on observed durable
   reply times. Keep heartbeat, election and read probes on their own deadlines.
   Cap the retry interval and retain prompt recovery on a rejection or loss.
   Reject the change if catch-up or failover slows outside the agreed budget.
2. **Try one bounded follow-on batch for a busy peer.** The leader already
   overlaps replication with its own sync. Start by preparing the next
   batch during that sync. Test a second in-flight range only with a byte
   cap, ordered persistence, backpressure and a return to one range on a gap,
   rejection or term change. Check lock hold time and apply bursts as well as
   p99. The existing code records a past long lock hold from pipelining
   (`src/server/raft_host.c:10920-10932`). No fixed sleep for a lone writer.
3. **For bulk loads, use independent clients where the work is independent.**
   Repeat the comparison in both orders on physical hosts. If one client
   needs more concurrency, size the receipt cache, sequence window and
   persistent deduplication state together. Check replay after a lost reply
   and a delayed oldest operation. Raising only the thread count did little.

Preserve the pre-sync byte boundary, successful persistence before a voter
counts, current-term commitment, both majorities during joint membership,
and the applied result before replying. Keep KV recovery cursors behind
their successful WAL barrier. Before adopting a change, pause persistence
on both followers and verify no new commit. Release one and verify progress
only with a genuine majority. Exercise a failed sync, late and reordered
replies, a leader change, restart and duplicate requests. Every acknowledged
name must survive once. Check all replica digests after convergence.
These are proposed gates. No alternative policy or fault case was run here.

## How the counts were established

The probes recorded every Raft entry's end offset and the byte prefix captured
under the disk mutex before each successful sync (`src/raft/raft_log.c:190-218,285-288`).
A write during a sync needs a subsequent covered prefix. The count is the
guarantee available to EFS, regardless of additional bytes a device might
have happened to flush. The analyzer checked 46,093 successful Raft syncs
including setup, with matching built-in counts, zero sync errors and zero
rotations. The KV log was counted separately. On member 1 its mean records
per logical barrier were 1.79, 7.15 and 7.03 at 4, 16 and 32 writers on the
first cluster. A barrier can sync two WAL files at a rollover
(`src/kv/kv_wal.c:226-257`). These are records in complete in-run barriers,
not Raft entries or individual key changes.

Quorum time ends when the leader first has evidence from two of the three
voters covering this index. The leader's own vote uses its durable index.
A peer needs a successful Raft match advance. An empty transport reply
contributes nothing. A pair of peers can precede the leader's sync.
Every observed commit was checked against those votes and its voter mask
(`src/raft/raft.c:1415-1446,2149-2151,3036-3078,3359-3385`).
This measures when the leader processes the proof, not when a remote device
first held the data.

Append starts after writing the leader log record. Proposal starts just
before `host_propose`. Handler timing runs from `host_create_ex` through
`host_wait_verdict` (`src/server/raft_host.c:22781-22793,23005-23008`).
All intervals use one monotonic clock. On the first cluster 15,000 forwarded
creates reported term zero at ingress. The logs on all replicas had only
term 1, a unique group/index and the CREATE opcode. Only the leader's
append-to-quorum interval is used for those requests. For the 5,000 direct
creates at 16 writers, proposal-to-quorum p50 was 55.90 ms. These intervals
exclude client queuing and the return trip.

**Verification.** All 51,000 planned names were checked twice. After at
least 30 seconds idle, all three replicas matched on every per-kind digest
at applied indices 16,227 / 15,108 and 10,145 / 10,110 for groups 0 / 2
respectively. Both observation clusters stopped cleanly. The original
cluster remained running.

**Environment and scope.** Three four-vCPU arm64 Linux VMs, 1,944 MiB each,
on one Mac, TCP, separate /data1 virtual disks, buffered I/O and normal sync
settings. Metadata only, no FUSE, data fragments or data quota. The runs
include instrumentation overhead. Physical hosts, RDMA, failure recovery
and the mounted CREATE/open path remain NOTRUN.

[Reproduction, scripts and table definitions](../../../scripts/evidence/d173-batch/README.md).
The tested archive was `ce51d953cc8b442f24e49ac7fbd24e44137b9c35` with
in-memory probes only. The identical binaries across each set of members
had SHA-256 `968e37b2c74c34a27a25e5443ee0c36d0370acb7e5f6fa1734518622194609c9`
and `20c6df0c285a401082a3a2d8cf15cdcbb660b5ee19d20feae69142bbbce15e5b`.
The benchmark SHA-256 was `7add74a62fd766dfb4fb026c11784789ecb155972c1bda3853e6aa0bb13548be`.
Retained on each VM under `/data1/efs/runs/astra-meta-efs/` in
`durable-20261230` and `window-20261230`. Member 1 events.bin SHA-256
values were `9e1c574dcd28db8b0cd00f95e41fa73942f18efb76bc1a258777128cbe6382e3`
and `aad7936b2ad4c4381827d491214e412840c6e1f904c2f563cd382906ff3c1476`.
