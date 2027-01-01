# Direct and EFS performance after TRIM

**Slot 09 easy-write medians reached 1.527 GB/s over RDMA and 1.449 GB/s over TCP over IB.** The same EFS binaries delivered 3.61× and 3.49× their respective pre-TRIM rates.

D48 / H6, 1 January 2027 UTC. PASS for verification. Both transports fell short of the 2.00 GB/s easy-write target (1,907.35 MiB/s). The before and after runs were separated in time. Idle time, background work and changes in drive state could also have contributed.

## Local direct writes

One 10 GiB sequential write to an anonymous XFS file per drive and period. Rates are decimal MB/s from dd with 1 MiB blocks and direct I/O. Members were exclusive. The final fdatasync was timed separately. NVMe counters recorded at least 10 GiB written for every copy.

| Host | Slot | Device | Before MB/s | After MB/s | Change |
|---|---|---|---:|---:|---:|
| fcstor007 | 09 | nvme3n1 | 652.1 | 4,039.4 | +519.5% |
| fcstor007 | 07 | nvme8n1 | 2,575.2 | 2,574.7 | -0.02% |
| fcstor007 | 06 | nvme9n1 | 2,576.9 | 2,579.4 | +0.1% |
| fcstor008 | 09 | nvme8n1 | 370.8 | 1,443.4 | +289.3% |
| fcstor008 | 07 | nvme7n1 | 2,491.6 | 2,556.1 | +2.6% |
| fcstor008 | 06 | nvme3n1 | 4,044.1 | 4,047.3 | +0.1% |
| fcstor005 | 09 | nvme3n1 | 3,899.5 | 3,480.2 | -10.8% |
| fcstor005 | 07 | nvme9n1 | 2,518.0 | 2,496.6 | -0.8% |
| fcstor005 | 06 | nvme2n1 | 3,656.7 | 4,048.5 | +10.7% |

All 42 numbered member filesystems recorded new discards. Slot 09 on fcstor008 remained the slowest of the nine measured drives. Its PCIe link negotiated 16 GT/s ×2 both times. The other two slot 09 links were 16 GT/s ×4. The measurements do not establish the cause of the remaining gap. See [drive measurements](dd.csv) and [TRIM status](trim.csv).

## IOR on slot 09

Every EFS figure uses exclusive fcstor007, fcstor008 and fcstor005 members. Both leaders stayed on fcstor007 at every measured boundary. K denotes a separate shared fcstor003 mount with a K380 six-member TCP private reclaim journal loss and replay reservation. All runs used production defaults at `15c3066e45ef5a2ca0432aed5d53b48970ea057b`, 128 KiB chunks, 2+1 protection and 16 ranks. The matched a04 baseline and a07 repeat used the same driver. The comparison uses wall time from MPI launch to exit. Each median covers three repetitions.

| Transport | Case | Before MiB/s | After runs in MiB/s | After median MiB/s | Change | Mount |
|---|---|---:|---:|---:|---:|---|
| RDMA | easy write | 403.6 | 1,496.1 / 1,455.8 / 1,336.8 | 1,455.8 | +260.7% | K |
| RDMA | easy read | 6,451.8 | 6,728.5 / 6,717.9 / 6,452.2 | 6,717.9 | +4.1% | K |
| RDMA | hard write | 74.4 | 144.2 / 132.8 / 135.7 | 135.7 | +82.4% | K |
| RDMA | hard read | 2,455.5 | 2,353.8 / 2,353.6 / 2,261.2 | 2,353.6 | -4.2% | K |
| TCP over IB | easy write | 395.8 | 1,442.8 / 1,381.8 / 1,254.6 | 1,381.8 | +249.1% | K |
| TCP over IB | easy read | 5,765.6 | 5,764.2 / 5,938.1 / 5,978.2 | 5,938.1 | +3.0% | K |
| TCP over IB | hard write | 75.0 | 132.8 / 132.2 / 119.0 | 132.2 | +76.4% | K |
| TCP over IB | hard read | 2,337.2 | 2,094.7 / 2,258.3 / 2,094.8 | 2,094.8 | -10.4% | K |

