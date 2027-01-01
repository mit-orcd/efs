# IOR write performance on three fcstor members

**PASS for the full suites and verified storage experiments. The 2 GB/s target remains open.** The largest gain came from moving the three backing stores to different local NVMe volumes. On the same uninstrumented build, median RDMA rose **2.87×** and TCP over IB **2.74×**. The slow volumes increased both direct write time and the time other fragments spent waiting for a writer. Foreground synchronization took less than a microsecond per fragment.

For every figure, fcstor007, fcstor008 and fcstor005 were exclusive. Both leaders stayed on fcstor007. The mount on **shared fcstor003** had a K380 six-member TCP journal-loss and replay reservation (K). During the full suite and early profiling it also shared with consolidation round 2 builds, checks and private clusters up to eight jobs (C). Tables mark the most recent reservation sample. K380 alone was listed from the 03:06:32 UTC sample onward. Actual activity varied.

## Final placement check without timers

Same EFS binaries as the [complete suite](full.md), source `31dfb330cdfd6f22dc69998ff6130502fe5cba42`. For each placement the driver ran native RDMA first and then TCP over IB. Three verified 8 GiB easy writes per transport with 16 local ranks, 128 KiB chunks and eight member writers. Speeds include MPI launch and exit. Slots are in member order 007 / 008 / 005.

| Slots | Transport | Three trials in MiB/s | Median MiB/s | GB/s | Shared 003 |
|---|---|---|---:|---:|---|
| 04 / 05 / 06 | RDMA | 469.64 / 493.73 / 493.76 | 493.73 | 0.518 | K |
| 04 / 05 / 06 | TCP over IB | 487.78 / 477.82 / 483.43 | 483.43 | 0.507 | K |
| 09 / 09 / 09 | RDMA | 1,418.33 / 1,456.20 / 1,406.10 | 1,418.33 | **1.487** | K |
| 09 / 09 / 09 | TCP over IB | 1,326.32 / 1,337.07 / 1,305.10 | 1,326.32 | **1.391** | K |

The same physical hosts, leader placement, protection, FUSE settings and synchronization policy were used throughout. Each leg used fresh stores. Slot 09 means one separate device on each host. [production.csv](production.csv) includes the internal IOR clock and readback. A decimal 2 GB/s requires 1,907.35 MiB/s.

## Where fcstor008 spent time

Means per 64 KiB fragment, with 196,608 observations per three-write leg except for one extra body in q02's RDMA test on 04 / 09 / 06. Times come from efs_store_put entry through return. Queue includes the wait for a writer and the wakeup. Write includes the data syscall only. Open, close, preparation, scheduler return and other work account for the remainder. Foreground sync includes durability enrollment. Background syncfs and fdatasync are per barrier, overlap foreground work and must not be added to per-fragment latency.

| Placement and transport | Store ms | Queue ms | Write ms | Foreground sync µs | syncfs ms | fdatasync ms | Shared 003 |
|---|---:|---:|---:|---:|---:|---:|---|
| Original, RDMA at start | 5.137 | 4.130 | 0.965 | 0.30 | 2.388 | 1.079 | KC |
| Original, TCP over IB at start | 3.487 | 2.524 | 0.912 | 0.33 | 2.310 | 0.994 | KC |
| Move 008, RDMA | 0.216 | 0.061 | 0.111 | 0.30 | 0.575 | 0.386 | K |
| Move 008, TCP over IB | 0.212 | 0.053 | 0.107 | 0.36 | 0.575 | 0.408 | K |
| Restore original, RDMA | 9.343 | 7.494 | 1.805 | 0.31 | 5.363 | 1.963 | K |
| Restore original, TCP over IB | 8.986 | 7.130 | 1.805 | 0.33 | 5.583 | 2.009 | K |
| All on 09, RDMA q03 opening | 0.318 | 0.144 | 0.127 | 0.30 | 0.607 | 0.337 | K |
| All on 09, TCP over IB q03 opening | 0.303 | 0.122 | 0.124 | 0.35 | 0.616 | 0.381 | K |

On fcstor008 the original volume was /data1/05 on nvme6n1. Across the restored RDMA control, a direct write averaged 1.805 ms elapsed and 0.025 ms of thread CPU. Whole-device writes averaged 2.056 ms with 96.1% busy time. On /data1/09 on nvme8n1 in the single-member move the corresponding measurements were 0.111 ms elapsed, 0.026 ms CPU, 0.112 ms device write time and 43.0% busy. The block counters include all IO on that device. They cannot distinguish firmware, media condition, filesystem state, or other competing requests.

