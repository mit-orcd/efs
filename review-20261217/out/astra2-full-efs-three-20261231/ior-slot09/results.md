# Slot 09 on three fcstor members

**Shared-file I/O improved. Easy I/O is still limited.** In the default configuration, the updated client increased hard writes by 44–109% and hard reads by 129–309% across the two transports and both baselines. For each hard operation and transport, even the slowest run on the new defaults beat the fastest run in either baseline. The original build also sped up on easy writes by the end, so the initial gain on that test is inconclusive. The fastest default easy-write median was 0.423 GB/s. The 2.00 GB/s target remains open.

**D48 / H6 follow-up, 1 January 2027.** PASS for functional checks and hard-workload throughput. Neither easy operation showed a consistent substantial gain. FAIL for the 2 GB/s write objective. All results are for 128 KiB chunks. No metadata engine, Raft, server or storage-format changes were made in this series.

## Matched IOR medians in MiB/s

K beside a figure means three exclusive members on fcstor007, fcstor008 and fcstor005, in that order, and a separate shared mount on fcstor003. Its other tracker entry was K380, six-member TCP private reclaim journal loss and replay measurement, listed as about eight minutes. The reservation does not prove continuous activity. Both leaders were on fcstor007 throughout each measured leg. RDMA ran before TCP over InfiniBand. All three stores used slot 09.

Opening and closing use the same 6097c2fb73 binaries. Default and 512 MiB use the same 15c3066e45 binaries. Default leaves memory unchanged, with 128 MiB soft and 256 MiB hard limits. The 512 MiB column doubles those two limits only for the mount. Rates are medians of three independent IOR invocations in each cell, including MPI launch. The last two columns compare the new default to each old-build baseline. Positive means faster.

| Transport / operation | Opening baseline | Default | 512 MiB | Closing baseline | Default vs opening | Default vs closing | Mount |
|---|---:|---:|---:|---:|---:|---:|---|
| RDMA easy write | 355.4 | 403.6 | 384.6 | 403.6 | +13.6% | 0.0% | K |
| RDMA easy read | 6,459.0 | 6,451.8 | 6,454.8 | 6,719.4 | -0.1% | -4.0% | K |
| RDMA hard write | 51.8 | 74.4 | 86.6 | 39.9 | +43.7% | +86.6% | K |
| RDMA hard read | 1,074.1 | 2,455.5 | 2,685.0 | 1,035.1 | +128.6% | +137.2% | K |
| TCP over IB easy write | 348.6 | 395.8 | 391.0 | 411.7 | +13.5% | -3.9% | K |
| TCP over IB easy read | 5,767.8 | 5,765.6 | 5,975.6 | 5,768.4 | 0.0% | 0.0% | K |
| TCP over IB hard write | 36.0 | 75.0 | 82.9 | 35.8 | +108.2% | +109.3% | K |
| TCP over IB hard read | 576.6 | 2,337.2 | 2,564.0 | 570.9 | +305.3% | +309.4% | K |

The comparison uses 16 ranks on one mount. Easy writes and reads use 16 files, 512 MiB each and 2 MiB transfers. Hard operations share a file, with 4,000 segments of 47,008 bytes per rank. Every write uses IOR -e. The read gets a fresh mount, followed by a complete byte scan against the expected pattern. A separate [comparison CSV](comparison.csv) includes IOR's own phase clock. The four suites ran sequentially and the samples are small. These are measured changes, with no statistical significance claim.

The closing RDMA easy-write median matched the new default within 0.01 MiB/s. TCP easy writes were 3.9% slower than the closing control, and RDMA easy reads were 4.0% slower. Variability in this series is large enough to obscure a small effect. The data do not support claiming an easy-workload speedup.

## What changed

