# D173 · Why a CREATE waits for a follower

[Follow-up with the suffix change, physical measurements and persistence options](d173-ack-suffix-20261230.md).

**PASS for measurement, Dec 30, 2026.** On three VMs, the first follower
proof took 72.75 ms on average in the busiest run with one leader. The
largest interval was waiting inside the follower, 31.39 ms. Of that,
24.53 ms overlapped persistence for the other group. The follower then
spent 22.86 ms in its own disk sync. Sending more copies did not make
the original sync finish sooner.

**First change to test:** preserve a still-outstanding suffix when an
older reply advances only the prefix. Keep the existing durability and
quorum tests. Measure the effect before changing any timer or adding
a second batch in flight. No product policy was changed in these tests.

## Where time went

The [earlier profile](d173-durable-batching-20261230.md) left the time
after enqueue partly unexplained. We measured 44,000 fresh, empty-file
CREATEs on two three-member metadata-only clusters, in succession. Both
had three fixed voters in groups 0 and 2. On the first cluster members 1
and 3 led separate groups. On the second, member 1 led both. Each load
used 32 total writer threads on member 1. One client used 32, two
independent clients used 16 each. Each main case used ten fresh directories
of 1,000 names, half the files per group. One run per case.

| Leaders | Clients | Creates/s | Mean append to first peer proof | Mean append to quorum | Quorum p50 / p99 |
|---|---:|---:|---:|---:|---:|
| Separate | 1 | 233.1 | 53.61 ms | 53.68 ms | 53.46 / 87.83 ms |
| Separate | 2 | 358.2 | 70.15 ms | 70.17 ms | 67.46 / 146.35 ms |
| Together | 1 | 249.6 | 54.45 ms | 55.83 ms | 54.66 / 89.79 ms |
| Together | 2 | 379.7 | 72.75 ms | 73.67 ms | 69.89 / 147.67 ms |

Mean milliseconds per file, following the peer whose **Raft match**
first advanced through the file's index. Each column covers 10,000
creates. Intervals start at the leader's completed log write. They
exclude the client queue, proposal setup, apply and the client reply.

| Interval | Separate, 1 | Separate, 2 | Together, 1 | Together, 2 |
|---|---:|---:|---:|---:|
| Leader append to outbox | 18.68 | 27.06 | 13.92 | 16.84 |
| Leader outbox to send | 0.48 | 0.72 | 0.13 | 0.12 |
| Follower arrival to Raft processing | 2.01 | 2.84 | 18.50 | 31.39 |
| Process through entry write | 0.06 | 0.05 | 0.06 | 0.06 |
| Written to sync start | 4.91 | 5.15 | 0.02 | 0.02 |
| Follower Raft fdatasync | 18.81 | 23.47 | 20.38 | 22.86 |
| Sync return to reply queue | 0.04 | 0.07 | 0.01 | 0.02 |
| Reply queue to send | 0.19 | 0.25 | 0.19 | 0.20 |
| Reply arrival to match advance | 7.06 | 8.93 | 0.10 | 0.10 |
| Remaining round trip including TCP and scheduling | 1.35 | 1.63 | 1.13 | 1.15 |

Each duration uses one machine's monotonic clock. The remainder is the
leader's send-to-reply-arrival duration minus the follower's arrival-to-
reply-send duration. It includes both transports and uninstrumented host
work. For identical replies the analyzer uses the earliest matching receipt
and last corresponding enqueue before send. That can shift time between
the two small reply intervals. Individual retries lack a unique wire ID.

Three observations explain the larger costs.

- **A previous batch holds up the next.** With two clients, 26.21 of
  27.06 ms before enqueue with separate leaders and 13.98 of 16.84 ms
  together overlapped the wait for an earlier match on the same peer and
  group. Only one fresh data window is normally allowed
  (`src/raft/raft.c:1179-1195,2164-2174`).
