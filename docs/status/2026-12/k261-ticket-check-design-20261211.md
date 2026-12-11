# K261: the forwarded ticket check on the fragment PUT (design, December 11, 2026)

- **Purpose:** design a fix for the write-ticket check that a storage member forwards on each fragment PUT ([K261](../k/K261.md), D95 alpha 1.1). For review by the coordinator and "fable questions" before any code.
- **Verdict:** A is **built** (see "A built" below), at VERIFY, awaiting review; not merged. The sections before that one are the design and the measurements behind it, written when nothing was built. The row stays OPEN.
- **Source:** devel `2ecc19909` plus `scripts/evidence/k261/status_probe.py`; the step 1 sections below are devel `cf7a1b869`.
- **Step 1 (measurement only, after review):** done. No product code changed; no build go for A.

## Answer first

1. **Reproduced on hardware RDMA.** A fragment PUT takes 2.1 to 3.4 ms on the member, of which the disk store is 0.13 to 0.17 ms and the ticket check 0.95 to 1.86 ms. Two thirds or three quarters of the checks are forwarded.
2. **Most of a forwarded check is a queue, not work.** A member has **2 connections** per peer for forwarded checks. With one writer, 0.75 to 1.98 ms of a 1.1 to 2.4 ms forwarded check is waiting for one of them; with 16 mounts the wait is 64 to 91 ms. Some 16-mount runs also refused checks; step 1 found they are timeouts of that queue.
3. **Recommendation: batch the questions** (option A): one request carries up to 32 tickets, the lane leader takes one fresh proof after receiving it and answers per ticket. The safety rule is unchanged. **Its case is many mounts writing at once.** For one writer, expect little: a 32-connection pool removed nearly all of the same wait and the wall time did not clearly move.
4. **The write-speed gain is small, and bounded by measurement.** With the check removed altogether (unsafe, measurement only), one writer's 1 GiB write went from a median 2.25 s to 1.95 s (about 13%), 16 mounts from 2.72 s to 2.12 s, and 16 writers on one mount (64 MiB each) did not change (2 writer threads per member; with 8, step 1 found about 10%, and nothing at 1 GiB each). No option can do better than that on this fixture.

5. **16 writers on one mount are limited by the mount, not by this check** (step 1): `write()` waits for its turn in the buffer pool's admission queue while the pool is nearly empty. A would not change that much. The extra 10% of fragment PUTs are half-written chunks uploaded twice.

## The check, in POSIX and protocol terms

A program's `write()` ends up as three fragment files on three members. Before a member stores one, it asks the leader of the file lane's metadata group: **is this exact ticket still ADMITTED, and is its writer's session still not fenced?** The answer needs a ReadIndex round that begins after the fragment arrived (`put_upload()` in `src/server/put_upload.c`, `EFS_MD_REQ_PUT_TICKET_STATUS`). A refusal means no file and no acknowledgement.

**Why two thirds forward** (routing read in the code; the placement effect is from counts, the placement code was not traced). The ticket row lives in the lane's metadata group and only that group's leader answers (a follower forwards the whole question since W166). Fragment placement does not follow leadership, so a member usually is not the leader. With four members the measured share was 2/3 (16,384 of 24,576) or 3/4 (18,432) depending on which members led the two groups (per run below); the Codex run's 2/3 is the lower of the two. The same counts suggest 5/6 is possible with an unlucky pair (group 0 on node 2, group 2 on node 3); that case's counters were not captured.

**What a PUT without the check could store wrongly.** Read: the publication apply checks the session and requires the ticket ADMITTED again (`efs_put_ticket_publish_item()`), so an unchecked fragment does not become part of a file by itself. Inferred from that: `read()` bytes are not at risk through publication; what the store does with a second PUT of an existing fragment id was not read. It could store:

- a fragment of a fenced mount on a member the fence did not reach. The fence needs only a majority (K54); such a member learns of it from this check's `FENCED` answer and seals its own floor. A fenced mount's `write()` would then leave bytes on disk after the operator was told they cannot.
- (inferred, the collector was not traced for this) a fragment that no ticket row or orphan record names, which the orphan collector would then never delete: space and quota used, `ENOSPC` earlier than it should be.
- a late fragment of a ticket already published, rejected or retired. A member that sealed the stream or session floor refuses it by itself (K133); a member that has not would accept it.

## Measurements

Fixture: four `efsd` on one host (2+1, 128 KiB chunks, so 64 KiB fragments, quota 30 GiB each, `--writers 2` as the test harness passes), clients on the same host, files of random bytes written with 1 MiB `write()` calls and `fsync()`, then compared through a fresh mount (**0 wrong files in every run**). `fcstor004`: one member per NVMe drive (`/data1/05` to `/data1/08`), `EFS_TRANSPORT=rdma` on `mlx5_2`; every member and the mount logged `transport rdma: rdma on mlx5_2` in the run that printed it. amd: one shared NVMe, TCP and soft RoCE (`rdma on rxe0` logged); amd is disk-bound (1 GiB in 20 to 37 s), so **only its counts are used**.

Means per fragment PUT on the member, `fcstor004`, stock behaviour, one writer, seven runs:

