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

Every poll, refusal or gate pass of a uuid refreshes its `last-heard` stamp. An entry not heard from within `EFS_AQ_LEASE_MS` (1000 ms) is dropped the next time anyone looks at that inode. A waiter polls at least every 64 ms (the client backoff cap) plus a round trip, the publication wait and the stripe; 1 s is more than ten of its poll intervals. This is a new bound, not a raised one: a live waiter that is expired by mistake only loses its place and queues again at the tail; a waiter that gave up (EIO, unmount, process death), whose mount was fenced (admission refuses it before it can refresh) or whose leader changed stops polling and is skipped one lease later. A dead head therefore costs the others at most one lease. A table that is full (256 entries, many inodes) first drops expired entries; if still full the join fails and the request is served unordered, as today: the queue is an ordering aid, never a reason to refuse.

### Leader change, restart

The queue is not replicated. A new leader has an empty table: waiters refused for a foreign OPEN row join it in the order their next polls arrive (an order reset, no refusal for lack of an entry), holders pass as holders. Safety does not depend on the queue at all: the gate only adds foreign-OPEN refusals before capture, so nothing was allocated under a refused identity (the K137 exactly-once argument for the foreign-OPEN refusal applies unchanged) and the replicated reserve is as before. The worst case after a leader change is today's unordered behaviour for as long as the table is being rebuilt, one lease at most for stale entries of a former leader (it can regain leadership with old entries: they expire by time).

### Why nothing new is written to the Raft log per poll

The gate and the queue are read-only on the replicated state: `efs_aq_*` touches a table in memory, `host_append_holds_open` is up to two `efs_meta_capture_append` calls (reads, no proposal), a refused request returns before any transaction. A poll still costs what a probe costs (reads); the only durable cost is the fence the client sends once per refused real reserve, as in K137.

### Interaction with the K137 fence-once path and K129

A queue refusal is `EFS_ERR_FOREIGN_OPEN`, so the client fences once (the abandon with `EFS_APPEND_KEEP`: a copy that had applied is kept, no hole), frees its slot and waits by probes, exactly as for a held file. The refusal is made before capture, so the fence argument ("nothing was allocated under a refused identity") holds. K129: an idle owner that holds its OPEN rows publishes after 1 s; with the queue it is still a holder (never refused) and publishes at the same time; once published, the waiters are served in order instead of racing. An owner whose mount died keeps its rows until the K129 fence, and the queue behind it waits as the waiters did without it (the lease only drops the dead *waiters*).

### Bound

A waiter's wait is the holders ahead of it. A holder keeps the file for at most one burst (32 writes or 1 s) plus its publication plus the head's poll interval (at most 64 ms plus a round trip): about 1.2 s per mount ahead. With N mounts on one file the last waiter waits (N-1) x 1.2 s, which for 16 mounts is about 18 s against the 25.6 s the client's loop allows (400 attempts at its backoff); the bound would be exceeded near 21 mounts on one file, when the loop's own limit ends the write with EIO. The 400 attempts, the backoff and the handoff window are not touched; the measured longest call is in "Results".

## Tests

- `tests/test_append_queue.c` (fast): the queue with a parameter clock, no sleep: arrival order is queue order, a poll never moves an entry, a leave promotes exactly the next arrival, a returning waiter queues at the tail, a silent head is skipped, a full table queues nobody.
- `tests/test_k142_ordered_wait.py` (test-long): 8 waiter mounts start one at a time (the next starts after the previous logged its first wait probe) behind a mount that holds the file; then the hold is released while the fault `EFS_FAULT_APPEND_QUEUE_PAUSE_FILE` (faults efsd only) keeps the head from being granted, so the file is free and the queue is not; a ninth mount that never waited must not be served in the 4 s it is given. The pause ends and the oracle is the order of the records in the file: A, the eight waiters in the order they started, then the new write.
- Mutants, `scripts/evidence/k142/mutants.py` (run from a built tree; each is applied to a copy, rebuilt and run against the test that must fail): `new-writes-bypass` (a non-queued caller passes the gate) and `no-queue` (the gate passes everyone) are killed by the ordered-wait test; `head-is-newest`, `lease-never-expires`, `join-moves-entry` by the queue unit test; `holder-refused` (the holder exemption removed) by `tests/test_k137_shared_append.py`.
- K137 gates unchanged and rerun: `tests/test_k137_foreign_hold.py`, the shared driver 2x12x12 and 3x4x4.

## Results

(filled in below after the runs)
