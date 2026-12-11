# K261: where the PUT ticket admission time goes (December 9, 2026)

- **Purpose:** find where the ticket admission time of a streaming write goes and design its removal ([K261](../k/K261.md), D95 alpha 1.1). Row stays OPEN.
- **Verdict:** the split is measured on RDMA for the **FUSE 10 GiB stream** (new file once, rewrite three times) and for a library-level burst; counts on amd. No product change, no option built, **no option has a wall-clock gain shown**. The row's 5.07 is not reproduced: it came from an older build, and devel's batches are larger (7.9 to 9.2 per batch). Result 3 is the main finding.
- **Source:** devel `6288972af` plus `scripts/evidence/k261/probe.patch` (timing probes, scratch builds only, never in `src`).

## Method

- `scripts/evidence/k261/probe.patch` adds, to a scratch copy: per-ticket and per-batch client timing in `put_ticket_owner.c` (enqueue to taken by a sender, linger, batch RPC, single RPC, session admit, ticket in hand to the first fragment attempt, waiters at once), one line at client exit (`k261probe client final`), and member timing in `server_raft_host_submit` for ADMIT, STATUS, SETTLE, ADMIT_BATCH and SETTLE_BATCH (handler time, split at the session proof and the Raft proposal), one line every 2 s (`k261probe member`).
- **RDMA, library path.** `scripts/evidence/k261/rdma_member.sh` and `scripts/evidence/k261/rdma_write.sh`: three members `fcstor003` to `fcstor005` (nodes 1 to 3, 2+1, 128 KiB chunks, seven `/data1/NN/k261split-20261209` roots each, quota 35 TB, port 21991, `EFS_TRANSPORT=rdma`, `mlx5_2`), client `fcstor006`. One writer: `efs-bench --size 3G --io-size 1M --workers 1` writes a new file with 1 MiB `write()` calls from RAM and ends with the writeback sync (the `fsync()` path), through the client library. Leaders as formed: group 0 on node 1, group 2 on node 3 (not pinned). Probe build for client and members.
- **Counts on amd.** `scripts/evidence/k261/count.py TREE 2`: three loopback members, one mount per pass, 2 GiB new file, then the same 2 GiB range rewritten, each with fsync. amd was loaded (load average 24): **its timings are not results**, only its counts.
- Hosts were idle before (load 0, no efsd, no client), and are released: members stopped, `/data1/NN/k261split-20261209` removed with `edelete`, `~/k261-split-20261209` removed on ORCD and amd, `/data1/efs/runs/k261-count-20261209` removed on amd. No raw output is kept.

## Result 3: the FUSE 10 GiB stream on RDMA (the step-1 measurement)

Same members and probe build as Result 1 (members `fcstor003` to `005`, client `fcstor006`), plus a private libfuse 3.18.3 (`make libfuse`, the project recipe, approved by the user on Dec 9 for this task; `deps/` removed with the tree). `scripts/evidence/k261/rdma_fuse.sh`: `dd bs=1M count=10240 conv=fsync` from a 10 GiB local file (`/tmp`, urandom, read once into the page cache first), one mount per run. Leaders as formed: leader of group 0 is `fcstor003`, of group 2 `fcstor004` (inferred from which members ran ADMIT_BATCH); `fcstor005` follows both and forwards its STATUS calls. Binary hashes (first 16 hex): `efs-fuse` 4f241e9084624fc6, `efsd` 43a0d2349f774c24.

