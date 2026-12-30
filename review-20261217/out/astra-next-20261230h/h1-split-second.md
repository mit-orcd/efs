# H1 · What sets the migration pace?

**Both the maintenance timer and the time spent doing the work set the pace.** In the 1,104 seconds with usable boundaries, 27 seconds had no MIGRATE record and 918 had two or three. The exact empty-second count for all 1,200 seconds is **NOTRUN** because G2 first saved a complete-record offset at second 96.

| Records in one second | Number of such seconds |
| --- | --- |
| 0 | 27 |
| 1 | 60 |
| 2 | 489 |
| 3 | 429 |
| 4 | 99 |

The 1,104 bins contain 2,721 records. The first 96 seconds account for the remaining 237, bringing the full count to 2,958 or 147.90/min. The early file sizes include preallocated space and cannot resolve the distribution inside those 96 seconds. The full empty-second count is bounded between 27 and 122 inclusive.

Of 2,720 adjacent pairs in the resolved portion, 1,644 appeared in the same one-second sample, 1,049 in adjacent samples and 27 two samples apart. A zero sample gap means both became visible in one bin. **NOTRUN** for exact inter-record times because the samples give no individual timestamps within a second. An empty MIGRATE bin can still contain cross-group work.

## Source limits at the measured tag

| What limits the pace | Value today | File and line | What else uses the same constant |
| --- | --- | --- | --- |
| Wait between passes | `GC_LOOP_MS = 1000` ms from the end of maintenance, with an exception for a full orphan batch. Work and scheduling add time. | `src/server/raft_host.c` 11569, 15405–15413, 15505–15512 | Reclaim and rebuild idle rules, the metadata fairness cap and the transaction recovery thread, lines 13839–13849, 15560–15579 and 15608–15626. |
| Visits per pass | `HOST_SPREAD_MAX = 8` total queue pops. One unfinished directory can be requeued and receive all eight. | `src/server/raft_host.c` 163, 25720–25748, 25764–25770, 25788, 25810–25814 | Only this spread loop in the allowed files. Other queued directories share the eight visits. |
| Names per visit | At most one, enforced by the single-name planner and apply call. No numeric batch setting. Up to eight local names can move per pass. A new crossing normally needs a copy visit and a later cleanup visit, so eight visits can complete four such moves from scratch. | `src/server/raft_host.c` 3307–3318, 25547–25552, 25590–25600, 25625–25656, 25670–25688, 25710–25721 | No shared numeric constant. The forwarded planner also calls `host_dir_migrate` at 19575. |

At the same work mix, tenfold throughput would mean 24.65 explicit MIGRATE records/s and roughly ten times the visit budget per second, which would require more useful moves per pass or much shorter passes with enough capacity for the read, replication and transaction work. Raising the visit cap alone also lengthens the pass. The samples cannot isolate service time per move.

## Method and commands

I used only [G2's retained data](../astra-next-20261230g/g2-split-pace.md) from shared hosts. The G2 mount was on **fstor007**, the three private members on **fcstor012**, TCP, tag `v1.0.3-alpha`, commit `cb0b11071875293ca12c922ddaca019176bfc16a`. No new host work was needed for H1.

The two independent scans of member 1 agree. I selected DIR/MIGRATE entries (11/2), all group 2, after the fill. I counted records ending no later than each complete-frame offset, checked the cumulative count against that second's group index, and differenced consecutive samples. The 96-second prefix is one aggregate. The two CSVs listed in [paths.md](paths.md) retain the bins and individual sample gaps.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
git -C /Users/mike/git/efs grep -nE 'GC_LOOP_MS|HOST_SPREAD_MAX|efs_meta_dir_migrate_one|host_dir_migrate\(|host_dir_spread_pass\(' cb0b11071875 -- src/server/raft_host.c include/efs/settings.h include/efs/meta_cmd.h 'src/meta/meta_apply/*dir*'
git -C /Users/mike/git/efs show cb0b11071875:src/server/raft_host.c | nl -ba | sed -n '163p;3305,3319p;3356,3367p;11569p;13839,13849p;15405,15413p;15505,15512p;15560,15580p;15608,15627p;25547,25558p;25590,25600p;25625,25748p;25764,25770p;25788,25814p'
python3 -B nexth/report1.py
```
