From Mike and fable, Jan 2, 2027: package Q is read and accepted; here is package R. Thank you: Q1
showed that at the first ENOMEM 17,452 of 17,454 linked records could have been taken away, and that
the clean-up is only called from the write and append calls, never from the call that got ENOMEM; Q2
showed that more data slots move the wait from MIRROR to the two status slots per peer; Q3 showed that
12 directories give 4.24 times the rate of one and that the added time is the wait for apply. Each of
the three now has one next question, and this package measures exactly those three.
Three parts, in order; each part is complete by itself and is written up before the next one starts, so
a stop at any point leaves finished pages. Expect about a day.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No commits, no board messages, no messages to other sessions. Same rules as package Q for hosts
(only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts
shared, give each hold back when its part ends and ask anew for the next part), screens, and reports.
NEW PORTS: 26610 to 26699 (the earlier range is used up; 26600 to 26609 belong to another run). Members on fcstor012. Mounts on fstor007. Do
not ask for fcstor004, fcstor009 or fcstor011: a large store rests there. Nothing on fcstor010. Run names
start with astra-r-. Remove nothing on any host; name what you leave in paths.md. After this text you get
no further answers; if your tooling declines a step, write NOTRUN with the reason in one line, do not try
it in another form, go on with the next step. Never more than three things running at once.

A NEW VERSION
Commit 5b7c4a916bc1 (local branch devel in /Users/mike/git/efs holds it). This is the merged source of
the next release; packages L to Q ran on 7a1711b8fcea. So each part starts with ONE reference cell that
repeats a cell of package P or Q on the new commit, and its page gives both figures side by side.
Every cluster is fresh: three members, one store each, TCP, quota 64 GiB per member, every run once;
which member leads which group is said in each part and checked before and after with
`efs-mgmt raft-status`.
Measuring copies: built from commit 5b7c4a916bc1 in directories of their own, not committed. Each part
says what its copy adds. Show `git diff --stat` of each copy in the page and keep each diff as a file
beside your scripts. Your tags of packages P and Q (`P1BUDGET`, `Q1KEEP`, `P2STEP`, `Q2PEER`) may be
carried over to the new commit where a part asks for them.

