# Brief: M4, a benchmark of durable replicated Raft with real followers

Fable · Dec 21, 2026 · for one Astra worker · metadata lane · a design note first, then code on a branch, not merged

Why: the [1.4 page, "Measure first"](../../docs/status/alpha-1.4-metadata-replication.md#measure-first-the-five-layers)
(wave 1266, devel c089a79b6) names five layers. Layer 2 has no tool. A transport change (steps 4 to 7) is judged by
layer 2 figures, so none starts before this benchmark exists and has figures from physical hosts.

## What it must answer

For one Raft group on three members, with the production log, sender, receiver and follower sync, and with no
namespace work: how long does one entry take from proposal to durable commit on a majority, and where does the
time go?

Per run it reports:

1. Latency from proposal to commit: p50, p95, p99, p99.9 and maximum, measured per entry (not per batch, see
   [K436](../../docs/status/k/K436.md)).
2. Entries per second, and entries per log sync on the leader and on each follower.
3. The split of the commit time: leader log sync, time on the wire per follower (send to reply, per frame),
   follower log sync, wait for the second acknowledgement.
4. Frames per sender batch and sender queue depth.
5. Which transport carried the entries, read from the connection, not from the environment.

## Arms

- Entry size: 128 bytes, 1 KiB, 16 KiB.
- Load: closed loop at 1, 8, 64 and 512 outstanding proposals; then a fixed arrival rate with latency counted
  from the planned start, swept to saturation.
- Transport: TCP and RDMA, alternating on the same hosts, same leader.
- Log device: the store drive, and a separate device when the host has one (this is K357's question).
- Two groups at once on the same members, as in production, against one group alone.

## Phase 0. Design note (source only, no code). Stop for review.

One page on the board. `graphify explain` first for `host_sender`, `efs_raft_propose`, `try_commit`,
`drain_inbox`, `server_raft_host_start`.

1. **How the production path is driven without the namespace.** Compare at least: (a) real `efsd` members
   started with `--metadata-only`, with entries of an opaque benchmark type that apply as nothing; (b) a
   separate program that links the Raft host. For each: which production code runs unchanged, which is
   replaced, and which files change. An arm that replaces the sender, the log or the follower sync is not
   this benchmark.
2. **Where each of the five figures is taken**, by function and line, and what taking it costs.
3. **What may not reach a real cluster:** how a benchmark entry type is refused by a member not started for
   it, so it can never enter a cluster that holds files.
4. **Files you will change.** `raft_host.c` has one writer at a time: if you need it, your code waits for
   the `--metadata-only` worker's phase 5, or goes to that worker. Say which.
5. What exists already that you reuse: [`efs-bench --bench meta`](../../src/bench/bench_local.c) (one local
   log), [`xprt_bench`](../../tests/perf/tcp_rdma/xprt_bench.c) (bare transport),
   [`tests/test_raft.c`](../../tests/test_raft.c).

## Then

One commit per step, a failing test first: the entry type and its refusal; the driver; the latency and split
output; the fixed-rate mode. Then the runs.

## Done means

1. Three members on three physical hosts, client on a fourth; every arm above with three repetitions,
   alternating; spreads given.
2. Killing a follower mid-run: commits continue on two members, and the output says so. Killing the leader:
   the run reports the election gap and loses no acknowledged entry (check the log index after restart).
3. The cost of the measurement itself: the same run with the split switched off, difference stated.
4. A member started without the benchmark mode refuses a benchmark entry, with a test.
5. `make -i test` on a Linux host shows no failing line that devel at the branch point does not show.

## Rules

- Branch from devel's head; no commit to devel. Merge only by the tech lead, on the owner's yes in the tech
  lead's session, after my review.
- Threaded code: a landing needs a green thread-sanitizer run on a host with libtsan; NOTRUN is not a pass.
- ORCD hosts only until Jan 10, through the `orcd` helper, tracker checkout first, every process in a screen
  with log and rc file, stores in the tracker-assigned `/data1/NN/<run>/`. Nothing deleted without the
  owner's yes by exact path. Rates only from physical hosts.
- No new timeout, sleep, or raised bound. No wire or disk format change for existing entry types.