| Stage | Time |
|---|---|
| Whole PUT handler | 2.1 to 3.4 ms |
| Ticket check (all) | 0.95 to 1.86 ms |
| Forwarded check, end to end | 1.1 to 2.4 ms |
| ... of it, waiting for one of the 2 connections | 0.75 to 1.98 ms |
| ... of it, request and reply | 0.37 to 0.54 ms (leader's own proof and lookup 0.21 to 0.31 ms) |
| Check answered locally by the leader | 0.31 to 0.45 ms |
| Waiting for the per-session storage guard | 0.5 to 2.3 ms (see "Not this design") |
| Hash, and the store itself | 0.03 ms, 0.13 to 0.17 ms |

When the serving leader does not host the session's owner group (two of the four members host only one group), it makes a second remote call for the session; that was half of all checks in most one-writer runs, and such a leader's check took roughly 0.1 to 0.3 ms longer.

Wall time of the write, seconds (each cell lists every run; leaders moved between runs, so compare ranges, not pairs):

| Shape | stock | check skipped | guard released early | both |
|---|---|---|---|---|
| 1 writer, 1 GiB | 2.25, 2.38, 2.22, 2.33, 2.24, 1.98, 2.39 | 2.08, 1.88, 1.95 | not run in this form | 1.98, 1.88, 1.99 |
| 16 writers, 1 mount, 64 MiB each | 4.10, 4.78 | 4.33, 4.33 | 4.61, 4.39 | 4.20, 4.33 |
| 16 writers, 16 mounts | 4.17, 2.27, 3.11, 2.72, 2.65 | 2.14, 2.10 | not run | not run |

Larger connection pool (`EFS_PEER_STATUS_CONNS` 8 and 32, three runs each):

| | 2 (stock) | 8 | 32 |
|---|---|---|---|
| 1 writer: wait for a connection | 0.75 to 1.98 ms | 0.14 to 0.34 ms | 0.06 to 0.11 ms |
| 1 writer: wall | 1.98 to 2.33 s | 2.15 to 2.27 s | 1.94 to 2.28 s |
| 16 mounts: wait for a connection | 79 to 91 ms | 52 to 65 ms | 4 to 39 ms |
| 16 mounts: leader's proof and lookup | 0.55 to 0.76 ms | 1.5 to 2.2 ms | 1.6 to 5.8 ms |
| 16 mounts: wall | 2.65 to 3.11 s | 2.45 to 2.67 s | 1.92 to 2.76 s |

amd counts: forwarded 16,393 of 24,585 (TCP, 2/3), 18,432 of 24,576 (TCP, 3/4), 16,384 of 24,576 (soft RoCE, 2/3). With 16 mounts on amd's slow disk, 80,010 of 104,626 fragment PUTs were refused at the check and retried.

## Every run on `fcstor004`

Leaders are `group0/group2` node ids, forwarded is of the run's checks, load is the host's 1-minute average at the start (the high values follow the test's own 16-mount runs). One-mount runs mounted through node 1; 16-mount runs mounted four on each node. `-` means the counters were not captured. Leaders did not move during any run.

| Set | Shape, mode: wall s (leaders; forwarded; load) |
|---|---|
| S1 (data hashed inside the timed loop) | one writer. stock: 2.21 (1/2; 16,384; 2.5), 2.44 (1/3; 18,432; 3.6), 2.28 (3/4; 16,384; 2.3). skip: 2.15 (1/3; 2.1), 2.18 (1/3; 3.5), 2.15 (1/3; 2.6). guard early: 2.35 (1/4; 16,384; 1.9), 2.31 (1/4; 16,384; 3.1), 2.33 (3/4; 16,384; 2.9). both: 2.18 (1/3; 1.7), 2.13 (1/3; 2.9), 2.17 (1/4; 4.0). follower: 2.15 (3/4; 1.6), 2.30 (1/3; 2.5), 2.15 (1/2; 6.3) |
| S2 | one writer. stock: 2.25 (3/4; -; 4.7), 2.38 (1/3; -; 4.5), 2.22 (2/3; -; 6.4). skip: 2.08 (1/3; 4.4), 1.88 (3/3; 3.9), 1.95 (2/3; 5.5). both: 1.98 (1/3; 5.1), 1.88 (1/4; 3.6), 1.99 (1/4; 5.1) |
| S3 | 16 writers, one mount. stock: 4.10 (2/4; 20,240 of 27,021; 8.0), 4.78 (1/3; 20,346 of 27,024; 7.7). skip: 4.33 (1/3; 7.2), 4.33 (1/3; 6.2). guard early: 4.61 (1/4; 6.7), 4.39 (1/4; 6.0). both: 4.20 (1/3; 7.8), 4.33 (1/4; 5.3) |
| S4 | 16 mounts. stock: 4.17 (1/2; 18,719; 4.4; 287 refused), 2.27 (3/3; 18,432; 2.8; 0 refused). skip: 2.14 (1/3; 3.3), 2.10 (1/4; 2.4) |
| S5 pool, one writer (2 / 8 / 32 connections) | rep 1: 2.33 (1/3; 18,432; 1.4) / 2.15 (1/4; 16,384; 1.5) / 1.94 (2/2; 18,432; 1.4). rep 2: 2.24 (1/3; 18,432; 67) / 2.27 (1/2; 16,384; 59) / 2.04 (2/4; 18,432; 52). rep 3: 1.98 (2/2; 18,432; 68) / 2.27 (1/3; 18,432; 62) / 2.28 (1/4; 16,384; 54) |
| S5 pool, 16 mounts | rep 1: 3.11 (1/2; 18,753; 1.4; 321 refused) / 2.48 (1/4; 18,436; 70; 4) / 2.76 (1/2; 18,558; 85; 126). rep 2: 2.72 (1/4; 18,459; 45; 27) / 2.67 (1/3; 18,467; 35; 35) / 1.92 (2/2; 18,432; 86; 0). rep 3: 2.65 (1/4; 18,449; 47; 17) / 2.45 (1/2; 18,455; 49; 23) / 2.54 (3/4; 18,558; 39; 106) |
| S6 (transport lines printed) | one writer, stock: 2.39 (1/4; 16,384; 2.8) |

The stage table uses the seven stock one-writer runs with counters (S1, S5 with 2 connections, S6). The one-writer wall row uses S2, S5 with 2 connections and S6.

| | Codex run (relayed, not in the repository) | here, `fcstor004` |
|---|---|---|
| Cluster | four members on two hosts | four members on one host |
| Member PUT handler, mean | 2.34 ms | 2.1 to 3.4 ms |
| Store call | 0.116 ms | 0.13 to 0.17 ms |
| Ticket check, share of the handler | 52.3% | 28% to 69% |
| Forwarded share, forwarded check | 2/3, 0.957 ms | 2/3 or 3/4, 1.1 to 2.4 ms |
| Writers on separate files | 1 GiB each: 683 MB/s (1), 588 MB/s (16) | 1: 1 GiB at 440 to 540 MB/s; 16 of 64 MiB, one mount: 225 to 262 MB/s |

### Connection acquisition, timed separately

Five more stock runs on `fcstor004` (same fixture; probe now also times, inside `peer_conn_get()`, the sleep because both status connections are busy, and each new dial). Means per forwarded check:

| Run (leaders; load) | whole check | acquire a connection | of it: asleep, both busy | the acquisition itself | send to reply | wall |
|---|---|---|---|---|---|---|
| 1 writer (1/2; 0.9) | 1.098 ms | 0.750 ms | 0.731 ms | 0.019 ms | 0.344 ms | 2.18 s |
| 1 writer (1/4; 1.1) | 1.729 ms | 1.274 ms | 1.269 ms | 0.005 ms | 0.450 ms | 2.29 s |
| 1 writer (1/3; 1.1) | 1.365 ms | 0.958 ms | 0.951 ms | 0.007 ms | 0.402 ms | 2.30 s |
| 16 mounts (1/3; 5) | 67.7 ms | 66.8 ms | 57.0 ms (successful ones only) | not separable | 0.85 ms | 4.65 s (514 refused) |
| 16 mounts (1/4; 47) | 120.6 ms | 119.6 ms | 118.4 ms (successful ones only) | not separable | 1.03 ms | 3.08 s (29 refused) |

Acquiring a free connection costs 5 to 19 µs including the 12 dials of a run; the rest is waiting for a busy one. With 16 mounts the two columns count different calls (the sleep counter also sees the other users of this connection class and skips acquisitions that gave up), so they are not subtracted.

This matches the Codex agent's breakdown of 16,384 forwarded checks (relayed, not in the repository): 0.957 ms each, of which 0.625 ms before the send (both connections busy for 0.585 ms of it), 0.324 ms send to reply, 0.007 ms after.

## Invariants every option must keep

1. Admission before PUT, exact ticket ownership, durable apply, 2+1 protection (K261).
2. The proof that authorizes a fragment **begins after that fragment arrived**.
3. No cached verdict, client assertion or follower state without a fresh proof authorizes a PUT ([checklist AN](../alpha-1.0-2plus1-checklist.md), which also says to keep W166 routing).

## Options

### A. Batch the questions per lane leader (recommended)

The storage member keeps one queue per lane group (one destination: its leader) for questions it has to forward. A fragment thread appends its ticket; if fewer than two batches are out to that group, it takes everything queued (at most 32, `EFS_PUT_TICKET_BATCH_MAX`) and sends it, else it waits for its answer. So a batch is whatever queued while the connections were busy: no linger, no timer. The local-leader path does not change. ("fable questions" proposed the same shape.)

**What keeps a revoked ticket from being honoured:** the leader's ReadIndex begins after it received the batch, so after every fragment in it arrived. A revoke, reject or fence committed before that is seen and the verdict refuses. One committed after it is the same window as today between a check and the store, closed by the member's durable session and stream floors, whose seal waits for a store in flight.

What it saves is requests, connection occupancy and leader handler threads. It saves fewer quorum rounds than requests: checks that wait at the leader together already share a ReadIndex round (`read_proof.h`, S3).

- **Wire:** a new `EFS_MD_REQ_PUT_TICKET_STATUS_BATCH` (count, then the 224-byte tickets). The existing reply's 64-bit `salt` holds 2 bits per ticket, encoded as in rule a below.
- **Leader:** after receiving the batch, one paired ReadIndex (lane group and each owner group it hosts), then per ticket the checks of today: session state, `efs_session_accept`, `efs_put_ticket_get`. For owner groups it does not host it must ask **once per batch** with a list of (session, epoch, lane shard), not once per ticket; one call per ticket there would recreate the cost that [one-proof](k261-one-proof-20261207.md) removed from admission.
- **Connections:** the batch uses the existing status class, kept apart from the proof slots (the DQ deadlock, `peer_pool.c`). The owner list query stays where today's session GET goes, the data class (`host_rpc_submit` puts only `host_submit_read_only` commands on the status class); on the status class two leaders asking each other could hold every slot while waiting for one, the DQ shape again.

| Case | Why it stays safe |
|---|---|
| Proof freshness | A question joins only a batch not yet sent, so the leader's proof starts after its fragment arrived. Same rule as the follower coalescer in `read_proof.c`. |
| Exact ticket, admission before PUT | Each ticket is compared whole, as today; the verdict is per ticket. |
| Leader changed, or reply lost | The whole batch gets today's `NOT_PRIMARY` with the hint, or the transport error; each fragment is refused and the client retries it. Nothing is stored. |
| Fenced or revoked session (D92, K54) | That ticket's verdict is `fenced`; the member seals its floor as today. Neighbours of other sessions are not affected. |
| Expired, rejected or retired ticket | Verdict `refused`; no store. |
| K236/D74 shared-mode writes | Same PUT path, one check per fragment as today; the delegation proofs are a different request. |
| Durable apply, 2+1 | No change to admission, the store, publication or what counts as an acknowledgement. |
| Recovery and reclaim (K297, K328) | No change to store files, guards or the barrier history. The check still runs before `server_put_stream_begin()`. |

**Expected gain per PUT:** the connection wait (0.75 to 1.98 ms with one writer, tens of ms with 16 mounts), replaced by at most the wait for the batch in front (about one round trip, 0.4 to 0.5 ms here, **inferred**). Forwarded requests per fragment fall from 0.67 to 0.75 to that divided by the batch size, and the leader's handler threads and second owner calls fall with it. **Wall gain: at most the "check skipped" row above.** With one writer part of the saved time moves into the storage guard.

Size: a per-group queue in `put_upload.c` or beside it, one request type, a loop in the leader's ticket branch, and the owner list query.

#### Rules a build must follow (review by "fable questions", December 11)

- **a. Fail closed on the wire.** Per ticket: `0` retry, `1` admitted, `2` refused (stale or not admitted), `3` fenced. A verdict nobody wrote is therefore never "admitted". The reply echoes the count in its `index` field (`salt` is full at 32 tickets); a short reply, or a count that differs from the number sent, refuses **every** fragment of the batch.
- **b. Freshness.** The leader starts its ReadIndex after it has received the **whole** batch, and every lookup reads state applied at or past that index: for the lane group and for each owner group. That includes the owner list query: the owner group's leader answers from a ReadIndex it began after receiving the list.
- **c. Per-ticket verdicts.** The same ticket twice in one batch gets the same verdict twice. When one owner group cannot be reached, the tickets that need it get `retry` and the others get their verdicts.
- **d. A failing sender strands nobody.** A sender that finishes, by reply, error or member stop, frees its slot and wakes the thread of the oldest question still queued, which takes up to 32 and sends them. Each question keeps the deadline counted from **its own** arrival: one that expires while queued or in flight leaves the queue and refuses its own fragment (`EBUSY`, the client retries). The batch holds copies of its tickets, so a waiter that left early frees nothing the sender still reads.

### B. A larger connection pool (one line)

Raise `EFS_PEER_STATUS_CONNS`. Same invariants, no protocol change. Measured above: it removes most of the wait with one writer, but with 16 mounts 32 connections still leave 4 to 39 ms and the leader's check gets up to 8 times slower, since every question still costs its own request, handler thread and owner call. The ceiling (connections per round trip) moves; it is not removed. The Dec 7 runs with 8 connections found the same. **Not recommended as the fix;** it is the cheap fallback if A is judged not worth its size.

### C. A follower that hosts the lane group answers itself

It takes a follower ReadIndex (shared by all waiting readers) and reads its own copy. Safe in the Raft sense (a fresh proof, then applied state), but it **reverses W166**: a follower whose apply lags then cannot answer, which once failed `write()`/`close()` with `EIO` after 30 s. It would need a fallback to forwarding. Measured (probe, no fallback): `fcstor004` check 0.50 to 0.76 ms, no wall gain (2.15, 2.30, 2.15 s against 2.21, 2.44, 2.28 s in the same series); amd, slower than stock (check 17 to 22 ms against 7 to 14; wall 27 and 29 s against 22) with 72 refusals in one run. **Rejected.**

### D. Cache the verdict, or carry a proof the member checks by itself

**A verdict cached per chunk on the holder** looks attractive because one ticket covers all three fragments. It never hits: the three holders of a ticket must be three different members (`ticket_key()` in `src/meta/put_ticket.c` refuses a ticket with a repeated node), so each holder receives one fragment of the chunk and asks once. The only second question is a retry of the same fragment, which is rare and exactly when the answer may have changed. **What would keep a revoked ticket from being honoured from such a cache: nothing in the cache.** A reject or fence at the lane group sends the holder no message; only the durable floors would stop it, and a member the fence did not reach (K54) has none.

One holder asking for all three and passing the verdict on gives the other two a proof older than their fragment, plus a hop. A verdict per batch or per session, or a signed receipt from admission, is also older than the fragment: it breaks invariants 2 and 3, and a member the fence did not reach would store a fenced mount's bytes. It would need the user or coordinator to reopen the fence design (D92, K54). **Rejected.**

Moving the store to the lane leader, where the ticket lives, is the same network hop with the data on it instead of the ticket.

## Test cells for A (counts, never wall time)

Each is red on devel or has a negative control.

| Cell | Assert |
|---|---|
| Leader's reply held; 33 fragments of one group arrive | forwarded status requests in total at most 3: two out, one for the 31 queued (devel: 33) |
| Four-member mounted write, member counters | checks refused for any reason = 0 with 16 mounts and a stable leader (record each refusal's code) |
| Session fenced while a question is queued | that fragment's verdict `fenced`; fragment files created for it = 0; the member's floor sealed |
| Session fenced after batch 1 was sent, question 2 queued behind it | question 2 is answered by a later proof: `fenced`, 0 files. Negative control: letting it join batch 1's answer fails the cell |
| One batch: 1 fenced, 1 rejected, 30 admitted tickets | exactly 30 files stored, 2 refusals with their own codes |
| Leader changes with a batch out; reply lost | 0 files from refused fragments; `fsync()` returns 0 after retry; wrong bytes = 0 on a fresh mount |
| Serving leader without the owner group | owner requests per batch = 1 |
| Follower with lagging apply | `tests/test_w166_authority.py` unchanged and green |
| The sender's request fails with 31 questions queued | each of the 31 gets an answer or a refusal within its own deadline; none is left waiting |
| A 33rd question while two batches are out | it waits: no third request leaves before a reply |
| A batch in flight when the member stops | every question in it is refused; no fragment file is left for any of them |
| Reply truncated, or count one short (fault injected) | 0 files from the whole batch |
| Same ticket twice, and one owner group unreachable | two equal verdicts; `retry` for the tickets of that group only |
| Mounted write on four members | status requests sent per forwarded fragment < 1 (devel: 1) |

Existing cells to keep green: `tests/test_put_upload_server.c`, `tests/test_ticket_status_pair.py`, `tests/test_ticket_operation_route.py`, `tests/test_forward_once.py`, `tests/test_put_ticket_rpc.py`, `tests/test_put_seq_floor.c`, `tests/test_k54_member_down_fence.py`, `tests/test_k133_orphan_bodies.py`, `tests/test_k236_cross_mount.py` (including `--fenced-resume-late`, run by hand).

[Task AN](../2026-10/an-put-status-batching-20261028.md) (Oct 28) measured status batching as not worth building. Its load was a fixed 2 operations per second per writer, so nothing queued; it does not cover a streaming write.

## Step 1: what 16 writers on one mount wait for

**The dominant wait is on the client, in the buffer pool's admission queue: `write()` waits for its turn, not for room.** With 16 writers of 1 GiB each, 99% of the time inside `write()` is spent in admission, while the pool holds 6.5 MiB of its 256 MiB. No wait on the members comes close.

### What a writer is short of when it goes to sleep

Sampled under the pool's lock each time a writer went to sleep in `efs_buf_pressure_wait()` (one run each, no lock timer):

| Run | sleeps | pool held, mean | room free, but not first in the queue | room free, first in the queue | short of pool bytes | short of the 8 MiB metadata limit |
|---|---|---|---|---|---|---|
| 16 writers, 256 MiB pool (223 MB/s) | 1,527,808 | 6.5 MiB | **99.7%** | 0.3% | 130 sleeps | 0 |
| 16 writers, 1 GiB pool (223 MB/s) | 1,454,080 | 13.7 MiB | **99.7%** | 0.3% | 17 sleeps | 0 |
| 4 writers, 256 MiB pool (434 MB/s) | 8,192 | 108.7 MiB | 68% | 0.6% | 32% | 0 |
| 4 writers, 64 MiB pool (290 MB/s) | 28,672 | 22.4 MiB | 82% | 0.7% | 17% | 0 |

**By the code** (`efs_buf_reserve_request()` in `src/client/bufpool.c`): a reservation is granted only when nobody is queued or the caller is the head of the queue. A `write()` that must wait joins the queue, and from then on every new `write()` has to queue behind it. With 16 writers the queue does not empty: requests are admitted one at a time (32,766 in 77 s, one per 2.4 ms), although there is room for hundreds.

**Inferred, not traced:** the writers queued behind run pressure drains meanwhile, on a nearly empty cache, which keeps few uploads in flight, uploads half-written chunks (K332 below) and sends many tiny REPORTs. How the queue first forms and what makes one turn take 2.4 ms were not traced.

### The shapes compared

`fcstor004`, same fixture, `--writers 8` (the daemon's default). Wall timers around the client's stages (`status_probe.py`) and `lockprof.c`, an `LD_PRELOAD` timer of contended mutexes and condition waits. One run of each with the lock timer; it costs speed (16 writers: 193 and 204 MB/s with it, 224 without).

| | 4 writers x 1 GiB | 16 writers x 1 GiB |
|---|---|---|
| Write speed | 427 MB/s | 193 MB/s |
| `write()` time spent in buffer admission | 94% | 99% |
| Chunk uploads in flight, mean | 41 | 8.7 |
| Sleeps in admission per FUSE write request | 1.3 | 42 |
| Chunks uploaded per pressure flush a writer runs | 10 | 0.6 |
| One chunk upload: ticket admission, then sending | 7.3 ms, 5.1 ms | 3.3 ms, 1.9 ms |

Where the 16 writers' 1,394 thread-seconds inside `write()` went:

| | thread-s | share |
|---|---|---|
| Asleep in the admission queue (`efs_buf_pressure_wait()`) | 501 | 36% |
| The writer running a pressure flush itself (uploads) | 281 | 20% |
| The writer sending a REPORT itself | 224 | 16% |
| Trimming the caches | 103 | 7% |
| The rest of admission, mostly lock waits (below) | 271 | 19% |
| Outside admission | 14 | 1% |

The named locks, same run:

| Wait | thread-s | note |
|---|---|---|
| Buffer-pool lock `g_bp_mu` ([K315](../k/K315.md)) | 178 | seven call sites, all in the admission loop |
| Dirty-cache shard locks | 139 | picking a file to drain, trimming, the reclaim walk |
| Read-cache trim lock | 18 | |
| Ticket admission `g_admit.mu` | 9 | upload threads also sleep 263 thread-s for the admission **reply**, which is a Raft commit, not a lock |
| Publication op-id lock ([K313](../k/K313.md)) | under 1 | not among the mount's 40 largest wait sites, the smallest of which is 0.97 |
| Dirty-byte counters ([K311](../k/K311.md)) | not measured | atomics; a lock timer cannot see them |

The members, same run (all four together, 441,687 fragment PUTs):

| Wait | thread-s | note |
|---|---|---|
| Delegation query parked at the member (`host_delegation_park()`) | 178 | 322 parks of 0.55 s: a long poll for a change, by its code not a wait of a fragment PUT |
| For one of the 2 status connections (this page's check) | 145 | the sleeps only, 1.1 ms each |
| Writer thread: its own fragment being written ([K317](../k/K317.md)) | 56 | 126 µs per PUT, the write itself; no wait for a free slot among the 40 largest sites |
| Per-session guard ([K331](../k/K331.md)) | 41 | about 93 µs per fragment PUT (4 writers: 319 µs) |
| Quota lock ([K309](../k/K309.md)) | under 16 | 0.1 µs where `put_upload()` takes it; no site in `store.c` that large (the 40th largest is 15.5, idle threads included) |

**Making the pool larger does not help**, as the sampling above predicts. Pool size changed for the measurement only (`EFS_DCACHE_HARD_BYTES`), two runs each, no lock timer:

| Pool | 4 writers, MB/s | 16 writers, MB/s |
|---|---|---|
| 256 MiB (default) | 450, 438 | 234, 301 |
| 1 GiB | 418, 451 (never queued) | 247, 227 |
| 64 MiB | 306, 304 | not run |

16 writers run no faster with a pool four times larger; 4 writers with a pool four times smaller lose a third (they queue more). The mount keeps fewer uploads in flight whenever writers queue: 4 writers 41 with the default pool and 18 with 64 MiB, 16 writers 9 to 11 with either size. At 16 writers the mount used about 1.2 cores (4 writers: 1.9) and no thread was saturated.

## Step 1: the extra fragment PUTs ([K332](../k/K332.md))

**All of them are a second upload of a chunk that was first uploaded half-written.** Not one refusal, lost reply, resend, re-placement or replay.

| Shape | chunk uploads | second uploads | share |
|---|---|---|---|
| 16 writers x 1 GiB | 147,229 | 16,157 | 12% of the chunks |
| 16 writers x 64 MiB | 9,012 | 820 | 10% |
| 4 writers x 1 GiB | 33,012 | 244 | 0.7% |

Every second upload came from the flush pipeline, with different bytes. The first upload was a span, and so was the second except in 1 case (4 writers: 9 of 244). A later run tagged who fed the pipeline: **a pressure drain** for all but 6 of 51,750 jobs at 16 writers, so not `fsync()`, `close()` or a recall. The mount counted 0 failed uploads, 0 resends inside an upload and 0 re-placements; the members refused 0 checks. In the 64 MiB run, 820 chunks x 3 = 2,460 fragments, exactly the surplus the members counted (27,036 against 24,576).

Inferred, not traced: each 1 MiB `write()` reaches the mount as **two** FUSE write requests (32,768 requests for 16,384 calls). A drain that runs while the second request is queued uploads the chunk the first one ended in.

## Step 1: the refused checks with 16 mounts

**They are timeouts of the connection queue.** Every refused check came back `EBUSY` (-13) except 95 of 103,451 that were "not the leader" (-15).

| Run (16 mounts, 16 x 64 MiB) | refused | no connection within the budget | got one, budget already spent | sent, no reply in the time left | not the leader |
|---|---|---|---|---|---|
| `fcstor004` 1 | 2,167 | 2,098 | 36 | 33 | 0 |
| `fcstor004` 2 | 86 | 86 | 0 | 0 | 0 |
| `fcstor004` 3 | 12 | 11 | 0 | 1 | 0 |
| amd TCP 1 | 65,090 | 61,381 | 101 | 3,549 | 59 |
| amd TCP 2 | 36,096 | 33,293 | 66 | 2,701 | 36 |
| amd TCP 3 | 0 | 0 | 0 | 0 | 0 |

So 92% to 100% never got one of the 2 connections; nearly all the others got one so late that the reply did not fit (inferred from the budget). **A removes these (inferred, not built), and that is its strongest case:** each is a fragment the client has to send again.

## Step 1: A's ceiling with 8 writer threads per member

Wall time of the write in seconds, `fcstor004`, `--writers 8`, no lock timer, 0 wrong files in every run. "Check skipped" is the most A could gain.

| Shape | stock | check skipped | guard released early | both |
|---|---|---|---|---|
| 1 writer, 1 GiB | 2.32, 2.46, 2.22 | 1.92, 1.99, 1.83 | 1.86, 2.37, 2.45 | 1.94, 1.78, 1.56 |
| 16 writers, 1 mount, 64 MiB each | 4.56, 4.68, 4.69 | 4.13, 4.07, 4.37 | 4.00, 4.54, 4.32 | 4.28, 3.76, 4.21 |
| 16 writers, 16 mounts | 5.07, 3.06, 2.77 | 2.14, 2.18, 2.04 | 5.45, 3.06, 2.99 | 1.79, 2.01, 2.11 |
| 16 writers, 1 mount, 1 GiB each | 76.5, 73.3, 57.0 | 72.9 | 75.1 | 67.7 |

**A ranks above the guard.** Releasing the guard alone gains nothing measurable (medians against stock: one writer 2.37 against 2.32 s, 16 mounts 3.06 against 3.06, 16 writers on one mount 4.32 against 4.68). Skipping the check takes 17% off the one-writer time and 30% off the 16-mount time. With the check gone, also releasing the guard may add a little (1.92 to 1.78 s, 2.14 to 2.01 s), within the spread. For 16 writers on one mount at 1 GiB each, no cell moves the result beyond the stock runs' own spread (57 to 77 s).


### Step 1 runs

`fcstor004`, in the order run: wall seconds (leaders of group0/group2; 1-minute load at the start). Leaders did not move during a run.

| Set | Runs |
|---|---|
| T1 (lock timer on) | w16big 88.8 (1/3; 0.5), w4big 10.0 (1/3; 4.7) |
| T2 | stock, skip alternating. one: 2.32 (1/4; 3.0), 1.92 (3/2; 3.6), 2.46 (1/4; 23), 1.99 (1/3; 20), 2.22 (1/3; 10), 1.83 (1/2; 9). w16m1: 4.56 (1/3; 3.0), 4.13 (1/3; 3.1), 4.68 (1/4; 17), 4.07 (1/4; 16), 4.69 (1/3; 9), 4.37 (1/4; 9). w16m16: 5.07 (1/4; 3.5), 2.14 (1/3; 14), 3.06 (3/2; 15), 2.18 (1/3; 12), 2.77 (1/2; 10), 2.04 (1/3; 8). w4big stock: 9.88 (1/2; 7), 9.61 (3/4; 9). w16big: stock 76.5 (1/4; 6), skip 72.9 (1/4; 7) |
| T3 guard | guard early, both alternating. one: 1.86 (2/2; 6), 1.94 (1/3; 6), 2.37 (1/3; 5), 1.78 (1/2; 4), 2.45 (1/3; 32), 1.56 (3/3; 27). w16m1: 4.00 (1/2; 6), 4.28 (1/4; 7), 4.54 (1/3; 4), 3.76 (1/2; 7), 4.32 (1/4; 24), 4.21 (1/4; 22). w16m16: 5.45 (1/3; 7), 1.79 (3/3; 6), 3.06 (3/4; 6), 2.01 (1/2; 5), 2.99 (2/3; 18), 2.11 (1/3; 15). w16big: 75.1 (1/2; 12), 67.7 (1/2; 9) |
| T4 admission sampling | w16big 77.1 (1/4; 0.8), w4big 9.91 (1/3; 7); 1 GiB w16big 76.9 (1/4; 9); 64 MiB w4big 14.8 (1/3; 7) |
| T3 pool | 256 MiB: w16big 73.3 (1/2; 8), w4big 9.54 (2/4; 9); then w16big 57.0 (**3/3**; 8), w4big 9.81 (1/4; 9). 1 GiB: w16big 69.5 (1/2; 10), w4big 10.28 (1/3; 8); then w16big 75.7 (1/4; 10), w4big 9.52 (1/2; 9). 64 MiB: w4big 14.05 (1/4; 8), 14.13 (1/4; 9) |

The one fast 16-writer run (57.0 s) is the only one with node 1, which the mount uses, leading neither group.

## A's red-before again, with K333 landed (devel `a1c4758aa`)

**A is still worth building, and comes first.** Taking the check away is the only change measured that gains in all three shapes; more upload threads gain nothing; more admission batches in flight help only the 16-mount shape, by less.

`fcstor004`, four members on one host, RDMA, `--writers 8`, three rounds with the arms alternating, load 2 to 10, 0 wrong files in all 33 runs. Four arms, all but the first scratch-only:

- **stock**;
- **no check**: the member admits without asking (A's ceiling, not A: A still sends one request per batch);
- **128 upload threads** in the mount instead of 64;
- **4 admission batches** in flight per Raft group instead of 1.

| MB/s, three runs | stock | no check | 128 upload threads | 4 admission batches |
|---|---|---|---|---|
| One writer, 1 GiB | 459, 435, 430 | **512, 550, 572** | 462, 450, 522 | 442, 448, 439 |
| 16 writers x 1 GiB, one mount | 493, 526, 438 | **582, 630, 602** | 490, 452, 464 | 432, 495, 477 |
| 16 writers x 64 MiB, 16 mounts | 264, 198, 215 | **488, 541, 522** | not run | 379, 385, 389 |

**The red-before for a build of A** (16 mounts, stock):

| | run 1 | run 2 | run 3 |
|---|---|---|---|
| Checks refused for lack of a connection (the cell wants 0) | 402 | 2,248 | 851 |
| All refused checks, of those forwarded | 423 of 18,855 | 2,317 of 20,749 | 873 of 19,305 |
| A forwarded check waits for a connection, mean | 55 ms | 99 ms | 76 ms |
| Its round trip once it has one | 0.8 ms | 0.8 ms | 0.8 ms |

At one mount no check is refused; a forwarded check waits 1.7 to 2.1 ms (one writer) and 2.5 to 3.0 ms (16 writers) for a connection, against 0.5 to 0.8 ms on the wire.

**The new limits at 16 writers on one mount** (stock): 61 to 62 of the 64 upload threads busy; a chunk upload takes 15 to 18 ms, of which ticket admission 8 to 12 ms (an admission batch's round trip is 4.5 to 5 ms and carries 9 tickets, so a ticket waits for about one batch ahead and then its own).

- **The upload threads are not what is short.** With 128, 108 are busy, each upload takes twice as long (29 to 32 ms) and the speed does not rise.
- **Admission is not what is short at one mount.** With 4 batches in flight a ticket takes 3 to 5 ms instead of 8 to 12, and the speed does not rise. With 16 mounts it does (215 to 385 MB/s, median), and refused checks fall to 6 to 44; why was not examined.

**`amd` (TCP) could not confirm or contradict this.** Its disk set the speed of every run: an admission batch took 28 to 385 ms under a load of 4 to 55 from other work. Stock against no check, three runs each: one writer 10, 68, 95 against 15, 51, 85 MB/s; 16 mounts 118, 190, 118 against 85, 104, 55. No check was refused there this time (in step 1 two of three runs refused thousands). Its 16 x 1 GiB cells took 12 minutes each and were dropped.

**Not measured:** A itself (nothing was built), the arms together, more than one host, more than four members.

## A built (December 11)

Code: `src/server/status_batch.h` (member queue, lane leader handler, owner list handler), one line in `host_remote_cmd()`, two new RPC tags in `include/efs/meta_cmd.h`. `put_upload.c` and the local-leader path are unchanged. The first build was `b44c77ae6`; the fix for the bug below is `66be871e9`.

How it follows rules a to d: two verdict bits per ticket and the count echoed, a count that differs refuses the whole batch; the leader's proofs start after the whole batch arrived, and it asks a group it does not host once per batch; a sender that finishes wakes the oldest queued question; each question keeps the 400 ms read budget counted from its own arrival.

**A ticket that is not admitted is then asked on its own**, with the single form. The mount asks this question too (to tell a published image from a rejected one), and the two verdict bits cannot carry that state. The first build dropped it: `test_k38_swept_hint_live` failed with `fsync()` = `EIO` (7 of 12 runs on amd with the first build, 0 of 12 on devel, alternating).

**Only "not admitted" (`STALE`) asks alone.** A lost or failed exchange (a transport error, or `NOT_PRIMARY` after a leader change) refuses every fragment in the batch, and the mount retries them. A ticket answered `retry` or `fenced` is refused with that answer.

**The session's owner group never answers `fenced`.** When the lane leader does not host that group it asks it once per batch, and the answer comes from the session record alone: admitted, refused (`STALE`, `PROTO`) or retry. A mount whose session has moved on is refused there, then asked alone, and gets the same `STALE` the single form gives on devel in that placement. `FENCED`, on which a member seals its floor (K54), comes only from the lane leader's own floor (`efs_session_accept`), after the owner has admitted. Unit cells: `tests/test_status_batch.c`.

### Measured: the fixed build, `fcstor004`, RDMA, four members

Source `66be871e9` against devel `89e69e518`. 16 mounts, three runs each, alternating:

| 16 mounts | devel | with A |
|---|---|---|
| MB/s | 201, 347, 346 (median 346) | **501, 497, 476 (median 497)** |
| Checks refused for lack of a connection | 1,793, 143, 61 | **0, 0, 0** |
| Fragments refused for any reason (of about 18,500) | 1,845, 145, 61 | 0, 0, 13 |
| Wait for a connection per request | 91, 125, 88 ms | 0.8, 0.6, 0.8 ms |
| Requests sent per forwarded fragment | 1.0 | 0.16, 0.21, 0.21 |

One run each of the other shapes: one writer 478 (devel) and 469 MB/s (A), wait 1.6 ms and 0.02 ms; 16 writers on one mount 424 and 493 MB/s, wait 2.6 ms and under 0.01 ms. The first build (`b44c77ae6`, with the bug below) had three runs of each: one writer 488, 490, 499 against 475, 534, 484; 16 writers 522, 513, 451 against 557, 516, 505. No wrong files in any run.

**The speed gain is in the 16-mount shape**; the other two did not move beyond their spread, as the design expected.

**Not zero: refusals for other reasons.** One A run refused 13 fragments (`EBUSY`, retried by the client) and one first-build run 66. None was for lack of a connection: they were requests that ran out of their budget, or whose exchange failed, on members that were opening a new connection, and a setup took up to 400 ms in those runs, which is the whole budget of a check (from the counters; not traced). devel has the same two failures, but with A one of them refuses every fragment in its batch.

### Tests

- `tests/test_status_batch.c` (run by `tests/test_ticket_status_pair.py`, the gate's time budget being full): the real queue and both handlers against stubs. 33 questions with replies held leave in 3 requests, two out at most; per-ticket verdicts; a question queued after a batch left gets a later proof (a fence between them is seen); a short or failed reply admits nobody; a deadline while queued and while in flight; one proof and one owner request per batch; an unreachable owner group makes only its tickets retry. 20 runs each under TSan and ASan+UBSan, no failure. Seven deliberate breakages of the header are all caught.
- The same unit runs the real `host_remote_cmd` in front of the queue: a published, a rejected and an unknown ticket come back with their state and code. **Red on `b44c77ae6`**, green with the fix.
- `tests/test_host_read_deadline.py` and `tests/test_read_retry_budget.py`: the 400 ms read budget now belongs to the batch request; "not admitted" from a batch asks the ticket alone.
**The ask-alone shares the check's 400 ms** (`d262abc2d`). It first started a budget of its own, so a ticket that is not admitted could take 800 ms; the cell in `test_host_read_deadline.py` was red before.

**On `amd` (December 11), head `d262abc2d` (merged with devel `7a82c4bf2`) against that devel.** The throughput above is `66be871e9` against devel `89e69e518`: neither the K268 merge nor `d262abc2d` was measured.

- `make -i -j8 EFS_FUSE_PREFIX= test`: the same three failures on both trees (`test_build_libfuse.py`, `test_k33_setup.py`, `test_qualify_driver.py`), nothing head-only. An earlier run of the first build had also failed `test_ticket_status_pair.py` (a gcc `-Werror` in the new unit), `test_txn_stack_frames.py` (9,216-byte frame; fixed by decoding one ticket at a time) and `test_k38_swept_hint_live.py`.
- `test_k38_swept_hint_live.py`, 20 runs with the fix: 20 pass.
- Mounted, with the fix, all exit 0: `test_w166_authority.py`, `test_k96_status_slots_live.py`, `test_k133_orphan_bodies.py`, `test_k54_member_down_fence.py`, `test_k54_member2_unmount.py`, `test_k225_patched_image.py`, `test_k190_swept_base_live.py`, `test_k88_chunk_hints_live.py`, and `test_k236_cross_mount.py` plain, `--members 6 --fence-receipt`, `--failed-shared-write`, `--failed-shared-append`, `--recovery --unknown-outcome --idle-requests --fenced-resume --fenced-barrier`, `--concurrent-shared-writes`, `--fenced-resume-late`.
- On the Mac only: the new unit under TSan and under ASan+UBSan, 10 runs each at `66be871e9` and once each at `d262abc2d` (with `test_host_read_deadline.py`), clean; seven deliberate breakages of the queue and the handlers, all caught.
- At `90b5dad46` (the owner-path change after review), on `amd`: the new unit under TSan and under ASan+UBSan pass; `make -i test` on head and devel `7a82c4bf2` fails the same three tests; `test_k54_member_down_fence.py` and `test_k54_member2_unmount.py` pass.
- Not measured: a load where many tickets are not admitted (each costs the batch round trip and then a single ask).
**Not covered:** a mounted case for a leader change with a batch out, or for a member stop with a batch in flight; more than one host; more than four members.

## Not this design: the per-session storage guard

`put_upload()` takes `server_put_stream_begin()` and releases it after the store. The mutex is chosen by the client's session id, so **one member stores one mount's fragments one at a time**. Mean wait was 0.5 to 2.3 ms with one writer, and it absorbs much of what a faster check saves. Releasing it early (unsafe; it is what makes a fence wait for stores in flight) did not by itself shorten the write. A reader/writer lock (stores shared, seal exclusive) would keep the rule. It is now [K331](../k/K331.md).

## Limits

- A was measured on one host and one fixture; the 16-mount runs are 2 to 5 s long and devel's own rate there ranged from 201 to 363 MB/s across the day's runs.

- The red-before after K333 is one host (`fcstor004`) and one fixture; its 16-mount runs are 2 to 5 s long.

- One host for all members and clients; load average rose to 85 during the 16-mount series (the test's own processes). No multi-host run.
- Single runs vary by up to 20% with leader placement; no cell has more than seven repeats.
- The sections before step 1 ran with 2 writer threads per member; step 1 repeats the ceiling with 8.
- The probe's switches change one thing each but its counters add atomics on every PUT.
- The first `fcstor004` series hashed the data inside the timed loop; the wall times above are from runs after that was moved out, except where option C compares within the older series.
- The owner-call cost and A's expected wait are inferred from the stage times, not measured.
- Before step 1, refused checks were counted without their code and the 16-writer shapes wrote 1 GiB in total; step 1 has both.
- The wait ranking is one run per shape with the timers, on one host. The Codex cluster's own run was not repeated there.
- The admission sampling is one run per row; its counts are printed every 4,096 sleeps, so the last few are missing. It shows what a writer lacks when it sleeps, not how long each such sleep lasts.
- The lock timer sees mutexes, condition waits and sleeps, not time inside an RPC or on an atomic.

## Reproduce

### A against devel

`git archive` exports of `89e69e518` and `66be871e9`, each patched with `scripts/evidence/k261/status_probe.py TREE`, then `make libfuse && make efsd efs-fuse efs-mgmt`. Per cell `K261_WRITERS=8 EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 K261_HOST=<rdma address> K261_ROOTS=<four store dirs> python3 scripts/evidence/k261/status_run.py TREE base one|w16big|w16m16`, three rounds with the trees alternating. Binaries: devel `efsd` `2e19cca1351e`, `efs-fuse` `8d824b02f44f`; with A `ae9744cda759`, `eb60f27e9560` (first build `54a3c1fdc4f3`, `f6f415679d93`). The 16-mount cells are `w16m16`.

### A's red-before after K333

Source `a1c4758aa`, an export patched with `scripts/evidence/k261/status_probe.py TREE`; the two limit arms are copies of it patched with `scripts/evidence/k261/limits_arms.py TREE pool128|admit4`, rebuilding `efs-fuse` only. Each cell: `K261_WRITERS=8 [env as below] python3 scripts/evidence/k261/status_run.py TREE base|skip one|w16big|w16m16`, three rounds with the arms alternating. `fcstor004` binaries: `efsd` `2ad7aa77f715`; `efs-fuse` stock `0308c77c1257`, 128 threads `fd482ac7aad5`, 4 batches `b6e84f96b517`. `amd`: `efsd` `436ec65dcea6`, `efs-fuse` `fdbdc05f4efa`. Run directories on both hosts were removed afterwards.

On a build host, from a `git archive 2ecc19909` unpacked in `TREE` (never a checkout):

```sh
python3 scripts/evidence/k261/status_probe.py TREE
make -C TREE -j16 efsd efs-fuse efs-mgmt          # amd: add EFS_FUSE_PREFIX= ; fcstor: make -C TREE libfuse first
export EFS_STORE_ROOT=<run directory> TMPDIR=<work directory>
python3 scripts/evidence/k261/status_run.py TREE base one      # MODE: base, skip, noguard, noguard+skip, follower
python3 scripts/evidence/k261/status_run.py TREE base w16m16   # SHAPE: one, w16m1, w16m16
```

The connection-acquisition table is the same script (`base one` three times, `base w16m16` twice); its binaries were `efsd` `e24b1a252c8e`, `efs-fuse` `a4d5aaf00804`.

`fcstor004` environment: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 K261_HOST=172.16.223.58`, `K261_ROOTS=/data1/05/<run>,/data1/06/<run>,/data1/07/<run>,/data1/08/<run>`, `EFS_STORE_ROOT=/data1/07/<run>`. amd soft RoCE: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 K261_HOST=10.0.0.206`. Pool variants: copy `TREE`, edit `#define EFS_PEER_STATUS_CONNS` in `src/server/peer_pool.c`, rebuild `efsd`, run `base`.

Binaries (sha256 prefixes): `fcstor004` probe `efsd` `0f7b6ad63fcf`, `efs-fuse` `8202a94e6e13`; 8 connections `d6e2a1a3f7de`; 32 connections `a3ed35da91d1`; transport-line run `9b04b98a6b84`, `141c17569ff6`. amd soft RoCE `35c02662de80`, `92626ac8d3ef` (the amd TCP counting binaries were not recorded).

### Step 1

Same procedure from `git archive cf7a1b869`, plus on the host `cc -O2 -fPIC -shared scripts/evidence/k261/lockprof.c -o lockprof.so -ldl -pthread`.

```sh
export K261_WRITERS=8
K261_LOCKPROF=$PWD/lockprof.so python3 scripts/evidence/k261/status_run.py TREE base w16big   # also w4big: WAIT, CPU and K332 lines
python3 scripts/evidence/k261/status_run.py TREE base w16m16                                   # "refused by code" and noconn/nobudget/rpcfail
python3 scripts/evidence/k261/status_run.py TREE skip one                                      # MODE x SHAPE of the ceiling table
EFS_DCACHE_HARD_BYTES=1073741824 python3 scripts/evidence/k261/status_run.py TREE base w16big  # pool check; also 67108864 with w4big
python3 scripts/evidence/k261/status_run.py TREE noguard+skip one                              # guard columns
```

`w16big` needs about 25 GiB of store space. Binaries: `fcstor004` `efsd` `b9157c46b372`, `efs-fuse` `0c76ee09d860` (the first lock-timer runs, 204 MB/s and the 64 MiB K332 count: `efs-fuse` `dfabf2fd3d67`); the admission sampling and the pipeline tag: `efsd` `9b0834c7efcd`, `efs-fuse` `04f0f1d1418b` (its `K5BP` line); amd `efsd` `1c9ff79db6b9`, `efs-fuse` `e133d77b4003`.

All run directories, build trees and stores on both hosts were removed. No raw output is kept.
