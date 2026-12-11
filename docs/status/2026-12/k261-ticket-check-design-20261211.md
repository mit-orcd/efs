# K261: the forwarded ticket check on the fragment PUT (design, December 11, 2026)

- **Purpose:** design a fix for the write-ticket check that a storage member forwards on each fragment PUT ([K261](../k/K261.md), D95 alpha 1.1). For review by the coordinator and "fable questions" before any code.
- **Verdict:** design only, **NOTRUN** (nothing built). Measurements below are from a scratch probe. The row stays OPEN.
- **Source:** devel `2ecc19909` plus `scripts/evidence/k261/status_probe.py`.

## Answer first

1. **Reproduced on hardware RDMA.** A fragment PUT takes 2.1 to 3.4 ms on the member, of which the disk store is 0.13 to 0.17 ms and the ticket check 0.95 to 1.86 ms. Two thirds or three quarters of the checks are forwarded.
2. **Most of a forwarded check is a queue, not work.** A member has **2 connections** per peer for forwarded checks. With one writer, 0.75 to 1.98 ms of a 1.1 to 2.4 ms forwarded check is waiting for one of them; with 16 mounts the wait is 64 to 91 ms. Some 16-mount runs also refused checks (up to 321 in a run; the refusal code was not recorded).
3. **Recommendation: batch the questions** (option A): one request carries up to 32 tickets, the lane leader takes one fresh proof after receiving it and answers per ticket. The safety rule is unchanged. **Its case is many mounts writing at once.** For one writer, expect little: a 32-connection pool removed nearly all of the same wait and the wall time did not clearly move.
4. **The write-speed gain is small, and bounded by measurement.** With the check removed altogether (unsafe, measurement only), one writer's 1 GiB write went from a median 2.25 s to 1.95 s (about 13%), 16 mounts from 2.72 s to 2.12 s, and 16 writers on one mount (64 MiB each) did not change. No option can do better than that on this fixture.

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

## Invariants every option must keep

1. Admission before PUT, exact ticket ownership, durable apply, 2+1 protection (K261).
2. The proof that authorizes a fragment **begins after that fragment arrived**.
3. No cached verdict, client assertion or follower state without a fresh proof authorizes a PUT ([checklist AN](../alpha-1.0-2plus1-checklist.md), which also says to keep W166 routing).

## Options

### A. Batch the questions per lane leader (recommended)

The storage member keeps one queue per lane group for questions it has to forward. A fragment thread appends its ticket; if fewer than two batches are out to that group, it takes everything queued (at most 32, `EFS_PUT_TICKET_BATCH_MAX`) and sends it, else it waits for its answer. No linger, no timer. The local-leader path does not change.

- **Wire:** a new `EFS_MD_REQ_PUT_TICKET_STATUS_BATCH` (count, then the 224-byte tickets). The existing reply's 64-bit `salt` holds 2 bits per ticket: admitted, refused (stale or not admitted), fenced, retry.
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

### B. A larger connection pool (one line)

Raise `EFS_PEER_STATUS_CONNS`. Same invariants, no protocol change. Measured above: it removes most of the wait with one writer, but with 16 mounts 32 connections still leave 4 to 39 ms and the leader's check gets up to 8 times slower, since every question still costs its own request, handler thread and owner call. The ceiling (connections per round trip) moves; it is not removed. The Dec 7 runs with 8 connections found the same. **Not recommended as the fix;** it is the cheap fallback if A is judged not worth its size.

### C. A follower that hosts the lane group answers itself

It takes a follower ReadIndex (shared by all waiting readers) and reads its own copy. Safe in the Raft sense (a fresh proof, then applied state), but it **reverses W166**: a follower whose apply lags then cannot answer, which once failed `write()`/`close()` with `EIO` after 30 s. It would need a fallback to forwarding. Measured (probe, no fallback): `fcstor004` check 0.50 to 0.76 ms, no wall gain (2.15, 2.30, 2.15 s against 2.21, 2.44, 2.28 s in the same series); amd, slower than stock (check 17 to 22 ms against 7 to 14; wall 27 and 29 s against 22) with 72 refusals in one run. **Rejected.**

### D. Cache the verdict, or carry a proof the member checks by itself

Each (ticket, member) pair asks **exactly once**, so a per-ticket cache never hits. A verdict per batch or per session, or a signed receipt from admission, is older than the fragment: it breaks invariants 2 and 3, and a member the fence did not reach would store a fenced mount's bytes. It would need the user or coordinator to reopen the fence design (D92, K54). **Rejected.**

Moving the store to the lane leader, where the ticket lives, is the same network hop with the data on it instead of the ticket.

## Test cells for A (counts, never wall time)

Each is red on devel or has a negative control.

