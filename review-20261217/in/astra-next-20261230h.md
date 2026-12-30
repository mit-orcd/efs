From Mike and fable, Dec 30, 2026: package G is read and accepted; here is package H. Thank you: G answered all
four questions, and the careful parts (the second scan of the log in G2, the NOTRUN cells in G3, "one member
only" in G4) are what make the figures usable. This is measurement work on Mike's own file system (EFS) on your
own test clusters, as your normal login user. No product change, no commits, no board messages, no messages to
other sessions. Same rules as package G for hosts (only through the tracker at 127.0.0.1:8765, session and agent
as before, activity `cluster`, hosts shared, give each hold back when its part ends), ports 24200 to 24399,
screens, and reports. Members on fcstor011 or fcstor012. Mounts on fcstor003 only: a release test runs on
fstor007 and fcstor004 to 006 tonight, and eight busy mounts beside it would bend its figures and yours. If the
tracker declines fcstor003, go on with a part that needs no host (H1, H3a) and try again after each part. Use
fstor007 or fcstor004 to 006 only once the tracker shows no hold of the release sessions on them. fcstor003 is
shared with another worker's builds; say so beside the figures of H2. Nothing on fcstor010. Run names start with astra-h-. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the next
step. Never more than three things running at once.

THE VERSION STAYS
Tag v1.0.3-alpha (commit cb0b11071875293ca12c922ddaca019176bfc16a), the tree and binaries of packages F and G.

WHAT PACKAGE G SHOWED (accepted), AND WHAT EACH PART OF H ASKS
- G1: three members level off near 3,000 creates/s at four mounts; both leaders use about two cores, yet no
  thread uses more than 0.353 of one. So the members wait for something that is not processor time. H2 asks
  for what.
- G2: the split moves about 148 names a minute whatever else runs, and by source at most one name per step.
  A directory of 70,000 names takes 3.5 hours. H1 asks where each second of that goes.
- G3: every repeated create exchange has a pause of 50.04 to 50.15 ms in it. That is a fixed wait in the mount,
  not load. H3 finds it and the reply that leads to it.
- G4: one member wrote 10.4 GB in an hour for one directory of 100,000 names. But that hour lay inside the
  split, so the directory did change each minute. H4 asks what an hour costs when really nothing changes.

H1. WHERE A SECOND OF THE SPLIT GOES (no host needed: the log kept from G2, and the source)
a) From the continuous log of G2 on member 1 (your saved offsets), for the 2,958 MIGRATE records of minutes 0 to
20: the time between each record and the next, from the one-second samples you kept, as a table:
 | Records in one second | Number of such seconds |
and one line: how many seconds had no record at all. If your samples cannot give this, say so and give what
they can.
b) By source, same files as G2a. In one maintenance pass, how many visits can a directory get, and how many of
them can move a name? Name the constants (with file and line) that a change of pace would have to touch: the
wait between passes, the visits per pass, names per visit. Table of at most five lines:
 | What limits the pace | Value today | File and line | What else uses the same constant |
c) One sentence: from a) and b), is the pace set by a timer, by the time one move takes, or by both, and what
would a pace of ten times today's need by your reading. No change is asked for.

H2. WHAT THE MEMBERS WAIT FOR AT THEIR LIMIT
Fresh cluster of three members; 4 mounts and then 8 mounts, as in G1 (12 writers per mount, one directory per
writer, 10,000 empty creates per mount). Two runs per case, because a system call counter slows the members:
run A as in G1 with no counter; run B with `strace -f -c -e trace=fsync,fdatasync,sync_file_range,pwrite64,pwritev
-p <pid of the leader of group 0>` on that one member for the timed interval.
If strace is not on the member's host, the sync columns are NOTRUN; install nothing.
Before and after every run read `efs-mgmt raft-status` on all three members and keep the two outputs.
 | Mounts | Run | Creates/s in sum | Log entries committed, group 0 / group 2 (difference of the two readings) | Sync calls on the traced member | Entries per sync call | Mean seconds per sync call | Share of the interval inside sync calls |
Also from /proc/<pid>/status of each member at the end of each run A: the number of threads, beside the number
of connections the mounts hold (G1 showed 592 tasks at eight mounts).
One sentence: at the limit, what share of the leader's time is spent inside sync calls, and how many entries
does one sync call carry at 4 and at 8 mounts?

H3. THE 50 ms IN A REPEATED CREATE
a) By source only. Files you may read: src/client/inode_rpc.c, src/client/efs_fuse/namespace.c,
src/client/efs_fuse/open.c, src/client/ops.c, src/client/progress.c. Find every wait of 50 ms (or a wait that
starts at 50 ms and grows) on the way of a create from the kernel request to its reply. Table:
 | File and line | Which answer from a member leads to this wait | What is sent again after it |
b) Your timing helper of G3 stores the reply type but not the status. Extend YOUR helper (not the product) so
that it also stores the status field of each reply, and run the 80,000-name case of G3 once more: four mounts,
one shared directory, 20,000 creates per mount.
 | Status of the reply before the pause | Member that sent it | Its role for group 0 / group 2 | Count |
and the three cells of G3 that were NOTRUN, if the helper now gives them.
c) One sentence: which answer starts the pause, and does it begin only after the directory holds 65,536 names?

H4. WHAT AN HOUR COSTS WHEN NOTHING CHANGES (the long part; start it first, beside the others)
One cluster, one mount, as in G4, member 1 observed with the same system call list as G4. Three directories,
made one after another by one writer, each then left alone:
 - small: 60,000 names (below the point where a directory is spread);
 - spread: 70,000 names, and wait until a create in it reports HASHED (about 220 minutes in G2; probe once
   every 10 minutes with one create, as you did);
 - then no call at all on the mount for 60 minutes.
Observe only that last hour, after HASHED, with both directories at rest.
 | Minute | Publications in this minute | Bytes written, all files | Of which under temporary names | Bytes kept from the generation before |
One line per minute if there is a publication; if there are none, one line that says so for the whole hour.
One sentence: with nothing changing, does a member still publish, and how many bytes an hour?
If the hour shows no publication at all, make one change (one create in the small directory) and note what the
next publication writes: all name indexes again, or only what belongs to that directory.

5. EVERY STOP
A run that does not end within three times its expected duration is stopped by you (your own programs only, by
process id) and noted with its last line. Stop your clusters in the normal way when a part ends. Leave your
run directories where they are and list them; remove nothing on a host.

6. REPORT
Directory /Users/mike/git/efs/review-20261217/out/astra-next-20261230h/ with h1-split-second.md,
h2-member-limit.md, h3-fifty-ms.md, h4-quiet-hour.md, paths.md and STATUS.md (one line per part, written again
after each part). Each page: the answer sentence first, then the table, then method and commands, as in G.
Figures from shared hosts say so. A cell you could not fill is NOTRUN with its reason.
