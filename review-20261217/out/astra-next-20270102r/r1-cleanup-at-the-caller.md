# R1 · One cleanup at the caller

| Cell | Copy | Files created | Files/s | ENOMEM on stat | ENOMEM on rename | First ENOMEM · min | R1TRIM events | Retry got memory | Median µs per cleanup | Largest µs per cleanup |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | A | 963,751 | 356.94 | 0 | 0 | None in 45 min | 0 | 0 | NOTRUN · no caller trim | NOTRUN · no caller trim |
| 2 | B | 970,277 | 359.36 | 0 | 0 | None in 45 min | 0 | 0 | NOTRUN · no caller trim | NOTRUN · no caller trim |

| Cell | stat median ms | stat p99 ms | rename median ms | rename p99 ms |
| --- | --- | --- | --- | --- |
| 1 | 14.1256 | 24.0910 | 15.8853 | 27.1045 |
| 2 | 14.1494 | 23.7191 | 15.9067 | 26.6547 |

| Minute | Cell 1 linked records | Cell 1 live bytes | Cell 2 linked records | Cell 2 live bytes |
| --- | --- | --- | --- | --- |
| 0 | 0 | 0 | 0 | 0 |
| 5 | 12,008 | 5,772,480 | 12,556 | 6,026,880 |
| 10 | 10,573 | 5,082,528 | 12,150 | 5,836,032 |
| 15 | 15,556 | 7,471,488 | 264 | 131,904 |
| 20 | 3,355 | 1,610,976 | 6,759 | 3,244,320 |
| 25 | 9,253 | 4,441,440 | 12,106 | 5,813,760 |
| 30 | 13,445 | 6,453,600 | 15,836 | 7,601,280 |
| 35 | 16,243 | 7,798,368 | 1,578 | 759,664 |
| 40 | 16,936 | 8,137,920 | 3,454 | 1,662,528 |
| 45 | 16,459 | 7,900,320 | 4,259 | 2,044,320 |

| Reference | First ENOMEM · min | Completed files at stop | End condition |
| --- | --- | --- | --- |
| Q1 · 7a1711b8fcea | 27.5467 | 601,260 | Stopped at first ENOMEM and drained |
| R1 · 5b7c4a916bc1 · A | None in 45 min | 963,751 | Continued to 45 minutes |

Copy A passed Q1’s first ENOMEM point of 27.55 minutes and 601,260 files without an error and finished 963,751 files.
Copy B also saw no ENOMEM, so these runs cannot establish whether the retry prevents it.
Cleanup cost was NOTRUN because the allocator never returned NULL at either site, leaving zero caller trims to time.
From A to B, files/s rose 0.68%, stat p99 fell 1.54% and rename p99 fell 1.66%, all below 5% in magnitude.

## Method and commands

The Q1 figure includes the writers that drained after the first error. R1 counts all completions for the 45-minute cell, including the final drain. I used the Q1 workload with 24 writers, a new directory every 10,000 attempts per writer, exclusive create, a 4,096-byte write, fsync, close, stat and rename, without unlink. A failed call was recorded and work continued. Each writer stopped starting new files at 2,700 seconds. I counted successful write, fsync and close sequences and divided by 2,700 seconds. Elapsed times through drain were 2700.070 and 2700.070 s. The monotonic timer surrounds each writer’s stat or rename, including returns with errors. The two cells contributed 963,751 and 970,277 calls of each kind. Percentiles use nearest rank.

Copy A logged `P1BUDGET` and `Q1KEEP` only. Each minute, the logger walked the linked lists under one shard lock at a time and then sampled live bytes under the budget lock. These are adjacent observations. The live column excludes reservations. The minute-zero reading preceded the writer barrier. Actual trims numbered 60 and 59 on the ordinary write path, removing 750,109 and 767,630 nodes respectively. The allocator reported 0 and 0 null returns across all sites. Only errors seen by the writers count as ENOMEM in the table.

