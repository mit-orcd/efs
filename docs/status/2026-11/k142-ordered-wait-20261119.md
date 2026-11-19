# K142: an ordered wait for appenders on a shared file

Row: [K142](../k/K142.md), parent [K137](../k/K137.md) ([page](k137-shared-append-stall-20261113.md)). Evidence summary; raw output stays outside Git. Verdict: see "Results" (filled in after the runs).

User ruling (Nov 19): build an ordered wait; the invariant is not scoped down. No attempt count, timeout or handoff window is changed.

## Invariant

On a healthy cluster a waiting appender is served before appenders that started waiting after it. Its wait is bounded by the holders ahead of it, and no append fails.

## Design (written before the code)

### What was measured

Under a foreign OPEN hold a waiter polls with probes (`append.c`, reserve loop; `host_append_probe`). The file is free only briefly: the owner publishes every 32 writes or 1 s, then opens a 100 ms handoff window. A free answer is lost to another waiter's reserve plus its fence 16 to 57 % of the time, and a new write reserves without probing, so nothing favours the oldest waiter. The third K137 review measured 16 mounts x 2 threads x 1 file for 300 s: EIO in 6 of 32 threads (node9900) and 7 of 32 (fstor007), cluster healthy.

### Who keeps the queue, and where

One FIFO per inode in `src/server/append_queue.{c,h}`: a fixed table of 256 entries in the memory of the process that executes the append, guarded by one mutex. An entry is `(ino, client uuid, arrival number, last-heard ms)`. The key is the mount's uuid, not the identity: every probe takes a fresh seq, and the foreign-OPEN check of `append_foreign_open` is per uuid too. Threads of one mount share one place; what orders them inside the mount is the append stripe, which is not FIFO, and does not matter for the invariant (the invariant is between mounts: a mount's second thread is served with its first because the mount is the one that holds the rows).

Which process: `server_raft_host_append` runs the append only on a node that hosts both groups and is the covering leader (`host_leader_cover_pick` answers NOT_PRIMARY otherwise, `host_fwd_append` forwards to a host of both groups), so one process executes the appends of an inode at a time. The queue is that process's memory and is not replicated.

The gate sits in `host_append_owner`, after authority and session admission (so a fenced or unregistered session is refused before it can enter or refresh an entry) and before capture. It covers real reserves and probes; the abandon/fence path is untouched. Server changes in `raft_host.c`: three small static functions next to `host_append_probe` and two call sites in `host_append_owner`. `meta_apply/*` is not touched, and the client (`append.c`) is not changed at all: a queue refusal is the foreign-OPEN answer the client already waits on with fence-once and probes.

### How a new write joins behind the waiters

A reserve or probe that arrives while someone waits on the inode is in one of four states: nobody waits (the common case, one counter test under the mutex, nothing else), it is the head, it waits behind the head, or it is not queued. A non-head caller is refused with `EFS_ERR_FOREIGN_OPEN` and queued at the tail (or its stamp is refreshed), unless it is a holder (next section). Also any foreign-OPEN answer of capture, for a reserve or a probe, queues the caller. So a mount joins the queue at its first refusal, in the order the refusals reach the leader, and a new write that finds a queue joins behind it instead of racing for the free file. Cost: the new write's reserve is refused and fenced once, as it is today when the file is held; nothing per poll.

### The holder is never refused

A mount that owns OPEN rows on the file must pass the gate even when others wait. Its refused write would stay in flight, the in-flight write keeps the idle publication from closing its rows, and the K137 cycle is rebuilt (the head waits for rows the holder cannot publish); the mutant that refuses holders (below) fails the K137 shared-append gate for exactly this reason. Capture answers OK both for a holder continuing its burst and for a new write on a free file, so its answer cannot tell them apart. The gate therefore refuses a non-head only on positive evidence that the caller owns no OPEN row: capture refuses the caller for another uuid's OPEN row, or the append cursor says no row is OPEN at all (`efs_meta_apply_append_state`, the public read, `nopen == 0`: the file is free). Anything else, including an error or doubt, lets the request through to capture. Both reads are read-only; `meta_apply/*` is not edited. (A first version tried a second capture under a flipped uuid; capture refuses an unregistered session, so it always read "holder" and every non-head passed. The first live run of the ordered-wait test showed it.)

Only appenders that are not waiting are exempt: a holder arrived at a file it owns, it did not start waiting. The holder's reach is bounded by the client: it publishes at its next write after 32 writes or 1 s, and after the publication its rows are closed, so its next write is a non-holder and queues.

The check sits before capture; if the holder publishes between the check and the reserve, one write of a mount that did own the file at arrival passes: it lost nothing to anyone who had waited longer than the publication, and the head is not harmed (its next probe sees the new OPEN row and waits one more turn). Argued, not removed; the exact-image compare of the cursor in the reserve still guards the data.