| Per ticket, mean | new file, 14.41 s | rewrite, 16.51 s | rewrite | rewrite |
|---|---|---|---|---|
| Whole admission | **5.43 ms** | 8.03 ms | 8.06 ms | 8.02 ms |
| (a) queue until a sender took it | 1.77 ms | 2.65 ms | 2.71 ms | 2.68 ms |
| (a) ticket lookup and session admit | 0.015 ms | 0.024 ms | 0.027 ms | 0.019 ms |
| (a) sender linger, per batch | 0.032 ms | 0.020 ms | 0.021 ms | 0.021 ms |
| (b)+(c) batch RPC, client side, per batch | 2.33 ms | 3.55 ms | 3.46 ms | 3.53 ms |
| single ADMIT RPC | 1.32 ms | 1.59 ms | 1.62 ms | 1.56 ms |
| (d) ticket in hand to first fragment attempt | 0.0006 ms | 0.0006 ms | 0.0007 ms | 0.0006 ms |
| Batches, tickets per batch | 9,287, 7.9 | 7,654, 9.2 | 7,661, 9.1 | 7,747, 9.2 |
| Single ADMITs (share of tickets) | 8,792 (10.7%) | 11,145 (13.6%) | 12,073 (14.7%) | 10,738 (13.1%) |
| Requests per GiB | 1,808 | 1,880 | 1,974 | 1,847 |
| Workers waiting at once, mean, max | 31.9, 74 | 37.8, 68 | 37.7, 67 | 37.5, 69 |

The new-file run is one run. The three rewrites agree within 1%.

Member side, 2 s windows of the new-file run:

| Member | ADMIT_BATCH handler | of it: session proofs | of it: proposal and commit | batches per window |
|---|---|---|---|---|
| `fcstor003` (leads group 0) | **3.8 to 4.6 ms** | **2.95 to 3.61 ms** | 0.82 to 0.92 ms | 399 to 461, 12 to 14 tickets each |
| `fcstor004` (leads group 2) | 1.3 to 1.5 ms | 0.65 to 0.75 ms | 0.66 to 0.72 ms | 828 to 901, about 5.5 tickets each |

What it says:

1. **The batch RPC is the handler.** The windows' weighted handler mean, (440 x 4.1 + 830 x 1.45) / 1,270 = 2.4 ms, equals the client's 2.33 ms per batch. The wire and the client are under 0.1 ms: (b) is nothing.
2. **On the member that leads group 0, three quarters of the admission handler is session proofs.** A batch of 12 to 14 tickets touches many lane shards and the handler takes one session-owner ReadIndex per distinct shard, one after the other (about 0.3 ms each, as in Result 1). That is exactly the part the [one-proof change](k261-one-proof-20261207.md) removes (one proof per batch). The member that leads group 2 gets small batches and pays 0.7 ms. The proposal and commit is 0.7 to 0.9 ms on both.
3. **The two groups are unequal:** group 0 gets half as many batches of twice the size and a handler three times as slow; the client's one queue per group makes the tickets for group 0 wait for those slow batches. That is the 1.8 to 2.7 ms of queueing: while group 0's batch is out, its tickets pile up behind it.
4. **Unattributed: 1.4 ms (new) and 2.1 to 2.2 ms (rewrite) of the whole admission** (the sum of queue, 0.89 x batch RPC and 0.11 x single RPC is 4.0 ms against 5.43; 5.9 against 8.0 on rewrite). It is the time between the answer reaching the sender and each waiting ticket's thread returning. All waiters of all four groups sleep on one condition variable under one mutex (`g_admit.cv`, `g_admit.mu`) and every batch end broadcasts it; the code shows a wake-up convoy, but **no probe measured it**.
5. Single ADMITs are 10.7% to 14.7% of tickets (1.3 to 1.6 ms each, one Raft entry for one ticket), the row's order of magnitude.
6. STATUS: 23k received per 2 s window on each of `fcstor003` and `fcstor004` and 11.8k on `fcstor005`, 58.8k in all against about 34k originated (3 per chunk x about 11.4k chunks): the difference is forwards counted at both ends. Handler means 0.44 to 0.50 ms (`fcstor003`), 0.72 to 0.83 (`fcstor004`), 1.4 to 1.6 (`fcstor005`, a pure forward). The STATUS call is as slow as an admission and there are three per chunk, as the earlier page found.

Little's law on the new-file run: 81,920 x 5.43 ms = 445 s in admission over 14.4 s is about 31 workers inside admission at once of 64 (the probe's own waiting count says 32). **Half of the in-flight uploads are in admission at any moment**, so admission is on the critical path of this pipe; whether removing it shortens the wall time is still not measured, because no change was built.

## Result 1: the split on RDMA, one writer, 3 GiB new file (library path, no FUSE)

