From Mike and fable, Dec 30, 2026: package I is read and accepted; here is package J. Thank you: I gave three
clear answers. What makes them usable again: the note that the label efsd groups many threads (so the switch
counts name no function), the two shares in I1 kept apart, and "NOTRUN for a million-name directory" in I3.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login user.
No product change, no commits, no board messages, no messages to other sessions. Same rules as package I for
hosts (only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`, hosts
shared, give each hold back when its part ends), ports 24200 to 24399, screens, and reports. Members on
fcstor012. Mounts on fstor007. Do not ask for fcstor004, fcstor009 or fcstor011: a large store rests there.
Nothing on fcstor010. Run names start with astra-j-. Remove nothing on any host; name what you leave in
paths.md. After this text you get no further answers; if your tooling declines a step, write NOTRUN with the
reason in one line, do not try it in another form, go on with the next step. Never more than three things
running at once.

THE VERSION STAYS
Tag v1.0.3-alpha (commit cb0b11071875293ca12c922ddaca019176bfc16a), the tree and binaries of packages F to I.

WHAT PACKAGE I SHOWED (accepted), AND WHAT EACH PART OF J ASKS
- I3: the amount written for one create follows the directory that changed: 18.16 MB at 10,001 names,
  94.59 MB at 40,001, and 147.37 MB at 60,001 in H4. J1 asks which files carry that amount.
- I2: one mount with 48 writers makes 1,114 creates/s; four mounts with 12 each make 3,008. So each mount has
  its own limit, and all mounts together have a second one near 3,000. J2 asks where the limit of one mount
  begins. J3 asks about the second one.
- I1 and I2: an ordinary create takes 7.4 to 8.9 ms even with few writers. J3 also asks where those ms go.

J1. WHICH FILES CARRY THE AMOUNT WRITTEN FOR ONE CREATE (no host needed: the records kept from I3 and H4)
a) For I3 step 2 (10,001 names), I3 step 5 (40,001 names) and the H4 create (60,001 names), per file kind of
the new view (the endings .a, .d, .i, .n, .r, the manifest, and the temporary sort files as one line):
 | File kind | Bytes at 10,001 | Bytes at 40,001 | Bytes at 60,001 | Bytes per name at each size |
b) One line per file kind: does it grow in step with the names of that directory, faster, or not at all?
c) One sentence: which two kinds carry most of the amount, and what does the amount per name come to at each
of the three sizes?

J2. WHERE THE LIMIT OF ONE MOUNT BEGINS
a) By source only, at the tag. Files you may read: src/client/inode_rpc.c, src/client/client_internal.h,
include/efs/opid.h. How many creates can one mount have under way at the same time, which constant sets that
number (file and line), and where does the next create wait when the number is reached? Three lines.
b) Fresh cluster of three members, ONE mount, no tracer, each cell once with fresh directories, one directory
per writer, 10,000 empty creates in all per cell, each closed at once. Writers: 1, 4, 8, 12, 16, 20, 24, 32.
(1 mount x 48 writers is known from I2; copy that line and mark it I2.)
 | Writers | Creates/s | Median create, ms | 99th percentile, ms |
c) One sentence: from which number of writers on does the rate stop rising, and does that number agree with
the constant of a)?

J3. WHERE THE MS OF ONE CREATE GO, AND WHETHER THE SECOND LIMIT BELONGS TO ONE MEMBER
a) From the J2 cell with ONE writer, with your timing helper of H3 loaded in that one mount (helper only, no
product change): for the 10,000 creates, median and 99th percentile in ms of
 | Part of one create | Median, ms | 99th percentile, ms |
with the lines: first request (the probe) from send to answer; second request (the submit) from send to
answer; everything else between the kernel request and its reply. If the helper slows that cell, say by how
much against the same cell of J2 b) run with no helper.
b) By source only, at the tag. Files you may read: src/server/raft_host.c, src/raft/raft.c. On the way of one
create's submit from its arrival at the leading member to its answer: every fixed wait or timer (a sleep, a
timed wait on a condition, a pass that runs on a period), with its value. At most eight lines:
 | File and line | What waits there | Value | Does every create meet it, or only some |
c) Two cells, four mounts x 12 writers each, as in H2 run A, no tracer. Read `efs-mgmt raft-status` first.
Cell S: group 0 and group 2 led by the same member. Cell T: led by two different members. To get from one to
the other use `efs-mgmt raft-step-down <node:port> <group> <target-node-id>` once, wait until all three
members name the new leader, then run the cell. If the command does not move the leader, the cell you could
not reach is NOTRUN.
 | Cell | Leader of group 0 / group 2 | Creates/s in sum | Median create, ms | 99th percentile, ms |
d) Two sentences: which part of one create carries most of its ms, and does the rate near 3,000 creates/s
change when the two groups are led by one member or by two?

REPORT
Directory review-20261217/out/astra-next-20261230j/ with STATUS.md (one line per part), j1-files.md,
j2-one-mount.md, j3-one-create.md and paths.md, in the form of package I: the finding first in bold, the
table, then method and commands. Every cell is a figure you measured or NOTRUN with its reason. Say beside the
figures what else ran on the shared hosts. When all three parts are written, give all holds back, leave the
clusters stopped, and report "Package J is complete" with the four lines of STATUS.md.