In B, the initial allocation at `src/client/efs_fuse/delegation.c:1843,1874` returned before cleanup. Both sites are above their delegation lock acquisition. On a null return I sampled the charged `dcache_ent` count under the budget mutex, released it, timed exactly one `efs_dcache_trim_metadata()` and called the allocator once more. The timer includes Q1’s own trim logging and excludes the retry and `R1TRIM` line. The before count uses the node size class on this non-append workload. A per-thread counter reports actual nodes seen and removed during the sweep, which can differ from the initial count under concurrent access. The retry counts were 0 for `pending_open` and 0 for `pending_attr`. Together their trims removed 0 records. B remains a private measurement only.

I ran each cell once at `5b7c4a916bc1e65c0bca1541dd390b4140358b6f` as `erbmi1` on shared hosts, with fresh three-member TCP clusters on fcstor012 and mounts on fstor007. Each member had one store and a 64 GiB quota. The tracker held both hosts for this part only. I checked `efs-mgmt raft-status` on all members before and after each phase. The table gives the leaders and terms that agreed at both ends. All mounts detached, all three members exited normally in every run, and the holds were returned.

| Run | Phase | Start UTC | End UTC | Group 0 member / term | Group 2 member / term |
| --- | --- | --- | --- | --- | --- |
| R1A | budget | 2027-01-02 06:25:35.500 | 2027-01-02 07:10:38.043 | 3 / 1 | 3 / 2 |
| R1B | budget | 2027-01-02 07:14:20.873 | 2027-01-02 07:59:23.448 | 3 / 1 | 3 / 2 |

The unmodified base member served both runs. I also built a plain mount for later reference cells from the same archive. All diffs below use private Git indices. The supplied tree hash was `e743294daadf7d2823b9c167502339a4a3be5950`.

`astra-r-build-base-fcstor012-20270102r/efsd` · SHA-256 `e13ef14306846165224cb00b72e8abbc32b7ae4bb5d7d3272219bf354af7960f` · `git diff --stat`

```text
(empty)
```

`astra-r-build-plain-fstor007-20270102r/efs-fuse` · SHA-256 `fedd27795549e2b79569ca80d3850177614f93bee251c898597efaf5b940e952` · `git diff --stat`

```text
(empty)
```

`astra-r-build-r1a-fstor007-20270102r/efs-fuse` · SHA-256 `3bff201aedab96429aa575014e3c59f37c30a47860d8d3b790a49bb318b41b46` · `git diff --stat`

```text
 src/client/bufpool.c       | 51 ++++++++++++++++++++++++++++++++++++
 src/client/efs_fuse/main.c |  1 +
 src/client/write.c         | 65 ++++++++++++++++++++++++++++++++++++++++++++++
 3 files changed, 117 insertions(+)
```

`astra-r-build-r1b-fstor007-20270102r/efs-fuse` · SHA-256 `3c6876f55a6954c696f418cb9c2acd729ae537b2cc69530a11e449ff64ac37b7` · `git diff --stat`

```text
 src/client/bufpool.c             | 62 +++++++++++++++++++++++++++++++++
 src/client/efs_fuse/delegation.c | 29 ++++++++++++++++
 src/client/efs_fuse/main.c       |  1 +
 src/client/write.c               | 75 ++++++++++++++++++++++++++++++++++++++++
 4 files changed, 167 insertions(+)
```

Run from `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr`. The watcher checks detachment and member exit and then invokes the collector. `run1.sh` launches A and B in sequence and returns the holds.

```sh
python3 -B track.py take 'Package R1 / 5b7c4a916bc1 caller trim comparison on 26610-17' cluster >r1a/checkout.log
python3 -B remote.py fcstor012 treecheck >base/tree.log
python3 -B remote.py fstor007 treecheck >plain/tree.log
python3 -B buildgen.py
python3 -Bu build.py base plain >base/pair.log 2>&1
python3 -B make1.py
python3 -Bu build.py r1a r1b >r1a/pair.log 2>&1
python3 -B wire.py
python3 -B prep1.py
bash run1.sh >run1.log 2>&1
python3 -Bu read1.py r1a >r1a/analysis.log 2>&1
python3 -Bu read1.py r1b >r1b/analysis.log 2>&1
python3 -B report1.py --publish
```
