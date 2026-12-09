# K261: where the PUT ticket admission time goes (December 9, 2026)

- **Purpose:** find where the ticket admission time of a streaming write goes and design its removal ([K261](../k/K261.md), D95 alpha 1.1). Row stays OPEN.
- **Verdict:** split measured on RDMA for a **library-level** write burst (no FUSE), counts measured on amd for the streaming shape. **The FUSE 10 GiB streaming split on RDMA is NOTRUN** (no libfuse 3.18 on the ORCD hosts, see "What blocked"). No product change, no option built, no speed claimed. Design and recommendation below.
- **Source:** devel `6288972af` plus `scripts/evidence/k261/probe.patch` (timing probes, scratch builds only, never in `src`).

## Method

- `scripts/evidence/k261/probe.patch` adds, to a scratch copy: per-ticket and per-batch client timing in `put_ticket_owner.c` (enqueue to taken by a sender, linger, batch RPC, single RPC, session admit, ticket in hand to the first fragment attempt, waiters at once), one line at client exit (`k261probe client final`), and member timing in `server_raft_host_submit` for ADMIT, STATUS, SETTLE, ADMIT_BATCH and SETTLE_BATCH (handler time, split at the session proof and the Raft proposal), one line every 2 s (`k261probe member`).
- **RDMA, library path.** `scripts/evidence/k261/rdma_member.sh` and `rdma_write.sh`: three members `fcstor003` to `fcstor005` (nodes 1 to 3, 2+1, 128 KiB chunks, seven `/data1/NN/k261split-20261209` roots each, quota 35 TB, port 21991, `EFS_TRANSPORT=rdma`, `mlx5_2`), client `fcstor006`. One writer: `efs-bench --size 3G --io-size 1M --workers 1` writes a new file with 1 MiB `write()` calls from RAM and ends with the writeback sync (the `fsync()` path), through the client library. Leaders as formed: group 0 on node 1, group 2 on node 3 (not pinned). Probe build for client and members.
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
| **STATUS** (one per stored fragment) | **0.16 to 0.21 ms** | **about 12,000 to 12,500 per window per leader** |
| SETTLE (single) | 0.95 to 1.15 ms | 64 to 128 per window |

Reading it: on a quiet one-writer burst, **admission is one batch RPC, 0.9 ms, and the member's handler is 0.75 to 1.0 ms of it**, so the wire and client share (b) is under 0.15 ms and (c) is nearly all of it: about 0.3 ms session proofs and 0.5 ms for one Raft entry. Queueing (a) is 50 us here because only one cohort asks at a time. **Every chunk also costs three STATUS calls** (one per fragment the storage members store, see "What a ticket guarantees"): per chunk the leaders spend about 0.5 ms in STATUS against about 0.23 ms in admission (0.9 ms / 3.9 tickets). That is the "moved wait" of [the one-proof page](k261-one-proof-20261207.md), seen from the member.

## Result 2: counts on amd for the streaming shape (2 GiB, 16,384 chunks)

amd's batch RPC takes 60 to 80 ms (loaded, disk), which is why its batches are large. Only counts and ratios are used.

| Pass | Batch requests | Tickets per batch | Single ADMITs | Tickets per request | Waiters at once (mean, max) | STATUS calls |
|---|---|---|---|---|---|---|
| new file | 1,008 | 16.1 | 205 (1.3%) | 13.5 | 49.6, 76 | 49,152 (3.00 per chunk) |
| rewrite | 1,063 | 14.9 | 519 (3.2%) | 10.4 | 45.3, 75 | 49,152 (3.00 per chunk) |
| new file, an earlier run | 1,315 | 10.9 | 2,066 (12.6%) | 4.85 | 32.9, 73 | n/a |

- The single-ADMIT share moves between 1% and 13% from run to run on the same code: it depends on whether a worker arrives just after a batch returned.
- Batch sizes spread from 2 to 32 (a long tail of small batches and a spike of 32 at the cap).
- A rewrite takes the same path: one ticket per chunk, same STATUS count.
- **Ratio check (structural, not an RDMA result):** whole admission over batch RPC time is 1.66 to 1.69 on amd (106 and 121 ms over 60 and 72 ms), queue wait over RPC is 0.62 to 0.69.

## Why batches are not full (the 5.07)

Who asks: every PUT worker, one ticket per chunk, after it has encoded the chunk and hashed its three fragments (the ticket carries the three checksums and the node placement, so a ticket cannot be requested before the chunk is encoded). Workers are started by the flush pipe `flush_pipe_add` / `flush_pipe_start` in `src/client/write.c`: up to 64 jobs in flight, refilled **32 at a time** (`FLUSH_REFILL`) so that jobs starting together share a batch.

What bounds a batch (`admit_batched` in `src/client/put_ticket_owner.c`):

