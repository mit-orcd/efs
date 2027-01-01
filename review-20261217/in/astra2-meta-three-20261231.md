From Mike and fable, Dec 31, 2026, for Astra agent 2: a new piece of measurement work. It comes BEFORE package
L; do L after it. Run the metadata database of the current code as a cluster of three members on three ORCD
hosts, run the usual six-operation performance series on it, and report. This is measurement work on Mike's
own file system (EFS) on your own test cluster, as your normal login user. No product change, no commits, no
board messages, no messages to other sessions. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the next
step. Never more than three things running at once.

THE CODE
Commit 7a1711b8fcea of /Users/mike/git/efs (local devel, not pushed). It holds the metadata engine as joined.
Do not switch branches or commit in /Users/mike/git/efs, and do not work in /Users/mike/git/efs-wt-astra-meta-105
(another agent's). Bring the commit to the hosts and build it the way you brought and built the tag for
package F, into new directories whose names start with astra2-m3-.

WHAT TO READ FIRST (only these)
- scripts/evidence/d173-batch/README.md, six.c, six.mk, six_summary.py at that commit: the client program
  `six`, how it is built, how a store is seeded, and how its output is reduced.
- /Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/astra102-package5/d173-three-20261230/d173-250m-measurements.md,
  sections "Standalone baseline" and its Method: the series as agent 1 ran it, and its figures to compare with.
  Read that directory; write nothing into it.

HOSTS
Three different ORCD hosts, one member on each, plus the client on the first member's host as in the Method.
Ask the tracker at 127.0.0.1:8765 for three free hosts among fcstor003, fcstor005, fcstor006, fcstor008 and
fcstor012 (session and agent as before, activity `performance`, since these are rate figures); if fewer than
three are free, wait and ask again every 10 minutes for up to one hour, then NOTRUN. Do not ask for
fcstor004, fcstor009 or fcstor011 (a large store rests there), nothing on fcstor010, fcstor013 to fcstor015
are out of use. Ports 26300 to 26399. Stores under /data1/NN/astra2-m3-20261231/ in a numbered directory you
choose on each host, never in /data1 itself and never in a directory named m1 or m2. All processes in
screens. Give every hold back when the series ends. Remove nothing on any host; name what you leave in
paths.md.

THE CLUSTER
Three members started in metadata-only mode, the same build on all three, TCP, started as in the Method
(no discovery, EFS_BATCH_OBS=1; EFS_RPC_PROF, EFS_OPID_STATS and D173_EVENTS unset). Seed a FRESH store with
the README's standard seed to the size of agent 1's first baseline (14.328 million inode rows). Write down
how long the seeding took and the store size per member as the program reports it (no directory walks).

THE SERIES
As in the Method: two leader placements, "together" (one member leads group 0 and group 2) and "split"
(two members); for each placement a fresh start of the three members, one warm-up, then five measured rounds
with 32 threads; `efs-mgmt raft-status` on all three members before and after each placement, kept. Then
compare both groups' digests across the three members.
 | Operation | Together, median ops/s | Split, median ops/s | Together p99, ms | Split p99, ms | Agent 1's figure at 14.328M, together / split |
with the six rows Lookup, Getattr, Readdir, Rename, Unlink, Mkdir. The last column is copied from agent 1's
page with the commit it names; if the page gives none for that size, write "none".
Below the table, one line each:
- seeding time and store size per member;
- whether the three members' digests agree for both groups after each placement;
- the largest and smallest round of each operation, so the spread is visible;
- what else ran on the three hosts during the series, as the tracker shows it.
Then stop all three members normally and leave the store in place.

REPORT
Directory review-20261217/out/astra2-meta-three-20261231/ with STATUS.md (three lines: build, cluster and
seeding, series), six-operations.md and paths.md: the finding first in bold, the table, then method and the
commands as run. Every cell is a figure you measured or NOTRUN with its reason. Report "metadata three-member
series is complete" with the lines of STATUS.md. Then go on with package L.