- **The two groups share a processing thread.** The pump drains contiguous
  groups. It releases the host mutex but calls persistence synchronously
  before it can handle the next batch (`src/server/raft_host.c:9671-9715,
  9737-9786,10953`). With both leaders together and two clients, the 31.39
  ms follower wait overlapped 24.53 ms of other-group persistence and
  5.98 ms of same-group persistence. Follower wait p95 reached 72.9 ms.
  The response follows successful persistence and precedes local apply
  (`src/raft/raft.c:3036-3084`).
- **Splitting leadership moves the wait.** With two clients, 8.69 of
  8.93 ms after a reply arrived at the leader overlapped that member
  persisting the group it followed. Another 5.09 of 5.15 ms between the
  follower write and sync start overlapped a previous Raft disk sync.
  These overlap figures are portions of the table, never extra charges.

As a control, we used one client in one fresh directory at a time for
1,000 creates per group. With both leaders together, follower wait fell
to 0.24 and 0.23 ms and mean quorum time to 40.57 and 40.86 ms. With
separate leaders, follower wait was 0.18 and 0.25 ms. The control changes
the directory count and batch sizes too. It supports the directly observed
overlap but does not predict the speedup of a code change.

## Why entries travel twice

The trace follows the exact range, group, peer and occurrence in FIFO
order from enqueue through successful TCP send, transport completion,
inbox arrival and Raft processing. An **extra copy** is a file entry
sent to a peer that already received that index in an earlier frame.
The minimum is 20,000 copies per main case. A frame containing a repeated
prefix may also carry a useful new suffix.

| Leaders | Clients | Data frames with file entries | Timer retries | Sends after partial replies | Frames carrying only old entries | Extra file-entry copies |
|---|---:|---:|---:|---:|---:|---:|
| Separate | 1 | 4,155 | 0 | 0 | 0 | 0 |
| Separate | 2 | 2,360 | 3 | 4 | 3 | 55 |
| Together | 1 | 4,224 | 313 | 543 | 313 | 4,436 |
| Together | 2 | 2,681 | 338 | 1,196 | 338 | 14,071 |

**Timer retries.** Each of the 338 expirations in the last case occurred
at ten logical ticks. The nominal tick is 5 ms. The pump skips missed
ticks, so the median observed age was 59.90 ms. The earlier frames
that expired waited 48.09 ms on average inside the follower before Raft
processing, including 38.42 ms overlapping the other group's persistence.
These figures cover both peers, including the slower one. Queueing plus a
disk sync can exceed the deadline. The original transport reply had arrived
before all 4,125 repeated file entries were queued by the timer. On arrival
of those repeats, 3,026 of the originals were in their sync interval.
Transport receipt cannot serve as a durable acknowledgment.
See `src/server/read_proof_host.h:21`, `src/server/raft_host.c:70,10970-11004,
11246` and `src/raft/raft.c:989-1002,1291-1305,1334-1339`.

**Partial replies amplify a timeout.** A timeout can resend the old prefix
and add new entries. When a successful reply for the old range arrives,
the current check protects replies below the window start but clears a
window even if its end is still outstanding. It advances match correctly,
then can immediately send from match + 1 (`src/raft/raft.c:2120-2134,
2149-2151,2159-2174`, `src/server/raft_host.c:11268`). In the last case,
1,196 such sends repeated 9,946 file entries. Median time from the partial
reply check to enqueue was 9 µs. Another partial reply can repeat the cycle.

For example, member 1 sent group 0 indices 5161–5162 to member 3.
That batch waited 58.00 ms in the follower, 57.91 ms during the other
group's persistence. At age 59.574 ms the leader sent 5161–5170.
The reply through 5162 cleared the extended window. Just 10 µs later the
leader queued 5163–5170 a second time. The second send contained no new
entry. This is a narrower case than the earlier [K256](../k/K256.md) issue.

