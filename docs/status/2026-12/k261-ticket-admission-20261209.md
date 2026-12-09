# K261: where the PUT ticket admission time goes (December 9, 2026)

- **Purpose:** find where the ticket admission time of a streaming write goes and design its removal ([K261](../k/K261.md), D95 alpha 1.1). Row stays OPEN.
- **Verdict:** split measured on RDMA for a **library-level** write burst (no FUSE), counts measured on amd for the streaming shape. **The FUSE 10 GiB streaming split on RDMA is NOTRUN** (no libfuse 3.18 on the ORCD hosts, see "What blocked"). No product change, no option built, **no option has a gain shown from these numbers**. The row's 5.07 is **not reproduced**: it came from an older build (below). Design and recommendation below.
- **Source:** devel `6288972af` plus `scripts/evidence/k261/probe.patch` (timing probes, scratch builds only, never in `src`).

## Method

- `scripts/evidence/k261/probe.patch` adds, to a scratch copy: per-ticket and per-batch client timing in `put_ticket_owner.c` (enqueue to taken by a sender, linger, batch RPC, single RPC, session admit, ticket in hand to the first fragment attempt, waiters at once), one line at client exit (`k261probe client final`), and member timing in `server_raft_host_submit` for ADMIT, STATUS, SETTLE, ADMIT_BATCH and SETTLE_BATCH (handler time, split at the session proof and the Raft proposal), one line every 2 s (`k261probe member`).
- **RDMA, library path.** `scripts/evidence/k261/rdma_member.sh` and `scripts/evidence/k261/rdma_write.sh`: three members `fcstor003` to `fcstor005` (nodes 1 to 3, 2+1, 128 KiB chunks, seven `/data1/NN/k261split-20261209` roots each, quota 35 TB, port 21991, `EFS_TRANSPORT=rdma`, `mlx5_2`), client `fcstor006`. One writer: `efs-bench --size 3G --io-size 1M --workers 1` writes a new file with 1 MiB `write()` calls from RAM and ends with the writeback sync (the `fsync()` path), through the client library. Leaders as formed: group 0 on node 1, group 2 on node 3 (not pinned). Probe build for client and members.
- **Counts on amd.** `scripts/evidence/k261/count.py TREE 2`: three loopback members, one mount per pass, 2 GiB new file, then the same 2 GiB range rewritten, each with fsync. amd was loaded (load average 24): **its timings are not results**, only its counts.
- Hosts were idle before (load 0, no efsd, no client), and are released: members stopped, `/data1/NN/k261split-20261209` removed with `edelete`, `~/k261-split-20261209` removed on ORCD and amd, `/data1/efs/runs/k261-count-20261209` removed on amd. No raw output is kept.

## Result 1: the split on RDMA, one writer, 3 GiB new file (library path)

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

**The 5.07 belongs to an older build.** The row's run used `e5f7b9618` (Dec 7): `EFS_WRITE_PIPELINE` 32, and a flush that ran its 32 jobs together as one cohort with a barrier (`put_pool_run`, K257's subject). The live pipe with refills of 32 and 64 in flight (`486d91e87`, `c0afdfa82`, Dec 8) is what devel has now and what the amd counts above ran; **no RDMA batch size exists for devel's streaming shape**, and the probes here do not give one (the library path has neither). What follows is the mechanism, checked on the code and on amd's counts.

Who asks: every PUT worker, one ticket per chunk, after it has encoded the chunk and hashed its three fragments (the ticket carries the three checksums and the node placement, so a ticket cannot be requested before the chunk is encoded). Workers are started by the flush pipe (`flush_pipe_add`, `flush_pipe_start`, `put_pool_start` in `src/client/write.c`): up to 64 jobs in flight on devel, refilled **32 at a time** (`FLUSH_REFILL`) so that jobs starting together can share a batch.

What bounds a batch (`admit_batched` in `src/client/put_ticket_owner.c`):