R1. ENOMEM ON STAT AND RENAME: CLEAN UP AT THE PLACE THAT RUNS OUT OF ROOM
Q1: the linked records were free to go, but `efs_dcache_trim_metadata` (`src/client/write.c`) is called
only from `src/client/efs_fuse/write.c` and `src/client/efs_fuse/append.c`. `efs_buf_metadata_alloc`
(`src/client/bufpool.c`) only compares with the 8 MiB limit. Its callers for stat and rename are in
`src/client/efs_fuse/delegation.c` (two places that ask for a `pending_open` and a `pending_attr`).
Question: if those two places call the clean-up once and ask again, does ENOMEM go away, and what does
one clean-up cost the call that makes it?
Copy A of `efs-fuse` (reference): the `P1BUDGET` and `Q1KEEP` lines only.
Copy B of `efs-fuse`: copy A, and at each of the two places in `delegation.c`: when
`efs_buf_metadata_alloc` returns NULL, call `efs_dcache_trim_metadata()` once, then call
`efs_buf_metadata_alloc` once more. The clean-up is called by the caller, after the first call has
returned (Q1 noted the order: cache locks first, then the limit's lock). One line with tag `R1TRIM` per
such event: which of the two places, linked records before, records taken away, microseconds the
clean-up took, and whether the second call got its memory (1 or 0).
Two runs, the P1 workload each (24 writers, create 4,096 bytes with fsync, stat, rename, a new directory
every 10,000 files, nothing unlinked), 45 minutes each, run to the end also after an ENOMEM:
 cell 1: copy A.  cell 2: copy B.
Report file `r1-cleanup-at-the-caller.md`:
 | Cell | Copy | Files created | Files/s | ENOMEM on stat | ENOMEM on rename | Minute of the first ENOMEM | R1TRIM events | Second call got memory | Median µs per clean-up | Largest µs per clean-up |
 | Cell | stat median ms | stat 99th percentile ms | rename median ms | rename 99th percentile ms |
 | Minute | Cell 1 linked records | Cell 1 bytes in use | Cell 2 linked records | Cell 2 bytes in use |   (every 5 minutes)
Then four sentences: does cell 1 on the new commit show the first ENOMEM about where Q1 saw it (minute
27.5, 601,260 files); does cell 2 show any ENOMEM; what one clean-up costs; does cell 2 change files/s
or the 99th percentiles by more than 5 %.
Copy B is a measuring copy for this question only. It is not a repair and goes nowhere.

R2. TWO LEADERS: THE STATUS SLOTS
Q2: with 128 data slots the wait for a MIRROR connection fell to 0.001 ms, and the time moved to the
proof connections, which come from the status slots: `EFS_PEER_STATUS_CONNS` 2 in
`src/server/peer_pool.c` (next to `EFS_PEER_DATA_CONNS` 32).
Question: with more status slots, do creates per second with two leaders rise?
Measuring copies of `efsd`, each with the `Q2PEER` lines and TWO numbers set:
 | Cell | `EFS_PEER_DATA_CONNS` | `EFS_PEER_STATUS_CONNS` | Mounts |
 | 1 (reference, Q2's first cell) | 32 | 2 | 4 |
 | 2 | 128 | 2 | 4 |
 | 3 | 128 | 8 | 4 |
 | 4 | 128 | 32 | 4 |
 | 5 | 32 | 32 | 4 |
Same placement as P3 and Q2: group 0 led by one member, group 2 by another, four mounts creating, same
duration as Q2. One cell more at the end, with the copy of the best of cells 2 to 5, and ONE member
leading both groups, as the figure to compare with (P3: 4,062.49 creates/s on the old commit).
Report file `r2-status-slots.md`:
 | Cell | Data slots | Status slots | Leaders | Creates/s in sum | Median ms in member | Median ms getting MIRROR connection | Median ms getting proof connection (home) | Median ms getting proof connection (receiver) | Median ms send through answer |
Then three sentences: which cell is highest and by how much over cell 1; where the largest stage is in
that cell; how far that cell stays under the one-leader figure.

R3. UNLINKS IN 12 DIRECTORIES: WHAT THE APPLY WAIT WAITS FOR
Q3: from 1 to 12 directories the median wait for apply grew from 1.3185 to 4.8400 ms, nearly all of it
inside `host_waiter_sleep` (`src/server/group_view.c`, called at the place P2 named in
`src/server/raft_host.c`).
Question: while those callers sleep, is the apply step itself busy the whole time, or does it wait for
entries to arrive?
Measuring copy of `efsd`: the `P2STEP` lines, and in `host_apply` (`src/server/raft_host.c`) a clock
around each call. One line with tag `R3APPLY` per second and group: calls in that second, milliseconds
spent inside `host_apply` in sum, the largest single call in milliseconds, and the number of
`host_waiters_wake` calls in that second.
Two cells, Q3's method (17 directories of 70,000 empty files made first, two plain mounts for odd and
even directory numbers, then unlinks): cell 1 with 1 directory at a time (reference), cell 2 with 12.
Report file `r3-apply-wait.md`:
 | Cell | Directories | Unlinks/s in sum | Median ms wait for apply (odd lane) | Group | Median `host_apply` calls per second | Median ms inside `host_apply` per second | Largest single call ms | Median wakes per second |
Then three sentences: what share of each second group 0 and group 2 spend inside `host_apply` with 1
and with 12 directories; whether one wake serves one caller or several (calls per wake); which of the
two, a busy apply step or entries arriving late, the figures point to.

REPORTS
Directory `review-20261217/out/astra-next-20270102r/` in /Users/mike/git/efs: the three pages named
above, `STATUS.md` with one line per part, and `paths.md` with every directory left on a host and every
script and diff on the Mac. Figures with their unit; one run each, said so. End your last message with
the line "Package R is complete".
