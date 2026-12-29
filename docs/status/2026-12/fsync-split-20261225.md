# Where `fsync()` of a new 4 KiB file waits (Dec 25, one host)

**Verdict: PASS for the split; the figures are not separate-host figures.** The untimed third of `fsync()` is
`DATA_COMMIT`. Source `c76e76fe4f` (`adf174fed2` plus `src/client/efs_fuse/fsync_split.c` of that commit),
built with `make EFS_PUT_PHASE_DIAGNOSTICS=1`, on fcstor006 held alone: three members and one mount on the one host,
TCP over loopback, the three stores on one drive (`/data1/05`), cluster 71 s old or more, one writer, buffered
`open(O_CREAT|O_EXCL)`, 4 KiB `pwrite`, `fsync`, `close`, 500 warm-up files and then 3 rounds of 3,000.

## What `fsync()` waits for, in order (lines at `c76e76fe4f`)

| step | where | timed before | timed now |
| --- | --- | --- | --- |
| delegation flush cookie, "anything unpublished?" (local) | `efs_fuse/write.c:1138`, `append.c:203` | no | in the total only |
| the file's writeback jobs | `append.c:210` | no | `wb` |
| the file's append lock | `append.c:220` | no | `lock` |
| flush: rights view (MIRROR and SYNC), PUT ticket, fragments | `append.c:236`, `put_ticket_owner.c:259`, `write.c:6427`, `:6433` | put-phase, RPC-PROF | `put` (same, inside it) |
| REPORT | `append.c:239` | RPC-PROF | `report` |
| `DATA_COMMIT` to each member, then any degraded mark | `write.c:1095`, `data_commit.c:592`-`598` | **no** | `commit` |
| sticky error, other-cluster check, reply (local) | `write.c:1086`, `:1099` | no | in the total only |

## Measured: means of 9,000 `fsync()` calls

`fsync()` in the mount took **11.27 ms**; the program's medians in the three rounds were 10.89, 11.68 and 11.24 ms.

| part | ms | from |
| --- | ---: | --- |
| wait for the rights view (MIRROR, SYNC) | 4.51 | put-phase `admit` less the ticket |
| PUT ticket | 1.51 | RPC-PROF `ticket` |
| fragments | 0.45 | put-phase `run` |
| REPORT | 1.37 | `report` |
| **`DATA_COMMIT`** | **3.22 (29 %)** | `commit` |
| sum | 11.05, **98 % of 11.27** | |

The rest is flush time outside those calls (0.22 ms). `wb`, `lock` and everything local came to under 0.01 ms.
The span sums (`wb`, `lock`, `put`, `report`, `commit` against the total) agree by construction; the 98 % row check
is the one that could have failed.

**Cost of the timers:** off (not linked) in a normal build. On, per `fsync()`: at most 6 clock reads and 6 atomic
adds, well under 1 us against milliseconds. Argued, not measured.

**Left open by this one-host cell, answered below:** separate hosts, the inside of `DATA_COMMIT`, a plain build.

## Reproduce

`scripts/evidence/client-roundtrips/fsync-split.sh` (on the development branch) `c76e76fe4faf <run>` on a held host with
`/data1/05`, ports 19790-19792 free, the commit in `~/orcd/scratch/efs/efs-src.git` and
`scripts/evidence/client-roundtrips/calls.py` (on the development branch) in `~/orcd/scratch/efs/fsync-split/`. It starts and
stops its own members and mount and removes nothing. A part's mean is the difference of the `FSYNC-SPLIT` lines at
`n=9500` and `n=500`, over 9,000. Raw, not in Git: `~/orcd/scratch/efs/fsync-split/fsync-split-233139{,.out}`,
stores `/data1/05/fsync-split-233139` on fcstor006.

## Inside `DATA_COMMIT` (code, then one run)

| step | where (at `20cc10897e`) |
| --- | --- |
| client: the members that hold a pending fragment of the file, one thread each, **in parallel** | `data_commit.c:584`-`592`, `commit_one` |
| client: waits for **all** of them (or the proof reserve), then folds the verdicts; a degraded mark only if one failed | `data_commit.c:598`, `:752` |
| member: `handler.c:996` asks **every drive's** syncer, then waits for each | `store.c:2154`-`2175` |
| syncer: **`syncfs()` of the drive**, then the epoch record rewritten and **`fdatasync()`**, in series | `store.c:1874`-`1877` |
| a barrier already running is shared: a request waits for the one that covers what was acknowledged before it | `store.c:1977`-`1996` |

