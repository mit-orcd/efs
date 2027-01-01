# M4 · More mounts

**The highest measured rate was 4,942 creates/s at eight mounts with one leader, and 2,682 creates/s at four with two leaders. In the eight-mount, one-leader run, member 1 led both groups and was busiest at 279.14% CPU across five samples.**

| Mounts | Writers in all | Creates/s in sum, one leader | Median ms | Creates/s in sum, two leaders | Median ms |
| --- | --- | --- | --- | --- | --- |
| 1 | 12 | 1,270.27 | 8.708 | 1,054.41 | 10.200 |
| 2 | 24 | 2,359.46 | 9.253 | 1,990.22 | 11.277 |
| 4 | 48 | 4,077.65 | 10.686 | 2,682.34 | 14.858 |
| 8 | 96 | 4,942.12 | 18.858 | 2,643.83 | 31.754 |
| 16 | 192 | 3,799.68 | 47.820 | 2,601.41 | 66.971 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. Going from eight to 16 mounts with one leader cut throughput by 23.1% while median create time rose from 18.86 to 47.82 ms. With two leaders, four through 16 mounts stayed within 3.1% of the four-mount rate.

## Eight mounts with one leader

| Process | Mean CPU % over the five samples |
| --- | --- |
| Member 1 (PID 303459) | 279.14 |
| Member 2 (PID 303492) | 48.14 |
| Member 3 (PID 303493) | 47.62 |
| Mount 1 (PID 1477067) | 17.12 |
| Mount 2 (PID 1477083) | 15.66 |
| Mount 3 (PID 1477099) | 18.30 |
| Mount 4 (PID 1477116) | 15.74 |
| Mount 5 (PID 1477132) | 17.12 |
| Mount 6 (PID 1477148) | 18.34 |
| Mount 7 (PID 1477164) | 16.96 |
| Mount 8 (PID 1477181) | 17.08 |

Each figure averages all five process readings as printed by top, with 100% representing one CPU. The 80,000 creates took 16.187 seconds. Five samples at five-second spacing span about 20 seconds, so the last interval included about four seconds after the creates finished. I kept every sample and left the mounts attached until sampling finished. Member 1 was the busiest process in each sample. Only the eight-mount, one-leader cell was sampled.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 2. I moved group 2 once to member 1 and waited for all three views to agree. I ran one, two, four, eight and 16 mounts in order with member 1 leading both groups. Then I transferred group 2 to member 2 and ran the same sequence once. The raft-status snapshots from all three members agreed on leaders and terms at both boundaries of each cell.

A plain preparation mount created the private writer directories and detached. Each cell used fresh plain mounts. Twelve threads per mount shared 10,000 exclusive empty creates and immediate closes, each thread in its own directory. All workers waited at barriers before the start signal. First starts on different mounts were no more than 0.433 ms apart. The rate divides total creates by the interval from first open to last close on fstor007. Medians pool open-through-close times across mounts. The two CPU samplers were restricted to the verified child PIDs on fcstor012 and fstor007 respectively.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm"
python3 -Bu run.py m4 >m4.log 2>&1
```

```sh
top -b -n 5 -d 5 -p 303459,303492,303493
top -b -n 5 -d 5 -p 1477067,1477083,1477099,1477116,1477132,1477148,1477164,1477181
python3 -B report4.py --publish
```
