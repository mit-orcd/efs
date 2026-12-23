# K480: what one connection costs a member (2026-12-23)

Measured by session K075 on node9900 (physical), sources of devel 535ae66c9 (`src/` equal to afccb6613), three members on
the one host, one mount for `stat()`. Script: [k480_conn_cost.py](../../../scripts/evidence/k480/k480_conn_cost.py), run
from the tree root with `EFS_STORE_ROOT`, `TMPDIR` and `K480_DIR` set, `K480_TRANSPORT=tcp` or `rdma`. One run each.

Idle TCP connections to member 1, nothing sent on them:

| Idle connections | Threads | Descriptors | VmRSS kB | VmData kB | `stat()` median µs |
|---|---|---|---|---|---|
| 0 | 49 | 71 | 42,120 | 331,444 | 240 |
| 100 | 149 | 171 | 43,656 | 433,996 | 233 |
| 1,024 | 1,073 | 1,095 | 63,624 | 1,380,912 | 205 |
| 3,500 | 3,549 | 3,571 | 117,384 | 3,918,832 | 200 |

- One idle TCP connection: one thread, one descriptor, about 21.5 KiB resident, about 1 MiB of address space (the
  thread's stack). `stat()` does not get slower.
- One RDMA connection (4 and 8 mounts, 6 to 10 connections): two descriptors, 0.5 to 0.9 MB resident, about 7 MB of
  address space. VmLck is 0, so pinned memory does not show there.
- By calculation, not run, at 4,096 connections: about 90 MB resident over TCP, 2 to 4 GB over RDMA.
- On this host the first limit above 4,096 is the compiled one: hard limits are 524,288 open files, 1.5 million
  processes, 131,072 queue pairs, memory lock unlimited.

Not measured: RDMA at 100 connections and more (each needs its own client); busy connections; the member's soft limit of
open files (from source: raised to the hard one).
