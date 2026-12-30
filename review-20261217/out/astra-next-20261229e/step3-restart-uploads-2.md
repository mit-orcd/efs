# E3 · Upload after restart with both leaders on member 1

**No difference shown outside the scatter of the pairs.** Only pairs 3 and 4 qualified in both states. Their 256 MiB uploads took 0.58 and 15.13 ms longer after restart. The first-start times for these two pairs were already 17.27 ms apart. With only two complete pairs, the comparison cannot rule out a small restart cost.

The extra write time in both pairs was in writes 257–4,096. A shorter fsync offset nearly all of it in pair 3 and part of it in pair 4. The first 256 writes show no consistent restart penalty.

All figures use EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three private members on fcstor012, one private efs-fuse mount at a time on fstor007, TCP, normal user `erbmi1`. Both hosts shared under tracker activity `cluster`. Paths and binary identities are in [paths.md](paths.md). This step used the normal binaries. Each pass had one application thread and one store per member, 8 GiB quota per member, no tracer and no RPC profiler. Member and mount paths, including unused attempts, are in the inventory.

## Throughput including open, fsync and close

| Pair | First start MiB/s | Restart MiB/s | Leaders (0/2) |
| --- | --- | --- | --- |
| 1 | NOTRUN · election limit | NOTRUN · election limit | Neither admitted |
| 2 | 243.641 | NOTRUN · election limit | 1/1 for admitted passes |
| 3 | 241.892 | 241.759 | 1/1 for admitted passes |
| 4 | 238.009 | 234.707 | 1/1 for admitted passes |
| 5 | 239.662 | NOTRUN · election limit | 1/1 for admitted passes |

Of the ten scheduled passes, 6 qualified and 4 were excluded. 2 of five pairs have both observations. NOTRUN means the required 1/1 placement did not occur on the initial check or the five permitted additional starts. A skipped pass wrote no upload. Single qualifying passes remain visible but are excluded from paired differences.

## Time in each part of the upload

| State | Median ms of writes 1–256 | Median ms of writes 257–4,096 | fsync ms | close ms |
| --- | --- | --- | --- | --- |
| First start (4 passes) | 0.124082 | 0.045879 | 653.561203 | 0.085394 |
| Restart (2 passes) | 0.122694 | 0.063847 | 626.756557 | 0.097627 |

Each admitted pass created an exclusive file, wrote the same 64 KiB block 4,096 times, called fsync once and closed the file. I checked every write length and verified the final 256 MiB size. Per-state write medians pool the first 256 and remaining 3,840 elapsed times separately over admitted passes. The two final columns give medians across admitted passes, one value per pass. These include any unpaired passes. Raw elapsed nanoseconds for every write are in the corresponding client `latency.json`.

## Paired time differences in ms

| Pair | Total | Writes 1–256 | Writes 257–4,096 | fsync | close |
| --- | --- | --- | --- | --- | --- |
| 3 | +0.582 | -0.950 | +47.684 | -47.565 | +0.060 |
| 4 | +15.133 | +0.372 | +24.202 | -7.861 | -0.009 |

Restart minus first start, with positive values indicating more time after restart. The write columns here use sums, so a small number of long writes are visible even where the medians barely change. Total also includes open and the application loop outside the individual timers.

## Election checks

| Pair | State | First port | Starts checked | Leadership sequence (0/2) |
| --- | --- | --- | --- | --- |
| 1 | First start | 24220 | 6 | 1/2, 1/3, 1/3, 3/2, 1/3, 1/3 |
| 1 | Restart | 24225 | 6 | 2/2, 2/3, 2/1, 1/2, 1/3, 3/2 |
| 2 | First start | 24230 | 5 | 1/2, 2/1, 1/3, 1/3, 1/1 |
| 2 | Restart | 24235 | 6 | 3/1, 2/3, 3/1, 1/3, 2/2, 2/2 |
| 3 | First start | 24240 | 1 | 1/1 |
| 3 | Restart | 24245 | 5 | 2/1, 2/3, 3/1, 3/1, 1/1 |
| 4 | First start | 24250 | 1 | 1/1 |
| 4 | Restart | 24255 | 6 | 2/3, 1/3, 3/3, 3/3, 1/2, 1/1 |
| 5 | First start | 24260 | 3 | 1/3, 1/2, 1/1 |
| 5 | Restart | 24265 | 6 | 3/3, 1/2, 2/1, 2/1, 3/3, 1/2 |

Pairs alternated first start and restart. As in D3, the two states used independent stores. A first-start attempt always began with a new set of stores. Starting the same stores again would have changed the state being tested. Restart passes started a fresh cluster, shut it down normally, then reopened that set on each attempt. Every rejected election was followed by normal member shutdown. I checked the leaders from all three members before mounting, again before the first open and after close. Both groups remained on member 1 at all three checks for every admitted pass. No extra uploads were made to improve the comparison.
