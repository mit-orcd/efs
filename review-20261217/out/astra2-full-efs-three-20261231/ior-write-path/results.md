# Why the original IOR easy writes ran below 2 GB/s

**With 1 MiB EFS data chunks, median end-to-end IOR easy writes reached 3.41 GB/s over native RDMA and 3.28 GB/s over TCP on InfiniBand. TCP over 25 GbE delivered 1.80 GB/s and 1.84 GB/s in two sets of three.**

**2 GB/s target** · PASS for all six 1 MiB writes over the two InfiniBand paths and for all three 2 MiB RDMA writes. FAIL for all 128 KiB trials and all Ethernet trials. Recovery and mixed workloads were NOTRUN.

**Readback** · PASS for all 33 writes. The application still issued 2 MiB writes with fsync, and the full file system still admitted and protected every chunk. The only source edits were in disposable measurement builds. The 1 MiB build needs a fresh cluster and the same build on every host.

The three exclusive members were fcstor007, fcstor008 and fcstor005. The mount ran separately on shared fcstor003. The tracker also listed a K380 six-member TCP journal loss and replay test and a build of up to eight jobs and unit tests of twelve EFS joins. All rates below share this caveat. Both metadata groups were led by fcstor007. Each write had a separate remount and IOR readback check. These builds are measurement experiments on `d64164fe8b78`. No metadata database or Raft source files changed.

## Single-mount results · d64164fe8b78

All rates use one mount, 16 file-per-rank writers, 512 MiB per rank, 2 MiB transfers and fsync. EFS data chunks are the internal storage unit. The application transfer size stayed fixed. Rates in the three write columns are MiB/s measured from mpirun launch to exit. The final column is the median on IOR’s internal clock. The target of 2 decimal GB/s equals 1,907.35 MiB/s.

| Transport and chunk | Write 1 | Write 2 | Write 3 | Median MiB/s | Median GB/s | IOR phase MiB/s |
|---|---:|---:|---:|---:|---:|---:|
| TCP over Ethernet · 128 KiB | 707.1 | 716.4 | 701.0 | 707.1 | 0.741 | 724.0 |
| TCP over Ethernet · 1 MiB | 1,714.7 | 1,752.1 | 1,714.9 | 1,714.9 | 1.798 | 1,846.3 |
| TCP over Ethernet · 2 MiB | 1,199.0 | 1,181.9 | 1,173.3 | 1,181.9 | 1.239 | 1,250.6 |
| Native RDMA · 128 KiB | 763.1 | 766.7 | 745.6 | 763.1 | 0.800 | 790.9 |
| Native RDMA · 1 MiB | 3,311.5 | 3,248.6 | 3,248.9 | 3,248.9 | 3.407 | 3,688.7 |
| Native RDMA · 2 MiB | 1,986.5 | 2,010.1 | 1,962.9 | 1,986.5 | 2.083 | 2,126.0 |
| TCP over Ethernet · 128 KiB · inline | 725.5 | 725.8 | 725.8 | 725.8 | 0.761 | 750.6 |
| Native RDMA · 128 KiB · inline | 796.7 | 808.3 | 777.5 | 796.7 | 0.835 | 816.0 |
| TCP over IPoIB · 128 KiB | 725.8 | 700.9 | 703.9 | 703.9 | 0.738 | 722.0 |
| TCP over Ethernet · 1 MiB · repeat | 1,715.3 | 1,752.9 | 1,752.8 | 1,752.8 | 1.838 | 1,851.4 |
| TCP over IPoIB · 1 MiB | 3,063.2 | 3,123.4 | 3,125.2 | 3,123.4 | 3.275 | 3,460.3 |

The earlier unmodified runs recorded in `60acfbdd40` gave 704.08 MiB/s on TCP and 735.60 MiB/s on RDMA on the same hosts. With instrumentation and extra client drain headroom, the new 128 KiB controls changed by +0.4% and +3.7%, respectively. All comparisons below use the new controls.

The first six configurations use the usual eight server writers. Inline uses `--writers 0`, which performs the store on the calling thread. The last three controls add interface counters and repeat Ethernet between two TCP-over-InfiniBand runs. Native RDMA and TCP over IPoIB are separate transports.

## Why 128 KiB falls short

On the original routes the client kept about 62–63 of its 64 PUT slots active. Each 128 KiB body took about 10–11 ms. A full pipeline can carry only 8 MiB at once. Hitting 2 GB/s at that concurrency requires a mean service time of 4.19 ms or less per upload. Both admission and the fragment round trip consumed several milliseconds on their own.

