# Resuming client PUTs on three fcstor members

**D48 / H6 follow-up, 1 January 2027. PASS for client resumption and verified workloads. FAIL for the 2.00 GB/s easy-write goal.**

Free PUT workers can now pick up released replies queued behind another PUT. A second client fix suppresses overlapping speculative reads. In the r05 profiles the median of the per-mount mean waits after the admission reply fell **61% on RDMA and 65% on TCP over IB**, while concurrent read and write throughput improved **6.1% and 5.0%**. Neither transport reached 2 GB/s. Production easy write fell about 30% between the full suites. Repeating the untouched baseline exposed a severe change in storage performance. The evidence supports the latency fix and leaves the production throughput gain unresolved.

For every figure, fcstor007, fcstor008 and fcstor005 were exclusively reserved. Each store used slot 09. Both leaders stayed on fcstor007 at measured boundaries. The separate mount on **shared fcstor003 (K)** carried a tracker reservation for K380, a six-member TCP private reclaim journal loss and replay measurement. The tracker did not measure actual CPU usage. The workload check saw no matching foreign processes at the sampled boundaries.

## Production results

The baseline was `bd78922e2910d8ed92222a2a8098fef2683a5f7a`. The tested build was `6097c2fb7335864967429072276a3b07cdf39861` on `astra/ior-write-path-20261231`. It includes worker handoff in `fdbaa59606` and speculative read suppression in `6097c2fb73`. Only client read, write and their tests changed. Neither production suite had the probe enabled. The client used buffered FUSE, 16 local MPI ranks, 128 KiB chunks and 2+1 protection with direct member I/O. Each suite used a fresh cluster for RDMA first, then another for TCP over IB. Each case ran three times with stable leaders.

### End-to-end IOR rates in MiB/s

Wall time includes MPI launch through exit. Easy write covers 8 GiB per run with IOR sync on close. The target of 2.00 decimal GB/s equals 1,907.35 MiB/s.

| Transport and case | Baseline median | Final runs 1 / 2 / 3 | Final median | Change | Shared 003 |
|---|---:|---:|---:|---:|---|
| RDMA easy write | 1,370.5 | 977.5 / 965.7 / 949.0 | 965.7 | -29.5% | K |
| RDMA easy read | 6,453.2 | 6,460.6 / 6,719.1 / 6,452.4 | 6,460.6 | +0.1% | K |
| RDMA hard write | 51.6 | 48.6 / 48.1 / 48.7 | 48.6 | -5.9% | K |
| RDMA hard read | 876.8 | 781.1 / 999.0 / 863.5 | 863.5 | -1.5% | K |
| TCP over IB easy write | 1,336.6 | 943.5 / 937.9 / 907.0 | 937.9 | -29.8% | K |
| TCP over IB easy read | 5,768.4 | 5,768.9 / 5,570.1 / 5,769.4 | 5,768.9 | +0.0% | K |
| TCP over IB hard write | 54.4 | 39.4 / 40.1 / 40.1 | 40.1 | -26.4% | K |
| TCP over IB hard read | 607.2 | 663.4 / 423.2 / 523.9 | 523.9 | -13.7% | K |

Easy reads held steady. Hard writes slowed on both transports, and TCP hard reads regressed. Baseline RDMA hard writes alone ranged from 44.4 to 85.4 MiB/s. The hard cases were measured only in the full suites. They have no interleaved control for storage conditions.

### IOR timed phases in MiB/s

Each cell gives baseline → final median and percent change. These rates exclude launch and exit. The [complete comparison](comparison.csv) includes both clocks, all runs and the shared reservation. The [baseline](a01.csv) and [final](a02.csv) tables retain the cluster, term and CPU observations.

| IOR phase | RDMA | TCP over IB | Shared 003 |
|---|---:|---:|---|
| Easy write | 1,432.7 → 994.2 (-30.6%) | 1,387.3 → 962.8 (-30.6%) | K |
| Easy read | 7,991.9 → 7,910.3 (-1.0%) | 6,900.9 → 6,908.8 (+0.1%) | K |
| Hard write | 51.8 → 48.8 (-5.9%) | 54.7 → 40.2 (-26.5%) | K |
| Hard read | 948.6 → 933.4 (-1.6%) | 636.2 → 544.0 (-14.5%) | K |

## Why the early and late results differ

