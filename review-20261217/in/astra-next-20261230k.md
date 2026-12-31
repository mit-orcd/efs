From Mike and fable, Dec 30, 2026: package J is read and accepted; here is package K. Thank you: J changed what
we thought. One mount levels off at 12 writers, below the 16 slots, so the slots are not what holds it; and
half of a create's time lies after the submit's answer, inside the mount. Both came out because you measured
what was asked and said plainly what the figures do not show. This is measurement work on Mike's own file
system (EFS) on your own test clusters, as your normal login user. No product change, no commits, no board
messages, no messages to other sessions. Same rules as package J for hosts (only through the tracker at
127.0.0.1:8765, session and agent as before, activity `cluster`, hosts shared, give each hold back when its
part ends), ports 24200 to 24399, screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask
for fcstor004, fcstor009 or fcstor011: a large store rests there. Nothing on fcstor010. Run names start with
astra-k-. Remove nothing on any host; name what you leave in paths.md. After this text you get no further
answers; if your tooling declines a step, write NOTRUN with the reason in one line, do not try it in another
form, go on with the next step. Never more than three things running at once.

THE VERSION STAYS
Tag v1.0.3-alpha (commit cb0b11071875293ca12c922ddaca019176bfc16a), the tree and binaries of packages F to J.

WHAT PACKAGE J SHOWED (accepted), AND WHAT EACH PART OF K ASKS
- J3a: of 5.989 ms for one create, the submit takes 2.954 ms and 2.760 ms pass AFTER its answer before the
  mount replies to the kernel. K1 asks what the mount does in that time, and which part grows with writers.
- J3a: the submit itself takes 2.954 ms with one writer and no queue. K2 asks how much of that is time in
  sync calls on the members.
- J3c: one leader for both groups gave 3,850 creates/s, two leaders 3,034, one run each. K3 runs the pair
  once more in the other order.

K1. WHAT THE MOUNT DOES AFTER THE SUBMIT'S ANSWER, AND WHAT GROWS WITH WRITERS
a) Extend YOUR timing helper (not the product) so that inside one kernel CREATE it records EVERY request the
mount sends to a member, of any type, with type, member, send time and answer time; and the same for the
RELEASE that follows the create (the close of the new file).
b) Fresh cluster of three members, one mount with the helper loaded, 10,000 empty creates in all per cell, one
directory per writer, each file closed at once. Three cells: 1 writer, 12 writers, 24 writers.
For each cell, medians in ms:
 | Writers | Before the probe | Probe | Between probe and submit | Submit | After the submit's answer | Whole create | The close that follows |
c) For the 1-writer cell: every request type seen inside "After the submit's answer" and inside the close:
 | Where | Request type | Member | Requests per create | Median, ms |
If no request is sent in "After the submit's answer", say so; then the time is local work of the mount.
d) By source only, at the tag. Files you may read: src/client/efs_fuse/open.c, src/client/efs_fuse/namespace.c,
src/client/efs_fuse/release.c, src/client/inode_rpc.c, src/client/ops.c. From the submit's answer to the reply
to the kernel: the steps the mount takes, in order, each with file and line, and for each whether it sends a
request, waits on a lock or a condition, or writes a file. At most ten lines:
 | Step | File and line | Sends a request / waits / local work |
e) Two sentences: where do the 2.760 ms go, and which column of b) grows most from 1 to 24 writers?

K2. HOW MUCH OF THE SUBMIT IS TIME IN SYNC CALLS
The cluster of K1, one mount, ONE writer, 10,000 empty creates, no helper. During the timed interval run
`strace -f -c -w -e trace=fsync,fdatasync,sync_file_range -p <pid>` on the member that leads group 0 and, in
the same run, on one member that leads neither group. If strace is not on the host, the cells are NOTRUN;
install nothing. Read `efs-mgmt raft-status` on all three members before and after and keep the outputs.
 | Member | Its role for group 0 / group 2 | Sync calls | Sync calls per create | Mean ms per sync call | Summed sync ms per create |
and one line: creates/s of this run beside the 160.32 of J2 with no tracer.
One sentence: of the 2.954 ms of one submit, how many ms does the leader spend in sync calls, and how many
the other member?

K3. ONE LEADER OR TWO, ONCE MORE IN THE OTHER ORDER
As J3c, four mounts x 12 writers each, no tracer, fresh cluster, but this time cell T first (two different
leaders), then cell S (one member leads both), each once.
 | Cell | Order in this run | Leader of group 0 / group 2 | Creates/s in sum | Median create, ms | 99th percentile, ms |
Copy the two lines of J3c below them and mark them J3c.
One sentence: is one leader faster in both orders, and by how much in each?

REPORT
Directory review-20261217/out/astra-next-20261230k/ with STATUS.md (one line per part), k1-after-answer.md,
k2-sync-share.md, k3-leaders.md and paths.md, in the form of package J: the finding first in bold, the table,
then method and commands. Every cell is a figure you measured or NOTRUN with its reason. Say beside the
figures what else ran on the shared hosts. When all three parts are written, give all holds back, leave the
clusters stopped, and report "Package K is complete" with the four lines of STATUS.md.