There is a second, independent constraint. In `src/server/put_upload.c:137–192`, a member checks the ticket with the leader **before** acquiring the session guard. Then `server_put_stream_begin` takes a mutex selected by client UUID in `src/server/put_fence.c:55–66,160–173,384–394`. It stays locked through `efs_store_put` and is released by `server_put_session_end`. With one mount, three members and 2+1 coding, each member stores one fragment per logical chunk. A single member can therefore cap the whole stream.

At 128 KiB, 2 GB/s needs 15,259 chunks/s, leaving at most 65.54 µs of serialized work on each member per chunk. The busiest member took **144.7 µs over Ethernet and 139.1 µs over RDMA**. Its store call alone took 135.7 and 130.9 µs respectively. The two followers also spent 120–129 µs each in the store call. This is elapsed time in the storage path including any local waits. It does not isolate device latency. Holding that service cost fixed, even instantaneous ticket approval cannot reach the target.

A second way to see this is to budget the clock time for all three 8 GiB writes. The target allows 12.88 seconds. The slowest member spent **28.45 seconds on Ethernet and 27.34 seconds on RDMA** inside the per-session mutex alone. No two of those intervals on a given member overlap. The measured fragment phase alone also exceeded the 4.19 ms client budget on both routes.

Inlining stores changed end-to-end throughput by +2.6% and +4.4% respectively. Removing the handoff left the serialized storage work in place.

## What moving to 1 MiB changes

An 8 GiB write needed 65,536 chunk uploads at 128 KiB and 8,192 at 1 MiB. Each member wrote 4 GiB of fragments either way. On RDMA, the highest mean guard hold across members rose from 139 to 248 µs while each store carried eight times as much data. End-to-end throughput rose **4.26× on RDMA** and **2.43× on Ethernet TCP**.

At 2 MiB the client issued 15,039 uploads on TCP and 14,390 on RDMA over three runs, against 12,288 logical chunks each. That increased physical work by 22.4% and 17.1%, respectively. Mean active uploads fell to 12 on Ethernet and 7 on RDMA. All runs recorded exactly one attempt per PUT body and zero retry pauses. This puts the extra work above the fragment retry loop. The counters cannot attribute every extra upload to a particular cache flush or overwrite. The 1 MiB case was the best of the three tested sizes on both original routes.

## Network control · d64164fe8b78

The original client route was `ens10f0np0` at 25 Gb/s with MTU 1500. The alternate TCP route used IP over InfiniBand on `ibs1f0` with a 200 Gb/s link. Both sets of TCP runs logged `EFS_TRANSPORT=tcp`. The controller selected the corresponding addresses for all peers, including member traffic.

At 128 KiB, switching the TCP route changed the median by −0.4%. At 1 MiB, TCP on InfiniBand improved by +78.2% over the adjacent Ethernet repeat. On Ethernet the busiest member held the guard for about 50% of IOR write time at 1 MiB, versus 93% on TCP over InfiniBand.

With two data fragments and one parity fragment, a 2 GB/s write needs 24 Gb/s of outgoing fragment payload before TCP, Ethernet or EFS overhead. At the observed 12.56 GiB of interface traffic per 8 GiB written, the same ratio at 2 GB/s would require about 25.12 Gb/s before any uncounted framing. The route comparison and this estimate both point to a link limit on Ethernet at 1 MiB. The shared counters prevent an exact per-process wire-rate claim.

| Case | Interface | TX GiB | TX / IOR time, Gb/s | TX / process time, Gb/s |
|---|---|---:|---:|---:|
| TCP over IPoIB · 128 KiB | ibs1f0 | 12.41 | 9.39 | 9.16 |
| TCP over Ethernet · 1 MiB · repeat | ens10f0np0 | 12.56 | 24.38 | 23.08 |
| TCP over IPoIB · 1 MiB | ibs1f0 | 12.35 | 44.80 | 40.44 |

Figures are medians. Interface TX counters cover the mpirun interval, including other users’ traffic. Dividing that volume by the shorter IOR phase is an estimate of the transfer rate while the write is active. The process-time column uses the same interval as the counter sampling. These are interface bytes, without a correction for link framing. The 2+1 payload alone is 12 GiB per 8 GiB logical write.

## Client timing · d64164fe8b78