No per-fragment `fdatasync`, no directory `fsync`. A member syncs **more than this file's fragment**: `syncfs` writes
back everything dirty on that filesystem. A barrier also runs without a COMMIT when an epoch is 200 ms old or 256 MiB.

Member split, same cell as above (fcstor006 alone, three members on one drive), source `20cc10897e`
(`src/server/commit_split.c` of that commit), 9,000 requests per member, ms per request:

| member | whole request | `syncfs` | record `fdatasync` | waiting for the syncer | barriers |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 2.98 | 1.60 | 1.36 | 0.02 | 9,014 |
| 2 | 2.98 | 1.59 | 1.37 | 0.02 | 9,010 |
| 3 | 2.97 | 1.57 | 1.38 | 0.02 | 9,014 |

The client's `commit` was 3.22 ms, so 0.24 ms is threads, network and the slowest of three. **It is not a queue for the
syncer** (0.02 ms, one barrier a request). It is two sync operations in series, each about 1.4 to 1.6 ms here against
about 0.4 ms for one sync in use. **Inference, not measured:** the three members sync one drive at once, beside their
Raft logs and KV; separate hosts should show whether that is why.

## Is `DATA_COMMIT` required before REPORT? (facts, no proposal)

The order today is the other one: REPORT (`write.c:1085`, inside the flush), then `DATA_COMMIT` (`write.c:1095`).

- [D42](../decisions.md) F22 (K35) requires both before `fsync()` returns 0: two durable fragments of every stripe
  **and** durable metadata naming that version and placement. It states no order between them.
- One dependency runs the present way: the degraded mark is written against the published mapping. Before publication
  it answers NOT_FOUND, and the client then closes the PUT ticket (`data_commit.c:752`-`765`, `stripe_close_for_absence`),
  which refuses a later REPORT. A REPORT success also "proves publication, not storage durability" (`:261`).
- Crash after REPORT, before `DATA_COMMIT` (today): metadata names a version whose fragments may be only in the
  members' page cache. `fsync()` has not returned, so nothing was promised; other mounts may already read the data. A
  member that stops uncleanly then fences its root until verified recovery, and what it lost is lost.
- Crash after `DATA_COMMIT`, before REPORT (the reverse): durable fragments that no mapping names, under a PUT ticket
  never published: invisible to every reader, collected as an abandoned upload.

## Separate hosts (the run that counts)

**Verdict: PASS.** Source `20cc10897e`, client fcstor006, one member each on fcstor008, 009 and 011 (one drive
`/data1/05` each), TCP over the InfiniBand addresses, all four held alone, cluster 63 s old or more, fresh cluster per
build, one writer, the same workload (9,000 files after 500). Node 1 led group 0; group 2's leader was node 3 in the
plain run and node 2 in the diagnostic run.

| `fsync()` of a new 4 KiB file, diagnostic build | ms (mean) |
| --- | ---: |
| wait for the rights view (MIRROR, SYNC) | 1.54 |
| PUT ticket | 0.67 |
| chunk map read (inside the flush; inference) | 0.13 |
| fragments | 0.47 |
| REPORT | 0.50 |
| **`DATA_COMMIT`** | **1.21 (26 %)** |
| sum | 4.52, 97 % of **4.64** measured in the mount |

The other 0.12 ms is flush time outside these calls. Without the chunk-map row the sum is 95 %.

| member, ms per COMMIT | whole | `syncfs` | record `fdatasync` | barriers / requests |
| --- | ---: | ---: | ---: | --- |
| fcstor008 | 1.02 | 0.59 | 0.42 | 9,002 / 9,000 |
| fcstor009 | 0.93 | 0.58 | 0.34 | 9,001 / 9,000 |
| fcstor011 | 1.03 | 0.49 | 0.52 | 9,001 / 9,000 |

So on its own drive a member does two syncs in series, each about 0.3 to 0.6 ms, about 1 ms; the client's 1.21 adds
threads, the network and the slowest of three. On one shared drive the same two took 3.0 ms.

