# G2 · Split pace and the cost of other calls

**The 20-minute windows before and from the start of the four operations both averaged 147.90 MIGRATE records/min.** The last SPLITTING probe was at minute 210, the log first showed FINISH at 210 min 24 s, and the first HASHED probe was at minute 220.

During SPLITTING, relative to HASHED, create and close took 1.657× as long, the full listing 1.247× and unlink 1.027×, while stat was almost unchanged at 0.996×.

Both listings returned every expected name exactly once, with no missing, unexpected or duplicate names.

## G2a · What sets the pace in the source

| Question | Answer | File and line |
| --- | --- | --- |
| What starts a step? | When maintenance is due, the garbage collector runs the spread pass. The parent group's leader takes a queued directory, checks its layout is still SPLITTING and calls the migration planner. | `src/server/raft_host.c` 15405–15413, 15505–15512, 25720–25748, 25764–25770, 25788 |
| How many names can a step move? | At most one. A local step can also finish without moving a name. A crossing normally takes separate copy and cleanup visits using transactions. Counting DIR/MIGRATE alone misses those visits. | `src/server/raft_host.c` 3307–3318, 25547–25552, 25590–25600, 25628–25656, 25672–25685, 25710–25721 and `include/efs/meta_cmd.h` 292–299 |
| How long does the next step wait? | The current read and proposal or transaction must complete. An unfinished directory is requeued and can recur within the same pass of up to eight visits, with no fixed sleep per name. The next maintenance deadline is normally 1,000 ms after the pass, plus scheduling and other work. A full orphan batch can waive the delay. | `src/server/raft_host.c` 163, 11569, 15505–15512, 15570–15578, 25651–25656, 25715–25717, 25730–25732, 25810–25814 |
| Do creates slow steps, or steps slow creates? | SPLITTING forces cross-group creates through a transaction even on a used lane. Migration and creates can contend for the same keys and Raft work. A conflicting change can block a move, and waiting metadata can lengthen a short idle when storage capacity allows. The source alone cannot quantify either effect. | `src/server/raft_host.c` 3305–3316, 13070–13082, 15515–15518, 15572–15578, 22746–22750, 22783–22805, 25628–25645, 25810–25812 |
| What ends the split? | When no move remains, the leader proposes FINISH. It rereads the directory. A pending PUT can leave it SPLITTING, which queues another pass. The transition is confirmed when a create reports HASHED. | `include/efs/meta_cmd.h` 296–299 and `src/server/raft_host.c` 3360–3365, 22876–22880, 25678–25685, 25797–25808 |

## G2b · One thread on one mount

| Step | Layout | Calls | Seconds | Calls/s | Entries the listing returned |
| --- | --- | --- | --- | --- | --- |
| stat | 1 SPLITTING | 2,000 | 0.521985 | 3,831.52 | — |
| getdents64 | 1 SPLITTING | 549 | 0.210696 | 2,605.65 | 70,000 |
| unlink | 1 SPLITTING | 2,000 | 11.224708 | 178.18 | — |
| create + close | 1 SPLITTING | 2,000 | 24.710910 | 80.94 | — |
| stat | 2 HASHED | 2,000 | 0.523949 | 3,817.17 | — |
| getdents64 | 2 HASHED | 550 | 0.168996 | 3,254.52 | 70,020 |
| unlink | 2 HASHED | 2,000 | 10.926646 | 183.04 | — |
| create + close | 2 HASHED | 2,000 | 14.914554 | 134.10 | — |

Listing calls are actual getdents64 invocations, including the final zero return. Each phase made one complete pass. The listing factor above compares whole passes. Entry counts exclude `.` and `..`. Both passes returned each of those special entries once. The 20 additional names in the second listing are the layout probes. All stat, unlink and create calls succeeded.

| MIGRATE/min, minutes 0–20 | Minutes 20–40, including the four steps | Last 20 minutes to FINISH |
| --- | --- | --- |
| 147.90 (2,958 records) | 147.90 (2,958 records) | 143.90 (2,878 records) |