The opening and final suites started about an hour apart. To test whether baseline performance held up, p01 repeated the original and final production binaries in sequence. It then reversed the order for the diagnostic pair. The last round, p02, ran the original production binaries again. Binary manifest hashes matched the earlier runs. K denotes the same shared fcstor003 mount and K380 reservation. Every row has three verified easy writes and three verified mixed runs per transport. These checks omit the intervening hard cases.

| Run in order | Transport | Easy writes, MiB/s | Median wall | IOR phase | Mixed read | Mixed write | Mixed copy | Mixed verify | Shared 003 |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| p01 Control | RDMA | 800.5 / 774.0 / 749.3 | 774.0 | 793.4 | 323.5 | 565.2 | 80.6 | 1699.7 | K |
| p01 Control | TCP over IB | 719.5 / 675.0 / 645.7 | 675.0 | 688.8 | 291.7 | 509.7 | 72.7 | 1440.1 | K |
| p01 Final | RDMA | 628.5 / 583.6 / 598.5 | 598.5 | 609.6 | 293.3 | 512.5 | 73.0 | 1586.0 | K |
| p01 Final | TCP over IB | 528.8 / 532.2 / 509.2 | 528.8 | 536.3 | 262.4 | 458.4 | 65.3 | 1613.5 | K |
| p01 Final, profiled | RDMA | 515.5 / 507.5 / 489.3 | 507.5 | 515.1 | 257.6 | 450.0 | 64.1 | 1709.9 | K |
| p01 Final, profiled | TCP over IB | 498.3 / 480.7 / 473.9 | 480.7 | 488.5 | 246.6 | 430.8 | 61.4 | 1546.6 | K |
| p01 Control, profiled | RDMA | 495.2 / 482.1 / 465.7 | 482.1 | 490.0 | 241.4 | 421.8 | 60.1 | 1524.6 | K |
| p01 Control, profiled | TCP over IB | 486.3 / 464.4 / 466.9 | 466.9 | 472.9 | 230.5 | 402.6 | 57.4 | 1424.6 | K |
| p02 Control | RDMA | 463.0 / 465.7 / 454.0 | 463.0 | 469.5 | 223.5 | 390.5 | 55.7 | 1705.1 | K |
| p02 Control | TCP over IB | 435.9 / 415.9 / 377.6 | 415.9 | 421.2 | 182.0 | 317.9 | 45.3 | 1526.6 | K |

The identical control went from 1,370.5 to 774.0 to 463.0 MiB/s on RDMA and from 1,336.6 to 675.0 to 415.9 MiB/s on TCP over IB. The later production comparison showed lower mixed write throughput on the final binary, down 9.3% on RDMA and 10.1% on TCP. In the reversed diagnostic order the selected build led the mixed control by 6.7% and 7.0%. These runs do not isolate a production mixed-workload gain.

[Repeat trials](paired.csv) and [closing control](closing.csv) give the individual measurements. [Late profiles](paired-profile.csv) show the same latency improvement under slower storage. On RDMA the median of the three mount means fell from 9.39 to 4.24 ms and p99 from 58.4 to 30.0 ms. On TCP over IB the mean fell from 9.75 to 4.45 ms and p99 from 59.1 to 31.3 ms. In this reverse-order pair the selected client led on easy write by 5.3% and 3.0%. The time trend favors whichever build ran first. The two orders support lower resumption latency, while the size of the throughput gain remains uncertain.

### What changed on slot 09

For each write, [devices.py](devices.py) takes the first and last 100 ms samples inside the measured interval and computes counter differences. [Device measurements](devices.csv) include all three members for the two full suites, r05 and both repeat rounds. The times below use Linux whole-device write milliseconds divided by completed writes. Busy percentage uses device I/O time. Queue depth is weighted I/O time divided by elapsed time. These statistics include other users of the same device. K denotes shared fcstor003 with the K380 reservation.

