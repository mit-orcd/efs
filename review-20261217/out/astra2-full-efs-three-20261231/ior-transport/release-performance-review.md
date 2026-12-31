# Which release ideas could help 128 KiB writes reach 2 GB/s?

**Test the Alpha 1.1 client change that frees an upload worker while a ticket is pending.** Measure whether it can keep two batch RPCs per group busy *and* give each RPC more tickets. The current implementation trades one for the other. Simply making a sender wait for more work already lost a little throughput in the earlier trials.

The [roadmap](../../../../docs/status/release-roadmap.md) and [release index](../../../../docs/status/releases.md) treat 1.1 through 1.4 as work areas with overlapping schedules. This review covers client, storage and transport work. It leaves the metadata database and Raft unchanged. No release prototype was applied.

## What the current numbers can explain

**All IOR measurements and estimates here use the same three exclusive members, fcstor007, fcstor008 and fcstor005.** Both groups ran with fcstor007 as leader. The separate mount on fcstor003 shared the host with the K380 six-member TCP journal loss and replay exercise and a build and unit tests of twelve EFS joins using up to eight jobs. Interference was unquantified. Each trial used 16 MPI ranks writing one 512 MiB file each, 2 MiB transfers, fsync and the original 128 KiB chunks. Rate includes MPI launch through exit. Times are per-run means summarized by the median of three runs per transport.

**These measurements predate Protocol 35.** The [six integrated writes](results.md) used `730dbaaa22` and Protocol 33. All passed remount and readback. The [earlier controlled comparison](../ior-admission/results.md) isolated the client change. Two senders per group with the second enabled at eight queued tickets cut queueing by 39–40% and raised median throughput by 4.6% on TCP over IB and 5.1% on RDMA. Adding the RDMA changes moved both medians by less than 1%.

| Integrated build | End-to-end MiB/s | Queue ms | RPC ms | Of which exchange ms | Total admission ms | Fragment phase ms | Whole PUT ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | 943.91 | 1.388 | 4.395 | 4.359 | 6.100 | 1.566 | 7.670 |
| RDMA | 1,033.03 | 1.270 | 3.936 | 3.899 | 5.486 | 1.371 | 6.847 |

RPC time accounts for about 72% of admission. Connection selection took just 2.3 and 7.4 microseconds respectively. The exchange includes sending, waiting for work at the peer, processing there and receiving the reply. These clocks cannot determine the cause inside that interval or rule out a server contribution. Dispatch, waking the caller and other overhead explain the rest of admission.

### How much work must overlap?

2 decimal GB/s requires 15,259 full chunks/s. With 64 workers occupied throughout each PUT, a worker would have only 4.19 ms per chunk. Admission alone already exceeds that. Freeing the worker can hide the wait, but the senders still have to admit the same number of tickets.

| Median per trial, same shared mount | TCP over IB | RDMA |
|---|---:|---:|
| Tickets per batch | 9.88 | 9.85 |
| Elapsed ms per batch RPC | 4.112 | 3.719 |
| Mean simultaneous batch RPCs during IOR, out of four | 3.23 | 3.22 |
| Modeled GB/s with four continuously busy, same batch size and time | 1.26 | 1.39 |
| Tickets per batch needed at four busy senders and unchanged time | 15.69 | 14.19 |
| Busy senders needed at unchanged batch size and time | 6.35 | 5.76 |
| Mean concurrent PUT bodies observed | 59.7 | 58.7 |
| Concurrent admissions needed at unchanged elapsed times | 93 | 84 |
| Concurrent PUT bodies needed at unchanged elapsed times | 117 | 104 |

The alternatives in the table hold different quantities fixed. The estimates describe steady-state rates under those assumptions. The end-to-end target demands additional headroom. They omit MPI startup, final drain and rare single-ticket calls (153 TCP and 265 RDMA out of 196,608 tickets each). Larger batches can take longer, and extra concurrency can increase queueing. Neither the 1.26/1.39 estimates nor the required job counts are fixed limits.

