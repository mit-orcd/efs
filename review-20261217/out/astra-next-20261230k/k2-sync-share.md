# K2 · Member sync time per create

**The group 0 leader accumulated 10.299 ms of sync calls per create and member 3 accumulated 9.100 ms, but the portion inside J3a’s 2.954 ms submit is NOTRUN because the two summaries contain no request boundaries.**

| Member | Role for group 0 / group 2 | Sync calls | Sync calls per create | Mean ms per sync call | Summed sync ms per create |
| --- | --- | --- | --- | --- | --- |
| 1 | leader / follower | 119,409 | 11.9409 | 0.862501 | 10.299044 |
| 3 | follower / follower | 103,504 | 10.3504 | 0.879175 | 9.099810 |

**Rate** — 106.50 creates/s in 93.900 s with both member traces, beside [J2’s 160.32 creates/s](../astra-next-20261230j/j2-one-mount.md) untraced (-33.57% in this run).

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. K1 had detached its timed mount. The two K2 tracers ran simultaneously on separate members. K3 had yet to start. Groups 0 and 2 remained on members 1 and 2 at both boundaries, at terms 1 and 1.

## What the totals cover

| Member | Call | Calls | Summed ms | Errors |
| --- | --- | --- | --- | --- |
| 1 | fsync | 311 | 599.427 | 0 |
| 1 | fdatasync | 119,018 | 102,387.034 | 0 |
| 1 | sync_file_range | 80 | 3.976 | 0 |
| 3 | fsync | 319 | 757.570 | 0 |
| 3 | fdatasync | 103,105 | 90,237.482 | 0 |
| 3 | sync_file_range | 80 | 3.052 | 0 |

Each `-f -c -w` summary adds elapsed time across all traced threads of one member. Calls can overlap within and across members. They cover the whole create and close workload, the short interval before and after the writer while attaching and detaching, and background work. K1 also shows why a submit is only one part of the workload. In [J3a](../astra-next-20261230j/j3-one-create.md), 2.954 ms was the median for submits to member 2, the group 2 leader. The requested K2 targets were members 1 and 3, and K2 had no mount helper to identify each submit. Dividing either sum by that median would mix populations and cannot measure a fraction of a submit.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through J. I reused K1's three members and ran a new plain mount with no timing helper. One writer made 10,000 new empty files in a fresh directory and closed each immediately. I read `raft-status` on each member before the traces and after they detached. The two target processes were my verified children. The controller checked attachment to all threads before releasing the writer barrier, then detached after the writer finished. The first tracer was ready 0.254 s before the second. The totals include this difference in coverage. Its bracket was 02:02:38.479928–02:04:12.423767 UTC on 31 December 2026. Rate uses the writer's first open through last close. I checked the individual syscall rows against each summary total. Means use total milliseconds divided by calls, and per-create values divide by 10,000.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextk/series.py single >nextk/single.log 2>&1
```

The private member commands on fcstor012 are below. Status was read at both boundaries. The two tracer commands ran concurrently. [paths.md](paths.md) links the raw summaries, command records and full leadership readings.

```sh
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24330
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24331
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24332
strace -f -c -w -e trace=fsync,fdatasync,sync_file_range -o /data1/06/astra-k-single-20261230k/sync-n1.summary -p 4183978
strace -f -c -w -e trace=fsync,fdatasync,sync_file_range -o /data1/06/astra-k-single-20261230k/sync-n3.summary -p 4184012
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk
python3 -B report2.py --publish
```
