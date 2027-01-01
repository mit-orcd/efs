From Mike and fable, Jan 1, 2027: package P is read and accepted; here is package Q. Thank you: P1 showed
that 17,459 linked `dcache_ent` records of 480 bytes hold the whole 8 MiB and that nothing short of a new
mount process gives them back; P2 gave the four stage times of the unlink that crosses groups; P3 showed
that with two leaders the request waits 39 ms for one of 32 connections to the other member. Each of the
three now has one open question, and this package measures exactly those three.
Three parts, in order; each part is complete by itself and is written up before the next one starts, so
a stop at any point leaves finished pages. Expect about a day.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No commits, no board messages, no messages to other sessions. Same rules as package P for hosts
(only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts
shared, give each hold back when its part ends and ask anew for the next part), screens, and reports.
NEW PORTS: 26500 to 26599 (the earlier range is used up). Members on fcstor012. Mounts on fstor007. Do
not ask for fcstor004, fcstor009 or fcstor011: a large store rests there. Nothing on fcstor010. Run names
start with astra-q-. Remove nothing on any host; name what you leave in paths.md. After this text you get
no further answers; if your tooling declines a step, write NOTRUN with the reason in one line, do not try
it in another form, go on with the next step. Never more than three things running at once.

THE VERSION STAYS
Commit 7a1711b8fcea, the tree and binaries from packages L to P. Every cluster is fresh: three members,
one store each, TCP, quota 64 GiB per member, every run once; which member leads which group is said in
each part and checked before and after with `efs-mgmt raft-status`.
Logging copies as in package P: built from the same commit in directories of their own, added log lines
only, each line with a fixed tag, not committed. Q1 needs a new copy of `efs-fuse`. Q3 uses the P2 copy
of `efsd` as it is. Q2 needs the P copy of `efsd` with ONE number changed (said in Q2). Show
`git diff --stat` of each copy in the page and keep each diff as a file beside your scripts.

Q1. WHY THE LINKED RECORDS STAY
P1: after the writers stopped, 17,459 linked `dcache_ent` records held 8,380,320 bytes; idle time, sync,
stat and unlink gave back 0 bytes; the log had 20 pressure messages, so `efs_dcache_trim_metadata`
(`src/client/write.c`) ran and still took nothing away. That function removes a linked record only when
`dcache_metadata_idle` says yes.
Source first (no host): write down the condition in `dcache_metadata_idle` term by term, and for each
term the place in `src/client/` that sets it and the place that clears it.
 | Term | Set at (file:line) | Cleared at (file:line) | What has to happen for it to clear |
Logging copy of `efs-fuse`: in `efs_dcache_trim_metadata` count, per call, the linked records looked at,
the records taken away, and for each record that stays the FIRST term of `dcache_metadata_idle` that
keeps it. Write one line with tag `Q1KEEP` at the end of every call (call number, looked at, taken away,
one count per term) and the same line once a minute from the P1 logger, also when no call happened.
Run: the P1 workload (24 writers, create 4,096 bytes with fsync, stat, rename, a new directory every
10,000 files, nothing unlinked) until the first ENOMEM or 45 minutes, whichever comes first. Then stop
the writers and do these four steps one after another on the same mount, reading the `Q1KEEP` line and
the `P1BUDGET` line after each:
  a. wait 2 minutes with nothing running on the mount;
  b. write ONE new file of 64 MiB through the mount with fsync and close it, wait 2 minutes;
  c. open, read one byte of, and close every file of ONE batch directory (10,000 names), wait 2 minutes;
  d. rename every file of that batch directory back to the name it had before its rename, wait 2 minutes.
 | Minute | Files created | Linked records | Calls of the trim so far | Taken away so far | Kept by term 1 | term 2 | ... |
   (one line per five minutes of the run, one column per term of the condition)
 | Step | Linked records before | after | Budget live bytes before | after | Term that keeps most records after the step |
   (a to d)
