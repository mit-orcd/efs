# M5 · Four hours on one mount

**Creates fell from 331.57/s in hour 1 to 259.85/s in hour 4, a 21.6% decline. Reported storage leveled off near 32 GiB per member while both live and cumulative file counts kept rising. Six minutes fell more than 20% below the mean, and the members logged Raft snapshots in three of those minutes.**

## Hourly rates

| Hour | Creates/s | Stat/s | Rename/s | Unlink/s | Slowest minute, creates/s | Fastest minute, creates/s |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 331.57 | 331.57 | 331.57 | 165.78 | 311.47 | 366.77 |
| 2 | 305.64 | 305.65 | 305.65 | 152.82 | 274.00 | 328.58 |
| 3 | 275.35 | 275.35 | 275.35 | 137.68 | 212.32 | 315.30 |
| 4 | 259.85 | 259.85 | 259.85 | 129.92 | 210.20 | 303.95 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. These are the observed rates over the full four hours. I measured all 240 minutes. A continuous 24-writer comparison is NOTRUN for 52 of them because at least one writer was inactive for part or all of the minute. The 188 minutes with all 24 writers still showed a decline. Their means by hour were 345.02, 304.93, 276.01 and 260.69 creates/s, based on 27, 45, 57 and 59 full minutes.

## Storage and file counts

| Minute | Store bytes, member 1 | Member 2 | Member 3 | Files present from counters | Files created to date |
| --- | --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 0 | 0 | 0 |
| 60 | 16,558,297,088 | 16,558,297,088 | 16,558,297,088 | 596,847 | 1,193,668 |
| 120 | 29,791,940,608 | 29,791,940,608 | 29,791,940,608 | 1,147,020 | 2,293,998 |
| 180 | 34,438,811,648 | 34,438,811,648 | 34,438,811,648 | 1,642,661 | 3,285,269 |
| 240 | 34,337,505,280 | 34,337,505,280 | 34,337,505,280 | 2,110,370 | 4,220,705 |

These are the exact `bytes: used=` counters from `efs-mgmt status`. By minute 150 each was about 32 GiB. In the last hour the reported bytes fell 0.29% while files present rose 28.47%. Both file counts grow in nearly fixed proportion because each writer removes every second file. This workload cannot separate those two effects, and neither count explains the late plateau. Member logs also show packing and reclamation activity.

## Ten-minute means

| Minutes | Creates/s | Mean active writers |
| --- | --- | --- |
| 1–10 | 352.12 | 24.00 |
| 11–20 | 342.40 | 24.00 |
| 21–30 | 335.02 | 23.70 |
| 31–40 | 323.74 | 23.00 |
| 41–50 | 320.46 | 23.00 |
| 51–60 | 315.70 | 23.00 |
| 61–70 | 306.44 | 23.00 |
| 71–80 | 311.02 | 23.84 |
| 81–90 | 311.79 | 24.00 |
| 91–100 | 311.23 | 24.00 |
| 101–110 | 299.53 | 24.00 |
| 111–120 | 293.87 | 24.00 |
| 121–130 | 287.98 | 24.00 |
| 131–140 | 278.45 | 24.00 |
| 141–150 | 274.85 | 24.00 |
| 151–160 | 275.00 | 24.00 |
| 161–170 | 269.79 | 23.97 |
| 171–180 | 266.05 | 24.00 |
| 181–190 | 272.97 | 24.00 |
| 191–200 | 255.11 | 24.00 |
| 201–210 | 252.22 | 24.00 |
| 211–220 | 265.66 | 24.00 |
| 221–230 | 259.64 | 24.00 |
| 231–240 | 253.47 | 23.86 |

## Slow minutes and member logs

The overall mean was 293.10 creates/s. I defined “far below” as less than 80% of this mean, or 234.48/s. Minute 240 includes the earlier stop of the continuation workers. The other five low minutes had all 24 writers.

| Minute | Start UTC | Creates/s | Below mean | Mean active writers | Member log observations |
| --- | --- | --- | --- | --- | --- |
| 132 | 2026-12-31 21:00:48 | 212.32 | 27.6% | 24.00 | Raft snapshot and 79 report-split lines |
| 195 | 2026-12-31 22:03:48 | 232.12 | 20.8% | 24.00 | KV compaction and garbage collection |
| 196 | 2026-12-31 22:04:48 | 229.07 | 21.8% | 24.00 | KV compaction and packing |
| 206 | 2026-12-31 22:14:48 | 219.48 | 25.1% | 24.00 | Raft snapshot and two report-busy lines |
| 213 | 2026-12-31 22:21:48 | 232.37 | 20.7% | 24.00 | KV compaction and 11 report-split lines |
| 240 | 2026-12-31 22:48:48 | 210.20 | 28.3% | 22.60 | Raft snapshot and 41 report-split lines |

