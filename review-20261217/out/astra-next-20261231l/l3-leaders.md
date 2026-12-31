# L3 · One leader or two

**On devel, one leader was 47.77% faster than two, a difference of 1,316.90 creates/s.**

| Cell | Leader of group 0 / group 2 | Creates/s in sum on devel | Creates/s in K3 | Median create on devel, ms |
| --- | --- | --- | --- | --- |
| S | 1 / 1 | 4,073.91 | 3,806.37 | 10.642 |
| T | 1 / 2 | 2,757.01 | 3,049.56 | 14.767 |

S has one leader for both groups. T has a different leader for each. The difference uses T as the denominator. [K3](../astra-next-20261230k/k3-leaders.md) ran T then S and found a 24.82% advantage for S. Devel ran S then T. I checked both K3 rates against the saved writer times.

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. K3 also ran alongside E0 holds. L1 and L2 had finished and their cluster was down before L3. All members were processes on one physical host. One timing per placement cannot isolate run order or load from engine changes.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the new binaries built from this tree. Groups 0 and 2 initially elected members 1 and 3. Before either timing I moved group 2 to member 1 to establish S and waited for all three members to agree. After S's four mounts detached, I moved group 2 from member 1 to member 2 once. All three members named the new leader at poll 1. Group 0 stayed with member 1. The leader and term for each group agreed at both ends of each cell.

A preparation mount created one fresh directory per writer per cell and detached. Four untraced mounts each ran 12 writers. Each mount contributed 10,000 exclusive empty-file creates with immediate close. I divided 40,000 by the time from earliest open to last close across the four mounts on one monotonic clock. The median pools all 40,000 open-through-close times.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextl/series.py leaders >nextl/leaders.log 2>&1
```

The controller read these three statuses before timing, after each transfer and around each cell. The transfer commands appear in execution order. Targets are one-based node IDs. The raw leader field uses a zero-based Raft ID.

```sh
/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt raft-status 10.1.223.66:24360
/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt raft-status 10.1.223.66:24361
/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt raft-status 10.1.223.66:24362
/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt raft-step-down 10.1.223.66:24362 2 1
/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l/efs-mgmt raft-step-down 10.1.223.66:24360 2 2
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl
python3 -B report3.py --publish
```
