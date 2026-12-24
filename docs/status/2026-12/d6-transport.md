# D6 TCP beside RDMA

Across three alternating pairs with matching tracker holds, RDMA median IOR reads were 69.7% faster with one file per rank and 88.6% faster with a shared file. RDMA median writes were 23.3% and 21.9% slower, respectively. Both hosts were shared, and the three members used one physical store filesystem. Reads immediately followed writes with cache state uncontrolled. The standalone a4 TCP observation and the initial stopped attempts are shown separately from the three-pair results.

## Topology and measurement

Stock devel 89c55a73d17ebae23c13c6f7a76d553185191f9f, private libfuse 3.18.3 and installed Open MPI 5.0.11rc1. Three logical members shared the node9900 XFS filesystem, with one private store per member. XFS reported 32 KiB stripe units and 64 KiB stripe width. A single fstor007 mount served the local MPI ranks. Both physical hosts had shared tracker grants, so other activity can affect rates and CPU. The two endpoint pairs were 10.1.99.0 and 10.1.4.127 for TCP, and 172.16.99.0 and 172.16.4.127 for RDMA. The TCP check identified the owned FUSE PID and TCP seed socket. In the initial a4 RDMA attempt, the owned FUSE log recorded strict RDMA on mlx5_0 and three segmented-v1 connections, with TCP used for setup. That attempt stopped before I/O because its filtered RDMA CM capture was empty. The cause of the empty capture is unknown. The follow-up arms used owned FUSE transport-up records and QP counters to verify RDMA traffic.

The 16-rank check ran inside each client screen before mounting. PMIx warned that it lacked a compression library. IOR used 16 core-bound ranks, POSIX buffered I/O, 16 MiB per rank, 1 MiB transfers, one segment and 256 MiB per phase. Each write included fsync and was followed by an immediate read with uncontrolled cache state.

## Standalone TCP IOR throughput and CPU

Throughput is IOR phase bandwidth in MiB/s. CPU is CPU seconds per GiB over the whole invocation, including MPI startup and teardown, divided by 0.5 GiB of logical write plus read. Client CPU covers the FUSE daemon. Individual member CPU uses nearest wall-clock samples from the independent 1 Hz sampler, with approximately one second boundary uncertainty plus unmeasured cross-host clock offset. Short invocations make these member estimates coarse. NOTRUN marks a member estimate when both boundaries pick the same sample or either nearest sample is more than one second away.

| Transport | Layout | Write MiB/s | Read MiB/s | Invocation s | Client CPU s/GiB | Member 1 | Member 2 | Member 3 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TCP | fpp | 580.38 | 1432.54 | 0.89 | 3.30 | 3.34 | 4.16 | 2.66 |
| TCP | shared | 552.88 | 1622.90 | 0.89 | 2.42 | 3.42 | 3.82 | 2.54 |
| RDMA | Both | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN |

## Standalone TCP mdtest rates

Operations per second from one TCP invocation per row. The installed mdtest 4.0.0 configuration used 64 files per rank for both placements. The 64-directory placement used one file per leaf across 64 leaves. The 1- and 8-rank cases used core binding and the 64-rank cases used hardware-thread binding. File byte settings were zero and 4 KiB. Dedicated readdir and rename measurements were unavailable and are NOTRUN. The initial a4 RDMA metadata cases are NOTRUN.

| Ranks | Directories | Bytes/file | Files | Create | Stat | Unlink |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 0 | 64 | 737.87 | 1649.15 | 1194.92 |
| 1 | 1 | 4096 | 64 | 313.30 | 1792.16 | 1281.64 |
| 1 | 64 | 0 | 64 | 536.95 | 1590.02 | 1179.20 |
| 1 | 64 | 4096 | 64 | 305.80 | 1551.86 | 1106.52 |
| 8 | 1 | 0 | 512 | 1064.87 | 10734.90 | 2137.90 |
| 8 | 1 | 4096 | 512 | 847.69 | 10947.89 | 1946.61 |
| 8 | 64 | 0 | 512 | 2374.39 | 9255.44 | 5187.96 |
| 8 | 64 | 4096 | 512 | 1186.07 | 9534.29 | 5405.34 |
| 64 | 1 | 0 | 4096 | 1069.72 | 21791.52 | 1767.73 |
| 64 | 1 | 4096 | 4096 | 822.50 | 19818.94 | 1472.34 |
| 64 | 64 | 0 | 4096 | 3233.88 | 17863.77 | 9220.56 |
| 64 | 64 | 4096 | 4096 | 2123.39 | 17632.37 | 9507.47 |

## Run TMPDIRs

