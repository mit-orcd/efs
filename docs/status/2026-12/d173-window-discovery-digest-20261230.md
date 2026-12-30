# D173 · Wider admission, shorter discovery locks and live replica checks

30 December 2026 · `astra/meta-102` · [Prior run on the same database](d173-three-host-10m-20261230.md)

## One client with 32 writers

**Doubling the reply window improved median throughput by 64% with the
leaders together and 79% with them apart.** One client stopped spending
most of the CREATE call waiting for permission to start. Two 16-thread
clients already had two independent windows. Their throughput changed by
+5% and −0.5% in the same comparison. The gains are specific to this
metadata-only client and workload.

Measured creates/s, median of five alternating rounds. The last column
is admission time as a percentage of the sum of CREATE call times, from
a separate 10,000-create timing run per placement. Each pair is together / split.

| Change | One client × 32 | Two clients × 16 | One client admission |
| --- | ---: | ---: | ---: |
| u0 · 16 slots | 9,313 / 8,773 | 15,977 / 15,092 | 54.66 / 54.80% |
| u1 · 32 slots | 15,256 / 15,673 | 16,787 / 15,012 | 13.83 / 15.31% |
| u2 · plus 256-key discovery slices | 15,269 / 15,075 | 17,185 / 15,022 | 12.58 / 16.41% |
| u5 · live-check build with pacing | 15,575 / 15,218 | 17,686 / 15,151 | 13.28 / 13.37% |

For one client, mean CREATE time dropped from 3.488 / 3.475 ms to
2.004 / 2.073 ms at u1. The 99th percentile of append-to-quorum time
**rose** from 1.898 / 1.767 ms to 2.371 / 2.475 ms. More requests in
flight can increase queueing. The improvement is in admission. Paired
starts also drifted by a median 61 ms in the u1 split run, included in the rate.

**Store requirement.** Use matched protocol 32 clients and members.
`EFS_OPID_REPLY_CACHE` now sets both limits. The oldest outstanding
sequence still constrains admission. A full reply value occupies 937
encoded bytes instead of 489. The row is count-prefixed. Writable stores
record `EFS_KV_READER_OPID32` before replay. Do not reopen the retained
store with a 16-slot build.

## A reply can wait through several scans

Measured maxima in milliseconds. The scan column measures time holding the
shared KV view during discovery. Overlap is the most time a single Raft
apply spent waiting for the write lock while discovery held that view.
Reply wait is time from a reply reaching the leader to Raft processing
it, across the one- and two-client captures. The last column counts affected
creates, which may share a reply. A dash means no qualifying overlap observed.

| Round | Longest scan | Most overlap | Longest reply wait | Replies ≥10 ms by create |
| --- | ---: | ---: | ---: | ---: |
| u0 | 30.159 / 30.838 | 29.288 / 28.900 | 58.425 / 29.146 | 10 / 9 |
| u1 | 30.944 / 31.350 | — / 29.423 | 1.733 / 29.642 | 0 / 12 |
| u2 | 5.214 / 5.446 | 3.326 / 2.661 | 34.455 / 32.060 | 27 / 13 |
| u5 first | 5.409 / 5.464 | 3.742 / 2.641 | 3.995 / 14.058 | 0 / 14 |
| u5 repeat | 5.579 / 5.897 | 4.079 / 2.902 | 3.904 / 5.329 | 0 / 0 |

The first slice change alone left the leader waiting across successive
applies. In `u2gcapx`, file 19410529, 33.121 ms of a 34.455 ms reply wait
overlapped blocked writes during discovery. In `u2scapx`, file 19617086,
the corresponding times were 31.418 and 32.060 ms. The next build left
a 500 µs gap outside the lock when a metadata operation was waiting.
The two u5 timing runs used different file ranges. Grouped admission was 13.39%
in the second. Split admission was 12.79%. On the first split run, file 21218335 took
14.058 ms in the reply queue. Only 1.810 ms overlapped a measured apply
write wait during discovery. Multiple scans in that interval do not
establish the cause of the remaining delay.

**Remaining cost.** For two clients and split leaders the 99th percentile
of append-to-quorum time rose from 2.973 ms at u1 to 5.511 and 5.730 ms
at u5. Many short interruptions can affect more operations. This merits
another measurement before choosing a general default.