**How much was redundant?** Of 1,534 sends with repeated entries in the
last case, 338 contained only old entries and 1,196 also advanced the sent
range. All 14,071 repeated file entries were already written locally by
the time Raft handled the repeat. Of those, 12,202 were already covered
by a successful sync. None had advanced that peer's match on the leader
when the repeat was queued. Thus the repeated bytes added no new log entry
in these runs. Some sends could still recover a lost reply or carry fresh
commit information. Filtering all repeated frames would be unsafe.
The much smaller retry count with split leaders did not yield higher
throughput here. Avoid promising a throughput gain from retry suppression.

## Proposed order of work

1. **Trim the pending range on a partial success.** For a validated current
   reply with start ≤ match < end, advance only the proven match. Retain
   the outstanding suffix starting at match + 1 with its original end,
   send tick and commit context. This keeps the existing freshness check
   aligned with next_index. Do not restart its timer. Clear on full proof,
   invalidate on a genuine rejection or leadership change, and keep the
   existing expired-window retry, read probes and heartbeat deadlines.
   Test whether this stalls useful suffixes as well as how many bytes it saves.
2. **Address the main latency cost separately.** Prototype a bounded
   persistence handoff for the two groups. Keep a barrier pending for one
   group while allowing only independent work in the other. Preserve
   per-group serialization and the shared log's captured byte prefix.
   The current disk deferral belongs to the pump thread. Moving only the
   syscall would violate that ownership. Check cross-group transactions,
   ordered apply, failed sync fencing, snapshots and shutdown. Do not
   let the other group acknowledge bytes written during a sync.
3. **Prove safety and progress before landing either.** Replay the exact
   partial reply above, then delay or lose the suffix reply and require
   bounded retransmission. Exercise old-term replies, rejection, step-down,
   follower restart and disk errors. Hold follower persistence and verify
   that no success is counted until the covered range is durable. Require
   the existing current-term and joint-quorum checks, read authority and
   applied verdict. After restart, every acknowledged create must be present
   exactly once. Compare identical loads in both orders on physical hosts,
   including p99, retransmitted bytes, catch-up and failover.

## Evidence

All 44,000 names passed fill and independent read-back. All three replicas
agreed on per-kind KV digests after 30 idle seconds at group 0 / 2 indices
11,191 / 11,129 and 11,188 / 11,131 respectively. All six trace hashes
matched and all test processes stopped normally. The original cluster stayed
running. Only observation code ran in unpacked archives of
`21d73e67bedd6e22a5b1278e59f71ba047da81b4`. All three observed daemons had
SHA-256 `522e5792fddd9988a75834e5c674321fcc2828d7e50c36c7ca7f94adc8d228d3`.
Three arm64 Linux VMs shared a Mac, each with four vCPUs, 1,944 MiB RAM,
a virtual /data1 disk, buffered I/O and normal syncs. TCP, no FUSE,
fragment storage or data quota. Physical hosts, RDMA, fault cases and
policy changes remain NOTRUN. The measurements include probe overhead.

[Reproduction and trace definitions](../../../scripts/evidence/d173-batch/README.md#follower-investigation).
The [probe installer](../../../scripts/evidence/d173-batch/instrument.py)
targets an extracted archive. The [prefix analyzer](../../../scripts/evidence/d173-batch/analyze.py)
and [follower analyzer](../../../scripts/evidence/d173-batch/follower.py)
run offline. The [prefix tests](../../../scripts/evidence/d173-batch/test_analyze.py)
and [frame tests](../../../scripts/evidence/d173-batch/test_follower.py)
use synthetic observations.
The test directories under `/data1/efs/runs/astra-meta-efs/` are
`follower-20261230` and `grouped-20261230` on each VM. Member 1 trace SHA-256
values were `885292d7625a8fbf7666fd0d8e42fdc1b68f317187aabcc83f014916c46818cd`
and `3c1190d91f98088c8aa6fc99b599ee55a2b95c39aa7cc75baa4aaa01d653c3ff`.