| Run | Transport | Logical MiB/s | Mean write ms on 007 / 008 / 005 | 008 device MiB/s | 008 busy | 008 depth | Shared 003 |
|---|---|---:|---|---:|---:|---:|---|
| a01 Opening control | RDMA | 1370.5 | 0.104 / 0.128 / 0.084 | 875.1 | 53.4% | 2.3 | K |
| a01 Opening control | TCP over IB | 1336.6 | 0.109 / 0.124 / 0.094 | 841.4 | 52.2% | 2.2 | K |
| r05 Profiled final | RDMA | 1469.2 | 0.105 / 0.141 / 0.082 | 926.2 | 53.4% | 2.6 | K |
| r05 Profiled final | TCP over IB | 1443.3 | 0.105 / 0.140 / 0.084 | 901.4 | 53.8% | 2.5 | K |
| a02 Full final | RDMA | 965.7 | 0.131 / 1.023 / 0.104 | 606.5 | 96.8% | 9.9 | K |
| a02 Full final | TCP over IB | 937.9 | 0.130 / 1.105 / 0.100 | 585.9 | 97.3% | 10.6 | K |
| p01 Repeat control | RDMA | 774.0 | 0.121 / 1.330 / 0.418 | 487.4 | 95.9% | 10.4 | K |
| p01 Repeat control | TCP over IB | 675.0 | 0.310 / 1.470 / 0.625 | 424.1 | 94.6% | 10.8 | K |
| p01 Repeat final | RDMA | 598.5 | 0.346 / 1.636 / 1.012 | 383.0 | 96.8% | 11.7 | K |
| p01 Repeat final | TCP over IB | 528.8 | 0.313 / 1.788 / 1.459 | 333.1 | 93.9% | 10.4 | K |
| p02 Closing control | RDMA | 463.0 | 0.930 / 1.748 / 1.720 | 289.9 | 91.2% | 9.7 | K |
| p02 Closing control | TCP over IB | 415.9 | 0.874 / 2.248 / 1.358 | 261.6 | 93.7% | 10.5 | K |

At the start of the slowdown, fcstor008 was the outlier. In the closing TCP control, even the unchanged baseline saw a mean device write of 2.25 ms there. Its slot 09 device, nvme8n1, took about eight times longer per write and spent almost all of the timed window busy. During p01, fcstor005 also reached millisecond write times and over 90% busy time. Across the selected diagnostic runs, mean fragment elapsed time increased from 3.05 to 12.45 ms on RDMA and from 3.23 to 13.40 ms on TCP over IB. This is consistent with storage limiting throughput under sustained load. A high queue at the device can include work from other processes. Neither the counter series nor the tracker identifies a firmware, cache or hardware cause.

The entire device on fcstor008 recorded only 13.8 MiB of writes during the 393-second gap between r05 and a02. The counters include time spent waiting for I/O. They cannot isolate the device’s internal service time. The user-specified slot stayed fixed. No storage, metadata, Raft or transport setting was tuned to obtain a higher rate.

## Where a worker waited before the storage slowdown

Profiling starts at the shared admission RPC answer. A ticket can sit on the original worker's queue while that worker performs another PUT. The baseline spent over 99% of its post-answer time waiting for pickup. The median of the per-mount mean lock waits was below 0.3 microseconds. With at least two answers already ahead, the baseline mean ready wait was 8.33 ms on RDMA and 10.01 ms on TCP over IB. A free worker with an empty queue took 0.015 and 0.022 ms respectively.

The timings below compare the fresh control with the selected code in r05, three writes per cell. Each entry is a median of mount means or of mount percentiles. Async includes parked tickets only. The complete breakdown is in [profile.csv](profile.csv). K denotes shared fcstor003 with the K380 reservation throughout.

| Transport | Client | Async mean ms | Ready mean ms | p95 ms | p99 ms | Taken by a peer | Shared 003 |
|---|---|---:|---:|---:|---:|---:|---|
| RDMA | Control | 2.387 | 2.367 | 9.685 | 16.488 | 0% | K |
| RDMA | Selected | 0.929 | 0.898 | 3.835 | 7.143 | 48.45% | K |
| TCP over IB | Control | 2.820 | 2.802 | 11.068 | 18.758 | 0% | K |
| TCP over IB | Selected | 0.980 | 0.952 | 3.755 | 7.659 | 51.1% | K |

A callback appends to its original queue. The worker releases a parked record under that queue's mutex only after it has left the submitter's wait and allocation scopes and charged the outstanding reply. A free peer may then take a released FIFO head behind an active PUT. The owner remains responsible for unclaimed work. When one pickup exposes the next answer in a burst, the worker offers that answer immediately. Helpers use trylocks. The 64 workers and 128 admission reservations stay fixed. Local ready replies have priority, followed by fresh local work when there is admission capacity. The client retains its existing fencing, deadline and cancellation paths.

### What limited the early throughput gain

These are overlapping elapsed times in milliseconds. Queue, RPC and return cover all ticket participants. The RPC cost is charged to each participant. Fragment and total body time use the PUT body population. A larger batch, more waiting for the shared RPC and more time writing fragments consumed part of the saving. These numbers cannot establish a cause inside either the database or Raft.