The normal client template was `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k<seed-port>/u`. The single repeat of pair 2 used `q<seed-port>/u` under the same root because the short directory prefix was changed for repeat attempts. Client TMPDIR was also the PRTE temporary base. Each mounted arm used the same client TMPDIR for its ordinary stop. Member TMPDIR used the corresponding `t` directory.

| Arm | fstor007 client TMPDIR | node9900 member TMPDIR |
| --- | --- | --- |
| sol-d6-810-r1-a1-tcp | No client launch | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/sol-d6-810-r1-a1-tcp/server-tmp` |
| sol-d6-810-r1-a2-tcp | Unknown. Intended `/home/erbmi1/orcd/scratch/efs/sol-d6-810/sol-d6-810-r1-a2-tcp/client-tmp`; wrapper logs absent | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/sol-d6-810-r1-a2-tcp/server-tmp` |
| sol-d6-810-r1-a3-tcp | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19266/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19266/t` |
| sol-d6-810-r1-a4-rdma | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19272/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19272/t` |
| sol-d6-810-r1-a4-tcp | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19269/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19269/t` |
| sol-d6-810-r1-a5-rdma | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19278/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19278/t` |
| sol-d6-810-r1-a5-tcp | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19275/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19275/t` |
| sol-d6-810-r2-a5-rdma | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19281/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19281/t` |
| sol-d6-810-r2-a6-rdma | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/q19293/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/q19293/t` |
| sol-d6-810-r2-a6-tcp | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/q19260/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/q19260/t` |
| sol-d6-810-r3-a5-rdma | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19290/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19290/t` |
| sol-d6-810-r3-a5-tcp | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19287/u` | `/home/erbmi1/orcd/scratch/efs/sol-d6-810/k19287/t` |

The first MPI-only screen validation used `/home/erbmi1/orcd/scratch/efs/sol-d6-810/tmp`. The short-path rank-only preflight used `/home/erbmi1/orcd/scratch/efs/sol-d6-810/p3/t`. Neither preflight mounted EFS.

## Stops and evidence

| Arm | Stop | Workload |
| --- | --- | --- |
| sol-d6-810-r1-a1-tcp | Striped XFS advisory and launcher waiting for the second listener before starting the third member | NOTRUN |
| sol-d6-810-r1-a2-tcp | Client screen exited before producing wrapper logs. Cause unconfirmed | NOTRUN |
| sol-d6-810-r1-a3-tcp | Mounted and proved TCP. Member CPU handshake timed out | NOTRUN |
| sol-d6-810-r1-a4-tcp | Completed and stopped normally. Target holds matched at boundaries | TCP IOR and mdtest |
| sol-d6-810-r1-a4-rdma | Mounted and logged RDMA connections. Independent CM capture was empty, so the transport-proof gate exited before I/O | NOTRUN |

Each started daemon was stopped normally. The mounted arms drained using their original TMPDIR. Both tracker grants were released after the initial attempts. The later release authorized a fresh repeat and the remaining pairs.

Remote logs and SHA256 manifests are under `/home/erbmi1/orcd/scratch/efs/sol-d6-810/`, in the exact arm directories listed above. Each arm's retained stores are under `/data1/efs/runs/` followed by the arm name. Local copies with verified manifests are under `/Users/mike/Documents/Codex/2026-12-23/efs-discovery-d6/work/evidence/`. The rank validation is in the `p3` subdirectory. Tracker hold snapshots and cluster status are in `work/`. The handoff and stop records are on tracker #810.

## Follow-up transport pairs

The RDMA gate now uses the owned FUSE log. Before I/O it requires transport-up records on mlx5_0. After the ordinary stop it requires QP counters with application traffic, TCP measurement enabled, zero post-setup TCP bytes and zero violations. EFS uses verbs QPs and does not require an RDMA CM ID for this data path. The earlier a4 TCP figures remain standalone because the node9900 co-hold changed during the a4 RDMA arm. The follow-up order was TCP first in pairs 1 and 3, and RDMA first in pair 2. The K535 co-hold ended during the first pair 2 arm, so that attempt stopped before the TCP arm and was repeated once.

| Pair attempt | Transport | Evidence | Hold snapshots |
| --- | --- | --- | --- |
| sol-d6-810-r1-a5-rdma | RDMA | 234 QP records, application TX/RX 2,945,588,060/1,142,971,537 bytes | Matched |
| sol-d6-810-r1-a5-tcp | TCP | Owned TCP socket | Matched |
| sol-d6-810-r2-a5-rdma | RDMA | 231 QP records, application TX/RX 2,945,416,163/1,136,636,514 bytes | Changed or incomplete |
| sol-d6-810-r2-a6-rdma | RDMA | 261 QP records, application TX/RX 2,945,661,725/1,139,582,825 bytes | Matched |
| sol-d6-810-r2-a6-tcp | TCP | Owned TCP socket | Matched |
| sol-d6-810-r3-a5-rdma | RDMA | 235 QP records, application TX/RX 2,945,703,212/1,142,535,614 bytes | Matched |
| sol-d6-810-r3-a5-tcp | TCP | Owned TCP socket | Matched |

