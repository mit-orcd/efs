# K386: writers scaling on plain devel, and sizing of option (a) (Dec 18)

Scope: plain devel `312ad940d` (no prints, no timers), host node9900, one run shape: every writer rewrites the same 8-chunk span (`same_chunk_writers.py N multi 0 --count 20 --chunks 8`), 20 calls per writer, 5 reps per count, writers on one mount and on two mounts. Nothing here is a fix. Sizing of option (a) is in the second part and is a design, not a build.

## 1. Figures

Each call is one `pwrite()` of the 8-chunk span plus `fsync()`. Times are per call. Every run passed `--check` (the final file is one writer's whole image) and every call returned 0 (no `errno`, no EIO).

Worst call over 5 reps (ms), median of per-rep medians (ms), and the STALE replay rounds per call (a proxy: lines of `report-stale:` in the mount logs divided by calls):

| Writers | Mounts | Worst call (ms) | Median call (ms) | Errors (any errno) | EIO | STALE rounds per call |
|---|---|---|---|---|---|---|
| 2 | 1 | 72 | 6.2 | 0 | 0 | 0 |
| 4 | 1 | 90 | 15.3 | 0 | 0 | 0 |
| 8 | 1 | 140 | 33.2 | 0 | 0 | 0 |
| 16 | 1 | 364 | 62.0 | 0 | 0 | 0 |
| 2 | 2 | 207 | 7.7 | 0 | 0 | 0.29 |
| 4 | 2 | 372 | 13.7 | 0 | 0 | 0.24 |
| 8 | 2 | 657 | 26.9 | 0 | 0 | 0.19 |
| 16 | 2 | 1377 | 55.5 | 0 | 0 | 0.17 |

Per-rep detail is in the run logs (`k386-scale-r<rep>-m<mounts>-w<writers>.log`, listed in section 4). Per-rep worst calls at 16 writers on two mounts: 1173, 1177, 1072, 1251, 1377 ms.

What the figures say:

- No call failed at any count, on either layout, in any rep. The EIO path was not reached.
- Worst call grows roughly linearly with writers on two mounts (657 ms at 8, 1377 ms at 16, a factor of about 2.1). The 30 s bound would be reached near 350 writers if that trend held. That is an extrapolation from two points, not a measurement.
- On one mount no STALE round was logged; the writers share one mount's dirty state, so they do not race each other at the owner.
- The 8-writer, two-mount case here is 0.66 s worst. The earlier 8-writer, two-mount runs on amd today (same shape, same write code path) were 8.2 to 20 s. That gap is about 10x and is not explained by the code. Plausible causes, none measured: the host (node9900 has 192 CPUs and runs other gates; amd has 32), the libfuse build (amd ran libfuse 3.18.2, node9900 a private 3.18.3 build), and load on the host at the time. Until the same plain build is run on amd, the amd tail should be treated as host-dependent, not as a devel property at 8 writers.

Shape of the workload (answering the reading in the question): every writer's `pwrite()` covers the same range, offset 0, C chunks, so the writers fully overlap. Ordinary workloads with this shape: several processes writing one shared file at a fixed offset (a shared log header, a checkpoint slot), and MPI-IO collective overwrites of one region. Both are fable's reading; the driver does not model either directly.

## 2. Option (a): arrival-order admission at the owner for overlapping units

### 2.0 Risk first: what a parked unit blocks

- **What blocks.** A parked unit holds its REPORT reply, so the handler thread that serves that connection blocks until the unit is released. The dispatch is one thread per TCP connection, served in turn (`efsd.c:673` `conn_thread` into `server_handle_conn`), so a parked unit blocks its own connection, not a shared pool. The client checks a connection out for one request at a time (`inode_rpc.c:32`: "Checkout is pool serialization (16 conns/node)"), so a parked unit does not delay another request on its own socket. It does use one of that client's 16 connections to the owner node: 16 parked units from one mount would take the whole pool, and that mount's other calls to that node would wait for a checkout. That is a new cost of parking that the cap must cover (see below).
- **Unrelated files.** A parked unit must not hold any lock while it waits (no raft lock, no `g_unit_mu`, no KV lock). If it does, every file behind that lock waits, which is the real risk. The design rule is: release everything before the wait, and re-take nothing until the wake. The remaining cost to unrelated files is the connection budget: each parked unit uses one connection slot out of `EFS_SERVER_MAX_CONNS` (4096, `server_internal.h:15`), and one stack.
- **Cap (proposal, not measured).** At most 16 parked units per inode and 256 per server, and at most 8 per client mount to one owner node, so a mount keeps at least half its 16 connections to that node for other calls. 256 is 6% of the server connection cap, so a hot file cannot exhaust connections for the rest of the server.
- **A capped-out unit** is refused the park and goes down today's path: PREPARE, STALE on a base mismatch, replay. So a capped-out unit is no worse than today. It is not worse, and it is not better.
- **Retries bound.** The queue bounds retries to about N-1 waits per call, not to zero. A woken waiter still runs PREPARE against the newest generation, and a commit from a unit that was not in the queue (one that arrived after the queue drained, or after the cap refused it) can land between the wake and the PREPARE. Then the waiter STALEs once more and replays. Zero retries is not guaranteed.

### 2.1 What the queue has to do, and what it does not

A STALE is decided against the chunk's committed generation (`publish.c:377`, `if (expect != committed) return EFS_ERR_STALE;`). A queue that holds a losing unit until the earlier overlapping unit commits does not by itself make the unit succeed: its base is still the old generation, so it fails the same CAS once more. What the queue changes is the number of retries. A unit waits for the overlapping commits it must follow, then replays once against the newest generation. A call with N overlapping writers then needs at most N-1 waits and one replay per wait, instead of the optimistic loop of 7 to 118 rounds seen in the diagnostic.

### 2.2 Where the queue lives

- Site: the owner is the inode group's leader; the REPORT enters at `server_raft_host_report` (`raft_host.c:33761`), then `host_report_resolve` (`raft_host.c:32555`), then the PREPARE stage (`host_pub_unit_txn` / `host_pub_unit_stage`, `raft_host.c:31661` and `31795`).
- State: one volatile record per inode on the owner: the units in flight (PREPARE done, RESOLVE not yet applied), each with its chunk set, and a FIFO of parked units (unit identity, client uuid and session epoch, arrival sequence). Volatile means it is not in the KV and is not in the raft log.
- Wake: the queue is released when an in-flight unit's RESOLVE applies. The RESOLVE result is already computed in `host_pub_set_settled` (`raft_host.c:31904`) and the commit path near `raft_host.c:31955-31965`; the wake hooks there.
- Holding the reply: the request's handler thread blocks on the queue instead of answering (`handler.c:1422-1433`, the REPORT reply sends). The reply is unchanged on the wire.

### 2.3 Wire change

None. The owner holds the reply; the client sees either a normal reply or the existing `NOT_PRIMARY` route bounce. The client's REPORT deadline is unchanged (`write.c:13421`, `report_clock_ms() + 30000`).

One cost to size: a parked unit holds a handler thread. The queue depth is bounded by the number of writers of that inode, but the handler pool must not be exhausted by parked waiters. A cap on parked units per inode, with the overflow refused as today (BUSY), is part of the design.

### 2.4 Leader change

The queue is volatile, so a leader change loses it. The waiters on the old leader get `NOT_PRIMARY` or a broken connection and re-send the REPORT with the same publication id. The re-sent unit is evaluated at the new leader without a queue position: it is either committed or STALE once, and the STALE then takes the existing replay path. Publication ids already make a re-sent unit idempotent (the "twin attempt" handling in `host_pub_unit_abort`, `raft_host.c:31755`, and the K13 ticket). So no durable queue state is needed. The cost of a leader change is one extra replay per waiter, not a lost or duplicated write.

### 2.5 Bound on one waiter

A waiter holds at most the client's existing 30 s REPORT deadline (`write.c:13421`). The waiter's wait ends on an event (an in-flight unit's RESOLVE), not on a timer, following D64 (`docs/status/decisions.md`, D64: "a wait ends on an event ... not on a timer"). For N writers over one chunk set the expected wait is at most N-1 commits, each a PREPARE plus DECIDE plus RESOLVE. That is the same order as the one-replay cost measured in the replay print (about 31 ms per round at 16 writers). This is an estimate, not a measurement: N x (commit + replay) per call.

### 2.6 A dead client at the head

- A parked head unit has not been PREPAREd: it holds no owner state and nothing to recall. The owner drops it when the handler's connection is gone or when the waiter's 30 s no-progress budget ends with no event (D64, D78).
- A head unit that was PREPAREd and is in flight is recovered by the existing finisher (`host_fin_add`, `raft_host.c:31661` region), which resolves the unit as today.
- Grants are not taken automatically: D78 ("nothing takes the owner's grant automatically, so D59 stands"). Only an operator fences a session.

Note on the K384 reference in the request: the K384 row on devel does not state a 30 s recall rule. The 30 s rule that applies here is D64 and D78.

### 2.7 Overlap with grok's 4a frontier

Grok's branch `grok/append-4a` (worktree `/Users/mike/git/efs-append-4a`, uncommitted changes in `src/meta/meta_apply/publish.c`, `append.c`, `rows.c`) makes a REPORT that ends beyond an append frontier return BUSY to any writer that is not the holder (`publish.c` around lines 336-350 and 411-425 in the worktree, using `cur.frontier`, `cur.nopen` and `ln.append_holder`). That is a BUSY, not a queue: the caller retries.

Overlap:

- Both put an owner-side test on the same publication path, and both key on a per-inode "holder" or frontier.
- 4a's state is durable (the append row and the lane copy of the bar in the KV). Option (a)'s queue must stay volatile. They must not share the record.
- What can be shared is the wake: "park until the in-flight unit on this inode resolves" is the same event 4a needs if it ever wants to queue instead of BUSY. One helper, two callers, no shared durable state.
- Recommendation: do not share the record; share only the wake helper, and only after 4a lands. Until then (a) touches the REPORT path in `raft_host.c`, and 4a touches `publish.c`, so the two patches do not conflict on the same lines.

## 3. What is not established

- The 8-writer tail on amd is not reproduced on node9900 with the same code. That is the largest open question for the 1.0 decision. The same plain build should run on amd when the host is free (it was held by `k372-cells` at 19:00 and was not taken).
- Rounds per call on node9900 come from a proxy (report-stale lines per call), not from a per-call id. The per-call distribution from the earlier diagnostic (median 7, max 118 at 8 writers, on amd) is the only per-call round data, and it came from the amd host.
- The queue design in section 2 is not built or tested. Its bound is an estimate.

## 4. Run artifacts

- Host: node9900. Tree: `/data1/efs/src/k386-p` (plain devel `312ad940d`, private libfuse 3.18.3, the driver patched for `--mounts` and per-call lines, `scripts/evidence/task-gb/same_chunk_writers.py`).
- Store roots: `/data1/efs/runs/k386p/c-*` (40 kept run dirs).
- Logs: `/data1/efs/logs/k386-scale-r<rep>-m<mounts>-w<writers>.log` (driver output) and `-mlogs.log` (mount logs), progress `k386-scale-progress.log`, build `k386-p-build.log`.
- Scripts: `/data1/efs/runs/k386-scale.sh` (the run), `/data1/efs/runs/k386-pbuild.sh` (the build), `/data1/efs/runs/k386-scale-an.py` (the table).

## 5. Diag run on intel2 (build k386-diag2, Dec 18)

Build: plain `312ad940d` plus the prints only (`src/common/k386_diag.{h,c}`, `k386c` in `write.c` report loop, `k386o` wrapper around `server_raft_host_report`, thread-local fsync timer in `raft_log.c`). Unit proofs on the Mac: `tests/k386/test_k386_diag.c` (P1: one 2.5 s call plus 100 fast calls gives exactly 3 lines; P2: two fsyncs of 3 and 4 ms sum to 7.000 ms). Mount proof on intel2 (2 writers, 60 calls): `k386c` printed from both mounts and `k386o` from the owners, each line type seen at least once. Owner fsync was 0 in the proof: the commit fsync is not on the handler thread for these rounds, so the owner's fsync figure is not reliable (fallback: member's own log, not done).

Conditions: intel2 (8 CPUs, one XFS NVMe data disk), 2 mounts, multi mode (all writers overlap, 8 chunks), 60 calls per writer, 3 reps, all RC=0, all errno 0.

| Writers | Worst call (s) | Median (ms) | p99 (s) | Slow calls (>2 s) | Rounds in slow calls | Longest single wait (ms, site) |
|---|---|---|---|---|---|---|
| 8 | 15.8 / 9.6 / 10.9 | 332-365 | 3.0 / 4.4 / 7.1 | 3, 8, 6 (17 total) | 27-195 | 65-181 (replay 15 of 17, pace-busy 1, rpc 1) |
| 16 | 13.8 / 13.1 / 16.2 | 711-760 | 13.3 / 10.3 / 12.5 | 12, 17, 10 (39 total) | 27-185 | 68-145 (replay 37 of 39, pace-busy 2) |

Reading:
- Every slow call had 20+ rounds: starvation, not one long wait. The longest single wait is 65-181 ms, so no single wait dominates the call.
- Per round, a slow call spends about 80 ms in the replay (79-84 ms over all slow calls). On amd, the earlier split was 31 ms per round (PUT 21, verdict 9). The replay is not split further in this build.
- Owner rounds are short: median 0 ms, max 63 ms, sampled. The time is on the client's replay loop, not the owner's round.
- vmstat over the runs: CPU idle median 37-39%, I/O wait median 31-34%. iostat on nvme0n1: %util 99-100% for the whole run, w_await median 1.5 ms. The data disk is busy all the time while the CPUs are not saturated. Not a CPU-saturation effect.
- fsync and pwrite: the client's report time (fsync) accounts for the whole slow call. pwrite was not timed separately, so the pwrite share is not on record.

Not measured here: node9900 and amd under this build; the replay split; the owner fsync (attribution).
