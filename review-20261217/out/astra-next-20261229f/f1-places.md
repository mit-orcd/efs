# F1 · What limits the 16 operation slots?

**One mount levelled off near 1,100 creates/s from 16 through 96 writers.** The sequence window accounted for 98.6% of observed refusals at eight writers. By 48 writers, no free slot accounted for 51.6%. Both limits mattered at high concurrency.

**A second mount raised combined throughput by 67.7%**, from 1,121.16 to 1,880.36 creates/s at the same 48 writers and 20,000 total creates.

## Version anchor

| Version | Writers | Directories | Creates | Mean ms/create | Difference from E |
| --- | --- | --- | --- | --- | --- |
| E · 1.0.2 | 48 | 48 | Trace-free subset of 20,000 | 42.34 | Reference |
| F · 1.0.3 | 48 | 48 | 20,000 | 42.083 | -0.61% |

The change is inside the requested 15% band. E's reference comes from [the earlier shared-host comparison](../astra-next-20261229e/step2-create-under-load.md), one mount on fstor007 and three members on fcstor012, TCP, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. It uses pairs wholly outside E's trace bracket. F's anchor used a fresh cluster with the counters and mount timer off for the entire run.

## One directory per writer, one mount

**The three count columns are refused attempts through the last printed sample.** The number of distinct requests that waited is NOTRUN. The counters have no identifier to deduplicate retries. Each failed take is assigned exactly one reason. The values below are lower bounds on attempts over the run.

| Writers | Creates/s | ms/create | Refused attempts (distinct requests NOTRUN) | No free place | Oldest sequence ≥16 behind, place free | Mean ms waited per create |
| --- | --- | --- | --- | --- | --- | --- |
| 8 | 888.84 | 8.963 | 2,498 | 35 | 2,463 | NOTRUN¹ |
| 16 | 1,147.94 | 13.807 | 196,074 | 59,916 | 136,158 | NOTRUN¹ |
| 32 | 1,097.69 | 28.779 | 589,346 | 285,000 | 304,346 | NOTRUN¹ |
| 48 | 1,121.16 | 41.937 | 902,027 | 465,365 | 436,662 | NOTRUN¹ |
| 96 | 1,113.39 | 84.398 | 1,407,883 | 748,776 | 659,107 | NOTRUN¹ |

¹ **NOTRUN** for all writer counts. The counter reports the oldest outstanding operation's age at refusal and its sampled maximum. Neither measures the waiting caller's wait, and there is no accumulated wait time.

## Two mounts, 24 writers each

| Mounts | Writers per mount | Creates per mount | Individual rates, creates/s | Sum of individual rates | Combined creates/s | Mean ms/create |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 48 | 20,000 | 1,121.16 | 1,121.16 | 1,121.16 | 41.937 |
| 2 | 24 | 10,000 | 940.18, 945.70 | 1,885.88 | 1,880.36 | 24.770 |

The rate gain uses total work divided by the common interval from the first open to the last close. The arithmetic sum is slightly higher because the mounts finished at different times.

## Counter check

| Mount log stem | Reports | Taken | No free place | Sequence window | No-free-place share |
| --- | --- | --- | --- | --- | --- |
| writers8-m0 | 22 | 57,559 | 35 | 2,463 | 1.4% |
| writers16-m0 | 18 | 58,850 | 59,916 | 136,158 | 30.6% |
| writers32-m0 | 19 | 59,416 | 285,000 | 304,346 | 48.4% |
| writers48-m0 | 18 | 57,318 | 465,365 | 436,662 | 51.6% |
| writers96-m0 | 18 | 56,806 | 748,776 | 659,107 | 53.2% |
| dual-m0 | 11 | 28,666 | 86,015 | 146,712 | 37.0% |
| dual-m1 | 11 | 28,788 | 85,245 | 148,334 | 36.5% |

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once. Ports 24280–24282 for the anchor and 24290–24292 for the writer sweep. F3 ran concurrently with the sweep on a separate cluster. The anchor ran first. The leaders for groups 0/2 were 2/1 in the anchor and 1/2 throughout the sweep and dual-mount comparison at both endpoints. There was no external tracer. The sweep used one fresh cluster and a new mount per case to start counters at zero. A separate preparation mount made the directories before the sweep. Each native thread used a preopened directory descriptor and distinct filenames. The mean is the sum of all individual monotonic openat-through-close times divided by the 20,000 successful creates. No data was written.

The mount checks for the presence of `EFS_OPID_STATS` on first use (I set it to `1`) and prints cumulative counters to stderr on refusal at most once per second, in `src/client/inode_rpc.c` `opid_take_locked` lines 444–495.

If no slot is free, the slot counter wins even when both conditions hold. Otherwise the sequence counter counts refusals when the next sequence is at least 16 beyond the oldest unresolved one. See `include/efs/opid.h` line 20, `src/client/client_internal.h` line 165 and `src/client/inode_rpc.c` `opid_take_locked` 469–491. The retry loop is in `opid_begin` 548–585. These are mount-wide attempts, including work associated with release. A quiet tail after the last print is unobserved. The raw lines are in the per-mount `.fuse.log` files.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextf/series.py anchor >nextf/anchor.log 2>&1
python3 -Bu nextf/series.py places >nextf/places.log 2>&1
```

The client built the native writer with `gcc -O2 -std=gnu11 -pthread writers.c -o writers`. The retained client `workload.py` passes `PAIRS` and `WHICH`, preopens one test directory per writer and releases all threads on a barrier. Individual timestamps remain in each `.pairs` file. The local table command was `python3 -B nextf/report1.py`.
