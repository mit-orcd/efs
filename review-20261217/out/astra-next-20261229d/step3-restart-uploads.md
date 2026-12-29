# D3 · Upload after restart, K391

**On the shared hosts, 1.0.2 showed a 9.10% lower untraced median rate after restart at one store with zero observed access calls, and the gap did not grow at 12 stores, where the median fell 7.61%.**

EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012 and one `efs-fuse` mount at a time on fstor007. Both hosts shared through tracker activity `cluster`, normal login `erbmi1`, TCP. One application thread. Every measurement below uses this configuration. All 12 requested slots 01–12 were mounted and writable. The single-store runs used 01. The other cases used all 12 in numeric order for each of the three members. Each member had an 8 GiB quota.

## Untraced uploads · shared hosts

The five pass columns are MiB/s with no tracer or RPC profiler. Each pass opened an exclusive new file, made 4,096 checked 64 KiB writes, called fsync once, closed the descriptor and checked that the file was 256 MiB. Throughput includes open through close. The write median is the median elapsed time around the individual `write` calls pooled over the five passes, 20,480 values per row. It excludes fsync and close.

| Stores | State | 1 | 2 | 3 | 4 | 5 | Median MiB/s | Median write ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | First start | 221.57 | 232.82 | 197.53 | 212.73 | 217.18 | 217.18 | 0.044713 |
| 1 | Restart | 196.76 | 195.01 | 237.53 | 198.99 | 197.42 | 197.42 | 0.048173 |
| 12 | First start | 194.67 | 221.41 | 198.42 | 217.42 | 218.42 | 217.42 | 0.045689 |
| 12 | Restart | 225.38 | 183.64 | 195.66 | 231.02 | 200.88 | 200.88 | 0.045278 |

For each store count the order was first start 1, restart 1, first start 2, restart 2, continuing through pair 5, then one additional pair for syscall summaries. I used separate fresh store sets for each pass to start each upload from an empty namespace, keeping only one three-member cluster and one mount active at once. For a restart I brought all members up healthy, stopped those three normally and restarted them on the same stores before launching the client. The first-start case uploaded without an intervening stop.

### Paired elapsed time · shared hosts, untraced

Milliseconds for the restarted upload minus milliseconds for the preceding first start. Positive means slower after restart. The last column compares the two median rates, which need not give the median paired time difference.

| Stores | 1 | 2 | 3 | 4 | 5 | Median paired Δ ms | Change in median MiB/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | +145.66 | +213.20 | -218.22 | +83.14 | +117.97 | +117.97 | -9.10% |
| 12 | -179.19 | +237.79 | +18.23 | -69.30 | +102.36 | +18.23 | -7.61% |

Four of the five one-store restarts and three of the five 12-store restarts took longer than the preceding first start. At one store the median paired difference was +117.97 ms per 256 MiB. At 12 it was +18.23 ms, with individual differences ranging from −179.19 to +237.79 ms. Both 12-store restarts that were faster had the two metadata leaders on the same member. The pairs are descriptive. With five shared-host pairs and varying leader placement, the experiment cannot isolate an intrinsic restart penalty or assign it to a syscall. The one-store result does show a gap in the absence of a store search, and there is no evidence here of an additional penalty growing with the store count.

### Metadata leaders in each pass

Each cell is group 0 leader / group 2 leader. Start and end snapshots agreed in all passes. Columns 1–5 match the shared-host untraced uploads above. The last column is the separate strace pass.

| Stores | State | 1 | 2 | 3 | 4 | 5 | Summary |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | First start | 1/2 | 3/3 | 2/3 | 3/1 | 1/3 | 1/3 |
| 1 | Restart | 1/3 | 2/3 | 1/1 | 2/3 | 2/3 | 1/3 |
| 12 | First start | 1/3 | 1/3 | 1/3 | 1/2 | 1/2 | 1/1 |
| 12 | Restart | 1/1 | 3/2 | 2/1 | 1/1 | 3/1 | 2/2 |

## Member 1 · one separate count pass per case

```sh
strace -f -c -o totals.txt -p "$member1_pid"
```

Only the syscall summary was collected. The top six are ranked by the reported seconds. The seconds are the values printed by `strace -c -f`, divided by the new piece count. They aggregate across threads and include the attachment interval. For example, the first one-store summary reports 352.116226 s while the traced operation window lasted about 6.57 s. These totals cannot be interpreted as elapsed upload time, CPU demand or a latency decomposition. There are no traced rates. Each denominator is 2,048 new member-1 pieces from the before/after inventory of `data/exports` across all its stores. All 24 uploads produced the expected file size and member-1 piece count.