| Transport | Client | Tickets per batch | Queue | RPC | Return | Fragment | Total body | Shared 003 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| RDMA | Control | 13.8 | 1.32 | 4.11 | 2.31 | 2.54 | 10.23 | K |
| RDMA | Selected | 15.5 | 1.54 | 4.62 | 0.88 | 3.05 | 10.10 | K |
| TCP over IB | Control | 12.3 | 1.17 | 3.85 | 2.76 | 2.92 | 10.67 | K |
| TCP over IB | Selected | 14.2 | 1.40 | 4.22 | 0.94 | 3.23 | 9.85 | K |

At 128 KiB per body, 2 GB/s needs about 15,259 bodies/s. Holding the observed 124 RDMA or 119 TCP bodies in flight constant would require about 8.1 or 7.8 ms per body, even before launch and drain. This estimate assumes unchanged concurrency. The later measurements show both shared admission RPC and fragment time increasing as the devices slowed.

## Mixed workload

The r05 comparison has three independent runs on each transport per variant. Six writers, three readers, a copier and a synchronized overwrite/read pair share a timed interval. Read and write rates share that interval and fixed byte counts, so their percentage changes are linked. The copy has its own timer. Every run includes 128 fsync calls and a separate remount to verify all 12 files. The hot file has 16 sync samples per run, making its nearest-rank p95 sensitive to a single pause. K denotes shared fcstor003 with K380.

| Transport | Client | Read MiB/s | Write MiB/s | Copy MiB/s | Verify MiB/s | Writer p95 ms | Copy p95 ms | Hot p95 ms | Shared 003 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| RDMA | Control | 417.2 | 728.9 | 103.9 | 1691.8 | 105.1 | 104.2 | 40.0 | K |
| RDMA | Selected | 442.6 | 773.2 | 110.2 | 1738.7 | 95.2 | 103.4 | 38.2 | K |
| TCP over IB | Control | 388.0 | 677.9 | 96.6 | 1685.5 | 102.1 | 99.5 | 41.1 | K |
| TCP over IB | Selected | 407.4 | 711.7 | 101.4 | 1534.9 | 100.4 | 105.0 | 37.6 | K |

The joint workload completed faster on both transports, with throughput up 6.1% and 5.0%. Mixed async p99 fell from 4.09 to 1.58 ms and from 4.83 to 2.12 ms. TCP verification throughput fell 8.9% and copy p95 rose 5.6%. The uninstrumented suites below supply a separate single sample of each operation.

Overlapping read-ahead windows could request the same data before a worker marked it pending. A 32 KiB advisory table now filters speculative jobs before allocating a buffer. Its owner clears the entry on refusal, error, expiry or completion. A hash collision with another key permits untracked prefetch. An inode alias can suppress speculation. Demand reads ignore this hint. In three timed mixed runs it skipped 27,250 of 40,721 candidates on RDMA and 30,687 of 44,297 on TCP over IB. These are avoided speculative attempts. They do not count network reads saved.

## How the selection was made

All diagnostic comparisons use the shared K380 mount on fcstor003. [Overview](overview.csv) shows every valid pair, [trials](trials.csv) retains all three writes per transport, [mixed](mixed.csv) has each concurrent run, and [prefetch](prefetch.csv) reports the corrected counters.

* In r01, transferring a reply only if a peer was already idle redirected just 6.9% of RDMA and 5.5% of TCP tickets. Letting a worker check for answers after it finished its current job brought mean resumption below 1.1 ms, but aggressive helping cut average concurrency and TCP writes slowed.
* In r03, prioritizing local admissions restored concurrency. A 96-slot limit shortened waits at the cost of throughput. A 160-slot limit lengthened waits. We discarded the pre variant's six writes and six mixed trials after detecting a shadowed variable in a diagnostic counter. The corrected clean build repeated that client patch in r05.
* In r05, cue also exposed a new head after each pickup. With prefetch suppression, cueread balanced resumption, mixed performance and easy writes. Relay treated workers with outstanding admissions as idle. Its combination with prefetch suppression raised hot-file p95 on both transports relative to cueread. Roomy raised the limit on relay to 160. It reached 1553 and 1482 MiB/s on easy writes, but its mean resumption rose to 1.42 and 1.60 ms and TCP mixed writes fell to 633 MiB/s. These experiments stayed outside the product.
* Two attempts stopped before timing. The r02 threshold of 16 failed the eight-request overlap check in `python3 -B tests/test_k171_ticket_wait.py`. The r04 alternating policy could leave fresh work waiting behind an outstanding answer in `python3 -B tests/test_put_pool_budget.py`. The rejected series are supplied for local test reproduction only. No rejected build contributes a performance figure.