The combined pass budget is still 4,096 merged keys per group. Tombstones
and inclusive restarts count. There can be 15 repeats inside a pass.
Candidates still need the same link, generation and lease checks at apply.
The tradeoff is more iterator setup. The median whole GC pass with both
leaders together took 56 ms at u1 and 65 ms at u2. The two u5 runs took 67 and 67.5 ms.
The 256-key slice limits merged work, not elapsed time.

## A live content check while both groups commit

Each row includes two full scans under writes, followed by six full
scans with writers idle and the service still running. The time and
commit columns show group 0 / group 2. Progress is the change in leader
commit index observed inside the common scan interval after starting
the writer. Index changes include all records. The probe column counts
sets of three voter samples.

| Build and placement | Seconds under writes | Committed entries | Leader terms | Probe sets | Worst nearest peer age in ticks | Inodes after |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| u3 together | 3.664 / 3.733 | 8,104 / 8,047 | 50 / 91 | 71 | 9 / 9 | 13,885,873 |
| u3 split | 3.780 / 3.676 | 8,078 / 8,075 | 51 / 93 | 71 | 9 / 9 | 13,901,889 |
| u5 together | 3.789 / 3.808 | 8,074 / 8,077 | 58 / 107 | 71 | 9 / 9 | 14,326,313 |
| u5 split | 3.787 / 3.813 | 8,099 / 8,043 | 59 / 109 | 71 | 9 / 9 | 14,342,329 |

The leaders kept their terms and all three replicas agreed on membership and
roles. Each leader had a peer acknowledgment at most nine ticks old in
every sample. The configured tick is 5 ms. Neither group stopped making
progress while the checks ran. All 16,000 new files were listed and
checked in each run. Both busy scans returned the original inode counts.
The subsequent live scans matched across all voters at the same applied
position for each group, with exactly 16,016 more inode rows. The longest
interval between probe starts was 0.51 s. The slowest set of three
status calls took 14.8 ms. These are samples. Monotonic commits and
unchanged terms provide the additional evidence for continued quorum.

One earlier attempt (`u3glivex`) stopped sampling when a follower reported
`formation_complete=0`. Both scans completed and the 16,000 added files
were checked again on restart. That attempt is excluded from the table.
With the corrected measurement script, the u3 runs recorded 20 and 21
individual intermediate zero flags, respectively. The u5 counts were 19 and 23.
All four runs had complete formation at both boundaries.

### Method

Run `scripts/evidence/d173-batch/live.py` from the client binary directory
with a fresh name range. Its [instructions](../../../scripts/evidence/d173-batch/README.md)
include the arguments. Group 0 has its leader on voter 1. Place the group 2
leader on voter 1 or 3. Check group 0 on voter 1 and group 2 on voter 3
while one client adds 16,000 files in 16 new directories. Require both
leaders to commit during the checks and the writer to finish within them.
Read back every name. With the members still live, compare all three applied
positions, counts and per-kind digests for each group. Sample all members
throughout. Require the same terms and leaders, three voters, and a recent
acknowledgment from at least one other voter per leader.

The full check captures the applied and commit positions with a private view
of mutable rows and pins immutable segments. It releases the host mutex
before the scan. A full check may refuse a busy or oversized image and
only one may run per member. The 64 MiB capture budget limits accounted
memory. The time to copy the mutable rows can vary. Position-only checks
still use the short probe timeout.

The status parser tests are in `scripts/evidence/d173-batch/test_live.py`.
Require formation at the start and end. Record intermediate zero values.
In `host_formation_complete` a local cursor ahead of its durable position
can clear this flag during writes. Check for halted replicas, resync,
role and term changes, voter changes and stale acknowledgments on every poll.

## Store and evidence

The same database started at 12,748,000 files. It grew by 1,580,000 files
and 1,580 directories across 23 starts. All reserved test members stopped
normally each time. The final live count was 14,328,000 files, 14,328
directories and the root, or 14,342,329 inode rows and 28,741,861 total
replicated keys per voter. The last applied positions were 7,243,840
and 7,220,238. The three stores together used 20,792,291,328 allocated
bytes (19.36 GiB). No database was copied, reset or removed.

A separate read-only walk of each stopped store took 40.492, 41.555
and 40.785 seconds respectively. The three outputs were byte-identical
(SHA-256 `388b57e53d388392511da5fde58dcc34bcd5675cb2cdb4ab3c37db9016b488d4`).
Both groups' key totals, per-kind counts and digests matched the final
live checks. The three tracker reservations were released.