1. One queue and **one sender at a time per Raft group** (`g_admit.sending[g]`). A worker queues its ticket; if nobody is sending for its group it becomes the sender and takes **whatever is queued at that moment**, up to 32 (`EFS_PUT_TICKET_BATCH_MAX`). Everyone else waits for that batch to be answered. So the batch size is the number of tickets that arrived while the previous batch was in flight: **arrival rate times RPC time**. A faster RPC gives a smaller batch by construction.
2. The only wait for company is the linger (`EFS_PUT_ADMIT_LINGER_US`, 1 ms), and only while the sender's own cohort (`bp.cohort.running`) still has workers that have **entered** and not yet queued. Workers still waiting in the pool queue or for a thread are not counted (the live pipe zeroes the cohort once, in `flush_pipe_start`). Measured linger per batch: 35 to 98 us on amd's streaming shape, 57 us on the RDMA library path, far under the 1 ms bound, so the batch closes as soon as the sender has looked.
3. Tickets are split by lane to the two metadata groups (`efs_raft_shard_group`): 32 jobs make about 16 per group at best, and a batch holds one group only. Of the 4 queues, 2 are used.
4. A sender that finds one ticket sends a **single ADMIT** (one Raft entry for one ticket). The row's 22.9% are those, and the 1% to 13% above.

Why the mean wait is 2.244 ms with a 1.43 ms RPC: with one batch in flight per group, a ticket that joins the queue waits for the rest of the running RPC and then for its own batch's RPC, on average 1.5 to 1.7 RPC times (1.5 x 1.43 = 2.1 ms; amd ratio 1.66 to 1.69). This is the inference that fits both the row's number and amd's ratio; it was not measured per site on the FUSE stream, because that run is NOTRUN.

Little's law on the row's own run (32 in flight, instrumented writes of 18.8 to 23.6 s): 81,920 chunks x 2.244 ms = 184 s of worker time in admission is **about 8 to 10 workers inside admission at any moment** of 32; with the 1.379 ms transfer, 296 s, about 13 to 16 busy of 32. Admission shortens each chunk's latency; whether that shortens the write depends on whether the pipe is latency bound (the 32 to 64 change gained 14%, which says partly) or fed too slowly by `write()` (K260). **Whether removing admission shortens the 10 GiB write is not measured**; [the one-proof run](k261-one-proof-20261207.md) cut admission 2.8 to 2.1 ms and the whole PUT and dd did not improve.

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

## Failure cases, for every option

- **Member down or leader change:** a batch that fails or is unanswered keeps its tickets in the ledger as `sent`; each falls back to the single ADMIT with its exact verdicts and retries (admission is idempotent), and the exact body is retried until the thread's deadline. A, B, C keep this. D moves the retry to the storage member and needs it designed. E: a STATUS batch lost is asked again, per ticket.
- **Ticket unused** (the PUT fails or the object is given up): `efs_client_put_release(seq, 0)` marks it done; settle abandons it (REJECTED, body kept for the collector). B and C add tickets that may never be used, so they hold ledger slots (`LEDGER_MAX` 65,536) and stream slots (4,096) longer.
- **File truncated or unlinked meanwhile:** the ticket binds the FileID generation; the lane settles it REJECTED or GONE and the body joins the orphan ledger. No option changes this; B and C widen the window between ticket and PUT.
- **Another mount writing the same chunk:** unchanged: publication CAS and, between sessions, the admission stamp (`late_image`). A cannot reorder across sessions in a way the stamp does not already allow, since stamps come from the member's apply order.
- **Crash between ticket and PUT:** as in "What a ticket guarantees". D adds the case of a fragment stored before the ticket is durable.

## Recommendation