The slowest post-TRIM write beat the fastest baseline write in each of the four write cases. Hard reads slowed on both transports. All 24 timed phases passed, including 12 full file scans after fresh mounts. All eight direct commands and both mixed workloads passed. All 22 mounts detached, all six EFS member processes stopped normally, and the four tracker holds were returned.

## Easy-write device measurements

The whole-device counters include queueing and any background I/O. Entries are medians of three per-run values from approximately 100 ms samples within each IOR window. The first and last partial intervals are omitted.

| Transport | Member | Mean block write ms before → after | Device busy % before → after | Physical write MiB/s before → after | Mount |
|---|---|---:|---:|---:|---|
| RDMA | fcstor007 | 1.549 → 0.117 | 81.6 → 50.5 | 262.2 → 934.1 | K |
| RDMA | fcstor008 | 2.006 → 0.186 | 87.5 → 54.8 | 258.5 → 924.7 | K |
| RDMA | fcstor005 | 2.287 → 0.114 | 88.2 → 49.0 | 256.4 → 932.5 | K |
| TCP over IB | fcstor007 | 1.984 → 0.136 | 89.4 → 54.7 | 256.4 → 888.9 | K |
| TCP over IB | fcstor008 | 2.250 → 0.156 | 91.7 → 51.8 | 252.3 → 866.9 | K |
| TCP over IB | fcstor005 | 1.608 → 0.124 | 76.7 → 49.0 | 252.0 → 892.0 | K |

Mean block write latency on fcstor008 fell by about 91% on RDMA and 93% on TCP over IB. All three members saw large reductions. No device recorded further discards in the timed IOR windows.

Easy-write throughput declined from repetition one to three by 10.6% on RDMA and 13.0% on TCP over IB. On fcstor008, the corresponding mean write times were 0.186, 0.156 and 0.193 ms on RDMA and 0.157, 0.142 and 0.156 ms on TCP. All three members recorded lower busy percentages in the third repetition than in the first. These measurements do not show a return to the earlier high device latency or explain the remaining gap to 2 GB/s.

## Direct EFS and mixed controls

Single observations in MiB/s, one per transport and period. Each mixed workload includes concurrent I/O and a later verification pass. The single samples give limited evidence for small differences.

| Transport | Operation | Before | After | Change | Mount |
|---|---|---:|---:|---:|---|
| RDMA | efs bench 1 write | 196.4 | 333.7 | +69.9% | K |
| RDMA | efs bench 1 read | 574.9 | 609.7 | +6.1% | K |
| RDMA | efs bench 8 write | 204.8 | 332.8 | +62.5% | K |
| RDMA | efs bench 8 read | 715.8 | 662.7 | -7.4% | K |
| RDMA | mixed read | 216.8 | 450.7 | +107.9% | K |
| RDMA | mixed write | 378.7 | 787.4 | +107.9% | K |
| RDMA | mixed copy | 54.0 | 112.2 | +107.9% | K |
| RDMA | mixed verify | 1,712.0 | 1,558.9 | -8.9% | K |
| TCP over IB | efs bench 1 write | 260.1 | 554.3 | +113.1% | K |
| TCP over IB | efs bench 1 read | 1,060.3 | 1,141.3 | +7.6% | K |
| TCP over IB | efs bench 8 write | 316.8 | 654.4 | +106.6% | K |
| TCP over IB | efs bench 8 read | 1,987.8 | 2,149.7 | +8.1% | K |
| TCP over IB | mixed read | 195.4 | 417.5 | +113.7% | K |
| TCP over IB | mixed write | 341.3 | 729.3 | +113.7% | K |
| TCP over IB | mixed copy | 48.7 | 104.0 | +113.7% | K |
| TCP over IB | mixed verify | 1,428.9 | 1,338.3 | -6.3% | K |

[Timing comparison with both clocks](comparison.csv) · [Device medians](device_medians.csv) · [Method and placement](methods.md)