The previous 16-ticket threshold averaged about 14 tickets per batch, but only 2.28–2.29 simultaneous calls. At eight tickets the earlier client averaged 9.6–9.7 per batch and 3.15–3.17 simultaneous calls. The higher threshold alone left senders idle. The small rate difference between those two settings is within run-to-run variation.

## Findings by release

### 1.1 · Free workers during admission first

In `src/client/write.c:6491–6500`, each worker waits for admission before starting fragment I/O. The second sender in `src/client/put_ticket_owner.c:554–670` overlaps batches, but the worker still waits. [T1](../../a11-t1-ticket-brief.md) instead holds a completed, checksummed job off the worker until the result arrives. The two changes address different waits.

The [1.1 design, lines 58–123](../../../../docs/status/alpha-1.1-performance-design.md) reports alternating three-run comparisons of `4a738da18` and `7ba1c53f7` with one mount, 8 GiB per writer and 1 MiB dd blocks. TCP rose from 591 to 655 MiB/s for one writer and 585 to 630 for two. RDMA rose from 562 to 630 and 556 to 603. At four writers, fallback reached about 21% in a single repetition. The retained [prototype](../../grok-keep/t1-ticket-5160cf601.bundle) is a later revision. These measurements do not establish a gain for 16-rank IOR.

Keep the existing deadlines, memory accounting, per-stream flush reservations and 32-ticket maximum. Count waiting jobs before publication. Start with the prototype's ceiling of twice the pipeline depth (128), then fall back to synchronous admission. Handle single inline writes separately. Resume each job exactly once, send no fragment on refusal and release any failed ticket. Verify that waiting jobs actually free a worker and that neither a stream reservation nor the memory budget prevents useful work from being scheduled.

The [same design, lines 164–291](../../../../docs/status/alpha-1.1-performance-design.md) also helps prioritize the remaining work.

- **Member storage.** The branch already addresses the K331 session lock in `d730dd5f61`. [Member counters](members.csv) show 2.6–2.9 µs for setup and lock acquisition and 1.46–2.05 concurrent store calls per member averaged over the write phase. Track member queue and disk tails when raising concurrency. Doubling the pipeline in an earlier experiment increased member PUT time by 33% with no RDMA gain.
- **Small writes and reads.** Early upload improved 64 KiB writes but hurt copy and barely moved the 1 MiB control. The proposed D166 layout still stores three 64 KiB fragments per full chunk. Neither is a priority for this stream. The 1,024-entry read-view table is already present in `src/client/read.c:2885`. Further reuse needs peer recall, truncation and stale-read tests. For small-file creates, compare one parent directory with separate directories and time the wait before FUSE sees the request.

### 1.2 · Measure copies and make failures part of the test

- [K605](../../../../docs/status/k/K605.md) and [K606](../../../../docs/status/k/K606.md) propose measuring the background search for dirty chunks and extra data copies. The search in `src/client/write.c:13270` starts at shard zero. Count locks per chunk reclaimed, bytes copied per user byte and time blocked on the write budget ([K632](../../../../docs/status/k/K632.md)). Change the search or snapshot ownership only if the measurements justify it.
- Use the [1.2 checklist](../../../../docs/status/alpha-1.2-checklist.md) and individual cases as stress tests. Inject persistent refusal (K429), a ticket delayed behind 4,096 later requests (K529), a third member returning BUSY (K539) and duplicate uploads around fsync (K540). Check retry rates, stream progress, ticket cleanup and data after remount. None of the six integrated writes had an extra admission attempt or paused PUT. These failure scenarios have no demonstrated steady-state cost here.

### 1.3 · Trace the exchange without slowing it down

Use [K302–K308](../../../../docs/status/alpha-1.3-checklist.md) to sample a request ID, group, batch and attempt. Record when jobs become ready, when a sender takes them, when the client sends and receives, when the member receives and replies, and when the caller runs again. Use bounded per-thread buffers, count drops and report p50/p95/p99, unexplained time and CPU per GiB. Compare tracing on and off. Join by ID and use monotonic durations on each host. Subtracting timestamps from different hosts would conflate clock offsets with latency.

