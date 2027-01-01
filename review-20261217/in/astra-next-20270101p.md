From Mike and fable, Jan 1, 2027: package O is read and accepted; here is package P. Thank you: O named
the line (`efs_buf_metadata_alloc` in `src/client/bufpool.c`, the 8 MiB limit), showed that all 63 calls
came from it, and showed that the files were left in order. That is exactly what a repair needs. The
logging copy worked well as a measuring tool, so this package uses it again, three times: once more in
the mount for the budget itself, and twice in the member program for the two slow steps from package N.
Three parts, in order; each part is complete by itself and is written up before the next one starts, so
a stop at any point leaves finished pages. Expect about a day.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No commits, no board messages, no messages to other sessions. Same rules as package O for hosts
(only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts
shared, give each hold back when its part ends and ask anew for the next part), ports 24200 to 24399,
screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask for fcstor004, fcstor009 or
fcstor011: a large store rests there. Nothing on fcstor010. Run names start with astra-p-. Remove nothing
on any host; name what you leave in paths.md. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the
next step. Never more than three things running at once.

THE VERSION STAYS
Commit 7a1711b8fcea, the tree and binaries from packages L to O. Every cluster is fresh: three members,
one store each, TCP, quota 64 GiB per member, every run once; which member leads which group is said in
each part and checked before and after with `efs-mgmt raft-status`.
Logging copies: as in O2, built from the same commit in directories of their own, with added log lines
only, each line with a fixed tag. They change no behaviour and are not committed. P1 uses a copy of
`efs-fuse`; P2 and P3 use ONE copy of the member program `efsd` (build it once for both parts). Show
`git diff --stat` of each copy in the page and keep each diff as a file beside your scripts.

P1. THE 8 MiB BUDGET: WHAT HOLDS IT AND WHAT GIVES IT BACK
O2: at the first ENOMEM the budget held 8,388,464 of 8,388,608 bytes with nothing reserved.
Source first (no host): list every call of `efs_buf_metadata_alloc` and of `efs_buf_metadata_free` in
`src/client/` (`git grep -n efs_buf_metadata_ 7a1711b8fcea -- src/client/`).
 | Record (struct name) | Bytes | Allocated at (file:line) | Given back at (file:line) | What has to happen for it to be given back |
Logging copy of `efs-fuse`: in `efs_buf_metadata_alloc` and `efs_buf_metadata_free` keep one counter of
live bytes per allocation size, and once a minute write one line with tag `P1BUDGET`: the two totals the
function compares (`g_metadata`, `g_meta_reserved`) and the live bytes per size.
Run: the O2 workload (24 writers, create 4,096 bytes with fsync, stat, rename, a new directory every
10,000 files, nothing unlinked) until the first ENOMEM or 45 minutes, whichever comes first. Then stop
the writers and do these five steps one after another on the same mount, reading the `P1BUDGET` line
after each:
  a. wait 5 minutes with nothing running on the mount;
  b. run `sync` on the client host once, wait 2 minutes;
  c. stat every file of ONE batch directory once (10,000 names), wait 2 minutes;
  d. unlink every file of FOUR batch directories (40,000 names), wait 2 minutes;
  e. detach the mount, attach the same logging copy again, list one directory, read the line.
 | Minute | Files created | Budget live bytes | Reserved bytes | Live bytes of the largest size class | Its record |
   (one line per five minutes of the run)
 | Step | Budget live bytes before | after | Change |   (a to e)
Four sentences: which record holds most of the budget, how many bytes of budget one created file costs
on average, which of the five steps gives bytes back and how many, and what the source says has to
happen before that record is given back.

P2. THE UNLINK THAT CROSSES GROUPS: WHERE ITS 5 MS GO
N2: past 65,536 names in one directory, INODE_UNLINK took 6.56 ms for names of an odd lane and 1.41 ms
for names of an even lane.
Logging copy of `efsd`: in `src/server/raft_host.c`, inside `host_unlink_impl`, `host_unlink_txn` and
`host_txn_commit_ex`, one line with tag `P2STEP` at the start and end of each stage a cross-group unlink
passes (gathering the participants, PREPARE sent and answered, DECIDE written, RESOLVE sent and
answered, the wait for the local group to apply), each with a monotonic time in microseconds and the
transaction's identifier, so that the lines of one unlink can be put together. For the single-group
path: one line at its start and one at its end.
Run: one directory filled to 100,000 empty files through a plain mount; one member leads both groups.
Then on a helper mount, 12 threads: create 10,000 more files, then unlink those 10,000.
 | Lane | Unlinks | Median ms in the member, whole request | Gathering | PREPARE | DECIDE | RESOLVE | Wait for apply | Other |
   (two lines: even and odd lane; medians in ms; "Other" is the whole minus the named stages)
 | Stage | Median ms | 99th percentile ms | Runs one at a time for the whole member? (yes/no, with the source line that shows it) |
   (odd lane only)
Three sentences: which stage holds most of the added time, whether that stage lets unlinks of other
directories proceed at the same moment, and how much of the mount-side 6.56 ms is spent outside the
member.

P3. TWO LEADERS: WHERE THE DELEGATION REQUEST WAITS
N4: with the two groups led by two different members, the median of the RAFT_MKFS / DELEGATION request
inside a FUSE callback rose from 9.02 to 66.45 ms and creates fell from 4,059.88 to 2,666.22 per second.
Source first: find in `src/server/handler.c` the function that serves that request, and follow it in
`src/server/raft_host.c` and `src/meta/delegation.c`.
Same logging copy of `efsd`, with tag `P3STEP`: a line when the request arrives, at each point where it
waits (a lock taken, a proposal handed to a group, a wait for a group to apply, a message to the other
member and its answer), and when the answer is sent; monotonic microseconds and a request identifier.
Run, as N4: four helper mounts, 12 writers each, 20,000 creates per mount (empty file, exclusive open,
close). Two cells: one member leads both groups; two different members lead one group each.
 | Leaders | Creates/s in sum | Requests timed | Median ms in the member | Largest stage | Its median ms | Its 99th percentile ms |
 | Leaders | Stage | Median ms | Share of the whole |   (every stage, both cells)
If the logging copy changes the create rate of the one-leader cell by more than 10 % against N4's
4,059.88, say so in the page and keep the figures.
Three sentences: which stage grows when there are two leaders, whether it is a wait for the OTHER member
or a wait inside the member that got the request, and what the source says the request needs from the
group it does not lead.

REPORT
Directory `review-20261217/out/astra-next-20270101p/` in /Users/mike/git/efs: `p1-budget.md`,
`p2-unlink-stages.md`, `p3-two-leaders.md`, `STATUS.md` (one line per part with its main figure) and
`paths.md` (what you left on which host, by full path, and the ports used). Each page: the tables above,
the sentences asked for, then method and commands as in package O. Write no other files in the
repository, commit nothing. At the end all clusters are stopped in the normal way, all mounts detached,
all tracker holds returned; then stop and tell Mike "Package P is complete" with the STATUS lines.