### How the head is granted

Nothing is "pushed". When the owner publishes its rows are closed and the file is free for exactly one uuid: only the head passes the gate, every other mount (queued or not, unless it holds rows, and nobody does while the file is free) is refused before capture. The head's next poll (at most the 50 ms backoff plus a round trip, inside the 100 ms handoff window and in any case never lost to anyone) finds it free; its probe answer is OK, it sends the real reserve, and the entry is removed when that reserve is granted. The next arrival is then the head, and the file is held by the previous head (a foreign OPEN row), so the rest keep waiting until its publication. The head leaves the queue on its granted reserve, not on a probe OK (a probe grants nothing).

### How a waiter leaves without blocking the ones behind

Every poll, refusal or gate pass of a uuid refreshes its `last-heard` stamp. Time is `CLOCK_MONOTONIC`, read inside the queue's mutex (review B1: a wall clock read outside the lock let an older reading expire live entries by unsigned underflow, and a wall-clock step would expire all; the unit test pins a reading older than a stamp, a backward step and a forward jump). An entry not heard from within `EFS_AQ_LEASE_MS` (1000 ms) is dropped the next time anyone looks at that inode. A waiter polls at least every 64 ms (the client backoff cap) plus a round trip, the publication wait and the stripe; 1 s is more than ten of its poll intervals. This is a new bound, not a raised one: a live waiter that is expired by mistake only loses its place and queues again at the tail; a waiter that gave up (EIO, unmount, process death), whose mount was fenced (admission refuses it before it can refresh) or whose leader changed stops polling and is skipped one lease later. A dead head therefore costs the others at most one lease. A table that is full (256 entries, many inodes) first drops expired entries; if still full the join fails and the gate lets the request through unordered, as today (review: it first still refused it; `tests/test_append_reservation_reply.py` now pins it): the queue is an ordering aid, never a reason to refuse. The lease is checked against the client's poll interval by an assertion in the unit test (at least ten times the 64 ms backoff cap), the mutant `rev-lease-100ms` fails it.

### Leader change, restart

The queue is not replicated. A new leader has an empty table: waiters refused for a foreign OPEN row join it in the order their next polls arrive (an order reset, no refusal for lack of an entry), holders pass as holders. Safety does not depend on the queue at all: the gate only adds foreign-OPEN refusals before capture, so nothing was allocated under a refused identity (the K137 exactly-once argument for the foreign-OPEN refusal applies unchanged) and the replicated reserve is as before. The worst case after a leader change is today's unordered behaviour for as long as the table is being rebuilt, one lease at most for stale entries of a former leader (it can regain leadership with old entries: they expire by time).

### Why nothing new is written to the Raft log per poll

The gate and the queue are read-only on the replicated state: `efs_aq_*` touches a table in memory, `host_append_holds_open` is up to two `efs_meta_capture_append` calls (reads, no proposal), a refused request returns before any transaction. A poll still costs what a probe costs (reads); the only durable cost is the fence the client sends once per refused real reserve, as in K137.

### Interaction with the K137 fence-once path and K129

A queue refusal is `EFS_ERR_FOREIGN_OPEN`, so the client fences once (the abandon with `EFS_APPEND_KEEP`: a copy that had applied is kept, no hole), frees its slot and waits by probes, exactly as for a held file. The refusal is made before capture, so the fence argument ("nothing was allocated under a refused identity") holds. K129: an idle owner that holds its OPEN rows publishes after 1 s; with the queue it is still a holder (never refused) and publishes at the same time; once published, the waiters are served in order instead of racing. An owner whose mount died keeps its rows until the K129 fence, and the queue behind it waits as the waiters did without it (the lease only drops the dead *waiters*).

### Bound

A waiter's wait is the holders ahead of it. A holder keeps the file for at most one burst (32 writes or 1 s) plus its publication plus the head's poll interval (at most 64 ms plus a round trip): at most about 1.2 s per mount ahead, in practice far less (see the cost explanation under Results). With N mounts on one file the last waiter waits (N-1) x 1.2 s, which for 16 mounts is about 18 s against the 25.6 s the client's loop allows (400 attempts at its backoff); the bound would be exceeded near 21 mounts on one file, when the loop's own limit ends the write with EIO. The 400 attempts, the backoff and the handoff window are not touched; the measured longest call is in "Results".

## Tests