1. One queue and **one sender at a time per Raft group** (`g_admit.sending[g]`). A worker queues its ticket; if nobody is sending for its group it becomes the sender and takes **whatever is queued at that moment**, up to 32 (`EFS_PUT_TICKET_BATCH_MAX`). Everyone else waits for that batch to be answered. So the batch size is the number of tickets that arrived while the previous batch was in flight: **arrival rate times RPC time**. A faster RPC gives a smaller batch by construction.
2. The only wait for company is the linger (`EFS_PUT_ADMIT_LINGER_US`, 1 ms), and only while the sender's own cohort (`bp.cohort.running`) still has workers that have **entered** and not yet queued. Workers still waiting in the pool queue or for a thread are not counted, and in the live flush pipe the cohort is reset (`flush_pipe_retire`), so the linger probably has nobody to wait for (inferred from the code; measured only on the library path: 57 us per batch).
3. Tickets are split by lane to the two metadata groups (`efs_raft_shard_group`): 32 jobs make about 16 per group at best, and a batch holds one group only. Of the 4 queues, 2 are used.
4. A sender that finds one ticket sends a **single ADMIT** (one Raft entry for one ticket). The row's 22.9% are those, and the 1% to 13% above.

Why the mean wait is 2.244 ms with a 1.43 ms RPC: with one batch in flight per group, a ticket that joins the queue waits for the rest of the running RPC and then for its own batch's RPC, on average 1.5 to 1.7 RPC times (1.5 x 1.43 = 2.1 ms; amd ratio 1.66 to 1.69). This is the inference that fits both the row's number and amd's ratio; it was not measured per site on the FUSE stream, because that run is NOTRUN.

Little's law on the row's numbers: 81,920 chunks x 2.244 ms = 184 s of worker time in admission over a 15.5 s write is **about 12 workers inside admission at any moment**, of 64 uploads in flight; admission plus the 1.379 ms transfer is 296 s, about 19 busy workers on average. So the pool is not saturated: admission shortens each chunk's latency, and the wall-clock effect depends on whether the pipe is latency bound (the 32 to 64 change gained 14%, which says partly) or fed too slowly by `write()` (K260). **Whether removing admission shortens the 10 GiB write is not measured**; [the one-proof run](k261-one-proof-20261207.md) cut admission 2.8 to 2.1 ms and the whole PUT and dd did not improve.

## What a ticket guarantees

- Admission is a Raft entry on the lane's group: it writes the ticket row `ADMITTED` with the lane's publish stamp (`efs_put_ticket_admit`, `efs_meta_apply_lane_seq`, K122) under a session check (`efs_session_accept`).
- **A PUT without an ADMITTED ticket is refused.** Each storage member, on a fragment, asks the lane leader for the ticket's STATUS under a fresh ReadIndex (`put_upload` in `src/server/put_upload.c`, `EFS_MD_REQ_PUT_TICKET_STATUS`); not ADMITTED (including FENCED sessions) means no store and no acknowledgement. That is three STATUS calls per chunk.
- The 2+1 receipts and `fsync()` rely on it: the client's acknowledgements per fragment (`efs_client_stripe_note`) name an object the lane already owns, and a REPORT carries the ticket, so the published mapping refers only to an object that was admitted and acknowledged by at least two members. `fsync()` returns when the dirty chunks are PUT and published; an unadmitted object could never be published.
- A crash between ticket and PUT leaves the ticket `ADMITTED` and no fragment (or one or two). The mount's settle (`efs_client_put_settle`, background) abandons unreported tickets in per-stream sequence order (REJECTED, body kept for the collector); after a crash the session is revoked and **the lane leader drains** the stream (`efs_put_ticket_drain`). Stored fragments of a rejected ticket join the orphan ledger and are deleted only after durable session revocation. Nothing is deleted from age or absence alone.
- A ticket binds the FileID generation (`inode_gen`), the placement and three checksums. A file unlinked or truncated meanwhile: the ticket settles REJECTED/GONE and its body is collected; a lost publication CAS likewise.

## Options

Gain is stated from the numbers above; none is promised for dd.

