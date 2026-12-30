From Mike and fable, Dec 30, 2026: package H is read and accepted; here is package I. Thank you: H settled all
four questions. The parts that make it usable are again the careful ones: the bound 27 to 122 in H1, the note
that 8B ran beside a release hold, the second scan in H3, and "one member only" in H4. This is measurement work
on Mike's own file system (EFS) on your own test clusters, as your normal login user. No product change, no
commits, no board messages, no messages to other sessions. Same rules as package H for hosts (only through the
tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts shared, give each hold back
when its part ends), ports 24200 to 24399, screens, and reports. Members on fcstor012. Mounts on fstor007, as in
H. Do not ask for fcstor004, fcstor009 or fcstor011: another long run needs them alone. Nothing on fcstor010.
Run names start with astra-i-. Remove nothing on any host; name what you leave in paths.md. After this text you
get no further answers; if your tooling declines a step, write NOTRUN with the reason in one line, do not try it
in another form, go on with the next step. Never more than three things running at once.

THE VERSION STAYS
Tag v1.0.3-alpha (commit cb0b11071875293ca12c922ddaca019176bfc16a), the tree and binaries of packages F to H.

WHAT PACKAGE H SHOWED (accepted), AND WHAT EACH PART OF I ASKS
- H2: 3,008 and 3,072 creates/s at four and eight mounts; sync calls took 13 % and 4 % of the interval. So the
  members do not wait for their disks. I2 asks whether the limit belongs to the members or to each mount.
- H3: all 316 pauses follow NOT_PRIMARY from member 1, the first after 65,595 opens. I1 asks what they cost.
- H4: a quiet hour costs nothing. One create afterwards wrote 147,366,209 bytes and took 60.9 s to show. I3
  asks what that amount follows: the size of the directory changed, or the size of everything.

I1. WHAT THE PAUSES COST (no host needed: the records kept from H3, and one more source file)
You may now also read include/efs/busy_pace.h at the tag. It defines EFS_BUSY_PACE_MS, the cell H3 left NOTRUN.
a) One line: the wait in ms for attempt 0, 1, 2, 3, 4 and above, by that file.
b) From the H3 records of the 80,000-name case:
 | Mount | Creates | Creates with a pause | Summed pause time, s | Run time of this mount, s | Pause share |
and one line for all four mounts together.
c) For the 304 create calls with a pause and for the 79,695 without: median and 99th percentile of the whole
call, from the kernel request to its reply, in ms. Two lines.
d) One sentence: what share of the run's time went into these pauses, and how much longer does a create with a
pause take than one without?

I2. DOES THE CREATE LIMIT BELONG TO THE MEMBERS OR TO EACH MOUNT
Fresh cluster of three members. Each cell once, no tracer on any process, each with fresh directories, one
directory per writer, 10,000 empty creates per mount, each closed at once, as in H2 run A. Cells in this order:
 4 mounts x 3 writers, 4 x 6, 4 x 24, 4 x 48, then 1 mount x 48 writers.
(4 x 12 and 8 x 12 are known from H2; copy those two lines into the table and mark them H2.)
 | Mounts | Writers per mount | Writers in all | Creates/s in sum | Median create, ms | 99th percentile, ms |
Before and after each cell, for the member that leads group 0, read /proc/<pid>/task/*/status and keep, per
thread name, the difference of voluntary_ctxt_switches and of nonvoluntary_ctxt_switches. Give the five thread
names with the largest voluntary difference per cell:
 | Cell | Thread name | Threads of that name | Voluntary switches | Per create |
Read `efs-mgmt raft-status` on all three members before and after each cell and keep the outputs.
One sentence: does the sum stay near 3,000 creates/s when the writers in all go from 12 to 192, and is one
mount with 48 writers slower than four mounts with 12 each?

I3. WHAT THE AMOUNT WRITTEN FOR ONE CREATE FOLLOWS (start this first; it has the waits)
One cluster, one mount, one writer, member 1 observed with the same system call list and the same stage trace
setting as H4. Steps, one after another; after each step wait until the view on member 1 shows all names, then
go on. "Measure" means: for the first publication after that step, the cells of the table below.
 1. make directory d1 with 10,000 empty files
 2. one create in d1                                   measure
 3. make directory d2 with 40,000 empty files
 4. one create in d1                                   measure
 5. one create in d2                                   measure
 6. make directory d3, empty, and one create in it     measure
 7. one create in d1, 10 minutes after step 6          measure
 | Step | Names in the directory changed | Names in all | Catalogue bytes written | Of which under temporary names | Bytes kept from the view before | Files replaced | Seconds from the change to the new view |
One sentence: does the amount written for one create follow the directory that changed, or the names in all?
A second sentence: by these cells, what would one create cost in a store of one million names?

REPORT
Directory review-20261217/out/astra-next-20261230i/ with STATUS.md (one line per part), i1-pause-cost.md,
i2-create-limit.md, i3-one-create.md and paths.md, in the form of package H: the finding first in bold, the
table, then method and commands. Every cell is a figure you measured or NOTRUN with its reason. Say beside the
figures what else ran on the shared hosts. When all three parts are written, give all holds back, leave the
clusters stopped, and report "Package I is complete" with the four lines of STATUS.md.