- `tests/test_append_queue.c` (fast): the queue with a parameter clock, no sleep: arrival order is queue order, a poll never moves an entry, a leave promotes exactly the next arrival, a returning waiter queues at the tail, a silent head is skipped, a full table queues nobody.
- `tests/test_k142_ordered_wait.py` (test-long): 8 waiter mounts start one at a time (the next starts after the previous logged its first wait probe) behind a mount that holds the file; then the hold is released while the fault `EFS_FAULT_APPEND_QUEUE_PAUSE_FILE` (faults efsd only) keeps the head from being granted, so the file is free and the queue is not; a ninth mount that never waited must not be served in the 4 s it is given. The pause ends and the oracle is the order of the records in the file: A, the eight waiters in the order they started, then the new write.
- Mutants, `scripts/evidence/k142/mutants.py` (run from a built tree; each is applied to a copy, rebuilt and run against the test that must fail): `new-writes-bypass` (a non-queued caller passes the gate) and `no-queue` (the gate passes everyone) are killed by the ordered-wait test; `head-is-newest`, `lease-never-expires`, `join-moves-entry` by the queue unit test; `holder-refused` (the holder exemption removed) by `tests/test_k137_shared_append.py`; after review also `wall-clock-underflow`, `rev-lease-100ms` (unit test), `rev-no-leave` (a granted head stays queued) and `full-table-refuses` (reply test). The script prints the assertion that killed each.
- K137 gates unchanged and rerun: `tests/test_k137_foreign_hold.py`, the shared driver 2x12x12 and 3x4x4.

## Results

Verdict: **PASS for the invariant on the measured shapes** (0 EIO on the branch in every run; longest call 2.4 to 2.9 s against 13 to 42 s on devel). Cost: total records fall (below). Gates on fstor007 are listed at the end.

- **Source:** branch `claude/k142-ordered-wait-b58863` (commits `K142 WIP ...` on devel `fadaf1bc8`), built from `git archive` with `make efs-fuse efs-mgmt efsd tests/faults/efsd` (build id `unknown`), against a devel `fadaf1bc8` tree built the same way.
- **Host:** node9900 (192 cores), through the shared ORCD socket; three loopback `efsd` members (fault build), TCP, buffered FUSE, driver `~/efs-artifacts/rev137-20261118/scripts/k137_shared16.py` (a copy of `scripts/evidence/task-gh/k137_shared.py` with 16 mount tags): M mounts x T threads x F files, 4 KiB `write()` per record, 50 ms pause (0 for parity). `uptime` is in the table; the host was not idle during the later runs (load 6 to 16 from other users, none of `make_test_summary`, `efs-merge*`, `efs-U*` was running).
- **Reproduce:** `git archive <commit> | tar -x -C DIR`, copy the driver to `DIR/scripts/evidence/task-gh/`, `cd DIR && EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j16 efs-fuse efs-mgmt efsd tests/faults/efsd`, then `python3 scripts/evidence/task-gh/k137_shared16.py --mounts 16 --threads 2 --files 1 --seconds 300` (and `--mounts 8 --threads 4 --files 2 --seconds 60`; parity `--mounts 1 --threads 4 --files 4 --seconds 15 --pause 0` and `--threads 16 --files 1`). Needs `/dev/fuse`. The driver cleans up. Raw logs and `results.tsv` stay in `~/efs-artifacts/k142-20261119/` on the ORCD shared home (not in Git).

### 16 mounts x 2 threads x 1 file, 300 s

| run | tree | exit | seconds | uptime (1, 5, 15) | records | per-thread min/max | longest call (s) | failed threads |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | devel | 0 | 319.6 | 2.46, 1.32, 0.82 | 11453 | 152/548 | 41.6 | 0 of 32 |
| 1 | branch | 0 | 311.4 | 13.66, 10.61, 5.13 | 7210 | 170/349 | 2.9 | 0 of 32 |
| 2 | devel | 0 | 309.2 | 15.92, 14.15, 8.24 | 11013 | 98/607 | 42.2 | 1 of 32 (EIO) |
| 2 | branch | 0 | 310.7 | 15.53, 15.18, 10.37 | 7230 | 162/457 | 2.9 | 0 of 32 |

Devel failed far less often here than in the review (6 and 7 of 32), but its longest calls (41.6 s, 42.2 s) are past the write deadline in both runs and a thread was lost in one. The branch: no failure, longest 2.9 s, spread 162/457 against 98/607. Every run's data check (every record exactly once, read from every mount) passed. Total records are 37 % lower on the branch (7,210 and 7,230 against 11,453 and 11,013). Cause (review measurement, replaces my first explanation of one 1 s burst per turn): a turn is short, 1.6 records at 16 mounts, 3.9 at 8 and 8.4 at 4, because the client's burst clock (`efs_open_append_burst_note`, `open.c`) restarts at each publication and keeps running while the mount waits in the queue; a mount that gets the file has already used its 1 s and hands it on after its next write. Each handover costs one fence: 21.2 Raft entries per record against 13.8 on devel. The burst clock is not changed in this round (longer turns move the longest call toward the 25.6 s limit; a follow-up row will measure that trade-off).

