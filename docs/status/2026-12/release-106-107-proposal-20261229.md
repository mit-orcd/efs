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
