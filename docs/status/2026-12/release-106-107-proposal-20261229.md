# Proposal for 1.0.6 and 1.0.7 (fable, Dec 29, 2026)

Mike asked which open rows that nobody works on would make a good 1.0.6 and 1.0.7. This is a proposal; the scope of a
release is Mike's decision. Nothing here is started.

## What is open

Register at devel `09a2183df6`: 671 rows, 270 OPEN. Of these, 51 are proposed for 1.0.4 (repairs, Grok), 23 belong to
the metadata track (Astra), the 1.0.3 and 1.0.5 rows are in work or decided. 188 open rows are outside all running
work. I read their titles and the Track, Cause and Owed lines of the candidates below; I did not re-read every row.

Files in use by running work, which a new release should stay out of: `src/common/rdma.c` and `rdma_message.c`
(1.0.5); `src/server/store.c`, `cluster.c`, `efsd.c`, `handler.c`, `member_store.c`, `raft_host.c` (metadata track and
1.0.4); `src/client/read.c`, `inode_rpc.c` (1.0.3, done before 1.0.6 starts).

## 1.0.6: names and directories, fewer requests per call (performance, client only)

The goal behind it is Mike's: faster than NFS with three servers, where the baseline is worst on names (create 7 to 15
times slower, D5). All five items are in the mount (`src/client/efs_fuse/`, `src/client/ops.c`), none in a file listed
above. Each starts with a count of requests per call on a physical host; an item under 5 % of its call is dropped, as
in 1.0.3.

| Row | The call | What is known | Owed before code |
|---|---|---|---|
| [K654](../k/K654.md) | `ls -l` makes one lookup request per entry: the mount has no readdirplus | by source; no figure | requests and seconds for `ls -l` of 1,000 and 100,000 entries |
| [K608](../k/K608.md) | `rename()` sends ten requests, nine of them lookups and attribute reads around the rename | measured (Astra, Dec 29): the nine are about 1.5 of 6.5 ms on one thread; with 16 threads 21 % of call time is the kernel's lookups before the rename | which of the nine the kernel asks for and which the mount adds |
| [K637](../k/K637.md) | `unlink()` and a rename into another directory rescan every entry of the directory and of each ancestor | `unlink()` 181 per second at 200,000 entries against 595 at 60,000 (Astra, 1.0.1, mixed with K633) | the same on 1.0.2 below the split, 10,000 against 60,000 entries |
| [K359](../k/K359.md) | `statvfs()` asks the members one after another, so `df` costs the sum of their answers | by source | seconds per `df` with 3 and with 9 members |
| [K639](../k/K639.md) | the kernel caches no name and no attribute of a mount: every `stat()` and every path step reaches the mount process | by source; the row asks for a design with a right that can be recalled | the design, and Mike's decision on it, before any code. It is the largest possible gain of the five and the only one that can change what a second mount sees, so it may move to its own release |