* **Partial writes.** Commit bb1161aad8 prepares a bounded group of dirty snapshots on the existing PUT workers. The old pressure path could wait on many merge reads in sequence before sending its first PUT. The new path checks for scratch space and preserves the caller's deadline, admission class, conditional publication, failure handling and REPORT boundary. It falls back to serial preparation for tight budgets and other chunk sizes.
* **Reads.** Commit 15c3066e45 lets the client answer a short read from a complete, current image and fetch a published span's two verified fragments together on a miss. A healthy parity reply gets a chance before retrying a stalled peer. Unaligned two-chunk reads retain local writer tracking and snapshot checks. A miss on either slice takes the ordinary path. Consecutive demand batches reserve separate GET queue positions, with a separate cursor for mapping work.
* **Measured effect.** On hard reads, median mount CPU seconds fell from 18.5 to 10.0 for RDMA and 26.6 to 12.8 for TCP. TCP hard reads still received about 8.6 GiB for a 2.80 GiB file. The default client overlaps work and spends less CPU on reads. It still has to fetch and merge immutable partial updates.
* **Memory tradeoff.** With 256 MiB soft and 512 MiB hard limits, median hard writes increased another 16.5% on RDMA and 10.6% on TCP. The largest observed mount high-water mark grew from 606.5 to 878.5 MiB. TCP hard-write receive traffic fell from 11.6 to 8.0 GiB. The RDMA mixed write rate fell 11.5%. Keep the defaults for general use. The larger limits are an option for sustained partial writes.

## Why the slot slowed down

The slowdown was reproducible below EFS. It appeared on different devices at different times in the [previous series](../ior-resume/results.md), including within individual runs of an unchanged binary. On the way from r05 to p02, median block write time on fcstor008 rose from 0.138 to 1.963 ms, and on fcstor005 from 0.086 to 1.648 ms. Device bytes per 8 GiB write stayed close to 5 GiB per member and flush latencies stayed near 0.26–0.27 ms on these two drives. These are whole-device observations, including queue time. The earlier comparison includes different builds and does not by itself identify a cause.

During the next 41 minutes 45 seconds, fcstor008 recorded only 14 ms busy and 6.2 MiB written. On fcstor005 the counters recorded 36 ms and 11.6 MiB. The slowdown remained after the gap. With the cluster stopped, nine local XFS O_DIRECT cases per device wrote 544 MiB each and verified every byte after close. Preallocation, larger writes and additional streams did not restore the earlier rate. These local rates exclude EFS, MPI, networking and file sync. The shared client played no part in these tests.

| Exclusive member | Single sequential MiB/s | Eight streams, first / last MiB/s | Fragment files, 4 / 16 streams MiB/s | Fragment p99, 4 / 16 streams ms | PCIe at inspection |
|---|---:|---:|---:|---:|---|
| fcstor008 | 218 | 211.9 / 240.5 | 246 / 248 | 2.69 / 10.17 | 16 GT/s ×2 |
| fcstor005 | 300 | 289.3 / 302.6 | 299 / 304 | 2.18 / 8.13 | 16 GT/s ×4 |
| fcstor007 | 325 | 335.9 / 320.6 | 345 / 329 | 2.01 / 8.13 | 16 GT/s ×4 |

All were KCD6XLUL7T68, firmware GPK3, with 15–16% XFS usage at preflight. The negotiated link on fcstor008 was ×2 with a reported maximum of ×4. No earlier link history was available. The visible PCIe error counters were zero and the visible cgroup I/O settings showed no rate cap. The tests did not have temperature or SMART data. No discard was observed in the controls. Firmware behavior, internal garbage collection, thermal throttling and the link width remain unproven explanations. Check controller telemetry and the negotiated link during the next maintenance window. There was no device reset, trim or change to host policy.

A full 128 KiB write produces three 64 KiB fragments on three members. At 2 GB/s logical, each member would need about 954 MiB/s even before record padding, files and other writes. The observed device rates are far below that. Reducing the writer count lowered individual I/O latency without raising application throughput. At two, four and eight writers per member the three-run medians were 339, 361 and 376 MiB/s for RDMA and 360, 352 and 380 MiB/s for TCP, all K. The default stays eight.