**The timers' cost** does not show: program medians of `open()` / `fsync()` by round, ms:

| round | plain `open` | diag `open` | plain `fsync` | diag `fsync` |
| --- | ---: | ---: | ---: | ---: |
| 1 | 1.91 | 1.94 | 4.58 | 4.56 |
| 2 | 1.88 | 1.87 | 4.80 | 4.83 |
| 3 | 1.93 | 1.94 | 4.55 | 4.56 |

The plain build links no wrapper (checked with `nm`) and ran without `EFS_RPC_PROF` or put-phase; so this is the cost
of all the diagnostics together, below the 0.03 ms seen between builds.

Reproduce: `scripts/evidence/client-roundtrips/fsync-sep.sh` (on the development branch) `20cc10897e <run>` with
`scripts/evidence/client-roundtrips/fsync-sep-host.sh` (on the development branch). Raw, not in Git:
`~/orcd/scratch/efs/fsync-split/fsync-sep-235025`, stores `/data1/05/fsync-sep-235025-{plain,diag}` on the four hosts.

## Many writers (expectation, written before the run)

The cell: separate hosts as above, diagnostic build, one mount, 6,000 files of 4 KiB with `fsync()` per arm from 1,
8, 24 and 48 processes, each in its own directory, then 24 beside one large sequential writer on the same mount; three
rounds in turn. A member's `syncfs()` covers **everything dirty on that drive**, not only the file being synced.

If one barrier serves all waiters (`store.c:1975`-`1996`: a request waits for at most the running barrier and the
next), then: requests per barrier rise with the processes; a member's `DATA_COMMIT` stays under about twice one
barrier, which is about 2 ms from the 0.93 to 1.03 ms of one writer; barriers a second level off near the inverse of
the barrier time. If requests per barrier stay near 1, or `DATA_COMMIT` passes two barrier times, it does not.
Beside the large writer: its fragments are `O_DIRECT`, so `syncfs` should find only logs, KV segments and file-system
metadata dirty; expected dearer, by less than twice. A larger rise would be option D's case.

## Many writers: results