Not in it, although close: K643 and K642 (open and truncate requests, measured under 5 % on 1.0.2); K334 (a call
right after `close()` waits for three commits: its cost is in the members' `raft_host.c`).

## 1.0.7: error numbers and time stamps as Linux gives them (repairs, client only)

A small repair release after the one for speed, as 1.0.4 follows 1.0.3. Rule: POSIX strictly, and Linux where Linux
is weaker (D180). Every item has a call, a condition and a wrong return value, so each gets a failing test first; the
POSIX suites over TCP and RDMA are the release run.

| Row | Call and condition | Returned now | Owed by Linux or POSIX |
|---|---|---|---|
| [K517](../k/K517.md) | many calls, when a member gives no answer in time | EBUSY | an error Linux has for that call (EIO) |
| [K478](../k/K478.md) | `truncate()`, `ftruncate()`, `fallocate()`, `utimensat()` after a flush without progress for 30 s | EBUSY | EIO |
| [K439](../k/K439.md) | `write()` over data the mount is discarding after a failed save | EBUSY | an error Linux lists for a regular file |
| [K526](../k/K526.md) | `truncate()` to a size beyond the largest file | EIO | EFBIG |
| [K481](../k/K481.md) | `fsync()` on a full store | EIO after 30 s | ENOSPC at once |
| [K412](../k/K412.md) | `ftruncate()` to the file's current size | 0, `st_mtime` and `st_ctime` unchanged | 0, both advanced |
| [K451](../k/K451.md) | `utimensat()` with the current time on the mount's top directory by a user without write access to it | 0 | -1 EACCES |

K517, K478 and K439 are one family (an internal "no answer in time" handed out as EBUSY) and may turn out to be one
change. 1.0.4's list must be compared with this one before it is fixed; I took only rows whose Track does not name
1.0.4.

## Corrected the same day, after the tech lead's reading of rows, branches and source

My first version went by titles for 1.0.7. Three of its seven rows are not what their titles say, and work exists
for three others. Checked by me where marked.

| Row | What is true | Consequence |
|---|---|---|
| K451 | not a defect on devel since Dec 6: the top directory goes through the same access check as any inode (row, Cause line; checked). Its mounted case has passed; the row waits for its closing | **out**: nothing to repair |
| K439 | out of date: `write()` turns EBUSY into EAGAIN today (`src/client/efs_fuse/write.c`, checked). EAGAIN on a blocking descriptor is not on Linux's list for a regular file either, so the row may live on under a new title | **out** until the row is rewritten |
| K517, K478 | a repair is already written, with failing-first units and a mounted check (branch `claude/fix-k517-2`, Dec 24, far behind devel; it has units for K478 too) | in, as a port of that work, not new work |
| K412 | a branch with two routes measured exists (`claude/k412-fix`, Dec 18); the open part is which clock to use, not the code | in, after that choice |
| K481 | its failing case exists (`full_store` in `tests/test_k106_halt_fsync_live.py` on `claude/k106-quota-16g`); the change is in `write.c` | in, after 1.0.4, which has five rows in that file |
| K637 | its cause is in `src/meta/metadata.c`, not in the mount's own files (row, Owners line; checked) | in 1.0.6 only if it can be repaired on the client's side alone, or with the metadata track's word |

**1.0.7 is therefore four items: K517 with K478, K526, K412, K481.**
**1.0.6 is K654, K608, K359, and K637 if it stays in the client.** K639 becomes a release of its own, after a
design and Mike's decision.

Files: 1.0.6 needs `src/client/efs_fuse/main.c` (the operations table, for K654), `lookup.c`, `release.c`,
`namespace.c`, `ll_run.c` and `src/client/ops.c`. They are free of 1.0.3 after its tag, and free of 1.0.4 only when
Grok's branch has ended: 1.0.4 already touches `main.c`, and its open rows name `write.c`, `node_cache.c`,
`inode_rpc.c`, `ll_run.c` and `ops.c`. So both releases start after 1.0.4, not beside it.

All three branches exist locally (28c9d46d50, 2cc5a335d0, b92d7f241c; checked by name, not read).

## Considered and left for later

- **More drives never slower** (K391, K505, K355, K356, K281, K405): Mike's own rule, and K391 has a trace since
  today. All of it is in `src/server/store.c` and the reclaim path, which the metadata track is moving right now, and
  the rows are booked for the storage engine work of 1.1. A release of its own once that branch has landed.
- **Counters and locks shared by all threads** (K309 to K327, 17 rows "speed, not measured"): nothing to release
  before someone measures them. This is discovery work of the kind Astra does.
- **Telemetry** (K302 to K308): a feature, not a handful of repairs.
- **Write rate** (K339, K445, K222, K365, K366, K521): the largest gap to the goal, tied to the metadata log and the
  1.1 fragment work.
- **Rare, seen once** (K158, K337, K346, K375, K390): parked by D67 until reproduced.

## Not checked

No row beyond its head lines; no source; no host. Whether a session I do not know of has one of these rows in work is
for the tech lead to say. Gains are not promised: three of the five 1.0.6 items have no figure yet.

## 1.0.8 and 1.0.9, prepared and not started (fable, Dec 29, later the same day)

Mike asked for two more packages picked from rows nobody works on, with as little conflict with running work as
possible. Both are drafts: no branch, no session, no decision number. Mike on 1.0.8: "we dont move anything, i
simply wont start 1.0.8 just yet"; on 1.0.9: "prepare and document 1.0.9 also".

**1.0.8: many readers on one mount (speed, one file: `src/client/read.c`).** Text:
`review-20261217/in/grok-108-brief-20261229.md`.

| Row | What is slow |
|---|---|
| [K604](../k/K604.md) | batches of chunk fetches use 15 of the 64 fetch workers (by source) |
| [K607](../k/K607.md) | `read()` of a file with holes asks three times for the same two answers (from a review; checked first) |
| [K665](../k/K665.md) | 32 sequential readers are slower in total than 16; the larger part of the cause is not known |
| [K667](../k/K667.md) | an in-order reader loses its read-ahead beside twenty other reads on the same open file; a change only if K401's tests stay green |
| [K322](../k/K322.md) | a counter shared by all readers; measurement only |

Open before it starts (tech lead): two other rows are in the same file, K671 in 1.0.5 (waiting for the 1.0.3 tag)
and K559, proposed for 1.0.4 but not named in its text. Mike moved neither.

**1.0.9: a member's housekeeping, and three test tools.** Text: `review-20261217/in/rel-109-brief-20261229.md`, no
worker named. Files: `src/server/reclaim.c`, `recovery.c`, `put_fence.c` and test files; checked against the
branches in work on Dec 29: only `put_fence.c` is touched elsewhere (six lines on the metadata branch).

| Row | What it is | State of work |
|---|---|---|
| [K534](../k/K534.md) | the telemetry unit test asks for more than the interface promises | written, `2e34ca094d`, never landed |
| [K597](../k/K597.md) | the transport bench uses a wrong inline size and receive depth | written, `claude/xprt-bench-boundary`, never landed |
| [K530](../k/K530.md) | two options of the release test driver end in a NameError | to do |
| [K435](../k/K435.md) | one small file per ended client session is kept for good and read at every start | by reading only; count first |
| [K356](../k/K356.md) | freeing space uses four threads per member however many drives it has | measurement first; kept at 1.5 times with the most drives |
| [K380](../k/K380.md) | after a lost reclaim journal a member keeps removed data of groups it does not host | by source only; show it first |

**Correction (tech lead, checked by me):** "only `put_fence.c` is touched elsewhere" looked at the 1.0.x and
metadata branches only. The paused 1.1 work changes all three server files: `put_fence.c` on `claude/landing-3b`
(+241 -48) and `claude/c3-land-prep-2`, `reclaim.c` on `claude/k585-join` (+288 -31), `recovery.c` on
`claude/c3-land-prep-2` (128 lines). So a change for K435, K356 or K380 would be redone at the joins of 1.1. K356 and
K380 are also named for 1.1 by decisions (D113/D158; the wave 1092 list), and K597 has Mike's word of Dec 28 that
nothing goes ahead of landings 1 to 3: moving any of the three needs his word and a decision number.
What is left without conflict: the three test tools, and for K435, K356 and K380 the measurements and the red
tests only, with no change in the members. That is a package without a release of its own; its results are what
1.1 needs. The draft text is marked accordingly.

Five releases already start from the same commit (1.0.4 to 1.0.7 in work, 1.0.8 drafted); each costs about half a
day of hosts to join and run. The tech lead would not open another before one has come in.

Not checked for 1.0.9: the rows beyond their summary lines; that the two written repairs apply on today's base.

**Mike, Dec 29: "Yes, shrink it".** 1.0.9 is now a preparation package, not a release: K534 and K530 repaired
(test files only); K435, K356 and K380 measured and given a red test, no change in the members; K597 left out
(his word of Dec 28 stands). The draft text is rewritten that way; still not started, no worker named.
