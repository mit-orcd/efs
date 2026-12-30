# G1 · Throughput and member CPU

**Throughput levelled off at four mounts.** Four to eight was the first doubling below 20% growth, with a 1.3% decrease. The two leaders each used about two cores at eight mounts, and the busiest thread observed at both endpoints used 0.353 of a core.

| Mounts | Creates/s in sum | Creates/s per mount, low–high | Mean ms/create | CPU s/wall s, member 1 | Member 2 | Member 3 | Leader, group 0 / group 2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1,114.19 | 1,114.19–1,114.19 | 10.674 | 0.885 | 0.888 | 0.355 | 1/2 |
| 2 | 1,912.08 | 956.04–967.07 | 12.352 | 1.320 | 1.333 | 0.479 | 1/2 |
| 4 | 3,032.86 | 758.22–763.29 | 15.669 | 1.967 | 1.988 | 0.653 | 1/2 |
| 8 | 2,993.41 | 374.18–375.33 | 31.733 | 2.027 | 2.036 | 0.686 | 1/2 |

Combined throughput grew 71.6% and 58.6% on the first two doublings. Mean open-through-close time more than doubled from four to eight mounts. Members 1 and 2 exceeded 0.9 CPU seconds per wall second at two, four and eight mounts. Member 3 stayed below 0.9. These shared-host observations establish where this configuration levelled off. They cannot establish a CPU bottleneck or an absolute server limit.

## Busiest observed thread per member, CPU seconds per wall second

| Mounts | Member 1 | Member 2 | Member 3 |
| --- | --- | --- | --- |
| 1 | 0.130 | 0.131 | 0.095 |
| 2 | 0.212 | 0.211 | 0.161 |
| 4 | 0.324 | 0.330 | 0.253 |
| 8 | 0.353 | 0.349 | 0.271 |

I matched thread IDs and start ticks at both endpoints. No thread from the first reading was missing at the second. For threads seen only at the end, the highest lifetime CPU divided by the full run interval was 0.019. These readings cannot identify threads born and gone between endpoints or short bursts within a run.

## CPU readings

| Mounts | Member | PID | Ticks/s | Wall s | User ticks | System ticks | Tasks before | Tasks after | New tasks | Busiest TID | Name | CPU s/wall s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | 3775598 | 100 | 8.9825 | 245 | 550 | 48 | 97 | 49 | 3775619 | efsd | 0.130 |
| 1 | 2 | 3775631 | 100 | 8.9826 | 246 | 552 | 39 | 87 | 48 | 3775737 | efsd | 0.131 |
| 1 | 3 | 3775632 | 100 | 8.9826 | 83 | 236 | 46 | 47 | 1 | 3775752 | efsd | 0.095 |
| 2 | 1 | 3775598 | 100 | 10.4966 | 461 | 925 | 66 | 145 | 79 | 3775619 | efsd | 0.212 |
| 2 | 2 | 3775631 | 100 | 10.4966 | 457 | 942 | 59 | 136 | 77 | 3775737 | efsd | 0.211 |
| 2 | 3 | 3775632 | 100 | 10.4967 | 157 | 346 | 48 | 48 | 0 | 3775752 | efsd | 0.161 |
| 4 | 1 | 3775598 | 100 | 13.2005 | 876 | 1720 | 85 | 294 | 209 | 3775619 | efsd | 0.324 |
| 4 | 2 | 3775631 | 100 | 13.2006 | 914 | 1710 | 76 | 302 | 226 | 3775737 | efsd | 0.330 |
| 4 | 3 | 3775632 | 100 | 13.2007 | 312 | 550 | 50 | 50 | 0 | 3775752 | efsd | 0.253 |
| 8 | 1 | 3775598 | 100 | 26.7604 | 1878 | 3547 | 88 | 592 | 504 | 3775619 | efsd | 0.353 |
| 8 | 2 | 3775631 | 100 | 26.7606 | 1889 | 3560 | 80 | 584 | 504 | 3775737 | efsd | 0.349 |
| 8 | 3 | 3775632 | 100 | 26.7607 | 708 | 1127 | 54 | 54 | 0 | 3775752 | efsd | 0.271 |

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F. Ports 24240–24242. One fresh cluster served the four cases in order. The preparation mount made fresh directories outside the timed intervals. Each measured mount had 12 native threads, one directory each, and 10,000 successful empty creates in total. Counters, mount timers and external tracing were off. F's 42.083 ms was retained as the reference without repeating the 48-writer anchor. G1 used 12 writers per mount. G2 started separately near the end of G1.

Each process opened its directory descriptors and prepared threads before release. The rate in sum uses all completions over the interval from the earliest start to the last close on the common client monotonic clock. Per-mount rates use each mount's interval. The mean is the arithmetic mean over all individual exclusive openat and close pairs. Empty creates used distinct names and no file data.

The server supervisor sampled its own three children immediately before releasing the writers and upon completion. For each process, subtract fields 14 and 15 of `/proc/<pid>/stat` across the interval, sum the two differences and divide by `SC_CLK_TCK` and that process's elapsed monotonic seconds. Thread snapshots surrounded those readings using `/proc/<pid>/task/<tid>/stat`. Leadership was read before and after each case with `efs-mgmt raft-status` on all three members. All endpoints agreed. The client and server intervals differ slightly because the CPU readings bracket the control messages and writer process exits.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextg/series.py members >nextg/members.log 2>&1
```

The client ran `gcc -O2 -std=gnu11 -pthread writers.c -o writers`. The exact invocations, arguments and environment are in the saved `stage-client` script. The server's per-case `-start.report.json` and `-end.report.json` contain the raw readings. The client saved all `.pairs` and `results.jsonl`. The local report command was `python3 -B nextg/report1.py`.
