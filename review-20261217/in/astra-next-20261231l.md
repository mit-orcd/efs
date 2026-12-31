From Mike and fable, Dec 31, 2026: package K is read and accepted; here is package L, the last of this series.
Thank you: K1 is the most useful single table of the whole series. One empty file, created and closed, costs
six replicated exchanges (submit, open, and four in the close), each near 3 ms, and K2 counts about twelve
sync calls per create on a member. K3 settled the leader question in both orders. That is now enough to plan
changes from. One thing is still open before anyone plans: all of F to K ran on v1.0.3-alpha, and devel has
since taken in the new metadata engine. Package L repeats the three deciding tables on devel, once, so we
know which findings still stand. This is measurement work on Mike's own file system (EFS) on your own test
clusters, as your normal login user. No product change, no commits, no board messages, no messages to other
sessions. Same rules as package K for hosts (only through the tracker at 127.0.0.1:8765, session and agent as
before, activity `cluster`, hosts shared, give each hold back when its part ends), ports 24200 to 24399,
screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask for fcstor004, fcstor009 or
fcstor011: a large store rests there. Nothing on fcstor010. Run names start with astra-l-. Remove nothing on
any host; name what you leave in paths.md. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the next
step. Never more than three things running at once.

THE VERSION CHANGES
Commit 7a1711b8fcea of /Users/mike/git/efs (local devel, not pushed). Bring it to fcstor012 and fstor007 and
build it the way you brought and built the tag for package F, into new directories whose names start with
astra-l-. Do not switch branches or commit in /Users/mike/git/efs. This build uses protocol 33 and store
version 19, so every cluster of L is fresh; it does not open the stores of F to K. If the build or the first
start of the members does not succeed, write what it printed, mark all of L NOTRUN, and stop.

L1. ONE MOUNT, MORE WRITERS (J2 again)
Fresh cluster of three members, one mount, no helper, 10,000 empty creates per cell, one directory per
writer, each file closed at once. Cells: 1, 8, 12, 16, 24, 48 writers.
 | Writers | Creates/s on devel | Creates/s in J2 (I2 for 48) | Median create, ms | 99th percentile, ms |
One sentence: where does one mount level off now, and at what rate?

L2. INSIDE ONE CREATE AND ITS CLOSE (K1 again)
The cluster of L1, one mount with your timing helper, cells of 1 and 24 writers.
 | Writers | Before the probe | Probe | Submit | After the submit's answer | Whole create | The close that follows |
and for the 1-writer cell
 | Where | Request type | Member | Requests per create | Median, ms |
One sentence: are there still six exchanges near 3 ms each for one created and closed file? If a count or a
type differs from K1, name it.

L3. ONE LEADER OR TWO (K3 again)
Fresh cluster, four mounts x 12 writers, no helper, cell S (one member leads both groups) and cell T (two
leaders), once each, S first.
 | Cell | Leader of group 0 / group 2 | Creates/s in sum on devel | Creates/s in K3 | Median create, ms |
One sentence: is one leader still faster, and by how much?

REPORT
Directory review-20261217/out/astra-next-20261231l/ with STATUS.md (one line per part), l1-one-mount.md,
l2-one-create.md, l3-leaders.md and paths.md, in the form of package K: the finding first in bold, the table,
then method and commands. Every cell is a figure you measured or NOTRUN with its reason. Say beside the
figures what else ran on the shared hosts. When all three parts are written, give all holds back, leave the
clusters stopped, and report "Package L is complete" with the four lines of STATUS.md. This series ends with
L; you will hear from Mike what comes after it.
