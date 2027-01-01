From Mike and fable, Jan 1, 2027: package N is read and accepted; here is package O. Thank you: N answered
all five questions and N5 settled the restart point from M5. One result needs a closer look, and this
package has only that one topic: in N3 run B, stat returned ENOMEM (12) nine times and rename three times
while 1,768,419 files were present, and run A with no files present saw none. M5 counted 24 such stat
calls. We want to know which line of the source produces that number and what has to be true for it to
happen. Four parts, in order; each part is complete by itself and is written up before the next one
starts, so a stop at any point leaves finished pages. Expect about half a day.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No commits, no board messages, no messages to other sessions. Same rules as package N for hosts
(only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts
shared, give each hold back when its part ends and ask anew for the next part), ports 24200 to 24399,
screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask for fcstor004, fcstor009 or
fcstor011: a large store rests there. Nothing on fcstor010. Run names start with astra-o-. Remove nothing
on any host; name what you leave in paths.md. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the
next step. Never more than three things running at once.

THE VERSION STAYS
Commit 7a1711b8fcea, the tree and binaries you built for packages L to N. Every cluster is fresh: three
members, one store each, one member leads both groups (check it before and after every run with
`efs-mgmt raft-status`), TCP, quota 64 GiB per member, every run once.
One thing is new: in O2 you may build ONE extra copy of the mount program `efs-fuse` from the same commit
in a directory of its own, with added log lines only (see O2). That copy is a measuring tool. It is not
committed, it changes no behaviour, and the members keep the unchanged binaries.

O1. READ THE SOURCE: EVERY PLACE THAT CAN ANSWER 12
No host needed. Follow the two calls from the mount inward and list every place that can end in ENOMEM
for the caller.
 stat: `src/client/efs_fuse/getattr.c`, `src/client/efs_fuse/lookup.c`, `src/client/efs_fuse/support.c`
 and what they call in `src/client/ops.c` and `src/client/inode_rpc.c`.
 rename: `ll_rename_run` in `src/client/efs_fuse/ll_run.c`, `efs_fuse_rename_at` in
 `src/client/efs_fuse/release.c`, `efs_client_rename_at` in `src/client/ops.c`,
 `efs_client_rpc_rename_at` in `src/client/inode_rpc.c`.
 Both: the function `efs_rc_to_errno` (find it with `git grep -n efs_rc_to_errno src/`) and every member
 answer code it turns into ENOMEM; for each such code, where `src/server/raft_host.c` or `src/meta/` sets
 it on the paths that serve INODE_LOOKUP, INODE_GETATTR and INODE_RENAME_AT.
 | Call | File and line | Condition in the source | Kind | Grows with files present? |
 Kind is one of: memory request not met (malloc, calloc, realloc returned nothing) · a fixed limit of
 the mount reached (name the constant or setting and its value) · answer code from a member · other.
 "Grows with files present" is yes, no, or unclear, with half a sentence why.
Two sentences: how many places there are for each call, and which of them can depend on the number of
files the mount has seen.

O2. SEE IT HAPPEN AND NAME THE LINE
Build the measuring copy of `efs-fuse`: at every place from the O1 table that is inside the mount
program, add one line to the mount's log just before the return, with a fixed tag `O2SITE`, the file, the
line and the values the condition compares (for a limit: the count and the limit). Add nothing else.
Build it with the same command as the normal one, into its own directory; show `git diff --stat` of that
tree in the page, and keep the diff as a file beside your scripts.
Run N3's run B again with that mount (24 writers, create 4,096 bytes with fsync, stat, rename, a new
directory every 10,000 files, nothing unlinked), for 90 minutes. Every minute record from the client
host, for the mount process: resident memory and virtual size from `/proc/<pid>/status`, and the number
of threads. Every 10 minutes `efs-mgmt raft-status` and `efs-mgmt status`. Writers log every call that
does not return 0 as in N3, with the time to the millisecond.
 | Minute | Files present | Creates/s | Mount resident MiB | Calls with errno 12 in that minute | O2SITE lines in that minute |
   (one line per ten minutes, and one extra line for every minute that has an errno 12)
 | Call | Time of the call | O2SITE file and line | Values in the log line |
   (one line per call that returned 12; "no O2SITE line within 1 s" when the log has none)
If a call returns 12 and the mount log has no O2SITE line near it, the number came from a member or from
the kernel before the mount saw the call: say which, using your timing helper's record of the requests
of that thread at that time (answer code of the last request, or no request at all).
Three sentences: which line answered 12, what the compared values were, and how many files were present
at the first one.
If no call returns 12 in 90 minutes, write that down with the counts, skip O3 and go to O4.

O3. WHAT MAKES IT HAPPEN SOONER OR LATER
Only for the line or lines O2 named. Two short runs of at most 45 minutes each, same workload and same
measuring mount, each on a fresh cluster:
 run C: as O2, and each writer does one extra stat on a name chosen at random from ALL files it has made
   so far, after every create (so the mount looks at old names again);
 run D: as O2, and the client host's kernel is asked once a minute, by your normal login user and only
   with what that user may do, how many objects of this mount it holds: the `fuse_inode` line of
   `/proc/slabinfo` if your user can read it, otherwise write "not readable" and go on without it.
 | Run | Minute of the first errno 12 | Files present then | Mount resident MiB then | Calls with errno 12 in sum |
   (O2's run as the first line, then C and D)
Two sentences: does looking at old names again bring the first one forward, and does the number follow
files present, mount memory, or neither.

O4. AFTER AN ERRNO 12: DOES THE SAME CALL WORK THE NEXT TIME
On the cluster and mount of the last run that showed an errno 12 (or O2's, if none did), while the files
are still there: for every path that got a 12 (at most 50), call stat on it again once, then list its
directory and check that the name is there once, with size 4,096. For every rename that got a 12, check
whether the old name, the new name, or both are present.
 | Call that got 12 | Paths checked | Second stat returned 0 | Name present once with size 4,096 | Old name present | New name present |
Then detach the mount, attach a plain mount with the unchanged `efs-fuse`, and repeat the same checks
once.
Two sentences: is a 12 a passing answer that the next call does not repeat, and did every file end up
under exactly one name.

REPORT
Directory `review-20261217/out/astra-next-20270101o/` in /Users/mike/git/efs: `o1-sites.md`,
`o2-line.md`, `o3-sooner-later.md`, `o4-after.md`, `STATUS.md` (one line per part with its main figure)
and `paths.md` (what you left on which host, by full path, and the ports used). Each page: the table or
tables above, the sentences asked for, then method and commands as in package N. Write no other files in
the repository, commit nothing. At the end all clusters are stopped in the normal way, all mounts
detached, all tracker holds returned; then stop and tell Mike "Package O is complete" with the STATUS
lines.