| Run and link | Easy write MiB/s | Physical MiB 007 / 008 / 005 | Busy % 007 / 008 / 005 | Write ms 007 / 008 / 005 | Mount |
|---|---:|---:|---:|---:|---|
| Opening RDMA | 355.4 | 5318 / 5194 / 5240 | 87 / 89 / 80 | 2.18 / 2.71 / 1.87 | K |
| Opening TCP over IB | 348.6 | 5305 / 5210 / 5218 | 84 / 87 / 82 | 2.11 / 2.31 / 2.27 | K |
| Default RDMA | 403.6 | 5300 / 5210 / 5184 | 82 / 88 / 88 | 1.55 / 2.01 / 2.29 | K |
| Default TCP over IB | 395.8 | 5282 / 5127 / 5194 | 89 / 92 / 77 | 1.98 / 2.25 / 1.61 | K |
| 512 MiB RDMA | 384.6 | 5344 / 5238 / 5313 | 86 / 93 / 77 | 1.80 / 2.57 / 1.50 | K |
| 512 MiB TCP over IB | 391.0 | 5375 / 5343 / 5260 | 92 / 81 / 86 | 2.21 / 1.80 / 2.16 | K |
| Closing RDMA | 403.6 | 5271 / 5204 / 5195 | 92 / 82 / 80 | 2.08 / 1.63 / 1.84 | K |
| Closing TCP over IB | 411.7 | 5255 / 5225 / 5180 | 90 / 83 / 86 | 2.09 / 1.91 / 1.96 | K |

Device columns are medians across the three easy-write windows per leg. The sampler records Linux block counters about every 100 ms. Edge samples exclude portions of the first and last intervals. See [local controls](direct.csv), [earlier medians](medians.csv), [idle gap](recovery.csv), [writer runs](trials.csv), [device deltas](devices.csv) and [per-phase measurements](windows.csv).

## All individual IOR rates in run order

MiB/s including MPI launch. Each triple is repetitions 1 / 2 / 3.

| Build and link | Easy write | Easy read | Hard write | Hard read | Mount |
|---|---|---|---|---|---|
| Opening RDMA | 348.62 / 355.39 / 355.39 | 6,458.97 / 6,452.56 / 6,710.94 | 53.34 / 34.71 / 51.75 | 1,263.22 / 838.16 / 1,074.12 | K |
| Opening TCP over IB | 371.50 / 348.57 / 340.56 | 5,971.54 / 5,767.80 / 5,571.40 | 37.60 / 33.16 / 36.01 | 576.63 / 559.74 / 620.31 | K |
| Default RDMA | 362.51 / 416.97 / 403.59 | 6,670.58 / 6,450.54 / 6,451.79 | 74.38 / 74.01 / 81.13 | 2,455.47 / 2,451.25 / 2,564.71 | K |
| Default TCP over IB | 423.43 / 395.77 / 387.32 | 5,772.33 / 5,765.28 / 5,765.57 | 75.37 / 67.15 / 74.97 | 2,337.20 / 2,259.70 / 2,352.51 | K |
| 512 MiB RDMA | 374.97 / 384.63 / 401.59 | 6,454.83 / 6,453.98 / 6,711.56 | 90.05 / 77.30 / 86.65 | 2,685.70 / 2,452.05 / 2,685.03 | K |
| 512 MiB TCP over IB | 387.42 / 392.97 / 391.04 | 5,765.43 / 5,976.57 / 5,975.58 | 85.10 / 75.46 / 82.89 | 2,564.28 / 2,453.91 / 2,564.03 | K |
| Closing RDMA | 384.63 / 411.73 / 403.60 | 6,460.73 / 6,720.03 / 6,719.43 | 43.44 / 39.87 / 38.87 | 1,094.53 / 1,035.11 / 802.92 | K |
| Closing TCP over IB | 435.87 / 401.53 / 411.68 | 5,767.88 / 5,977.76 / 5,768.39 | 32.80 / 35.81 / 36.10 | 570.88 / 480.03 / 588.49 | K |

## Mixed and direct controls

Each row below has one observation per suite, in MiB/s. The mixed case has six writers, three readers, one copy and a synchronized overwrite/read pair. Verification uses a remount. Timed reads can use the client cache. Direct efs-bench runs outside FUSE, so the mount memory limits do not apply to it. Single observations are directional only. Mixed write throughput was 0.6% higher on RDMA and 4.8% lower on TCP than the closing control. The one-off direct TCP eight-worker read also fell 8.7% against that control.