Four sentences: which term keeps most linked records at the first ENOMEM, which operation of the
workload (create, write with fsync, stat, rename) sets that term and leaves it set, whether any of the
four steps clears it, and what the source says has to happen for it to clear.

Q2. TWO LEADERS: THE 32 CONNECTIONS
P3: with two leaders, 61 % of the member time was the wait for a connection to send MIRROR; all 32 slots
of the data class (`EFS_PEER_DATA_CONNS` in `src/server/peer_pool.c`) were in use at 94 % of the starts;
one exchange kept its slot for 9.785 ms.
Logging copy of `efsd`: the P copy, plus lines with tag `Q2PEER` in the member that RECEIVES a MIRROR
request: when it arrives, at each point where it waits (source check, proposal handed to the group, wait
for the group to apply), and when the answer is sent; monotonic microseconds and a request identifier.
Build it three times, the copies differing in one number only: `EFS_PEER_DATA_CONNS` 32 (as it is), 64,
and 128. These are measuring copies, not committed.
Run, as P3 with two leaders (two different members lead one group each): four helper mounts, 12 writers
each, 20,000 creates per mount (empty file, exclusive open, close). Five cells, each on a fresh cluster:
  32 slots with four mounts (repeats P3's cell); 64 slots with four mounts; 128 slots with four mounts;
  32 slots with ONE mount; 32 slots with TWO mounts.
 | Slots | Mounts | Creates/s in sum | Median ms in the member | Median ms waiting for the MIRROR connection | Starts with every slot in use (%) | Median ms send through answer |
 | Stage in the receiving member (32 slots, four mounts) | Median ms | 99th percentile ms | Share of the 9.785 ms |
If the 32-slot, four-mount cell differs from P3's 2,773.76 creates/s by more than 10 %, say so in the page
and keep the figures.
Three sentences: how creates per second change from 32 to 64 to 128 slots, where the time goes once the
wait for a connection is gone (name the stage that is then largest), and which stage in the receiving
member takes most of the time an exchange keeps its slot.

Q3. THE UNLINK THAT CROSSES GROUPS, IN MANY DIRECTORIES AT ONCE
P2: the unlink of an odd lane took 6.385 ms in the member against 1.544 ms for an even lane, and the
mount sent one unlink at a time because all names were in one directory. The open question is whether
directories side by side add up.
The P2 copy of `efsd` with `P2STEP`, unchanged. One member leads both groups.
Prepare through plain mounts: 12 directories, each filled to 70,000 empty files (fill them side by side,
one writer per directory).
Run on one helper mount, three cells one after another on the same cluster: 1 directory, 4 directories,
12 directories in use at the same time, ONE thread per directory. In each cell every thread creates
5,000 more files in its directory and then unlinks those 5,000; a directory is used in one cell only
(cell 1 uses directory 1, cell 2 directories 2 to 5, cell 3 uses 6 to 12 and five more that you fill in
the same way before the run, so prepare 17 directories in all).
 | Directories | Unlinks/s in sum | Unlinks/s per directory | Median ms in the member, odd lane | even lane | Most unlinks inside PREPARE at one moment | inside DECIDE | inside RESOLVE |
 | Directories | Stage | Median ms | 99th percentile ms |   (odd lane; the five stages of P2, all three cells)
Three sentences: whether unlinks per second in sum grow with the number of directories (give the factor
from 1 to 12), which stage grows most when 12 directories run side by side, and whether the source line
you named in P2 for that stage explains it.

REPORT
Directory `review-20261217/out/astra-next-20270101q/` in /Users/mike/git/efs: `q1-linked-records.md`,
`q2-peer-connections.md`, `q3-unlink-directories.md`, `STATUS.md` (one line per part with its main
figure) and `paths.md` (what you left on which host, by full path, and the ports used). Each page: the
tables above, the sentences asked for, then method and commands as in package P. Write no other files in
the repository, commit nothing. At the end all clusters are stopped in the normal way, all mounts
detached, all tracker holds returned; then stop and tell Mike "Package Q is complete" with the STATUS
lines.
