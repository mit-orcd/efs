# K3 · Reverse the leadership order

**One leader was faster in both orders, with +756.81 creates/s (+24.82%) in K3, T then S, and +816.76 creates/s (+26.92%) in J3c, S then T.**

| Cell | Order in this run | Leader of group 0 / group 2 | Creates/s in sum | Median create, ms | 99th percentile, ms |
| --- | --- | --- | --- | --- | --- |
| T (K3) | 1 | 1 / 2 | 3,049.56 | 14.537 | 35.185 |
| S (K3) | 2 | 1 / 1 | 3,806.37 | 11.508 | 26.762 |
| S (J3c) | 1 | 1 / 1 | 3,850.35 | 11.374 | 25.994 |
| T (J3c) | 2 | 1 / 2 | 3,033.59 | 14.651 | 33.383 |

S has one leader for both groups. T has a different leader for each. The changes are S minus T, with T as the percentage denominator in each run. I copied [J3c](../astra-next-20261230j/j3-one-create.md) and checked both rows against its 80,000 retained timing records.

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. J3c also ran alongside E0 holds. K1 and K2 had finished and their cluster was down before K3. Each order has one observation per placement. Both placements keep all three member processes on the same physical server. This comparison cannot by itself identify a cause or separate host load from differences between runs.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through J. I used a fresh cluster for this comparison. The fresh cluster already had two different leaders, so T required no setup transfer. After T’s mounts detached I moved group 2 from member 2 to member 1 once. All three status readings agreed on the new leader at poll 1. Group 0 stayed with member 1 during both cells. I checked each group's leader and term at both ends of each timed interval.

A preparation mount created one fresh directory per writer per cell and detached. I started four untraced mounts per placement and released four ready processes with 12 writers each. Each mount contributed 10,000 exclusive empty-file creates with immediate close. I divided 40,000 by the time from the earliest open to the latest close across all four mounts, using one monotonic clock on fstor007. Each latency is open through close. The median averages the middle two of 40,000 values and the 99th percentile uses rank 39,600.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextk/series.py leaders >nextk/leaders.log 2>&1
```

The controller read these three statuses before timing, after transfers and around each cell. The transfer commands appear below in execution order. The target is the one-based node ID. Status and transfer output can also show the zero-based Raft ID. See [paths.md](paths.md) for raw readings and writer records.

```sh
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24340
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24341
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24342
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-step-down 10.1.223.66:24341 2 1
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk
python3 -B report3.py --publish
```