| Transport / operation | Opening baseline | Default | 512 MiB | Closing baseline | Default vs opening | Default vs closing | Mount |
|---|---:|---:|---:|---:|---:|---:|---|
| RDMA mixed write | 329.7 | 378.7 | 335.1 | 376.6 | +14.9% | +0.6% | K |
| RDMA mixed read | 188.7 | 216.8 | 191.8 | 215.6 | +14.9% | +0.6% | K |
| RDMA mixed copy | 47.5 | 54.0 | 47.8 | 53.7 | +13.5% | +0.6% | K |
| RDMA mixed verify | 1,705.8 | 1,712.0 | 1,662.8 | 1,709.4 | +0.4% | +0.1% | K |
| RDMA efs-bench write × 1 | 209.5 | 196.4 | 205.1 | 193.6 | -6.2% | +1.4% | K |
| RDMA efs-bench read × 1 | 559.8 | 574.9 | 555.5 | 575.9 | +2.7% | -0.2% | K |
| RDMA efs-bench write × 8 | 211.4 | 204.8 | 205.4 | 204.4 | -3.1% | +0.2% | K |
| RDMA efs-bench read × 8 | 744.0 | 715.8 | 693.1 | 817.5 | -3.8% | -12.4% | K |
| TCP over IB mixed write | 317.2 | 341.3 | 348.0 | 358.4 | +7.6% | -4.8% | K |
| TCP over IB mixed read | 181.5 | 195.4 | 199.2 | 205.1 | +7.6% | -4.8% | K |
| TCP over IB mixed copy | 45.2 | 48.7 | 49.6 | 51.1 | +7.6% | -4.8% | K |
| TCP over IB mixed verify | 1,337.8 | 1,428.9 | 1,759.9 | 1,455.5 | +6.8% | -1.8% | K |
| TCP over IB efs-bench write × 1 | 218.4 | 260.1 | 244.8 | 253.2 | +19.1% | +2.8% | K |
| TCP over IB efs-bench read × 1 | 985.1 | 1,060.3 | 1,033.6 | 1,053.3 | +7.6% | +0.7% | K |
| TCP over IB efs-bench write × 8 | 265.0 | 316.8 | 195.0 | 315.9 | +19.6% | +0.3% | K |
| TCP over IB efs-bench read × 8 | 2,054.8 | 1,987.8 | 2,118.5 | 2,177.6 | -3.3% | -8.7% | K |

## Validation and evidence

Twenty rounds counted by configuration, including the independent local matrix, against the budget of 25. Four full suites passed 96 timed IOR phases, 48 complete scans, 32 direct operations, eight mixed workloads with remounted verification, 88 mount cycles and 24 orderly member exits. Eleven one-pass comparisons added 88 IOR phases, and the writer controls added 24 easy writes. Each transport and configuration used a fresh cluster. The direct matrix used ordinary files while EFS was stopped. All mounts were detached and the tracker confirmed no reservations remained for this session. The [candidate table](screening.md) distinguishes optional experiments from the two committed changes.

All 25 focused Linux Python tests passed, including GET integrity with TCP and real RDMA endpoints, client pressure, memory, stale data, PUT recovery, fencing and the test recipe. Local checks included the silent-member deadline regression, six sanitizer-tested fixtures on the corrected candidate, graph regeneration and all 15 graph tests. Full make test and destructive device diagnostics were not run. The tests isolate a device constraint on these writes. The contribution of metadata and Raft to other workloads remains unmeasured here.

* Baseline `6097c2fb7335864967429072276a3b07cdf39861`. Selected build `15c3066e45ef5a2ca0432aed5d53b48970ea057b` on `astra/ior-write-path-20261231`.
* The upstream check reached `astra/meta-105` at `0ce03e8615`. Commit 761b89e9d3 carries its report and run-order correction. KV changes and the metadata probe stayed upstream.
* [Method, replay commands and hashes](methods.md), [build identities](identities.csv), [complete results](full.csv), [mount memory](memory.csv) and [screening runs](screening.csv).