Three examples from member 1, in minutes 132, 206 and 240 respectively, follow. Compaction appeared in all 240 minutes, and member 1 reported cumulative telemetry overflow. These records show concurrent events and cannot by themselves establish the cause of a slowdown.

```text
2026-12-31T21:00:49.479Z raft-host: apply-sleep us=25828 group=2 idx=17921736 applied=17921725
2026-12-31T22:15:13.067Z raft-snap: start group=2 incl=26693138
2026-12-31T22:49:36.157Z raft-snap: advance group=0 applied=30975064 elapsed_us=168628 rc=0
```

## Restart and file count

| Files expected | Files found | Members agree per efs-mgmt raft-status |
| --- | --- | --- |
| 2,110,370 | NOTRUN — status timed out before reattach | NOTRUN — restart ended before raft-status |

Across the 24 writer IDs, the run completed 4,220,705 creates and 2,110,335 unlinks including operations that finished just after the cutoff. Their difference agrees with the expected count calculated independently for 429 writer directories from the sequence numbers, parity and the failed stats. It is an expectation only. All 25 scheduled samples and both workload boundary checks agreed on member 1 for both groups, at terms 1 and 2 respectively. Those checks preceded the restart.

The mount detached and all three members stopped normally. I started the same stores once more at 22:49:56 UTC. My supervisor let a single 15-second `efs-mgmt status` timeout abort its longer readiness wait. It initiated shutdown before the verification mount could attach. The three restarted processes logged their listeners about 48 seconds after launch, then exited cleanly. I did not perform a second restart. This leaves persistence and member agreement after restart unverified.

## Writer interruptions

Across 17 writers, 24 calls to stat returned ENOMEM after the 4,096-byte write, fsync and close succeeded. Eleven errors occurred in minute 165. Every failure was within 45 ms of a `dcache-pressure` entry in the mount log. This is timing evidence only. The failed files retained their original names, including 11 even-numbered files that would otherwise have been unlinked.

Each affected original worker exited at its first failed stat. I continued from the next unused number on the same mount, in the same directory sequence and on the original clock. No failed call was replayed. Writer 7 was inactive for 2,608.18 seconds starting in minute 28 and writer 0 for 64.64 seconds starting in minute 71. The remaining 15 transitions took at most 1.72 seconds each. Seven more failed stats in the continuation workers skipped the remainder of that file's cycle. Continuations stopped issuing new operations five seconds before the cutoff so their directory handles would be closed before detach. Average activity was 23.81 writers over four hours.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. Before the run I moved group 2 from member 3 to member 1 and confirmed agreement. The run used one plain mount and a common barrier from 18:49:48 to 22:49:48 UTC. The operation clock was CLOCK_MONOTONIC. Every writer created a fresh directory per 10,000 file numbers and used exclusive open, a single 4,096-byte write, fsync, close, stat, same-directory rename and unlink on even file numbers. For hourly rates I counted successful completions in each fixed minute, counting a create at close. No counts were extrapolated. Writer logs include a row at each completed minute of a stream. I used each interrupted worker's saved partial counters for its last incomplete minute and zero contribution during its gap. I merged all 41 streams. The original supervisor's preliminary totals cover only its initial workers.

The boundary file count uses successful opens minus unlinks, including files already opened but still waiting for fsync. The last sample follows the drain. Two creates, two stats, seven renames and three unlinks completed after the 240-minute rate window. The ten-minute status and raft-status samples came from the three members without a store walk. I aligned log UTC timestamps to the writer clock at launch.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm"
python3 -Bu run.py m5 >m5.log 2>&1
```

The two continuation commands operated only on this run under the same tracker holds. The first handled writer 7. The second continued the other writers whose original stream ended at a failed stat. Both scripts were retained.

```sh
python3 -B remote.py fstor007 m5/continue-writer
python3 -B remote.py fstor007 m5/remaining-writers
python3 -B track.py release >m5/releases.log
python3 -B report5.py
python3 -B validate5.py
python3 -B evidence5.py
python3 -B logminutes.py
python3 -B report5.py --publish
```