3 GiB in 8.70 s (0.345 GiB/s). The per-write path differs from the FUSE stream (see "What blocked"), so read the split, not the rate.

| Quantity | Value |
|---|---|
| Tickets admitted | 24,576 (= 3 GiB / 128 KiB) |
| Batch requests (2 or more tickets) | 6,175, 24,245 tickets, **3.93 per batch**; sizes 2: 93, 3: 269, **4: 5,813** |
| Single ADMIT requests (a sender found one ticket) | 331 (1.3% of tickets) |
| Requests per GiB | 2,169 (6,506 requests in 3 GiB) |
| Whole admission, per ticket (mean, max) | 968 us, 8.5 ms |
| (a) before any request: ledger and generation lookup | 3.5 us |
| (a) session admit (cached per lane shard) | 4.4 us |
| (a) waiting in the queue until a sender took the ticket | 48 us (max 4.8 ms) |
| (a) sender linger per batch | 57 us |
| (b)+(c) batch RPC, client side | 903 us (max 4.8 ms); single ADMIT 743 us |
| (d) ticket in hand to first fragment attempt | 0.3 us |
| Workers inside admission at once | mean 4.5, max 12 |

Member side (probe lines, 2 s windows, both leaders, 13:50:55 to 13:51:02Z):

| Handler | Time | Count |
|---|---|---|
| ADMIT_BATCH, whole handler | 0.75 to 1.00 ms | about 750 to 790 per window per leader, about 3.9 tickets each |
| of it: session proof (a ReadIndex per distinct lane shard of the batch) | 0.28 to 0.38 ms | |
| of it: Raft proposal and commit | 0.45 to 0.61 ms | |
| ADMIT (single) | 0.66 to 0.74 ms | 35 to 50 per window |
| STATUS (one per stored fragment) | 0.16 to 0.21 ms, a mix of served-locally and forwarded calls | 12,000 to 12,500 per window per leader, **counted at the member that received the call and again at the leader it forwarded to**, so not a leader count |
| SETTLE (single) | 0.95 to 1.15 ms | 64 to 128 per window |

Reading it: on a quiet one-writer burst, **admission is one batch RPC, 0.9 ms, and the member's handler is 0.75 to 1.0 ms of it**, so the wire and client share (b) is under 0.15 ms and (c) is nearly all of it: about 0.3 ms session proofs and 0.5 ms for one Raft entry. Queueing (a) is 50 us here because only one cohort asks at a time. **Every chunk also costs three STATUS calls** (one per fragment the storage members store, see "What a ticket guarantees"), against about 0.23 ms of leader handler time per ticket in admission (0.9 ms / 3.9 tickets). The STATUS handler times above mix local and forwarded calls (the probe wraps the entry point on the member that received the call, and again on the leader), `fcstor004`'s line was not read, so **the leaders' time in STATUS per chunk is not measured**; the amd leader count (3.00 per chunk, below) is exact because one member led both groups there.

## Result 2: counts on amd for the streaming shape (2 GiB, 16,384 chunks)

amd's batch RPC takes 60 to 80 ms (loaded, disk), which is why its batches are large. Only counts and ratios are used. Loopback members, one member (node 1) led both metadata groups in the two passes above; the mount logs print RDMA counter lines, the transport the harness chose was not recorded. The linger was measured here on the streaming shape: 35 to 98 us per batch.

| Pass | Batch requests | Tickets per batch | Single ADMITs | Tickets per request | Waiters at once (mean, max) | STATUS calls |
|---|---|---|---|---|---|---|
| new file | 1,008 | 16.1 | 205 (1.3%) | 13.5 | 49.6, 76 | 49,152 (3.00 per chunk) |
| rewrite | 1,063 | 14.9 | 519 (3.2%) | 10.4 | 45.3, 75 | 49,152 (3.00 per chunk) |
| new file, an earlier run (quota 1 GiB per member, it ended in ENOSPC on the rewrite; leaders not recorded) | 1,315 | 10.9 | 2,066 (12.6%) | 4.85 | 32.9, 73 | n/a |

