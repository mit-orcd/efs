# Alpha 1.4 metadata replication — technical appendix

[Return to the proposal](alpha-1.4-metadata-replication.md) · [Create path](#follow-a-create-to-durable-commit) · [Implementation and tests](#implementation-and-tests) · [Failure tests](#failure-tests)

The source walkthrough describes the [reviewed revision](#review-baseline).
The isolation fixture, selective transport and qualification runs are proposed.

## Isolation fixture

The two existing metadata benchmarks answer different questions.

| Entry point | What it measures | What is missing |
|---|---|---|
| [`efs-bench --meta`](../../src/client/efs_bench.c), `run_meta_bench` | `published_client_start` discovers members, establishes the view and session, and enables metadata batching. `meta_worker` drives real namespace RPCs without a FUSE mount. Omit `--size` to skip file writes. | Ordinary daemons still start data services. `run_meta_phase` reports aggregate results. A generic create omits the mount’s pending open. |
| [`efs-bench --bench meta`](../../src/bench/bench_local.c), local `run_meta_bench` | Local LSM operations and synchronous Raft disk appends, singly and in batches of 32. | No election, remote follower, quorum or namespace apply. Use this to estimate storage cost only. |

**First planned run.** On a checked-out disposable cluster with a fresh
export, start all peers in TCP mode. Use the matching build. Set `seed` to `HOST:PORT`,
`export_name` to the export and `run_id` to a unique decimal number.
This example exercises the existing client. It creates and removes test names.

```sh
EFS_TRANSPORT=tcp ./efs-bench "$seed" --meta --export "$export_name" \
  --dirs 1 --files 4096 --workers 8 --id "$run_id" \
  --phases mkdir,create,stat,getattr,readdir,unlink
```

1. **Instrument before isolating.** Extend `meta_worker` with per-operation
   outcomes, latency and a repeatable name schedule. Record retry identity and
   cleanup separately. Today the benchmark includes the PID in names, so
   fixing `--id` alone cannot reproduce shard placement. Replay the same
   operations on a mount. For equivalent
   regular-file opens, add a zero-payload variant using `bench_create_held` and
   `bench_release`. Time the extra stat refresh and lease release separately.
   Compare names, attributes, permissions and errors after restart. Account
   for kernel caching and extra RPCs even when the logical trace matches.
2. **Remove the data dependency on the server.** This is the `--metadata-only`
   start mode of [D173](decisions.md), as its [brief](../../review-20261217/out/a14-metadata-only-brief.md)
   defines it. At [`efsd.c`](../../src/server/efsd.c) startup, keep the real declaration,
   membership store, discovery, export, session and request handling. Start
   `server_raft_host_start` with dedicated metadata storage. Preserve metadata
   transaction recovery, fencing, cleanup and membership progress. Trace quota
   and root checks, `server_writer_pool_start`, `server_packer_start`,
   `server_recovery_start` and their shutdown paths. Separate fragment work
   there and inside the host’s GC and recovery threads. Check dependencies
   before suppressing any worker. An ordinary daemon with an idle writer pool
   is only the control.
3. **Prove isolation.** Start with empty files and directories. Count client
   writes, chunk GET/PUT, rebuild, erasure coding and local fragment engine
   calls from startup through shutdown. Fail on any attempted payload I/O,
   including background work. Deliberately issue a forbidden operation to
   prove the guard trips. If startup requires a layout, supply only deterministic
   test references at that boundary. Never synthesize a successful write.
   Require zero fragment servers, no mount and matching metadata after snapshot
   and cold restart. This establishes no file-data durability claim.
4. **Add a separate raw Raft workload.** Use `efs_raft_new` with the same disk
   store, durable-index handling, peer sender, receiver and timers. Supply a
   minimal ordered apply callback that records a digest of test commands in
   a private fixture. Use separate stores from namespace tests. Check replay
   against the submitted history. Keep any memory-only diagnostic outside
   production and label it volatile. Never substitute a second metadata store.

The [session fixture](../../tests/live/client_namespace_session.c) and
[its driver](../../tests/live/gc_reclamation.py) provide replay and fencing
cases. The [route smoke test](../../tests/measure/metadata_route_smoke.c)
checks the old `efs_msg_inode_reply` size. The handler now sends
[`efs_msg_inode_lookup_reply`](../../include/efs/protocol.h), including parent
information. Correct that assertion before reusing the fixture. Its direct
TCP calls also bypass connection upgrade.

## Follow a create to durable commit

The paths below were checked in C. Most server symbols are in
[`raft_host.c`](../../src/server/raft_host.c), consensus functions in
[`raft.c`](../../src/raft/raft.c), and message dispatch in
[`handler.c`](../../src/server/handler.c).

1. **Client and ingress.** [`ll_create`](../../src/client/efs_fuse/main.c)
   calls [`ll_create_run`](../../src/client/efs_fuse/ll_run.c) and
   [`efs_fuse_create_at`](../../src/client/efs_fuse/namespace.c). The retained
   path uses [`efs_client_create_begin` and `create_request_rpc`](../../src/client/inode_rpc.c),
   `EFS_MSG_CREATE_RETAINED` and `server_raft_host_create_retained`. A plain
   [`efs_client_create`](../../src/client/ops.c) goes through
   `efs_client_rpc_create`, `rpc_create_target`, `EFS_MSG_INODE_CREATE` and
   `server_raft_host_create`. The retained path uses `host_create`. Both reach `host_create_ex`.
   Preserve the session, operation ID, replay receipt, parent checks, forwarding
   and pending-open proof. Respect [K372](k/K372.md) when a retained create
   reaches its deadline. Follow `efs_client_create_abandon` and settle any
   unknown outcome before scoring it. The namespace command records metadata. Adding a
   payload in the benchmark separately invokes `efs_client_write` and sync.
2. **Proposal.** `host_create_ex` resolves the parent and dentry shards. Trace
   `host_hashed_create_txn` separately from the direct `pack_create_cmd`,
   `host_propose` and `host_wait_verdict` case. `host_propose_impl` reaches
   `efs_raft_propose` or the staged `efs_raft_propose_local` path. The leader
   appends locally. `host_durable_synced_mode` maps the shared log’s synced byte
   offset to covered indexes per group. One flush can cover both groups.
3. **Send.** `send_ae` and `send_msg` invoke the callback installed by
   `attach_replica`. `host_send` encodes with [`efs_wire_raft_encode`](../../src/wire/wire.c)
   or fills an already prepared frame. It queues under the host lock without
   doing network I/O. The per-peer `host_sender` releases the outbox lock
   before sending `EFS_MSG_RAFT`. Preserve entry admission, retry on pressure,
   priority, heartbeat retraction and read-probe coalescing. `host_sender_depth`
   caps the pipeline at eight frames and respects RDMA message capacity.
4. **Receive and persist.** `server_raft_host_inbox` can handle read control
   inline, coalesce, enqueue or refuse a frame. `host_pump` and `drain_inbox`
   use `efs_wire_raft_decode` and call `efs_raft_recv_batch`. `on_ae_req` checks
   the term and log prefix and resolves conflicts. For a batch,
   `recv_batch_finish` calls `receive_persist` through `host_receive_persist`.
   The pump releases the host mutex while the group stays fenced.
   [`disk_batch_end`](../../src/raft/raft_disk.c) calls
   [`raft_log_defer_end`](../../src/raft/raft_log.c). Trace the covering
   `fdatasync` and any failure. The batch checks ownership, term, boot and
   storage state before releasing replies. It can reply before follower KV apply.
5. **Return.** The follower queues `AE_REP` back through its own sender.
   `on_ae_rep` updates confirmed progress. `try_commit` requires a current-term
   entry and `quorum_ok`. With the durable cap armed, the leader’s own vote
   stops at `durable_idx`. `apply_committed` calls `host_apply` and
   `host_apply_dispatch`. The waiting caller checks the verdict and returns
   the row or error. [`ll_finish_create`](../../src/client/efs_fuse/ll_run.c)
   can use the committed row directly and releases the open reference if
   the kernel rejects the reply.

| Signal | What the observer can conclude |
|---|---|
| Local RDMA send completion | The transport can retire the corresponding send resources. |
| Empty `EFS_MSG_RAFT_REPLY` | The remote handler responded. It ignores the inbox return code, so even a refused frame can get this reply. |
| Valid successful `AE_REP` | Raft can use the proven log prefix for that peer, subject to its term and progress checks. |
| Quorum, apply and operation verdict | The leader has a committed result. The client can still lose the response and must resolve the same operation ID. |

### Reads, transactions and recovery

- **Lookup and getattr.** [`ll_lookup` and `ll_getattr`](../../src/client/efs_fuse/ll_run.c)
  enter [lookup](../../src/client/efs_fuse/lookup.c) and [getattr](../../src/client/efs_fuse/getattr.c).
  Count memo hits and parked calls separately. `efs_client_rpc_lookup_parent`
  returns parent permission information with the child. `server_raft_host_lookup`
  uses `host_lookup_once`, `host_read_index_pair` and additional shard checks.
  `efs_client_rpc_getattr` reaches `server_raft_host_getattr`, which checks
  uncached generation or reads the required inode lanes. Missing groups can
  cause forwarding. Preserve the [read proof](../../src/server/read_proof.c),
  correlated probe responses and applied-index barrier. A write quorum alone
  cannot authorize a new read.
- **Rename.** `server_raft_host_rename_at` checks replay and destination state.
  Follow `host_rename_txn_prepare`, `efs_txn_coordinator` and `host_txn_commit_ex`
  or `host_txn_commit` across participants. A single log orders one group.
  Test visibility and recovery of the whole rename independently of log speed.
- **Elections.** `host_pump` drives `efs_raft_tick`, `start_prevote` and
  `start_election`. Vote messages use the same sender and return through
  `efs_raft_recv`. Observe term changes, invalidated read proofs, abandoned
  proposals and retries while a peer reconnects.
- **Snapshots and restart.** `host_maybe_snapshot` and `host_snap_open` pin
  the snapshot. `send_snap` reads chunks through `host_snap_read`.
  `on_snap_req`, `host_snap_chunk`, `host_snap_import_pump` and
  `efs_raft_snap_imported` handle installation. Check `on_snap_rep` and
  subsequent log catch-up. Startup opens `efs_kv_lsm_open` and
  `efs_raft_disk_open` with `EFS_RAFT_DISK_SYNC`. `attach_replica` arms
  durability and restores the applied position through `load_applied` and
  `efs_raft_restore_applied`. Verify interrupted import as well as clean replay.

### Which traffic uses RDMA today?

[Client connections](../../src/client/node_cache.c) and
[`server_peer_conn_new`](../../src/server/peer_pool.c) start on TCP and can
call `efs_rdma_client_upgrade`. The server handles `EFS_MSG_RDMA_SETUP`.
[`conn_pick_send_chan`](../../src/common/protocol.c) selects RDMA whenever
the connection has an RDMA context, independent of frame type or size.
Thus the generic Raft sender can move elections, snapshots and replication
together. Actual transport on a particular cluster still needs observation.

[`rdma.c`](../../src/common/rdma.c) already provides registered buffers,
`post_recv`, `recv_poller`, `post_send` with `IBV_WR_SEND` and inline support,
`reap_sends` and `efs_rdma_conn_destroy`. Reuse the
[message layer](../../src/common/rdma_message.c) for negotiation, segmented
receive, credits and bounds. Follow `efs_conn_recv_msg` through
`conn_rdma_frame` and message release. The TCP socket remains relevant to
connection lifetime. `auto` can retain TCP on a clean upgrade refusal.
A broken upgrade or strict RDMA failure destroys the connection.

## Implementation and tests

Review each step separately. Apply the [proposal’s stop rules](alpha-1.4-metadata-replication.md) in steps 1 and 3.

| Step and current caller | Contract and observation | Test and way back |
|---|---|---|
| 1. Trace `run_meta_phase`, `host_sender`, `drain_inbox` and `try_commit` | Extend [`EFS_BATCH_OBS=1`](../../src/common/batch_obs.c) with sampled correlation; it has no wire samples for log entries today. Measure parent contention, dispatch, queue, flush, quorum, apply and tracing cost. Keep wire and disk formats stable. | Compare identical traces with counters on and off. Disable sampling. |
| 2. Isolate `meta_worker` and `server_raft_host_start` | Use the [isolation fixture](#isolation-fixture). Preserve identity, recovery and committed state. Count attempted fragment calls. | Extend [bench CLI](../../tests/test_bench_cli.py), [session](../../tests/test_namespace_session.c) and restart cases. Start without `--metadata-only`, on fresh stores, to return to full members. |
| 3. Establish controls around `efs_raft_propose` | Measure echo, raw durable commit, real metadata, mounted metadata and full EFS separately. Record depth, entries per flush and the critical path. Set the threshold here. | Extend [transport bench](../../tests/perf/tcp_rdma/xprt_bench.c), [Raft](../../tests/test_raft.c) and [store](../../tests/test_raft_store.c). Replay on unmodified TCP. |
| 4. Narrow the choice at `host_sender` and `server_peer_conn_new` | First wrap connection selection and retirement on TCP. Preserve codec bytes, priority, ownership, deadlines and response checks. | Compare encoded frames and committed histories. Run [deadline](../../tests/test_peer_pool_deadline.py) and [ACK window](../../tests/test_raft_ack_window.py) cases. Revert the wrapper independently. |
| 5. Select AppendEntries at `host_sender_pick` and send time | Negotiate per peer. Measure actual channel by message type, refusals, reconnects and lag. Keep the existing receiver and persistence checks. | Extend [RDMA transport](../../tests/test_rdma_xprt.c), [message](../../tests/test_rdma_message.c) and [segmentation](../../tests/test_rdma_segmented.c) cases. Disable selection and reconnect on TCP. |
| 6. Tune `host_sender_depth` and `efs_rdma_send_frame` | Vary inline use, pool sizes, batching, bounded depth and polling separately. Record CPU, completions, stalls and tails. | Repeat credit exhaustion and [slow sync](../../tests/test_raft_slow_sync.py) under each setting. Restore each previous setting independently. |
| 7. Qualify restart and mounted callers | Check acknowledged history, recovery time, unrelated-group progress and application latency. | Run the failure matrix and project test chain. Demonstrate same-build TCP restart using the same stores. Keep the feature off if any check fails. |

### Proposed connection policy

- Use a dedicated connection per participating peer direction. Keep one
  ordered stream per peer and group for populated and empty `AE_REQ`,
  including heartbeat and ReadIndex traffic. Route matching `AE_REP` on the
  reverse sender. Preserve the existing scheduler’s priority decisions before
  transmission. A sender batch currently drains replies on one connection.
  Stop a batch at a channel change and drain its own replies before switching
  in the first prototype. Measure the resulting stalls. Never split empty and populated requests by size.
- First compare **dedicated TCP against dedicated RDMA** with identical queues.
  Pin clients, votes, management and snapshot transfers to their existing TCP
  paths in both runs. Replicated membership commands inside a log entry stay
  with that entry. A connection upgrade applies to the whole connection.
  Selecting individual frames on an upgraded socket would violate
  `efs_conn_wait_request`. Per-peer policy and capability agreement are proposed
  additions. The process-wide `EFS_TRANSPORT` switch alone cannot do this.
- Keep bounded buffers and posted receives. Reserve capacity for replies,
  elections and recovery. Never reuse a live buffer before completion or safe
  teardown. Fence a failed connection generation, retire outstanding work,
  establish a fresh connection and let Raft match the log and retry. Reject
  stale completions. Pass valid higher terms to Raft. A late failure must
  never erase newer proven progress. Track boot ID separately from connection
  generation.
- Test strict failure and explicit TCP recovery separately. Report channel,
  transition reason, backlog and reconnect count per direction. Mixed transport
  means peers running the **same build** with different capabilities. Preserve
  declaration and build checks. Roll back by disabling selection, draining or
  retiring both directions and restarting in TCP mode without a format change.

### Compare like for like

Start with three physical voters and a separate client. Repeat with four
members, mixed links and supported larger layouts. Record actual placement.
[`efs_md_group_voters` and `efs_raft_shard_group`](../../include/efs/raft.h)
default to group 0 for odd shards and group 2 for even shards. Both use
members 1–3 at three nodes. With four or more, group 2 defaults to 2–4.
Reconfiguration can change the voters. Compare colocated and split leaders
and rotate leadership. Use RXE and loopback for functional checks only
under [D160](decisions.md).

| Question | Paired runs |
|---|---|
| Where does time go? | Echo at observed message sizes, raw Raft, replicated namespace, mounted namespace, full EFS. Keep the local storage benchmark alongside them. |
| Which change helps? | Current TCP, tuned TCP, existing upgraded connections, dedicated TCP and selective RDMA. Match batching and queue limits. Repeat inline and polling changes one at a time. |
| Where does it saturate? | 1, 8, 32 and 128 outstanding operations, then a bounded sweep beyond saturation. Current `--workers` accepts at most 64. Use multiple generators with distinct names and measure actual outstanding work. |
| What does the application see? | Exclusive create, lookup, getattr, readdir, mkdir, unlink, chmod and same-group and cross-group rename. Compare one busy directory with many, cold and warm caches, and record actual shard distribution. |
| Does it survive interference? | Idle links, snapshot catch-up and a paused follower. Add concurrent bulk traffic, checkpoint bursts and rebuild in full EFS. Measure the slow voter after a leader change. |

Correlate client session and request ID with group, term, index, peer, boot
and connection generation. One transaction may span multiple indexes. Mark
proposal, queue, send, validation, log sync, semantic reply, quorum, apply
and client completion. Use local monotonic intervals unless clocks are
calibrated. Overlapping stages cannot be summed. Report leader proposal to
durable quorum separately from client submission to success.

Record successful operations/s, p50, p95, p99 and p99.9, attempted load,
timeouts, retries, stalls, errors, CPU time per durable commit, polling cores,
queue depth, entries per flush, flush latency, follower lag and elections.
Hold revision, build, durability, fixture and workload constant. Record dirty
state, NIC and firmware, link speed, CPU and NUMA placement, storage and I/O
mode, membership, cache state, payload distribution, generator, warmup and
duration. Alternate paired runs at least five times and publish each result
and its spread, including failed runs.

### Failure tests

| Inject or race | Required observation |
|---|---|
| Kill the leader before persistence, after quorum before client reply, and during reconnect | Acknowledged successes survive supported failures. Reconcile ambiguous operations with receipts and final history. Replaying the same identity has one effect. |
| Isolate a minority, change leaders, delay, duplicate or reorder replies across boots, terms and connections | No false quorum, stale read proof or regression of confirmed progress. All reachable voters converge after healing. Include a heartbeat that arrives ahead of missing entries. |
| Drop RDMA while TCP remains healthy, then lose TCP with RDMA active | Observe actual teardown, including control-socket loss. Verify strict failure, fresh TCP recovery and same-store restart. No silent fallback or stranded buffers. |
| Exhaust credits, fill the inbox, pause one follower, then transfer leadership | Bound memory and outstanding frames. Keep other groups moving. Verify retransmission after refusal, complete catch-up and eventual release of all buffers. |
| Delay or fail a log flush, interrupt snapshot import, then cold-start | No success based on an unflushed prefix. Check fencing, applied position and replay. Compare committed logical state per group at the same applied index after quiescence. Process crashes alone cannot establish power-loss safety. |
| Race independent clients on exclusive create, rename across groups and permission changes | Exactly one create winner, atomic namespace visibility, fresh authorized reads, and no leaked pending opens. Check both standalone and mounted paths. |

Use the existing `EFS_FAULT_RECV_PERSIST_FILE` pause in a private fault build
to hold a follower at its persistence barrier. Verify a transport reply cannot
advance that voter’s match index. Withhold the other follower’s response
when testing whether the leader can commit. Inject a sync error separately.
Extend [read probes](../../tests/test_raft_read_probe.py),
[read freshness](../../tests/live/raft_read_freshness.py),
[sync rotation](../../tests/test_raft_sync_rotation.py),
[log tail](../../tests/test_raft_tail.py) and
[snapshot lag](../../tests/live/rdma_snapshot_lag.py). Include peer, restart
and storage integration before recommending a default.

[D36](../how-it-works/architecture.md) targets preservation of acknowledged
data and authoritative metadata after any two permanent losses at four
nodes. Continued writes would require a surviving quorum. Two lost voters
can leave a single voter with an incomplete prefix. Two missing fragments
can make a 2+1 stripe unrecoverable. The [current checklist](alpha-1.0-2plus1-checklist.md)
retains 2+1. Keep that protection gap separate from this transport decision.

### How to qualify a change

Follow [AGENTS.md](../../AGENTS.md), [test selection](../how-it-works/testing.md#choose-tests-for-a-change)
and the [alpha test chain](../testing/test-plan.md). Start with
`python3 scripts/tests_for.py raft` and select the affected callers too.
Use tracker checkout and a worker thread for evidence and questions. Verify
the mounted data volume, assigned writable store, `EFS_STORE_ROOT` and mount
root before launching daemons. Keep stores off scratch and leave live
`orcd-mini` untouched. Clean up and check in the fixture.

Show the regression failing before the fix and passing afterward. Run
`make test`, the relevant thread sanitizer cases, `make test-long`, mini-chain
POSIX, then the TCP and RDMA testers in parallel with the change-specific
case. Record PASS, FAIL or NOTRUN, exact build identity, commands, limits and
cleanup. Keep raw traces outside Git. Opus reviews worker code and integration,
Fable reviews the design and evidence, and Mike authorizes the merge by Opus.

### Review baseline

Astra reviewed `devel` at `e3b3b551adaece59de564d2ed44c4f99c8224813`.
The subsequent change through `312e96ce3` touched defect documentation only.
Pin the actual comparison build and recheck these paths before measuring.
Keep the storage layout and FUSE transport constant across trials.

Graphify 0.9.97 recorded the same SHA and all 3,668 input hashes matched.
The extractor warned about `include/efs/protocol.h`, `src/client/efs_fuse/ll_run.c`
and a sync shim. Direct edges from `send_msg` to `host_send`, `receive_persist`
to `host_receive_persist` and `apply_committed` to `host_apply` are absent.
The callback assignments in `attach_replica` and the sender and pump queues
supply those links. Recheck them when pinning the experiment build.