| Transport and chunk | Mean active PUTs | Body ms | Admission ms | Fragment ms | Uploads per logical chunk |
|---|---:|---:|---:|---:|
| TCP over Ethernet · 128 KiB | 62.74 | 10.80 | 5.46 | 5.46 | 1.000 |
| TCP over Ethernet · 1 MiB | 53.16 | 28.83 | 6.65 | 22.18 | 1.000 |
| TCP over Ethernet · 2 MiB | 12.07 | 15.80 | 2.82 | 12.97 | 1.224 |
| Native RDMA · 128 KiB | 62.50 | 9.88 | 4.18 | 5.64 | 1.000 |
| Native RDMA · 1 MiB | 39.27 | 10.50 | 3.74 | 6.91 | 1.000 |
| Native RDMA · 2 MiB | 7.01 | 5.65 | 2.55 | 3.11 | 1.171 |
| TCP over Ethernet · 128 KiB · inline | 62.29 | 10.38 | 5.71 | 4.70 | 1.000 |
| Native RDMA · 128 KiB · inline | 62.23 | 9.60 | 4.32 | 4.99 | 1.000 |
| TCP over IPoIB · 128 KiB | 62.64 | 10.84 | 4.68 | 5.81 | 1.000 |
| TCP over Ethernet · 1 MiB · repeat | 53.17 | 28.72 | 5.99 | 22.31 | 1.000 |
| TCP over IPoIB · 1 MiB | 40.80 | 11.79 | 4.90 | 6.92 | 1.000 |

Each duration is the median of three per-run means. The medians can come from different repetitions, so the columns need not add up. Body includes admission and the subsequent fragment exchange. Mean active PUTs is summed PUT body time divided by IOR write time. These intervals overlap across workers. Aggregate time includes queueing and network time and cannot be read as CPU time in the database or Raft.

## Member timing · d64164fe8b78

| Transport and chunk | Member | Status µs | Wait µs | In guard µs | Store µs | Guard busy | Ceiling MiB/s |
|---|---|---:|---:|---:|---:|---:|---:|
| TCP over Ethernet · 128 KiB | fcstor007 | 383 | 3518 | 144.7 | 135.7 | 83.9% | 864 |
| TCP over Ethernet · 1 MiB | fcstor007 | 337 | 255 | 263.4 | 253.6 | 48.7% | 3,797 |
| TCP over Ethernet · 2 MiB | fcstor007 | 358 | 244 | 392.4 | 381.4 | 29.9% | 5,097 |
| Native RDMA · 128 KiB | fcstor007 | 303 | 4680 | 139.1 | 130.9 | 87.4% | 899 |
| Native RDMA · 1 MiB | fcstor007 | 213 | 4332 | 248.2 | 238.4 | 91.8% | 4,029 |
| Native RDMA · 2 MiB | fcstor007 | 203 | 513 | 323.8 | 313.3 | 40.3% | 6,176 |
| TCP over Ethernet · 128 KiB · inline | fcstor007 | 370 | 2683 | 132.8 | 123.4 | 79.8% | 941 |
| Native RDMA · 128 KiB · inline | fcstor007 | 307 | 3991 | 129.1 | 120.4 | 84.5% | 968 |
| TCP over IPoIB · 128 KiB | fcstor007 | 347 | 4679 | 147.0 | 138.1 | 86.0% | 850 |
| TCP over Ethernet · 1 MiB · repeat | fcstor007 | 284 | 309 | 268.0 | 257.7 | 49.5% | 3,731 |
| TCP over IPoIB · 1 MiB | fcstor007 | 304 | 4388 | 270.6 | 260.8 | 93.4% | 3,696 |

Each row shows the member with the highest mean guard hold over three repetitions. Status includes the call to check ticket authority. Wait includes setting up the session path and waiting for the mutex. Store is inside the guard and includes any writer-thread wait. Guard busy divides summed guard time by the three IOR write durations. The ceiling is chunk bytes divided by mean guard time with zero idle time, one upload per chunk and unchanged service cost. It is conditional, especially where extra uploads occurred.

## What this establishes

The original data path is sufficient to explain why faster metadata alone would miss 2 GB/s at the measured service costs. The existing metadata engine and Raft can support more than 2 GB/s on this sequential workload when each request carries more data. The experiment also reduced the number of tickets, checks and mapping updates per GiB. It cannot establish that the same engine would sustain 15,259 small-chunk admissions per second, or that it contributes zero latency. The original 25 Gb/s path has a separate bandwidth constraint.

The practical next step is to evaluate 1 MiB data chunks for large sequential writes. An alternative at 128 KiB would need to overlap stores safely. The K340 first-write optimization in `src/server/store_nvme.c:5–12` relies on serialization of retries. Any such change must preserve same-slot ordering and session and stream fencing. Keep the 128 KiB default until recovery, small writes, memory limits, rebuilds and mixed workloads have been tested. The 2 MiB results argue against increasing the default indiscriminately.

[Methods, checks and retained paths](method.md) · [All 33 writes](writes.csv) · [Member measurements](members.csv) · [Build generator](trial.py) · [Offline check](check.py)