| Cell | Assert |
|---|---|
| Leader's reply held; 33 fragments of one group arrive | forwarded status requests in total at most 3: two out, one for the 31 queued (devel: 33) |
| Four-member mounted write, member counters | status requests sent per forwarded fragment < 1; checks refused for any reason = 0 with 16 mounts and a stable leader (record each refusal's code) |
| Session fenced while a question is queued | that fragment's verdict `fenced`; fragment files created for it = 0; the member's floor sealed |
| Session fenced after batch 1 was sent, question 2 queued behind it | question 2 is answered by a later proof: `fenced`, 0 files. Negative control: letting it join batch 1's answer fails the cell |
| One batch: 1 fenced, 1 rejected, 30 admitted tickets | exactly 30 files stored, 2 refusals with their own codes |
| Leader changes with a batch out; reply lost | 0 files from refused fragments; `fsync()` returns 0 after retry; wrong bytes = 0 on a fresh mount |
| Serving leader without the owner group | owner requests per batch = 1 |
| Follower with lagging apply | `tests/test_w166_authority.py` unchanged and green |

Existing cells to keep green: `tests/test_put_upload_server.c`, `tests/test_ticket_status_pair.py`, `tests/test_ticket_operation_route.py`, `tests/test_forward_once.py`, `tests/test_put_ticket_rpc.py`, `tests/test_put_seq_floor.c`, `tests/test_k54_member_down_fence.py`, `tests/test_k133_orphan_bodies.py`, `tests/test_k236_cross_mount.py` (including `--fenced-resume-late`, run by hand).

[Task AN](../2026-10/an-put-status-batching-20261028.md) (Oct 28) measured status batching as not worth building. Its load was a fixed 2 operations per second per writer, so nothing queued; it does not cover a streaming write.

## The 16-writer drop (separate)

**In the shape measured here the ticket check does not explain it, nor does anything on the member's PUT path.** This is not the Codex shape: there each writer wrote 1 GiB (683 to 588 MB/s from 1 to 16 writers); here 16 writers wrote 64 MiB each, so creates, `fsync()`s and closes weigh far more. **A 1 GiB-per-writer run is owed** before this is applied to the Codex numbers. 16 writers on one mount ran at about half the one-writer rate (225 to 262 MB/s), and cutting the member's PUT handler from 1.2 to 1.5 ms down to 0.36 to 0.48 ms (check skipped, guard released) left the wall time unchanged. The wait for the member-wide `s->lock` in `put_upload()` was under 1 µs on average. 16 **mounts** did not show the same floor (2.1 s with the check skipped), so the limit is in what one mount shares.

One count points at the client: with 16 writers on one mount about 10% more fragment PUTs were sent than the data needs (about 27,000 against 24,576; one writer and 16 mounts send 24,576 plus a few retries). Why chunks are sent twice is not known.

K309/K317 are **not tested** by this: the fixture ran 2 writer threads per member on one host, and `s->lock` inside the store call (quota charge) was not timed separately. The Codex report does not say whether its writers shared a mount. A lock profile would need: production writer counts and separate hosts; in-process wait timing (no root, so not `perf lock`) of the client's dirty-cache, admission (`g_admit.mu`) and publication locks, and on the member of the session guard, the writer-slot wait and the quota lock; and the count of chunks PUT twice with its reason.

## Not this design: the per-session storage guard

`put_upload()` takes `server_put_stream_begin()` and releases it after the store. The mutex is chosen by the client's session id, so **one member stores one mount's fragments one at a time**. Mean wait was 0.5 to 2.3 ms with one writer, and it absorbs much of what a faster check saves. Releasing it early (unsafe; it is what makes a fence wait for stores in flight) did not by itself shorten the write. A reader/writer lock (stores shared, seal exclusive) would keep the rule. No K row found for it; for the coordinator to decide.

## Limits

- One host for all members and clients; load average rose to 85 during the 16-mount series (the test's own processes). No multi-host run.
- Single runs vary by up to 20% with leader placement; no cell has more than seven repeats.
- The "guard released early" and 16-mount cells ran with 2 writer threads per member; do not read them as the limit with a production pool.
- The probe's switches change one thing each but its counters add atomics on every PUT.
- The first `fcstor004` series hashed the data inside the timed loop; the wall times above are from runs after that was moved out, except where option C compares within the older series.
- The owner-call cost and A's expected wait are inferred from the stage times, not measured.
- Refused checks were counted without their code.
- The 16-writer shapes wrote 1 GiB in total, not 1 GiB per writer.

## Reproduce

On a build host, from a `git archive 2ecc19909` unpacked in `TREE` (never a checkout):

```sh
python3 scripts/evidence/k261/status_probe.py TREE
make -C TREE -j16 efsd efs-fuse efs-mgmt          # amd: add EFS_FUSE_PREFIX= ; fcstor: make -C TREE libfuse first
export EFS_STORE_ROOT=<run directory> TMPDIR=<work directory>
python3 scripts/evidence/k261/status_run.py TREE base one      # MODE: base, skip, noguard, noguard+skip, follower
python3 scripts/evidence/k261/status_run.py TREE base w16m16   # SHAPE: one, w16m1, w16m16
```

`fcstor004` environment: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 K261_HOST=172.16.223.58`, `K261_ROOTS=/data1/05/<run>,/data1/06/<run>,/data1/07/<run>,/data1/08/<run>`, `EFS_STORE_ROOT=/data1/07/<run>`. amd soft RoCE: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0 K261_HOST=10.0.0.206`. Pool variants: copy `TREE`, edit `#define EFS_PEER_STATUS_CONNS` in `src/server/peer_pool.c`, rebuild `efsd`, run `base`.

Binaries (sha256 prefixes): `fcstor004` probe `efsd` `0f7b6ad63fcf`, `efs-fuse` `8202a94e6e13`; 8 connections `d6e2a1a3f7de`; 32 connections `a3ed35da91d1`; transport-line run `9b04b98a6b84`, `141c17569ff6`. amd soft RoCE `35c02662de80`, `92626ac8d3ef` (the amd TCP counting binaries were not recorded).

All run directories, build trees and stores on both hosts were removed. No raw output is kept.