1. **No option has a gain shown.** The one measured cut of admission (the one-proof run, 2.8 to 2.1 ms) did not move dd. Do not build on the strength of this page.
2. **First measure what the FUSE stream does** (the NOTRUN of this page): the split above for the 10 GiB write and its rewrite on RDMA, once, with `probe.patch`, on devel. That decides between "admission is on the critical path of a latency-bound pipe" (then A, which is client-only and whose K122 risk is cleared above) and "write() feeds the pipe too slowly" (then K260's insertion stall comes first and admission is not the lever).
3. **If a design must be picked without that run: A first.** It is the smallest (a count in place of a flag in `admit_batched`), client only, and its main risk is answered above. E (batched STATUS) and D (fold admission into the PUT) address the leader's per-fragment work, which this page did not measure; they stay proposals until the leader-side STATUS share is measured.
4. **Red-before test for A** (not written: nothing is cleared to build): on the deterministic RPC fixture of `tests/test_put_ticket_owner.py`, 64 concurrent `efs_client_put_admit` calls against a stub batch RPC of fixed latency; assert the maximum batches in flight per group (1 on devel, 2 after) and the elapsed time for a fixed count (red on devel).

## Reproduce

1. Source: `git archive 6288972af`, then `patch -p1 < scripts/evidence/k261/probe.patch` in the tree. Build `make -j16 EFS_FUSE_PREFIX= efsd efs-bench efs-mgmt` on `fcstor003` (home is shared, the hosts have one CPU model). No binary hash was recorded.
2. Members: `scripts/evidence/k261/rdma_member.sh start 172.16.223.57` on `fcstor003`, then `scripts/evidence/k261/rdma_member.sh start 172.16.223.58 172.16.223.57` on `fcstor004` and `... .59 .57` on `fcstor005` (stores on seven empty `/data1/NN`, port 21991). Then `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 efs-mgmt raft-mkfs 172.16.223.57:21991` from `fcstor006`.
3. Client on `fcstor006`: `scripts/evidence/k261/rdma_write.sh 10 3G` (sets `EFS_DCACHE_HARD_BYTES=4294967296`, `EFS_DCACHE_DRAIN_BYTES=1073741824`). Member probe lines: `grep 'k261probe member' <store>/k261split-20261209/efsd.log` between the printed start and end times.
4. Cleanup: `scripts/evidence/k261/rdma_member.sh stop` on each member (kills its own pid, `edelete` of its own roots), then remove the build tree by name.
5. amd counts: build the tree with `EFS_FUSE_PREFIX=` (system fuse3 3.18.2), `EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=<dir> python3 scripts/evidence/k261/count.py <tree> 2`; remove the run directory after.

## What blocked

- **FUSE client on RDMA.** `efs-fuse` needs libfuse 3.18.0 or newer (`FUSE_MIN`). The ORCD hosts have no libfuse 3.18 and no meson or ninja; `make libfuse` installs them from pip and clones libfuse, which the brief rules out ("no downloads or installs"). amd has 3.18.2, but a binary built there targets glibc 2.43 (the ORCD hosts have 2.34; not tried) and amd takes no timings. The system libfuse on the ORCD hosts is 3.10.2 as far as found. A glob over the shared ORCD home (`~/*/deps/libfuse`, `~/*/*/deps/libfuse`, `efs-artifacts`) found no prefix. So the streaming run on RDMA is NOTRUN. What a build needs: a libfuse 3.18 prefix usable on the ORCD hosts (a user decision about a fetch, or a prefix built elsewhere for RHEL 9).
- **The library-level run is not the FUSE stream.** `efs-bench` has no FUSE write admission and drain (`fuse_write_admit`): above 256 MiB (`EFS_DCACHE_HARD_BYTES`) its writer returned EIO on the probe build, so the 3 GiB run set `EFS_DCACHE_HARD_BYTES=4294967296` and `EFS_DCACHE_DRAIN_BYTES=1073741824` (settings, not code). That EIO was seen on the probe build only and is not explained. Its batches hold the 4 tickets of one 1 MiB `write()` per group (inferred from the size histogram), not the pipe's 64 in flight; it ran at 0.345 GiB/s against 0.66 GiB/s for the FUSE stream. No rewrite, no 1 MiB random, no 4 KiB random, no read and no 100 ms write() rows were run: **no before and after exists, as no change was built.**
- `~/orcd/scratch` is a dangling link on the fcstor hosts (target not mounted), so source and binaries lived under `~` on the shared home, and were removed.

## Not checked

- The streaming split on RDMA, the rewrite split on RDMA, the K122 use of the admission stamp, the cost of A (extra entries) and of E, and whether admission bounds the 10 GiB write.
- The probe adds a mutex and four clock reads per ticket; its overhead on the RDMA numbers was not separated (the 3 GiB run rate is not a baseline).
- Probe member lines are 2 s windows; the last partial window of a run is not printed.
