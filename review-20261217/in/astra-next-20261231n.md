From Mike and fable, Dec 31, 2026: package M is read and accepted; here is package N. Thank you: M is the
cost map we asked for, and it is kept. Five things in it need a closer look, and they are the five parts
below: the rename into another directory that does not get faster with more threads, the rates that drop
as one directory grows, the slow drift over four hours, the second leader that costs instead of helping,
and the restart and recount that M5 could not finish. Each part asks one question and ends in one table
and two or three sentences. Do the parts in order; each part is complete by itself and is written up
before the next one starts, so a stop at any point leaves finished pages. Expect about a day.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No product change, no commits, no board messages, no messages to other sessions. Same rules as
package M for hosts (only through the tracker at 127.0.0.1:8765, session and agent as before, activity
`cluster`, hosts shared, give each hold back when its part ends and ask anew for the next part), ports
24200 to 24399, screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask for fcstor004,
fcstor009 or fcstor011: a large store rests there. Nothing on fcstor010. Run names start with astra-n-.
Remove nothing on any host; name what you leave in paths.md. After this text you get no further answers;
if your tooling declines a step, write NOTRUN with the reason in one line, do not try it in another form,
go on with the next step. Never more than three things running at once.

THE VERSION STAYS
Commit 7a1711b8fcea, the tree and binaries you built for packages L and M, so that every figure compares
with M. Every cluster is fresh unless a part says otherwise: three members, one store each, one member
leads both groups (check it before and after every cell with `efs-mgmt raft-status`), TCP, quota 64 GiB
per member, every cell once. Your timing helper from M1 (it records every request a mount sends to a
member with type, member, send time and answer time) is used again; extend the helper only, not the
product.

N1. RENAME INTO ANOTHER DIRECTORY
M1: 120 calls/s with 1 thread, 125 with 24, median 188 ms at 24 threads. Every other operation gained
at least 3.7 times.
One helper mount, 24 directory pairs prepared as in M1. Run 10,000 renames into another directory with
1, 2, 4, 8 and 24 threads, each thread in its own pair of directories.
 | Threads | Calls/s | Median ms | Request type sent | Requests per call | Median ms of that request |
Then one more cell with 24 threads where all threads use the SAME pair of directories.
Read the source for the request type with the longest median: in `src/client/` where it is sent and in
`src/server/raft_host.c` or `src/meta/` where it is served. Name the function and the lines where requests
of different threads wait for one another (a lock, a queue, one request at a time per group).
Three sentences: which request holds the time, where in the source the waiting happens, and whether
renames in unrelated directories have to wait for one another by design of that code.

N2. WHERE THE DIRECTORY GETS SLOW
M2: create and unlink rates held to 10,000 names and were much lower at 100,000; unlink fell to a fifth
at 1,000,000.
One plain mount for filling and one helper mount for timing. One directory. Fill it with empty files to
10,000, 20,000, 50,000, 100,000, 200,000 and 500,000 names. At each size, on the helper mount: create
10,000 more files, stat 10,000 existing names at random, unlink the 10,000 added files; 12 threads.
 | Names | Create/s | Unlink/s | Stat/s | Slowest request type in create | its median ms | Slowest request type in unlink | its median ms |
At 10,000 and at 500,000 names also read, for the busiest member, five samples of `top -H -b -n 1`
for the member process during the unlink step, and keep them.
 | Names | Thread name | Mean CPU % |   (the five busiest threads at each of the two sizes)
Then read the source that serves the slowest unlink request and name the function and lines whose work
grows with the number of names in the directory (a scan, a list that is walked, a record that is
rewritten whole).
Three sentences: between which two sizes does the rate drop, which request carries the added time, and
what in the source grows with the directory.

N3. DRIFT OVER TIME, OR DRIFT WITH THE NUMBER OF FILES
M5: creates fell 21.6 % over four hours while the number of files present rose to 2.1 million.
Two runs of 90 minutes each, same workload as M5 (24 writers; create 4,096 bytes with fsync, stat,
rename, a new directory every 10,000 files), each on a fresh cluster:
  run A: every writer unlinks EVERY file it made, so the number of files present stays near zero;
  run B: no writer unlinks anything, so the number of files present grows twice as fast as in M5.
Each writer logs one line per minute. Every 10 minutes read `efs-mgmt raft-status` and `efs-mgmt status`.
 | Run | Creates/s minutes 1-10 | minutes 41-50 | minutes 81-90 | Change first to last | Files present at the end | Store bytes per member at the end |
M5 also counted 24 stat calls that returned an error. In both runs, log for every call that does not
return 0: the minute, the call, the errno, the path's directory number.
 | Run | Call | errno | Count | First minute | Last minute |
Three sentences: does the rate follow elapsed time or the number of files present, how do A and B compare
with M5's first 90 minutes, and which errno did the stat calls return (or "none seen").

N4. ONE LEADER AND TWO, AT FOUR MOUNTS
M4: at four mounts one leader gave 4,078 creates/s and two leaders 2,682.
Four helper mounts, 12 writers each, 20,000 creates per mount (create an empty file with exclusive open,
close). Two cells: one member leads both groups; two different members lead one group each (arrange it
as in L3 and check it before and after).
 | Leaders | Creates/s in sum | Request type sent | Requests per create | Median ms | 99th percentile ms |
   (one line per request type, both cells)
During each cell, five samples of `top -b -n 1` for the three member processes, five seconds apart.
 | Leaders | Member 1 CPU % | Member 2 CPU % | Member 3 CPU % |
Two sentences: which request types are slower with two leaders and by how much, and is any member
busier than one CPU in either cell.

N5. STOP, START AND RECOUNT
M5's last step did not run: the status check gave up after 15 s while the members needed about 48 s to
listen again.
One plain mount, 24 writers, one leader, 30 minutes of the M5 workload (unlink every second file). Each
writer keeps its own list of the files that must exist at the end. Then: detach, stop the three members
normally, start them once more, and wait for `efs-mgmt status` to answer with a limit of 10 minutes,
asking every 10 seconds; write down the second at which each member's log shows its listener and the
second at which status first answers. Then attach and count.
 | Files expected | Files found | Files expected and absent | Files present and not expected |
 | Member | Seconds from start to listener | Seconds to first status answer | Last 3 log lines before the listener |
 | Members agree per `efs-mgmt raft-status` | Leader of group 0 | Leader of group 2 |
For 1,000 files chosen at random from the lists: read each and compare its SHA-256 with the one the
writer recorded.
 | Files read | SHA-256 equal |
Two sentences: is every file there with the right content, and what were the members doing in the
seconds before they listened (from their own log lines).

REPORT
Directory review-20261217/out/astra-next-20261231n/ with STATUS.md (one line per part, written when that
part ends), n1-rename-across.md, n2-directory-steps.md, n3-drift.md, n4-leaders.md, n5-restart.md and
paths.md, in the form of package M: the finding first in bold, the tables, then method and commands.
Every cell is a figure you measured or NOTRUN with its reason. Say beside the figures what else ran on
the shared hosts. When all five parts are written, give all holds back, leave the clusters stopped, and
report "Package N is complete" with the lines of STATUS.md.