The verified u5 loader on fcstor004 is
`/tmp/efs/bin/0f3e66927024-d173obs/efs-bench`
(SHA-256 `f975e0868ac2f6f85984e3a9c4bfc5f028d4b77884fba8836c9be08983c6ef30`).
Use it with `--meta-fill`. The server must be running on a reserved cluster.

## Reproducing the measurements

Use the [three-voter setup and trace checks](d173-three-host-10m-20261230.md).
The client ran on fcstor004 with voter 1. Voters 2 and 3 were on fcstor009
and fcstor011. Group 0 was on voter 1. Group 2 was on voter 1 for `g`
or voter 3 for `s`. Metadata only, TCP, no mount. Builds used the matching
archive sent with `send-src.sh`, four build jobs on voter 3 and the same
`-march=x86-64-v3` server binary on all three members.

| Label | Build | Server SHA-256 prefix | Change |
| --- | --- | --- | --- |
| u0 | `1b0969e716b6` | `398baaa72bb4` | Prior behavior with observation hooks |
| u1 | `dfe33a79b4b8` | `0f09628761e7` | Joint window change |
| u2 | `a85e3ac26b8a` | `7c93bc2579ef` | Sliced discovery |
| u3 | `e4f064523091` | `7a6d401c9387` | Pinned live check |
| u5 | `0f3e66927024` | `446db4969353` | Includes pacing `e5f9848dd1fe` and revised measurement script |

- In a fresh test archive run `scripts/evidence/d173-batch/instrument.py --follower --view-waits`.
  Build the server and both tools. Save the regular benchmark before
  applying `scripts/evidence/d173-batch/client_admission.py` to a timing build.
  Set `EFS_BATCH_OBS=1` for the servers. Set `D173_EVENTS` to a separate
  local file per member for the timing captures only. Reserve the hosts before resuming the stopped database.
- Use `efs-bench --meta-fill VOTER1 1000 FIRST COUNT THREADS`.
  Choose a fresh 1,000-aligned first number each time. Zero threads checks
  the resulting names. For `rep` alternate 16,000 files at 32 threads with
  two sessions each writing a disjoint 8,000 files at 16 threads.
  Measure from first start to last finish. Check each plan. For `cap` use
  the timing client for 10,000 files and two lots of 5,000, plus two
  1,000-file single-parent controls. Exclude controls from the admission
  and reply summaries. Use the entire trace for individual lock measurements.
- Run `scripts/evidence/d173-batch/physical.py CAPTURE`, then
  `scripts/evidence/d173-batch/latency.py CAPTURE`. Write waits shorter than
  100 µs are outside the trace. Timing overlap is local to one member.
  After a restart a voter may log its own last index at the vote instead
  of the pre-vote. Both provide the same field. The reducer still requires
  every contiguous log entry from the saved position through the final cut.
- Retained evidence is under `~/orcd/scratch/efs/astra102-d173-three-20261230/`
  and the local `astra102-package5/d173-three-20261230/`. Names combine
  label, `g` or `s`, `rep`, `cap` or `live`, and attempt `x` or `y`.
  Original files include `filebase.txt`, `origin.txt`, `pre.txt`,
  `digest.txt` and each stop receipt. Server stores are the existing
  `/data1/03/astra102-d173-three-t0gbig-20261230/nN` on the respective voters.
  Binary directories use `/tmp/efs/bin/BUILD-d173obs/`. The client on voter 1
  is `efs-bench`, with `efs-bench-adm` for admission timing.
  Logs remain under `/tmp/efs/logs/BUILD-d173obs/` and run files under
  `/tmp/efs/runs/`.

## Scope

The 32-slot build passed 24 focused Linux checks, sliced discovery eight,
live checking ten and the paced build 17. Coverage includes duplicate
requests, leases, Raft and log persistence, cursor restarts, tombstones,
foreground yielding, concurrent KV activity and snapshot checks.
The local snapshot fixture on macOS used a sync substitute to compile,
so the physical Linux tests are the reference for storage behavior.
No FUSE, RDMA, mounted POSIX suite, power interruption, member replacement
or full release gate. No change to majority, acknowledgment eligibility,
retry timing, read authority or the required durable barriers.
The database grew between rounds. Observed maxima are sample values,
not guaranteed deadlines.
