# D6 TCP beside RDMA

One TCP arm completed IOR and mdtest. The RDMA mount established connections on mlx5_0, but the required RDMA CM capture was empty, so the launcher stopped before running either benchmark. The campaign produced no complete transport pair and no repetition spread.

## Topology and measurement

Stock devel 89c55a73d17ebae23c13c6f7a76d553185191f9f, private libfuse 3.18.3 and installed Open MPI 5.0.11rc1. Three logical members shared the node9900 XFS filesystem, with one private store per member. XFS reported 32 KiB stripe units and 64 KiB stripe width. A single fstor007 mount served the local MPI ranks. Both physical hosts had shared tracker grants, so other activity can affect rates and CPU. The two endpoint pairs were 10.1.99.0 and 10.1.4.127 for TCP, and 172.16.99.0 and 172.16.4.127 for RDMA. The TCP check identified the owned FUSE PID and TCP seed socket. The RDMA FUSE log recorded strict RDMA on mlx5_0 and three segmented-v1 connections, with TCP used for setup. The launcher required an independently captured RDMA CM row for that PID, device and peer. Its filtered capture was empty. The evidence does not establish why.

The 16-rank check ran inside each client screen before mounting. PMIx warned that it lacked a compression library. IOR used 16 core-bound ranks, POSIX buffered I/O, 16 MiB per rank, 1 MiB transfers, one segment and 256 MiB per phase. Each write included fsync and was followed by an immediate read with uncontrolled cache state.

## IOR throughput and CPU

Throughput is IOR phase bandwidth in MiB/s. CPU is CPU seconds per GiB over the whole invocation, including MPI startup and teardown, divided by 0.5 GiB of logical write plus read. Client CPU covers the FUSE daemon. Individual member CPU uses nearest wall-clock samples from the independent 1 Hz sampler, with approximately one second boundary uncertainty plus unmeasured cross-host clock offset. Short invocations make these member estimates coarse. NOTRUN marks a member estimate when both boundaries pick the same sample or either nearest sample is more than one second away.

| Transport | Layout | Write MiB/s | Read MiB/s | Invocation s | Client CPU s/GiB | Member 1 | Member 2 | Member 3 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TCP | fpp | 580.38 | 1432.54 | 0.89 | 3.30 | 3.34 | 4.16 | 2.66 |
| TCP | shared | 552.88 | 1622.90 | 0.89 | 2.42 | 3.42 | 3.82 | 2.54 |
| RDMA | Both | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN | NOTRUN |

## mdtest rates

Operations per second from one TCP invocation per row. The installed mdtest 4.0.0 configuration used 64 files per rank for both placements. The 64-directory placement used one file per leaf across 64 leaves. The 1- and 8-rank cases used core binding and the 64-rank cases used hardware-thread binding. File byte settings were zero and 4 KiB. Dedicated readdir and rename measurements were unavailable and are NOTRUN. All RDMA metadata rates are NOTRUN.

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

## Stops and evidence

| Arm | Stop | Workload |
| --- | --- | --- |
| sol-d6-810-r1-a1-tcp | Striped XFS advisory and launcher waiting for the second listener before starting the third member | NOTRUN |
| sol-d6-810-r1-a2-tcp | Client screen exited before producing wrapper logs. Cause unconfirmed | NOTRUN |
| sol-d6-810-r1-a3-tcp | Mounted and proved TCP. Member CPU handshake timed out | NOTRUN |
| sol-d6-810-r1-a4-tcp | Completed and stopped normally. Target holds matched at boundaries | TCP IOR and mdtest |
| sol-d6-810-r1-a4-rdma | Mounted and logged RDMA connections. Independent CM capture was empty, so the transport-proof gate exited before I/O | NOTRUN |

Each started daemon was stopped normally. The mounted arms drained using their original TMPDIR. Both tracker grants were released. No repeat followed the RDMA stop. The second and third pairs remain NOTRUN.

Remote logs and SHA256 manifests are under `/home/erbmi1/orcd/scratch/efs/sol-d6-810/`, in the exact arm directories listed above. Each arm's retained stores are under `/data1/efs/runs/` followed by the arm name. Local copies with verified manifests are under `/Users/mike/Documents/Codex/2026-12-23/efs-discovery-d6/work/evidence/`. The rank validation is in the `p3` subdirectory. Tracker hold snapshots and cluster status are in `work/`. The handoff and stop records are on tracker #810.