| Stores | State | Rank | Syscall | % time | Calls | Calls/piece | Seconds/piece |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | First start | 1 | `recvfrom` | 69.73% | 145,771 | 71.17725 | 0.119895693 |
| 1 | First start | 2 | `futex` | 24.30% | 73,550 | 35.91309 | 0.041783078 |
| 1 | First start | 3 | `clock_nanosleep` | 3.37% | 1,059 | 0.51709 | 0.005787008 |
| 1 | First start | 4 | `poll` | 1.46% | 9,787 | 4.77881 | 0.002514500 |
| 1 | First start | 5 | `writev` | 0.37% | 54,656 | 26.68750 | 0.000630000 |
| 1 | First start | 6 | `restart_syscall` | 0.28% | 12 | 0.00586 | 0.000478163 |
| 1 | Restart | 1 | `recvfrom` | 69.69% | 146,916 | 71.73633 | 0.120111672 |
| 1 | Restart | 2 | `futex` | 24.55% | 74,710 | 36.47949 | 0.042308473 |
| 1 | Restart | 3 | `clock_nanosleep` | 3.34% | 979 | 0.47803 | 0.005757510 |
| 1 | Restart | 4 | `poll` | 1.47% | 10,350 | 5.05371 | 0.002535687 |
| 1 | Restart | 5 | `writev` | 0.36% | 55,147 | 26.92725 | 0.000613933 |
| 1 | Restart | 6 | `setsockopt` | 0.18% | 35,042 | 17.11035 | 0.000315546 |
| 12 | First start | 1 | `recvfrom` | 54.55% | 160,713 | 78.47314 | 0.090985700 |
| 12 | First start | 2 | `futex` | 39.00% | 96,124 | 46.93555 | 0.065045863 |
| 12 | First start | 3 | `clock_nanosleep` | 4.00% | 1,026 | 0.50098 | 0.006670352 |
| 12 | First start | 4 | `poll` | 1.50% | 11,492 | 5.61133 | 0.002495644 |
| 12 | First start | 5 | `writev` | 0.42% | 62,388 | 30.46289 | 0.000705730 |
| 12 | First start | 6 | `setsockopt` | 0.17% | 29,716 | 14.50977 | 0.000282274 |
| 12 | Restart | 1 | `futex` | 64.94% | 33,196 | 16.20898 | 0.032892610 |
| 12 | Restart | 2 | `recvfrom` | 27.29% | 30,547 | 14.91553 | 0.013820311 |
| 12 | Restart | 3 | `clock_nanosleep` | 4.38% | 277 | 0.13525 | 0.002216333 |
| 12 | Restart | 4 | `poll` | 1.93% | 1,686 | 0.82324 | 0.000977224 |
| 12 | Restart | 5 | `restart_syscall` | 0.31% | 22 | 0.01074 | 0.000157961 |
| 12 | Restart | 6 | `access` | 0.26% | 24,576 | 12.00000 | 0.000133010 |

At one store, member 1 led group 0 in both count passes. The combined shares of recvfrom and futex were 94.03% and 94.24%. At 12 stores, member 1 led both metadata groups on first start and neither on restart. Its recvfrom count changed from 78.47 to 14.92 per piece. Its futex count also fell, from 46.94 to 16.21 per piece, even as its share of total reported seconds grew. The different roles and the effect of tracing prevent attributing that shift to restart alone.

### Store checks, including cases outside the top six

| Stores | State | Member 1 PID | New pieces | access calls | Calls/piece | Seconds/piece |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | First start | 3411951 | 2048 | 0 | 0.00000 | 0.000000000 |
| 1 | Restart | 3413115 | 2048 | 0 | 0.00000 | 0.000000000 |
| 12 | First start | 3424690 | 2048 | 0 | 0.00000 | 0.000000000 |
| 12 | Restart | 3425941 | 2048 | 24,576 | 12.00000 | 0.000133010 |

The summary has no paths. The access row counts every access on that member, so it cannot by itself attribute each call to a new piece. Package C measured elapsed time under `-T` at four and eight stores. Those durations and the present summary seconds were obtained with different timing modes. Neither measures the time that removing a check would save on the untraced upload’s critical path.

## Reproduce

See [paths.md](paths.md) for setup, ports and paths. `python3 -Bu nextd/uploads.py` runs the 24 upload cases in the order above. `fresh1p1` is the first untraced one-store first start, and `restart12p6` the 12-store restart summary. The client retains `results.jsonl` and, where untraced, `latency.json` in nanoseconds. The server retains `member.jsonl`, the before, after and new-piece inventories, and `totals.txt` for each sixth pass.