**Verdict: PASS** (the expectation's two tests hold; its barrier-rate line does not). Source `12992d103e`, client
fcstor006, members fcstor008, 009, 011 (one drive `/data1/05` each), TCP, all held alone, large writer's client
node9900, fresh cluster, 63 s old or more. 6,000 files of 4 KiB per arm, three rounds; medians of the rounds, ms.

| processes | 1 | 8 | 24 | 48 |
| --- | ---: | ---: | ---: | ---: |
| files a second | 147 | 670 | 1,490 | 1,929 |
| `fsync()` p50 / p99 | 4.54 / 7.22 | 7.79 / 13.14 | 10.44 / 16.28 | 13.60 / 23.18 |
| `fsync()` mean in the mount | 4.52 | 7.97 | 10.59 | 14.22 |
| admission (rights view + PUT ticket) | 2.03 | 3.93 | 5.58 | 8.23 |
| rest of the flush (chunk map, fragments) | 0.63 | 0.85 | 1.09 | 1.64 |
| REPORT | 0.43 | 1.48 | 2.01 | 2.37 |
| **`DATA_COMMIT`** | **1.32** | **1.52** | **1.71** | **1.68** |

| per member (the three) | 1 | 8 | 24 | 48 |
| --- | ---: | ---: | ---: | ---: |
| COMMIT requests / barriers per arm | 6,000 / 6,003 | 6,000 / about 2,700 | 6,000 / 1,870-2,020 | 6,000 / 1,400-1,500 |
| requests per barrier | 1.00 | 2.2 | 3.0-3.2 | 4.0-4.3 |
| most requests in flight | 1 | 7 | 12-13 | 14-19 |
| request, ms | 1.03-1.10 | 0.94-1.29 | 0.90-1.37 | 0.80-1.22 |
| `syncfs` a barrier | 0.54-0.70 | 0.57-0.70 | 0.52-0.68 | 0.50-0.64 |
| record `fdatasync` a barrier | 0.32-0.54 | 0.64-0.84 | 0.57-0.82 | 0.54-0.79 |

- **One barrier does serve the waiters:** requests per barrier rise, and a member's request stays under twice a
  barrier. `DATA_COMMIT` grows 0.36 ms from 1 to 48 while `fsync()` grows 9.7 ms.
- **Barriers a second did not level near the inverse of the barrier time:** about 300 to 500 a member, against 700
  to 900 that the barrier time would allow. The requests in flight were too few to keep the syncer busy.
- **What grows is admission** (6.2 of the 9.7 ms), then REPORT (1.9). The rights view and the ticket cannot be told
  apart here above one writer: the put-phase file holds 256 threads. One writer, from it: view 1.54, ticket 0.48.

**Beside one large EFS writer** (option D, arm 0 against arm 1; 24 processes, 3 rounds each, after all the above):

| | alone | beside the writer (about 530 MB/s of `pwrite`) |
| --- | ---: | ---: |
| `fsync()` mean in the mount / p99 | 11.47 / 20.37 | 17.07 / 37.17 |
| admission / rest of flush / REPORT / `DATA_COMMIT` | 5.92 / 1.19 / 2.14 / 1.93 | 9.13 / 1.79 / 3.18 / 2.36 |
| member `syncfs` a barrier | 0.56-0.74 | 0.59-0.71 |
| member request | 0.96-1.45 | 1.35-1.76 |
| requests per barrier | 3.1-3.3 | 2.2-2.4 |

**`syncfs` did not get dearer through the large EFS file's data** (its fragments are `O_DIRECT`). `fsync()` got 5.6 ms
slower, of which `DATA_COMMIT` is 0.4; more barriers ran (the writer's own 200 ms and 256 MiB ones) and fewer requests
shared each. `syncfs()` still covers everything dirty on the drive, which a buffered writer is needed to show (arm 2).

**Beside a buffered writer on each member** (arm 2; source `12992d103e`, a second fresh cluster): on every member one
process writes 1 MiB blocks over a 4 GiB file on the store's drive, outside EFS, unthrottled (about 2 to 4 GB/s), with
up to 4.2 GB dirty. 24 processes, three rounds, alternating with the writers off:

| | alone | beside the buffered writers |
| --- | ---: | ---: |
| files a second | 1,477 | **21** |
| `fsync()` p50 / p99, ms | 10.47 / 14.99 | 10.79 / **35,699** |
| `fsync()` mean in the mount | 10.56 | 1,136 |
| of it `DATA_COMMIT` | 1.64 | 1,120 |
| member `syncfs` a barrier | 0.51-0.66 | **174-230** |
| member record `fdatasync` | 0.58-0.83 | 1.0-1.2 |
| member request | 0.89-1.33 | 571-873 |

**Here `syncfs` gets far dearer through other files' data:** it writes back everything dirty on the drive before the
barrier completes. The median `fsync()` is unchanged; the ones that meet a write-back wait seconds. No `fsync()`
returned an error. This is a worst case (an unthrottled writer), not a normal neighbour; what a throttled one costs is
not measured. Scripts: `scripts/evidence/client-roundtrips/fsync-many-dirty.sh` (on the development branch); raw
`~/orcd/scratch/efs/fsync-split/fsync-dirty-004910`, 4 GiB files left in the members' run directories.

**Dropped runs, not in any figure:** `fsync-many-001730` stopped after round one (the writer script had lost a
function). `fsync-many-002226`: rounds 2 and 3 overlap another session's build on fcstor006 (00:28:34-00:29:38 host
time; round 1 ran 00:24:23-00:26:53, before it); the whole cell was repeated rather than those two. Its one-writer arms
after a large-writer arm read 6.3 against 4.5 ms (cause not measured; the new order runs the large writer last).
`fsync-many-003409` and `-003450` were stopped or failed to build.

Reproduce: `scripts/evidence/client-roundtrips/fsync-many.sh` (on the development branch) `12992d103e <run>`, then
`scripts/evidence/client-roundtrips/fsync-many-table.py` (on the development branch) on its output. The first script runs
`scripts/evidence/client-roundtrips/fsync-many-host.sh` (on the development branch) on the hosts, with
`scripts/evidence/client-roundtrips/many.py` (on the development branch) as the load. Raw, not in Git:
`~/orcd/scratch/efs/fsync-split/fsync-many-003613`, stores `/data1/05/fsync-many-003613-diag` on the members.