Before inserting the probe, all five changed files in the selected candidate matched the production commit byte for byte. The initial diagnostic series passed verification for 90 accepted writes and 78 mixed runs. The two repeat rounds added 30 verified easy writes and 30 verified mixed runs. Including the 12 easy writes and four mixed runs from the full suites gives 132 accepted easy writes and 112 mixed runs. The 25-round budget covered two full suites, 16 diagnostic pairs including the discarded pre pair, two launch attempts blocked by tests, and five repeat pairs. The comparison uses matched conditions in fixed order on shared hardware. Three repetitions are too few to establish statistical significance.

## Direct and mixed checks on the production builds

Each row gives a single baseline → final measurement in MiB/s on each transport. The direct tests transfer 128 MiB per command. These short checks are especially sensitive to timing variation. Use the repeated diagnostic samples above for the mixed workload comparison.

| Operation | RDMA | TCP over IB | Shared 003 |
|---|---:|---:|---|
| efs-bench write, 1 worker | 360.1 → 307.4 (-14.6%) | 535.8 → 467.3 (-12.8%) | K |
| efs-bench read, 1 worker | 537.4 → 578.8 (+7.7%) | 1,125.2 → 1,147.9 (+2.0%) | K |
| efs-bench write, 8 workers | 339.8 → 321.6 (-5.3%) | 635.8 → 521.3 (-18.0%) | K |
| efs-bench read, 8 workers | 711.7 → 737.0 (+3.6%) | 1,947.5 → 1,974.0 (+1.4%) | K |
| Mixed read | 410.6 → 374.4 (-8.8%) | 383.8 → 343.1 (-10.6%) | K |
| Mixed write | 717.4 → 654.1 (-8.8%) | 670.5 → 599.5 (-10.6%) | K |
| Mixed copy | 102.3 → 93.2 (-8.8%) | 95.6 → 85.4 (-10.6%) | K |
| Mixed verify | 1,965.7 → 1,669.7 (-15.1%) | 1,348.8 → 1,444.3 (+7.1%) | K |

All four direct write samples were slower. All four direct read samples were faster. The single mixed workload in the later full suite also slowed on both transports. These checks do not show a general speedup across operations.

## Checks and replay

Both production suites passed all 24 timed phases, 12 full signature scans outside timing (69,590,679,552 bytes per suite), eight direct commands, two mixed verification runs, 22 clean unmounts and six orderly member exits each. All members reported full protection at the end of each measured leg. RDMA used mlx5_2 with zero post-setup TCP payload or violations. TCP easy write sent at least 8 GiB over ibs1f0 per repetition.

Some member telemetry buffers overflowed. [Evidence](evidence.csv) identifies the affected hosts and legs including the discarded pre runs in the lifecycle counts. No telemetry sink errors were reported. The latency analysis uses separate client events. Every retained client profile passed the count, sum, timestamp and pool-drain checks. Server telemetry should be treated as incomplete.

The Linux production build passed the seven test programs named in [builds.csv](builds.csv). Local tests covered late and inline callbacks, burst pickup, pressure and wait scope lifetime, cancellation, overlapping speculative reads, retry, expiry, startup, read/write races and allocation failure. The PUT pool, ticket-wait and prefetch fixtures passed under ThreadSanitizer and under AddressSanitizer with UndefinedBehaviorSanitizer. Four probe tests and 15 code graph tests passed. The Linux-only lock watch in the local K224 race fixture did not run on macOS. The full repository test gate, MDTest and release qualification were outside this focused run.

[Replay instructions](methods.md) include the topology, workloads, limits and checks. [Build identities](builds.csv) pin revisions and program digests. Raw events remain in `~/orcd/scratch/efs/<root>/fcstor003/events.jsonl` with per-host logs under the same root. The event and member-check digests are in [evidence.csv](evidence.csv). Member checks are extracts of retained logs. Store roots were left in place after orderly shutdown. All four reservations were returned after the closing control.

I checked `astra/meta-105` through `4d08fd3ac9`. Its new changes since the last check-in were confined to the KV engine and its tests. They were excluded from this client-only series. The server, database and Raft source trees match the opening baseline.
