# K260 · Mounted sequential writes and REPORT waits

[Row K260](../k/K260.md) · [Alpha 1.1 performance design](../alpha-1.1-performance-design.md) · Dec 21, 2026 · tracker #683

Client fcstor004, members fcstor003/006/007, stock devel `65d80c3478ad853f107952f3781f1f61587225cd`, private observer client `5efa5bbaa5852972ea7a599eef9d6d9a73be9539`, libfuse 3.18.3. The mount seeded fcstor003. Metadata leaders were fcstor003 (group 0) and fcstor007 (group 2) throughout. Each member used one XFS NVMe, respectively `/data1/14` on nvme13n1, `/data1/14` on nvme10n1 and `/data1/13` on nvme5n1. RDMA used mlx5_2 with no post-setup TCP bytes or violations in the captured counters.

| Transport | 1 MiB writes, MiB/s | 128 KiB writes, MiB/s |
|---|---:|---:|
| TCP | 437.33 [425.92–564.07] | 282.75 [275.25–315.97] |
| RDMA | 358.66 [317.42–551.85] | 194.40 [191.56–202.96] |

These are plain stock medians [min–max], three runs per cell. The 1 MiB rates were about 10–13% of the same hosts' K339 direct-drive write+fdatasync medians. K339 used 8 GiB direct I/O. K260 used 10 GiB buffered writes and final fsync. Place the observed slower RDMA results at both block sizes beside [K427](../k/K427.md). TCP ran first. The comparison includes elapsed-time and run-to-run effects, so transport causality is unresolved.

## Foreground waits

All six full-size 1 MiB observer runs matched all 10,240 writes per run to FUSE callbacks by accepted byte range and time, with zero dropped spans. The combined inode-predicate, condition-wait and mutex-reacquisition interval totaled 6.304–8.547 s per TCP run and 9.365–10.271 s per RDMA run. A uniquely observed REPORT slot holder overlapped up to 6.298–8.542 s and 9.359–10.265 s, respectively. Two RDMA waits had no identifiable holder. Lifetime overlap bounds the possible contribution of the observed holder and leaves wake and reacquisition time unresolved.

Dirty occupancy at full-store acceptance stayed at or below about 4.13 MiB against a 128 MiB soft reclaim threshold. No inline reclaim flush was observed in these six runs. The measured foreground stalls concentrate at publication admission, with little time in cache insertion or buffer admission. Carry the REPORT hold into the 1.1 write-path design beside the PUT ticket wait. No change or option choice was tested.

## Method and limits

An in-process deterministic random buffer supplied each write. Each run created an exclusive new file, wrote 10 GiB, fsynced and closed, then verified all bytes through an independent mount outside the timed window. Three 1 MiB repetitions alternated plain stock, stock with strace and private observer with strace. The tracing command was `strace -ttt -T -yy -s 0 -e trace=openat,write,fsync,close`. The observer records allocation and release of REPORT generations; the join uses the next traced syscall entry as a conservative callback time boundary and uses `-T` for syscall latency. Tracing and instrumentation materially changed throughput. The rate table uses plain stock only.

All 24 successful full-size runs and six separate 1 GiB diagnostics passed peer byte comparison. The first 10 GiB TCP 128 KiB stock trace expired at the existing 105 s deadline (rc 124). Other full-size 128 KiB trace arms, restart durability and injected failures were NOTRUN. The short diagnostics do not substitute for full-size trace evidence. All four hosts were released after normal teardown. Logs, retained paths and reproducer are recorded in tracker #683 reply 3971 and the sol-space report `k260-measurements.md`.
