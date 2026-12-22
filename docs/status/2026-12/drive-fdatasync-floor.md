# Physical append and fdatasync floor

A single append stream delivered 3,621 to 3,822 synced records/s on
the tested fcstor008 XFS NVMe. Two streams on one drive each sustained
about half the solo rate (50% for 512 B and 4 KiB, 53% for 64 KiB).
Their aggregate was 1.00–1.05× solo. Splitting across two drives
restored about the solo rate per stream and gave 1.99–2.01× aggregate.
Keep-size preallocation made no material difference to the solo rate.
[Tracker evidence #689, reply 4249](http://127.0.0.1:8765/ui/board/689).

## Results

Each rate or latency cell gives the median [min, max] across three repeats.
The latency cells summarize the per-run nearest-rank percentiles.
The cycle rate includes both pwrite and fdatasync. The latency columns
measure fdatasync alone. Stream 1 used nvme11n1. Stream 2 used nvme11n1
in the same-drive arm and nvme13n1 in the split-drive arm.

Record (B) | Arm | Stream / device | Syncs/s | p50 ms | p99 ms
---:|---|---|---:|---:|---:
512 | one | 1 / nvme11n1 | 3822 [3819, 3822] | 0.258 [0.258, 0.258] | 0.263 [0.263, 0.263]
512 | one-prealloc | 1 / nvme11n1 | 3823 [3823, 3823] | 0.258 [0.258, 0.258] | 0.263 [0.263, 0.263]
512 | same-drive | 1 / nvme11n1 | 1912 [1897, 1913] | 0.518 [0.518, 0.519] | 0.525 [0.525, 0.653]
512 | same-drive | 2 / nvme11n1 | 1912 [1898, 1912] | 0.518 [0.518, 0.518] | 0.525 [0.525, 0.657]
512 | split-drive | 1 / nvme11n1 | 3813 [3811, 3816] | 0.257 [0.257, 0.257] | 0.263 [0.262, 0.271]
512 | split-drive | 2 / nvme13n1 | 3875 [3874, 3876] | 0.254 [0.254, 0.254] | 0.260 [0.260, 0.260]
4,096 | one | 1 / nvme11n1 | 3818 [3798, 3820] | 0.258 [0.257, 0.258] | 0.262 [0.262, 0.309]
4,096 | one-prealloc | 1 / nvme11n1 | 3820 [3802, 3821] | 0.257 [0.257, 0.257] | 0.262 [0.262, 0.306]
4,096 | same-drive | 1 / nvme11n1 | 1911 [1908, 1912] | 0.517 [0.516, 0.517] | 0.524 [0.524, 0.553]
4,096 | same-drive | 2 / nvme11n1 | 1912 [1908, 1912] | 0.517 [0.516, 0.517] | 0.524 [0.524, 0.555]
4,096 | split-drive | 1 / nvme11n1 | 3820 [3819, 3820] | 0.256 [0.256, 0.256] | 0.261 [0.261, 0.261]
4,096 | split-drive | 2 / nvme13n1 | 3876 [3874, 3877] | 0.252 [0.252, 0.252] | 0.258 [0.258, 0.259]
65,536 | one | 1 / nvme11n1 | 3621 [3590, 3646] | 0.255 [0.255, 0.255] | 0.261 [0.261, 0.261]
65,536 | one-prealloc | 1 / nvme11n1 | 3628 [3597, 3646] | 0.255 [0.255, 0.255] | 0.261 [0.261, 0.261]
65,536 | same-drive | 1 / nvme11n1 | 1909 [1909, 1910] | 0.497 [0.497, 0.500] | 0.513 [0.513, 0.515]
65,536 | same-drive | 2 / nvme11n1 | 1910 [1908, 1910] | 0.498 [0.497, 0.500] | 0.513 [0.512, 0.515]
65,536 | split-drive | 1 / nvme11n1 | 3577 [3570, 3581] | 0.254 [0.253, 0.254] | 0.262 [0.262, 0.262]
65,536 | split-drive | 2 / nvme13n1 | 3626 [3624, 3627] | 0.250 [0.249, 0.250] | 0.258 [0.258, 0.260]

The active drive completed about 3,619–3,820 block flushes/s with one
plain stream and 3,818–3,822 with two streams on one drive. Mean
kernel flush time was 0.202–0.224 ms for the solo cells and 0.243–0.245 ms
for the shared-drive cells. Counts and time came from same-window
`/proc/diskstats` device deltas. Block flushes and application sync
cycles measure different boundaries.

## Method and scope

The host was fcstor008 with an exclusive performance hold and Linux
`5.14.0-687.39.1.el9_8.x86_64`. The two KCD6XLUL7T68 NVMe drives had
distinct serials. XFS slot `/data1/12` was `/dev/nvme11n1`, serial
`12E0A05XTDU8`. Slot `/data1/13` was `/dev/nvme13n1`, serial
`91S0A08VTDU8`.

The Python runner opened an exclusive new file per stream. One cycle
was a buffered `os.pwrite` at the next consecutive offset followed by
`os.fdatasync`. Each cell initiated work for 10 s, then let the final
in-flight sync complete. Two-stream cells started both workers from a
common gate. For the preallocated solo arm, Linux `FALLOC_FL_KEEP_SIZE`
reserved 4 GiB while leaving EOF at zero. The other arms grew files on
demand. Three repeats used forward, reverse, forward placement order
and reversed size order in repeat 2. Setup syncs were outside timing.

The two-stream result is a drive-level reference for a colocated journal
and KV log. The roughly 2,700 flushes/s per drive in [#682](http://127.0.0.1:8765/ui/board/682)
is about 70% of the small-record block flush rate measured here. It is a
cross-run comparison, not a measurement of headroom on the #682 devices.
EFS, replication and commit throughput were **NOTRUN**. The measured
rates apply to these fcstor008 drives and workload.

All 36 cells completed and the final screen verified all 54 retained
files and their byte counts. The host hold was released. Data remains
under `/data1/12/k339-drive-sync-4230-01a29967` and
`/data1/13/k339-drive-sync-4230-01a29967`. The runner, scripts, and
screened preflight, study and final logs and exit codes remain under
`/tmp/efs/logs/k339-drive-sync-4230-01a29967`. The full measurement report
has SHA-256
`7b1fbcacb746f2cb89f289696fa720be6ff2a21cbbbc077c5b36f472977ca313`.

## Scripts (tracker 675)

Astra's scripts behind this page, committed as they were used; paths and run names inside belong to those runs. Not run again when they were committed.

- [`scripts/evidence/k339/k339-drive-fdatasync.py`](../../../scripts/evidence/k339/k339-drive-fdatasync.py)