- The single-ADMIT share was 1.3%, 3.2% and 12.6% in the three passes; the conditions differ (quota, leader placement), so this is a range seen, not a repeat. A sender finds one ticket when a worker arrives just after a batch returned.
- Batch sizes spread from 2 to 32 (a long tail of small batches and a spike of 32 at the cap).
- A rewrite takes the same path: one ticket per chunk, same STATUS count.
- **Ratio check (structural, not an RDMA result):** whole admission over batch RPC time is 1.66 to 1.69 on amd (106 and 121 ms over 60 and 72 ms), queue wait over RPC is 0.62 to 0.69.

## Why batches are not full (the 5.07)

**The 5.07 belongs to an older build** (devel's batches are 7.9 to 9.2, Result 3). The row's run used `e5f7b9618` (Dec 7): `EFS_WRITE_PIPELINE` 32, and a flush that ran its 32 jobs together as one cohort with a barrier (`put_pool_run`, K257's subject). The live pipe with refills of 32 and 64 in flight (`486d91e87`, `c0afdfa82`, Dec 8) is what devel has now and what the amd counts above ran; Result 3 is devel's RDMA streaming shape. What follows is the mechanism, checked on the code, on Result 3 and on amd's counts.

Who asks: every PUT worker, one ticket per chunk, after it has encoded the chunk and hashed its three fragments (the ticket carries the three checksums and the node placement, so a ticket cannot be requested before the chunk is encoded). Workers are started by the flush pipe (`flush_pipe_add`, `flush_pipe_start`, `put_pool_start` in `src/client/write.c`): up to 64 jobs in flight on devel, refilled **32 at a time** (`FLUSH_REFILL`) so that jobs starting together can share a batch.

What bounds a batch (`admit_batched` in `src/client/put_ticket_owner.c`):

1. One queue and **one sender at a time per Raft group** (`g_admit.sending[g]`). A worker queues its ticket; if nobody is sending for its group it becomes the sender and takes **whatever is queued at that moment**, up to 32 (`EFS_PUT_TICKET_BATCH_MAX`). Everyone else waits for that batch to be answered. So the batch size is the number of tickets that arrived while the previous batch was in flight: **arrival rate times RPC time**. A faster RPC gives a smaller batch by construction.
2. The only wait for company is the linger (`EFS_PUT_ADMIT_LINGER_US`, 1 ms), and only while the sender's own cohort (`bp.cohort.running`) still has workers that have **entered** and not yet queued. Workers still waiting in the pool queue or for a thread are not counted (the live pipe zeroes the cohort once, in `flush_pipe_start`). Measured linger per batch: 20 to 32 us on the RDMA FUSE stream (35 to 98 us on amd), far under the 1 ms bound, so the batch closes as soon as the sender has looked.
3. Tickets are split by lane to the two metadata groups (`efs_raft_shard_group`): 32 jobs make about 16 per group at best, and a batch holds one group only. Of the 4 queues, 2 are used.
4. A sender that finds one ticket sends a **single ADMIT** (one Raft entry for one ticket). The row's 22.9% are those, and the 1% to 13% above.

Why admission is slow: with one batch in flight per group, a ticket that joins the queue waits for the rest of the running RPC and then for its own batch's RPC (queue 1.77 ms plus RPC 2.33 ms on the new file, Result 3), and the RPC itself is the member's handler, dominated on group 0 by sequential per-shard session proofs.

Little's law on the older row's run (32 in flight, writes of 18.8 to 23.6 s): about 8 to 10 workers inside admission at any moment of 32. On devel (Result 3) it is about 31 of 64. Whether removing admission shortens the write depends on whether the pipe is latency bound (the 32 to 64 change gained 14%, which says partly) or fed too slowly by `write()` (K260). **Whether removing admission shortens the 10 GiB write is not measured**; [the one-proof run](k261-one-proof-20261207.md) cut admission 2.8 to 2.1 ms and the whole PUT and dd did not improve.

## What a ticket guarantees

From `put_ticket.h` and `put_ticket_owner.c` comments, `put_ticket.c` (`efs_put_ticket_admit`) and `put_upload.c`; the settle and drain paths were **read in their comments, not traced**.

- Admission is a Raft entry on the lane's group: it writes the ticket row `ADMITTED` with the lane's publish stamp (`efs_put_ticket_admit`, `efs_meta_apply_lane_seq`, K122) under a session check (`efs_session_accept`).
- **A PUT without an ADMITTED ticket is refused.** Each storage member, on a fragment, asks the lane leader for the ticket's STATUS under a fresh ReadIndex (`put_upload` in `src/server/put_upload.c`, `EFS_MD_REQ_PUT_TICKET_STATUS`); not ADMITTED (including FENCED sessions) means no store and no acknowledgement. That is three STATUS calls per chunk.
- The 2+1 receipts and `fsync()` rely on it: the client's acknowledgements per fragment (`efs_client_stripe_note`) name an object the lane already owns, and a REPORT carries the ticket, so the published mapping refers only to an object that was admitted and acknowledged by at least two members. `fsync()` returns when the dirty chunks are PUT and published; an unadmitted object could never be published.
- A crash between ticket and PUT leaves the ticket `ADMITTED` and no fragment (or one or two). The mount's settle (`efs_client_put_settle`, background) abandons unreported tickets in per-stream sequence order (REJECTED, body kept for the collector); after a crash the session is revoked and **the lane leader drains** the stream (`efs_put_ticket_drain`). Stored fragments of a rejected ticket join the orphan ledger and are deleted only after durable session revocation. Nothing is deleted from age or absence alone.
- A ticket binds the FileID generation (`inode_gen`), the placement and three checksums. A file unlinked or truncated meanwhile: the ticket settles REJECTED/GONE and its body is collected; a lost publication CAS likewise.

## Options

Gain is stated from the numbers above; none is promised for dd.

| Option | What changes | Expected gain from these numbers | What it must not break | Failure cases and who handles them |
|---|---|---|---|---|
| **A. Two batches in flight per group** (client only) | `sending[g]` becomes a count of 2; a sender no longer waits for the previous batch | Waiting falls from about 1.5 to about 1 RPC time: admission 2.24 to about 1.5 ms of a 4.1 to 4.5 ms whole PUT call (up to 17% per chunk latency). Batches get about half as big, so more Raft entries (each 0.45 to 0.6 ms commit and a log sync). | Admission before PUT; exact ticket ownership. K122 checked: `late_image` (`src/meta/meta_apply/publish.c`) uses the admission stamp only between **different** sessions; within one session it compares the client's snapshot order (`order`, else the put sequence), neither of which a second batch in flight changes. The 4,096-ticket stream bound and in-order settle are unchanged. | Member down or leader change: each batch retries as today (admission is idempotent, `ledger_mark_sent` keeps the ticket). Ticket unused: settled as today. Another mount on the same chunk: unchanged (CAS at publication). Risk: no dd gain, as in the one-proof run. |
| **B. Ask ahead of the upload window** | Request tickets for the next refill while the current one uploads, in full batches | Not possible before encoding: the ticket carries the three checksums and the placement. Only the encode would move earlier, which needs buffers (`BUF_PARITY_RESERVE`); the ticket lead time is bounded by encode, not by the window. | Same. | Unused tickets after a failed upload would hold ledger slots (`LEDGER_MAX` 65,536, stream bound 4,096). |
| **C. One request per flush pass** (fill all 32 refill jobs' tickets in one request after encoding them together) | The refill thread encodes 32 chunks, then sends one ADMIT_BATCH per group for them | Batches of about 16 per group instead of 4 to 5, so entries per GiB fall from about 2,100 to 3,100 to about 500; admission per chunk about one RPC (1.4 ms) instead of 2.2 ms; but encoding is serialized on one thread unless done by the workers first (cost: a barrier like K257's). | Same; the barrier is what K257 removed. | A failed encode drops its ticket from the batch (the mask carries verdicts, as now). |
| **D. Fold admission into the PUT** | The storage member admits on the first fragment (a batched, per-member proposal) and acknowledges after commit; the client sends fragments at once | Removes the client admission RPC from the worker's latency (the whole 2.2 ms) **and** can fold the three STATUS calls into the same commit. Largest. | The fence design: the proof taken after the fragment arrives (D92) must stay fresh; admission must still precede any acknowledgement; replay and quota refusal verdicts move to the member. | Member crash after storing and before commit: fragment without ticket, an orphan the collector must find. Needs a new wire and Raft design (no compatibility concern, D95 rule). **Not small.** |
| **E. Batch the STATUS calls** (the one-proof page's proposal) | A storage member queues STATUS per lane group and asks once per batch | Three STATUS calls per chunk against one ticket: it may remove the leader contention that hid the earlier admission gain, but the leaders' STATUS share is not measured, so no figure is given. | A proof begins after each of its fragments arrived; per-ticket verdicts in the reply. | As in the one-proof page. |

## The earlier attempt (bundle `7f8939433`, not merged)

Read from the bundle (`claude/k261-one-proof`, restored to a temporary local branch, since deleted; never pushed), [its page](k261-one-proof-20261207.md), [K261](../k/K261.md) and [ledger 20261209-101](../2026-11/ledger/20261209-101-branch-bundles.md). It changed only `host_put_ticket_batch_submit` in `src/server/raft_host.c`: one session-owner ReadIndex per batch instead of one per distinct lane shard, with a new unit test (`tests/test_put_ticket_batch.py`, red 4 to green 1) and fence cases. It was not merged because admission fell (median 3.10 to 2.19 ms) but the wait moved to the fragment's ticket STATUS call (the fragment attempt doubled, 2.7 to 5.5 ms with two peer STATUS connections), so the whole PUT and dd did not improve; 8 connections removed the connection wait and still gave no gain.

What this page takes from it:
- **The same finding from the member side:** the session proof is 0.28 to 0.38 ms of the 0.75 to 1.0 ms ADMIT_BATCH handler here, which is the part that change removes; it is a real share, not the whole.
- **Its test method** (count owner ReadIndexes per batch) is the model for a red-before count; its fence cases must be kept by any change to the batch path.
- **Its proposal, batched STATUS (option E)**, kept as unproven for the same reason it gave: no speed promised, judge on dd.
- Its warning that faster checks make the client close smaller batches (more entries) applies to option A.

What it does not settle, and this page does not either: whether admission bounds the 10 GiB write.

## Re-run of the one-proof change on devel (December 9)

Base is devel `6288972af`; head is base plus only the `host_put_ticket_batch_submit` hunk of bundle `7f8939433` (one session-owner ReadIndex per batch; `host_session_establish_admit_covered` already exists on devel, the hunk applied cleanly). Same members, client and libfuse 3.18.3 as Result 3; one plain `efs-fuse` (base build) for both sides, so only the members differ. Per run: stores removed and members of that side started fresh, `raft-mkfs`, then a 10 GiB `dd` new file and a 10 GiB rewrite (`conv=notrunc`) on separate mounts. Five runs a side, alternated (base first in odd pairs, head first in even). Driver `scripts/evidence/k261/ab_oneproof.sh`. Leaders were not pinned; they are recorded per run. Binary identities: base `efsd` 8c1a11fa, head `efsd` 4d203e3f (first 8 hex; each carries its build time).

| Pair | Leaders base (g0, g2) | base new / rewrite, s | Leaders head (g0, g2) | head new / rewrite, s |
|---|---|---|---|---|
| 1 | n1, n2 | 14.03 / 16.14 | n2, n3 | 16.54 / 19.12 |
| 2 | n1, n1 | 12.86 / 14.34 | n1, n2 | 14.22 / 16.89 |
| 3 | n1, n3 | 13.93 / 16.35 | n1, n2 | 15.47 / 16.98 |
| 4 | n1, n3 | 14.14 / 16.58 | n1, n3 | 14.26 / 16.90 |
| 5 | n1, n1 | 12.89 / 14.42 | n2, n2 | 12.68 / 13.71 |
| median (range) | | **13.93 (12.86 to 14.14)** / 16.14 (14.34 to 16.58) | | **14.26 (12.68 to 16.54)** / 16.90 (13.71 to 19.12) |

**Verdict: FAIL on the pass rule.** The 10 GiB write is not faster beyond the spread: the medians are 2% (new) and 5% (rewrite) slower on head and the ranges overlap. No other row was run (nothing to protect once the main row fails).

What the layout does: when one member leads both groups, **both sides are faster**: 12.9 s and 14.4 s on base (pairs 2 and 5), 12.7 s and 13.7 s on head (pair 5), against 13.9 to 14.1 s and 16.1 to 16.6 s on base with two leaders. The layout moves the time by about 8%, more than the change does; the sides did not get equal layouts (head had the single-leader layout once, base twice), so the medians above carry that bias, and no layout-matched comparison has more than one run a side. Pin the leaders in any next run.

Why the change does not help, from one probe run of head with the probe patch (one member led both groups; 12.65 s, not comparable to the table):

- The session-proof time fell as designed: ADMIT_BATCH handler **1.3 to 1.5 ms of which session proofs 0.21 to 0.27 ms** (Result 3: 3.8 to 4.6 ms of which 3.0 to 3.6 ms on the group-0 leader). Client admission per ticket **2.51 ms** (Result 3 base, other layout: 5.43 ms); queue 0.77 ms, batch RPC 1.51 ms, waiters at once 17 (was 32).
- The wait moved to the fragment's STATUS call: the leader's STATUS handler is 0.21 to 0.27 ms, but the two members that only forward answer in **1.9 to 2.8 ms** per call (three calls per chunk, each member storing one fragment), the same effect the first A/B found. Admission fell by about half and the 10 GiB write did not follow.

So the admission time is real (Result 3), the session proofs are most of it on one leader, removing them is correct and cheap, and **it does not shorten the write because the fragment ticket check is the next serial step**. A change that lowers the STATUS round trip for the forwarding members (batched STATUS, option E, or fewer forwards) is the precondition for any admission change to show in dd; that is a design task with its own invariant (a fresh proof after each fragment arrives, per the one-proof page).

## Failure cases, for every option

- **Member down or leader change:** a batch that fails or is unanswered keeps its tickets in the ledger as `sent`; each falls back to the single ADMIT with its exact verdicts and retries (admission is idempotent), and the exact body is retried until the thread's deadline. A, B, C keep this. D moves the retry to the storage member and needs it designed. E: a STATUS batch lost is asked again, per ticket.
- **Ticket unused** (the PUT fails or the object is given up): `efs_client_put_release(seq, 0)` marks it done; settle abandons it (REJECTED, body kept for the collector). B and C add tickets that may never be used, so they hold ledger slots (`LEDGER_MAX` 65,536) and stream slots (4,096) longer.
- **File truncated or unlinked meanwhile:** the ticket binds the FileID generation; the lane settles it REJECTED or GONE and the body joins the orphan ledger. No option changes this; B and C widen the window between ticket and PUT.
- **Another mount writing the same chunk:** unchanged: publication CAS and, between sessions, the admission stamp (`late_image`). A cannot reorder across sessions in a way the stamp does not already allow, since stamps come from the member's apply order.
- **Crash between ticket and PUT:** as in "What a ticket guarantees". D adds the case of a fragment stored before the ticket is durable.

## Recommendation

1. **The one-proof change is correct and cheap but shows no write gain** (re-run above: FAIL, the wait moves to the forwarded STATUS calls). Do not land it alone; land it with, or after, a change that shortens the forwarded STATUS round trip. The leader layout (one member leading both groups) moves the write by about 8% and must be pinned in every A/B.
2. **Next, in this order of evidence:** (0) batched or fewer-forward STATUS (E), measured first with the probe on the forwarding members; (i) the unattributed 1.4 to 2.2 ms (wake-up convoy on `g_admit.cv`, a per-group condition variable is the small client change, to be proven with a probe first); (ii) option A (two batches in flight per group), whose K122 risk is cleared above and whose gain is bounded by the queue share (1.8 to 2.7 ms); (iii) batched STATUS (E) and folding admission into the PUT (D), which need leader-side STATUS measurement first.
3. **Red-before tests** (not written, nothing is cleared to build): for the proofs, the bundle's own test (owner ReadIndexes per batch, 4 on devel, 1 after); for A, 64 concurrent `efs_client_put_admit` calls on the fixture of `tests/test_put_ticket_owner.py` against a stub batch RPC of fixed latency, asserting the maximum batches in flight per group (1 on devel).

## Reproduce

0. `make libfuse` in the tree (libfuse 3.18.3, project recipe, unedited), then `make -j16 efs-fuse efsd efs-mgmt` (FUSE runs); the library runs need only `EFS_FUSE_PREFIX= efsd efs-bench efs-mgmt`. FUSE run: `scripts/evidence/k261/rdma_fuse.sh NAME new` then `NAME rewrite` on `fcstor006` (new file first; each prints the client probe line).
1. Source: `git archive 6288972af`, then `patch -p1 < scripts/evidence/k261/probe.patch` in the tree. Build `make -j16 EFS_FUSE_PREFIX= efsd efs-bench efs-mgmt` on `fcstor003` (home is shared, the hosts have one CPU model). No binary hash was recorded.
2. Members: `scripts/evidence/k261/rdma_member.sh start 172.16.223.57` on `fcstor003`, then `scripts/evidence/k261/rdma_member.sh start 172.16.223.58 172.16.223.57` on `fcstor004` and `... .59 .57` on `fcstor005` (stores on seven empty `/data1/NN`, port 21991). Then `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 efs-mgmt raft-mkfs 172.16.223.57:21991` from `fcstor006`.
3. Client on `fcstor006`: `scripts/evidence/k261/rdma_write.sh 10 3G` (sets `EFS_DCACHE_HARD_BYTES=4294967296`, `EFS_DCACHE_DRAIN_BYTES=1073741824`). Member probe lines: `grep 'k261probe member' <store>/k261split-20261209/efsd.log` between the printed start and end times.
4. Cleanup: `scripts/evidence/k261/rdma_member.sh stop` on each member (kills its own pid, `edelete` of its own roots), then remove the build tree by name.
5. amd counts: build the tree with `EFS_FUSE_PREFIX=` (system fuse3 3.18.2), `EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<dir> python3 scripts/evidence/k261/count.py <tree> 2`; remove the run directory after.

## What was limited

- The first attempt had no libfuse 3.18 on the ORCD hosts (system 3.10.2, no meson or ninja); the user then approved the project's `make libfuse` recipe for this task, and Result 3 ran on libfuse 3.18.3. The library-level runs (Result 1) came first and are kept as the quiet-burst control.
- **`efs-bench` is not the FUSE stream.** It has no FUSE write admission and drain (`fuse_write_admit`): above 256 MiB (`EFS_DCACHE_HARD_BYTES`) its writer returned EIO on the probe build, so the 3 GiB run set `EFS_DCACHE_HARD_BYTES=4294967296` and `EFS_DCACHE_DRAIN_BYTES=1073741824`. That EIO was seen on the probe build only and is not explained. It ran at 0.345 GiB/s against 0.62 to 0.75 GiB/s for the FUSE stream; its batches hold the 4 tickets of one 1 MiB `write()` per group.
- No 1 MiB random, 4 KiB random, read or 100 ms `write()` rows were run: **no before and after exists, as no change was built.**
- `~/orcd/scratch` is a dangling link on the fcstor hosts, so source and binaries lived under `~` on the shared home and were removed with the libfuse prefix and the 10 GiB source file (`/tmp/k261fuse`).

## Not checked

- Whether admission bounds the 10 GiB write; the cost of A (extra entries) and of E; the new-file split is one run; the wake-up convoy (Result 3, item 4) is inferred from the code and from the unattributed time, not probed; `fcstor005`'s admission handler never ran (it leads no group).
- The probe adds a mutex and four clock reads per ticket; its overhead on the RDMA numbers was not separated (the 3 GiB run rate is not a baseline).
- Probe member lines are 2 s windows; the last partial window of a run is not printed. STATUS counts include forwards at both ends.