3 complete pairs had matching tracker hold sets at all measured boundaries. A hold beginning and ending between checks may go unobserved.

- For the fpp workload, the RDMA median relative to TCP changed by -23.3% for writes and +69.7% for reads.
- For the shared workload, the RDMA median relative to TCP changed by -21.9% for writes and +88.6% for reads.

These figures describe one client and three logical members sharing a physical store filesystem. Treat the read figures as immediate reads with uncontrolled cache state.

### Follow-up IOR

| Arm | Layout | Write MiB/s | Read MiB/s | FUSE CPU s/GiB | Member 1 | Member 2 | Member 3 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-d6-810-r1-a5-rdma | fpp | 433.51 | 2410.39 | 3.90 | 4.90 | 4.88 | 3.36 |
| sol-d6-810-r1-a5-rdma | shared | 460.70 | 3953.06 | 2.04 | 4.06 | 4.48 | 2.96 |
| sol-d6-810-r1-a5-tcp | fpp | 526.34 | 1436.31 | 3.30 | 3.54 | 2.62 | 4.22 |
| sol-d6-810-r1-a5-tcp | shared | 544.69 | 1658.65 | 2.16 | 3.48 | 2.58 | 3.76 |
| sol-d6-810-r2-a5-rdma | fpp | 341.29 | 2202.04 | 5.06 | 4.86 | 3.44 | 5.30 |
| sol-d6-810-r2-a5-rdma | shared | 492.20 | 3818.05 | 2.04 | 4.14 | 2.92 | 4.14 |
| sol-d6-810-r2-a6-rdma | fpp | 382.99 | 2912.10 | 3.24 | 4.00 | 2.18 | 2.36 |
| sol-d6-810-r2-a6-rdma | shared | 337.59 | 3037.20 | 2.02 | 5.22 | 2.78 | 2.84 |
| sol-d6-810-r2-a6-tcp | fpp | 499.04 | 1361.94 | 3.40 | 4.76 | 4.02 | 3.04 |
| sol-d6-810-r2-a6-tcp | shared | 462.06 | 1610.78 | 2.20 | 2.26 | 2.06 | 1.50 |
| sol-d6-810-r3-a5-rdma | fpp | 344.58 | 2367.96 | 3.28 | 4.60 | 5.24 | 3.48 |
| sol-d6-810-r3-a5-rdma | shared | 360.74 | 3021.43 | 2.04 | 4.22 | 4.34 | 3.02 |
| sol-d6-810-r3-a5-tcp | fpp | 466.58 | 1420.12 | 3.30 | 4.02 | 2.80 | 4.20 |
| sol-d6-810-r3-a5-tcp | shared | 410.74 | 1523.62 | 2.42 | 3.54 | 2.62 | 4.02 |

Median and observed minimum–maximum from complete pairs with matching holds.

| Transport | Layout | Write MiB/s | Read MiB/s |
| --- | --- | ---: | ---: |
| TCP | fpp | 499.04 (466.58–526.34, n=3) | 1420.12 (1361.94–1436.31, n=3) |
| TCP | shared | 462.06 (410.74–544.69, n=3) | 1610.78 (1523.62–1658.65, n=3) |
| RDMA | fpp | 382.99 (344.58–433.51, n=3) | 2410.39 (2367.96–2912.10, n=3) |
| RDMA | shared | 360.74 (337.59–460.70, n=3) | 3037.20 (3021.43–3953.06, n=3) |

### Follow-up mdtest

Rates are operations per second. Median and observed minimum–maximum use complete pairs with matching holds.