| Option | What changes | Expected gain from these numbers | What it must not break | Failure cases and who handles them |
|---|---|---|---|---|
| **A. Two batches in flight per group** (client only) | `sending[g]` becomes a count of 2; a sender no longer waits for the previous batch | Waiting falls from about 1.5 to about 1 RPC time: admission 2.24 to about 1.5 ms of a 4.1 to 4.5 ms whole PUT call (up to 17% per chunk latency). Batches get about half as big, so more Raft entries (each 0.45 to 0.6 ms commit and a log sync). | Admission before PUT; exact ticket ownership; the K122 stamp order: two batches of one lane can now commit in either order, so a newer snapshot of a chunk could take an older stamp than its predecessor. **Unchecked**: the use of the stamp must be read first. | Member down or leader change: each batch retries as today (admission is idempotent, `ledger_mark_sent` keeps the ticket). Ticket unused: settled as today. Another mount on the same chunk: unchanged (CAS at publication). Risk: no dd gain, as in the one-proof run. |
| **B. Ask ahead of the upload window** | Request tickets for the next refill while the current one uploads, in full batches | Not possible before encoding: the ticket carries the three checksums and the placement. Only the encode would move earlier, which needs buffers (`BUF_PARITY_RESERVE`); the ticket lead time is bounded by encode, not by the window. | Same. | Unused tickets after a failed upload would hold ledger slots (`LEDGER_MAX` 65,536, stream bound 4,096). |
| **C. One request per flush pass** (fill all 32 refill jobs' tickets in one request after encoding them together) | The refill thread encodes 32 chunks, then sends one ADMIT_BATCH per group for them | Batches of about 16 per group instead of 4 to 5, so entries per GiB fall from about 2,100 to 3,100 to about 500; admission per chunk about one RPC (1.4 ms) instead of 2.2 ms; but encoding is serialized on one thread unless done by the workers first (cost: a barrier like K257's). | Same; the barrier is what K257 removed. | A failed encode drops its ticket from the batch (the mask carries verdicts, as now). |
| **D. Fold admission into the PUT** | The storage member admits on the first fragment (a batched, per-member proposal) and acknowledges after commit; the client sends fragments at once | Removes the client admission RPC from the worker's latency (the whole 2.2 ms) **and** can fold the three STATUS calls into the same commit. Largest. | The fence design: the proof taken after the fragment arrives (D92) must stay fresh; admission must still precede any acknowledgement; replay and quota refusal verdicts move to the member. | Member crash after storing and before commit: fragment without ticket, an orphan the collector must find. Needs a new wire and Raft design (no compatibility concern, D95 rule). **Not small.** |
| **E. Batch the STATUS calls** (the one-proof page's proposal) | A storage member queues STATUS per lane group and asks once per batch | Per chunk the leaders spend about 0.5 ms in STATUS against about 0.23 ms in admission, so STATUS is the larger leader cost; this also removes the contention that hid the earlier admission gain. | A proof begins after each of its fragments arrived; per-ticket verdicts in the reply. | As in the one-proof page. |

## Recommendation

1. **Do not build A to C now.** A has an unchecked ordering risk (K122 stamps) and the one-proof run showed that a faster admission can move the wait to the fragment's STATUS call without a dd gain; B cannot move before encoding; C is a barrier K257 removed.
2. **First measure what the FUSE stream does** (the NOTRUN of this page): the split above for the 10 GiB write on RDMA, once, with `probe.patch`. That decides between "admission shortens each chunk and the pipe is latency bound" (then A plus E together) and "write() feeds too slowly" (then K260's insertion stall comes first).
3. **If a design is to be chosen without more data: E, then A**, in that order. E removes the larger leader cost and the reason A showed no gain. D is the real fix but a design task of its own.
4. A red-before test for A or E exists to be written on the deterministic RPC fixture of `tests/test_put_ticket_owner.py` (64 concurrent `efs_client_put_admit` calls against a stub batch RPC of fixed latency; assert the number of batch requests and the maximum in flight per group; red on devel would show 1 in flight and N requests). Not written: no option is cleared.

## What blocked

- **FUSE client on RDMA.** `efs-fuse` needs libfuse 3.18.0 or newer (`FUSE_MIN`). The ORCD hosts have no libfuse 3.18 and no meson or ninja; `make libfuse` installs them from pip and clones libfuse, which the brief rules out ("no downloads or installs"). amd has 3.18.2, but a binary built there targets glibc 2.43 (the ORCD hosts have 2.34; not tried) and amd takes no timings. The system libfuse on the ORCD hosts is 3.10.2 as far as found. So the streaming run on RDMA is NOTRUN. What a build needs: a libfuse 3.18 prefix usable on the ORCD hosts (a user decision about a fetch, or a prefix built elsewhere for RHEL 9).
- **The library-level run is not the FUSE stream.** `efs-bench` has no FUSE write admission and drain: above 256 MiB (`EFS_DCACHE_HARD_BYTES`) its writer fails with EIO, so the 3 GiB run set `EFS_DCACHE_HARD_BYTES=4294967296` and `EFS_DCACHE_DRAIN_BYTES=1073741824` (settings, not code). Its batches hold the 4 tickets of one 1 MiB `write()` per group (inferred from the size histogram), not the pipe's 64 in flight; it ran at 0.345 GiB/s against 0.66 GiB/s for the FUSE stream. No rewrite, no 1 MiB random, no 4 KiB random, no read and no 100 ms write() rows were run: **no before and after exists, as no change was built.**
- `~/orcd/scratch` is a dangling link on the fcstor hosts (target not mounted), so source and binaries lived under `~` on the shared home, and were removed.

## Not checked

- The streaming split on RDMA, the rewrite split on RDMA, the K122 use of the admission stamp, the cost of A (extra entries) and of E, and whether admission bounds the 10 GiB write.
- The probe adds a mutex and four clock reads per ticket; its overhead on the RDMA numbers was not separated (the 3 GiB run rate is not a baseline).
- Probe member lines are 2 s windows; the last partial window of a run is not printed.