All listed MIGRATE records were in group 2. Group 0 had none. I counted 30,798 after the initial fill. The final column covers the 1,200 seconds ending at the first one-second sample containing the sole FINISH, so it excludes the idle gap to the next layout probe. Using the last 20 minutes up to the **probe** instead would give 74.35/min (1,487 records). Neither count includes the cross-group transactions. The equal first two counts show no sustained change over these windows. The four steps occupied only 36.76 seconds of the second window, so a short effect could be hidden.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F. Member ports 24250–24252. G2 ran on its own cluster beside G1, G3 and G4 at different times. Leaders were 2/3 for groups 0/2 at every endpoint. This used F's `tests/faults/efsd` target and the same k164 layout logging as F3. The proposal gate pointed to a verified absent path under this test run. The mount was the normal binary. The source table uses only the requested files at the tag. See below for the source queries.

I created names `f0000001` through `f0070000` in 458.722 seconds. Minute zero was 14:02:56 UTC on 30 December 2026. The first stat began 1200.093 seconds after the fill. For each phase the same thread ran stat, a full sequential directory listing via a synchronous single-threaded helper, unlink, then exclusive create and close. For stat and unlink the stride was 35 over the original range. Starting indices were 1 and 3 in the first phase, 2 and 4 in the second. New creates used 70,001–72,000 and 90,001–92,000. Probes used the next consecutive numbers above 72,000 from minute 30, one per 10 minutes. There were no other application calls on the mount between phases. All 2,000 successful creates in each phase confirmed its layout. The timings compare one sequence each, with different names and cache history.

The client used a preopened directory descriptor and monotonic time for each batch. The listing helper used a fresh descriptor and 64 KiB buffers. It retained the returned directory records in memory until EOF. Raw output and set comparison were outside the timed listing. I compared returned names to the full expected live set in each phase, accounting for all successful changes.

### Counting and checking the log

I read record headers and command tags from one copy of the log on member 1. Each count uses DIR/MIGRATE (11/2). FINISH is 11/3. The starting point was the applied snapshot immediately after the fill. File length showed preallocation, so a separate read-only observer in screen began at second 96, starting from the saved fill position. It tracked complete record boundaries and both group indices every second through completion. It issued no mount or management calls. All later cuts use the last complete record at each boundary, checked against the corresponding applied range. First visibility on a replica can precede application. The FINISH time has one-second sampling resolution.

The live ten-minute reader advanced beyond one group's applied boundary while finishing the other at minute 200. It flagged a gap in its minute-210 interval. The incomplete CSV and diagnostic remain in the run. I verified the continuous retained log from the fill forward independently, including group 2 index 651,299 at byte offset 97,240,262, the skipped MIGRATE. The scans through FINISH and after the run agree on every DIR record. The reported counts use that continuous sequence. Counting by saved offsets and by group index gave identical results for every window.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextg/series.py split >nextg/split.log 2>&1
```

The client ran `gcc -O2 -std=gnu11 listing.c -o listing`. The time observer and the postprocessing commands used the same tracker-checked transport as the driver. The two calls to `audit-log` read existing records before and after the post-HASHED phase.

```sh
python3 -B nextg/remote.py fcstor012 record-cuts
python3 -B nextg/remote.py fcstor012 audit-log
python3 -B nextg/remote.py fcstor012 audit-log
python3 -B nextg/getcuts.py
python3 -B nextg/report2.py
```

```sh
git -C /Users/mike/git/efs grep -n 'DIR_MIGRATE' cb0b11071875 -- src/server/raft_host.c include/efs/settings.h include/efs/meta_cmd.h 'src/meta/meta_apply/*dir*'
git -C /Users/mike/git/efs grep -nEi 'spread|dir_migrate|dir_finish|dir.*split|migrat.*dir' cb0b11071875 -- include/efs/settings.h include/efs/meta_cmd.h src/meta/meta_apply/readdir.c
git -C /Users/mike/git/efs show cb0b11071875:src/server/raft_host.c | nl -ba | sed -n '163p;3305,3323p;3355,3369p;11569p;13070,13085p;15405,15413p;15505,15524p;15560,15599p;22746,22752p;22783,22813p;22876,22880p;25547,25814p'
```