| Transport | Ranks | Directories | Bytes/file | Create | Stat | Unlink |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TCP | 1 | 1 | 0 | 687.78 (620.49–733.68, n=3) | 1666.02 (1576.86–1690.48, n=3) | 1137.09 (1069.46–1171.07, n=3) |
| TCP | 1 | 1 | 4096 | 288.61 (206.78–307.29, n=3) | 1686.79 (1534.66–1751.21, n=3) | 1100.80 (1037.95–1170.68, n=3) |
| TCP | 1 | 64 | 0 | 444.65 (404.33–488.31, n=3) | 1476.28 (1417.03–1531.25, n=3) | 1045.99 (957.81–1074.77, n=3) |
| TCP | 1 | 64 | 4096 | 275.84 (189.71–278.25, n=3) | 1458.63 (1454.58–1479.02, n=3) | 1052.67 (925.55–1098.54, n=3) |
| TCP | 8 | 1 | 0 | 822.25 (675.17–993.79, n=3) | 9573.48 (9165.92–9798.66, n=3) | 1710.62 (1383.89–1904.91, n=3) |
| TCP | 8 | 1 | 4096 | 721.73 (357.51–736.55, n=3) | 9766.88 (8565.88–10050.47, n=3) | 1637.16 (1258.26–1794.87, n=3) |
| TCP | 8 | 64 | 0 | 1951.30 (1222.78–2322.85, n=3) | 8460.56 (4768.42–8485.53, n=3) | 4447.61 (2595.55–4741.70, n=3) |
| TCP | 8 | 64 | 4096 | 906.06 (742.20–1129.77, n=3) | 7638.27 (7531.52–8902.63, n=3) | 4393.04 (3681.47–5050.91, n=3) |
| TCP | 64 | 1 | 0 | 820.61 (655.95–1020.77, n=3) | 21955.05 (19983.42–22344.31, n=3) | 1469.23 (1363.14–1540.72, n=3) |
| TCP | 64 | 1 | 4096 | 690.69 (535.86–763.38, n=3) | 20688.77 (20245.65–22222.08, n=3) | 1302.03 (1269.69–1412.52, n=3) |
| TCP | 64 | 64 | 0 | 2923.86 (2368.63–3174.93, n=3) | 17678.42 (16031.37–19628.51, n=3) | 8617.99 (7462.28–9720.90, n=3) |
| TCP | 64 | 64 | 4096 | 1870.62 (1497.49–1955.71, n=3) | 17684.75 (15879.29–18148.30, n=3) | 8288.68 (7560.15–8771.08, n=3) |
| RDMA | 1 | 1 | 0 | 552.73 (468.91–658.08, n=3) | 1643.35 (1534.85–1760.46, n=3) | 1096.55 (1029.37–1231.58, n=3) |
| RDMA | 1 | 1 | 4096 | 238.72 (220.73–303.53, n=3) | 1672.94 (1550.06–1745.05, n=3) | 998.38 (988.95–1186.00, n=3) |
| RDMA | 1 | 64 | 0 | 353.15 (296.38–476.07, n=3) | 1349.72 (914.33–1399.79, n=3) | 933.50 (864.34–947.47, n=3) |
| RDMA | 1 | 64 | 4096 | 217.74 (208.43–253.45, n=3) | 1512.07 (1402.87–1528.32, n=3) | 1006.78 (932.58–1061.59, n=3) |
| RDMA | 8 | 1 | 0 | 858.87 (549.77–888.86, n=3) | 9277.71 (8368.60–10217.74, n=3) | 1769.31 (1523.06–1847.66, n=3) |
| RDMA | 8 | 1 | 4096 | 472.58 (436.50–623.33, n=3) | 9654.34 (8853.38–9860.75, n=3) | 1484.44 (1327.96–1783.10, n=3) |
| RDMA | 8 | 64 | 0 | 1508.22 (1443.70–1797.40, n=3) | 7937.47 (7851.92–8342.30, n=3) | 3555.62 (3494.66–4552.56, n=3) |
| RDMA | 8 | 64 | 4096 | 678.16 (666.54–829.70, n=3) | 7736.11 (7647.60–8517.43, n=3) | 3990.40 (3848.87–4734.86, n=3) |
| RDMA | 64 | 1 | 0 | 667.97 (634.39–857.29, n=3) | 28650.16 (27965.71–33839.49, n=3) | 1377.59 (1374.41–1729.12, n=3) |
| RDMA | 64 | 1 | 4096 | 547.47 (537.92–609.77, n=3) | 29520.10 (26586.53–29869.46, n=3) | 1399.93 (1186.99–1497.89, n=3) |
| RDMA | 64 | 64 | 0 | 2762.06 (2260.33–3052.47, n=3) | 24108.14 (21985.22–26579.95, n=3) | 8496.09 (6977.95–8703.43, n=3) |
| RDMA | 64 | 64 | 4096 | 1908.60 (1454.24–2035.02, n=3) | 22945.74 (21325.56–30741.96, n=3) | 6994.37 (6264.41–7274.55, n=3) |

Follow-up logs and SHA256 manifests are in the exact arm subdirectories shown above, using the same remote and local evidence roots. Both clients and the owned server and sampler screens stopped normally in every completed arm. The retained stores and scratch used 8,579,182,592 allocated bytes at final release, below the 32 GiB budget. The tracker showed zero grants for this session after release.