Defer packed containers and FUSE io_uring for this test. [D1](../../../../docs/status/2026-12/d1-fuse-iouring.md) found no usable FUSE io_uring path on the 12 hosts it inspected. The individual [K258](../../../../docs/status/k/K258.md) and [K259](../../../../docs/status/k/K259.md) records supersede the checklist. Both were closed under D262 after measuring little cost at default settings.

### 1.4 · Profile reply handling and calibrate the transport control

- [K596](../../../../docs/status/k/K596.md) identifies up to seven checks before a three-fragment PUT blocks. The current passes are at `src/client/write.c:5649,5696,5743`. The RDMA helper in `src/common/protocol.c:866` ignores the nominal 24 µs budget. Measure empty probes, EAGAIN, context switches and CPU per GiB before trying one pass and a bounded wait. Keep partial TCP replies, deadlines and acknowledgement handling intact. This affects the fragment phase, which is much shorter than admission.
- [K597](../../../../docs/status/k/K597.md) corrects the echo control. The benchmark still compares a five-byte header plus payload with 256 bytes, omitting the 32-byte envelope. The largest possible inline payload is 219 bytes. The benchmark also defaults to 64 receives. Match the actual negotiated mount depth, request and reply sizes, IP over IB route, concurrency and load. The [older depth-one Ethernet echo](../../../../docs/status/2026-12/a14-xport-physical-echo-floor.md) cannot be subtracted from these IOR times. The test-only correction on `claude/xprt-bench-boundary` through `ca5fe27d3b` is a separate candidate.
- Profile member allocations, copies and writer wakeups under [K599](../../../../docs/status/k/K599.md) before optimizing them. The TCP fan-out and RDMA copy fixes K595, K594 and K598 are already ancestors of this branch (`b3edb0e23a`, `9e20332bd1`, `3a4e0d8506`).

## Proposed comparison

1. Build every endpoint at Protocol 35. Compare the present client with only T1 changed. Keep the servers identical, chunks at 128 KiB and both groups on the same leader. Use the same hosts, switch the order of control and candidate between repetitions, and run three matched writes per case on TCP over IB and RDMA. Prefer an exclusive client and record any sharing.
2. Check whether larger batches coexist with higher sender occupancy. Record the waiting-job high-water mark, fallback fraction, worker availability, memory pressure, CPU/GiB, member queueing and fsync tail latency. If senders remain idle while ready jobs exist, trace the handoff. If all four remain busy and latency grows with batch size, measure where that time is spent before adding senders.
3. Require successful independent reads after remount, intact protection and no leaked tickets. Force admission failure, cancellation, a full waiting queue and shutdown during a delayed reply. Run the single-writer, copy and mixed-reader controls before recommending a change.

## Reproduction and branch status

Run `python3 release_capacity.py` from this directory. The [script](release_capacity.py) checks all 24 runs against their two group records. It computes each trial separately and then takes medians, except for the total count of single calls. For a trial with B tickets per batch and L seconds per batch, four busy senders admit 4 × B / L tickets per second. B is batch tickets divided by batches and L is sender seconds divided by batches. Sender seconds divided by IOR phase seconds gives mean active calls. The per-ticket RPC clock counts the shared wait for each participant, so using it for L would overweight large batches. Concurrent job estimates use target chunks per second times mean elapsed seconds.

On `astra/ior-write-path-20261231`, `1b9c28df52` matches the Protocol 35 framing, handler and codec at `astra/meta-105` revision `3777fb3c4e`. This scoped integration preserves the branch's storage and client work and RDMA ownership tests. It omits the Raft sender, its test cases and upstream review documents. The only edits in the live freshness fixture update the wire declaration. All endpoints must use the same protocol. The GC status fixture now replies with its declared version.

The Linux build of efsd, efs-fuse and efs-mgmt passed. On shared fcstor003 the codec, D173 wire, segment reply, TCP/RDMA declaration, GC status loopback and mlx5_2 transport tests passed, including normal, chained, return-pair and return-four segmented modes. The GC fixture used the reserved port range. Local sanitizer and focused regression checks passed, including the `make test` recipe and budget check. The full test suite, mounted Protocol 35 IOR and the proposed T1 comparison remain unrun.