**The bottleneck moved.** With only 008 moved, RDMA store calls averaged 5.95 ms at 005, 3.38 ms at 007 and 0.22 ms at 008. Moving 005 as well cut its mean to 0.24 ms but left 007 at 3.79 ms. With all three moved the first q03 RDMA means were 0.22, 0.29 and 0.32 ms respectively. All these trials shared fcstor003 with K. The different devices and changing load make this a placement experiment. It does not establish a permanent fault, long-term performance on 09, or a general conclusion about Raft or the metadata engine.

**Why more writers did not help.** The opening RDMA trial spent 80% of its store time in the writer queue. At 32 writers on 008, queueing fell to 2.44 ms but the write itself reached 4.82 ms. Inline execution removed the queue and took 7.90 ms in the write. These were KC trials. At the original eight writers, medians slid from 912 to 538 MiB/s on RDMA and from 868 to 525 MiB/s on TCP over IB between the opening KC and closing K controls. That drift precludes attributing all the loss to a writer setting. Across the profiled IOR calls, no foreground PUT waited on the durability exposure limit.

## Client and storage experiments on 09

All numbers below use the same shared fcstor003 with K. Each entry is a median of three writes with readback. These were disposable builds. The 128-slot production default stays in place.

| Test | RDMA MiB/s | TCP over IB MiB/s | RDMA body ms | TCP body ms | Shared 003 |
|---|---:|---:|---:|---:|---|
| q03 opening control | 1,469.22 | 1,394.01 | 10.00 | 10.50 | K |
| Release slot when worker resumes | 1,496.22 | 1,370.49 | 12.73 | 13.93 | K |
| Prefer shorter busy writer queues | 1,443.19 | 1,370.64 | 10.02 | 10.71 | K |
| Align TCP PUTs for direct writes | 1,443.40 | 1,337.03 | 10.08 | 10.94 | K |
| Combine the three changes | 1,496.16 | 1,418.26 | 12.56 | 13.34 | K |
| q03 closing control | 1,430.68 | 1,393.95 | 10.19 | 10.51 | K |
| q04 opening control | 1,430.74 | 1,315.68 | 10.20 | 11.11 | K |
| 192 reservations | **1,524.07** | 1,382.21 | 13.85 | 15.54 | K |
| 256 reservations | 1,523.97 | **1,443.37** | 17.44 | 18.70 | K |
| q04 closing control | 1,456.00 | 1,348.09 | 10.18 | 10.82 | K |

The best experimental RDMA and TCP medians came from different builds. They reached 1.598 and 1.513 GB/s. TCP alignment removed the measured bounce copies but did not lift throughput. The combined change produced a small gain with longer PUTs. With 256 parking reservations, the delay from reply to worker resumption grew from 2.28 to 7.65 ms on RDMA and 2.76 to 9.02 ms on TCP against the opening q04 control. Each of the eight [mixed checks](mixed.csv) verified all 12 files. Neither larger queue beat the closing control for mixed write throughput on either transport. One mixed run per leg is a correctness and regression check, not a precise performance ranking. I would investigate the wait to resume on a busy client worker before increasing the bound.

## Evidence and scope

- [Complete IOR comparison](full.md) contains easy and hard writes and reads with matched TCP over Ethernet and native RDMA. [Both clocks](comparison.csv) include the committed historical triplets.
- [Storage trials](storage-runs.csv) covers 20 paired profile rounds. [Member costs](costs.csv) includes queue, open, write, CPU, barrier, slow tail, bounce and device observations. Per-leg means weight by operation count. The reported store p99 summary is the median of the three session p99 values.
- [Reproduction and placement](paths.md), [binary identities](builds.csv) and [capture hashes](artifacts.csv) accompany the profile and experimental patches. The probes were applied only to unpacked sources. Every one of the seven profiled variants reproduced all 17 recorded source hashes. There are no product changes in this series. The upstream report from `astra/meta-105` through `f78b666bb8` was imported separately. Its KV probe and four KV changes were excluded.
- Counting each paired full-suite repetition, the series used 25 paired rounds. The three full-suite pairs gave 24 timed IOR phases. The 20 profiled and two final production pairs gave 132 targeted 8 GiB writes, all verified after remount. The mixed workloads were run after IOR inside q04. Across the series, 50 clusters completed, 298 mounts detached, 150 members shut down orderly and all four tracker holds were released. All 25,191 RDMA mount counter lines had zero post-setup TCP and zero violations.
- All 23,592,963 profiled IOR fragment records matched the server and client counters, without missing records or store errors. One verified q02 RDMA repetition submitted 65,537 bodies instead of 65,536 on each member. The reason for that extra body is unresolved. It counts toward service costs, with no extra logical bytes credited. The independent client clocks and dedicated collector do not depend on the general telemetry log, which reported some overflow.