### 8 mounts x 4 threads x 2 files, 60 s

| run | tree | uptime (1, 5, 15) | records | per-thread min/max | longest call (s) | verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | devel | 15.28, 15.66, 11.98 | 4566 | 42/304 | 13.4 | PASS |
| 1 | branch | 13.70, 15.13, 12.06 | 3531 | 29/368 | 2.4 | PASS |
| 2 | devel | 14.01, 14.93, 12.22 | 4453 | 18/405 | 17.6 | PASS |
| 2 | branch | 13.60, 14.74, 12.34 | 3556 | 29/330 | 2.5 | PASS |
| 3 | devel | 13.36, 14.44, 12.41 | 4473 | 40/300 | 18.4 | PASS |
| 3 | branch | 13.12, 14.17, 12.47 | 3572 | 29/450 | 2.4 | PASS |

All exit 0. Records are 22 % lower on the branch; the longest call falls from 13 to 18 s to 2.4 to 2.5 s.

### Uncontended parity (1 mount), 4 alternating pairs, 15 s, no pause

| shape | devel records (4 runs) | branch records (4 runs) | longest call, devel / branch (s) |
| --- | --- | --- | --- |
| 1x4x4 | 6163, 7043, 6929, 6494 | 6789, 6910, 6992, 6938 | 0.1 to 1.6 / 0.1 to 1.2 |
| 1x16x1 | 3033, 2768, 2672, 2864 | 2693, 2800, 2896, 2992 | 0.1 to 0.8 / 0.2 to 0.8 |

Within the noise of the host (load 6 to 14); the queue is one counter test per append when nobody waits.

### Run table (exit codes)

All runs exit 0; every verdict is in `results.tsv` of the artifacts directory. Gates on the branch: `test_k137_foreign_hold.py` PASS (+12 Raft entries in 6 s of waiting, one acknowledged abandon per waiter), `test_k142_ordered_wait.py` PASS (10.6 s), shared driver 2x12x12 5 of 5 PASS (longest 1.0 to 1.4 s, records 4406 to 4701), 3x4x4 5 of 5 PASS (longest 1.1 to 1.2 s, records 1483 to 1572). Mutants (`~/efs-artifacts/k142-20261119/mutants.out`): `new-writes-bypass`, `no-queue`, `head-is-newest`, `lease-never-expires`, `join-moves-entry`, `holder-refused`: all KILLED (the first version of the ordered-wait test let `new-writes-bypass` survive; the pause fault was added for it).

### Round 2 (review fixes, branch head after `9610c5bdf`), node9900 and fstor007

Raw output in `~/efs-artifacts/k142-20261119/round2/` (`results.tsv`, `mutants.out`, `test.log`, `san-*.log`). All exit 0, host load 0.4 to 9.4.

- 16x2x1, 300 s: PASS, 0 of 32 failed, 7168 records, per-thread 159/350, longest call 2.9 s (uptime 9.40, 4.02, 4.91).
- 8x4x2, 60 s: PASS, 3579 records, 29/314, longest 2.6 s.
- `test_k142_ordered_wait.py` 2 of 2 PASS (10 s, 12 s), `test_append_queue` PASS, `test_k137_foreign_hold.py` 2 of 2 PASS, 2x12x12 2 of 2 PASS (longest 1.1 to 1.3 s), 3x4x4 2 of 2 PASS (1.1 s).
- Mutants (fstor007, nine plus `holder-refused`): all KILLED, each with the assertion that killed it in `mutants.out`.
- fstor007: `make all`, `make efsd`, `make test` (`test=0`), `test_make_test_recipe`, `gen_settings --check`, tsan (68 run, 0 failed) and asan (82 run, 0 failed) PASS.

### Not verified / limits

- While a queue exists a holder does the authority check, admission, capture and cursor read twice per write (once in the gate, once in the reserve); left as is, it costs only while someone waits.

- Not run on fstor007 (node9900 only); no multi-leader cluster: the queue is per process, and when the two Raft groups have different leaders the appends of one inode can run on more than one node, so the order is then per node (still safe, only unordered across nodes). In the loopback runs every append ran on one node (a debug print showed it).
- The measured longest call (2.9 s) is far under the 25.6 s of the loop, so the arithmetic bound (about 1.2 s per mount ahead, breaking near 21 mounts) is not exercised; no run above 16 mounts.
- Throughput of a shared file falls 22 to 37 % in the contended shapes.
- Cleanup-due and error answers let a non-head through (the "in doubt" rule); not measured how often.
- Not run: the K129 dead-owner and fenced-session shapes against the queue (argued only).
