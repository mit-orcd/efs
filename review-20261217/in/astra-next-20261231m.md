From Mike and fable, Dec 31, 2026: package L is read and accepted; here is package M. Thank you: L answered
what we needed. On devel one mount now reaches about 1,840 creates/s (1,120 before), the six exchanges per
created and closed file are all still there, and one leader for both groups is now 48 % faster than two. So
the engine raised the ceiling and left the per-file cost as it was. I said L would be the last of the series;
Mike asked for one more, a large one: a cost map of EVERY common operation on devel, not only create. It is
long on purpose, five parts, expect a day or more. Do the parts in order; each part is complete by itself
and is written up before the next one starts, so a stop at any point leaves finished pages.
This is measurement work on Mike's own file system (EFS) on your own test clusters, as your normal login
user. No product change, no commits, no board messages, no messages to other sessions. Same rules as package
L for hosts (only through the tracker at 127.0.0.1:8765, session and agent as before, activity `cluster`,
hosts shared, give each hold back when its part ends and ask anew for the next part), ports 24200 to 24399,
screens, and reports. Members on fcstor012. Mounts on fstor007. Do not ask for fcstor004, fcstor009 or
fcstor011: a large store rests there. Nothing on fcstor010. Run names start with astra-m-. Remove nothing on
any host; name what you leave in paths.md. After this text you get no further answers; if your tooling
declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with the
next step. Never more than three things running at once. If the full-EFS series on three hosts
(astra2-full-efs-three-20261231.md) has not been done yet, it comes after this package, not before.

THE VERSION STAYS
Commit 7a1711b8fcea, the tree and binaries you built for package L. Every cluster is fresh: three members,
one store each. Unless a part says otherwise: one member leads both groups (arrange it as in L3, cell S, and
check it before and after every cell with `efs-mgmt raft-status`), TCP, quota 64 GiB per member, every cell
once.

M1. THE COST OF EACH OPERATION, ONE WRITER AND 24
One mount with your timing helper. Extend the helper (not the product) so that it records, for ANY kernel
request the mount serves, every request the mount sends to a member, with type, member, send time and answer
time, as it did for CREATE and RELEASE.
Prepare with a second, plain mount: 24 directories, each with 2,000 empty files and 200 files of 4,096 bytes.
Then on the helper mount, for each operation below, 10,000 calls in all, once with 1 thread and once with 24
threads (each thread in its own directory):
  stat of an existing file            (one call: stat)
  open and close of an existing file  (open O_RDONLY, close)
  read of 4,096 bytes                 (open, read, close)
  write of 4,096 bytes, new file      (open O_CREAT, write, close)
  the same with fsync before close
  append 4,096 bytes to an existing file, fsync, close
  mkdir
  rmdir of an empty directory
  rename inside one directory
  rename into another directory
  unlink
  chmod
  truncate to 0 of a 4,096-byte file
  symlink, then readlink
  hard link
  listing a directory of 2,000 names  (opendir, readdir to the end, closedir; 240 listings in all)
 Table 1, one row per operation:
 | Operation | Calls/s, 1 thread | Median ms, 1 thread | Calls/s, 24 threads | Median ms, 24 threads | 99th percentile ms, 24 threads |
 Table 2, for the 1-thread cells, one row per request type an operation sends:
 | Operation | Kernel request | Request type sent | Member | Requests per call | Median, ms |
 Table 3, one row per operation:
 | Operation | Exchanges per call | Of these near 3 ms (2 to 4 ms) | Summed exchange ms | Time outside exchanges, ms |
Three sentences: which operations need more than one exchange near 3 ms, which need none, and which three
operations lose most from 1 to 24 threads (rate at 24 divided by rate at 1).

M2. DIRECTORY SIZE
Plain mount, 12 writers, all into ONE directory. Fill it in steps to 1,000, 10,000, 100,000 and 1,000,000
names (empty files). At each of the four sizes, before going on, measure in that directory:
create of 10,000 more files; stat of 10,000 existing names chosen at random; unlink of 10,000 of the files
just created; one full listing.
 | Names in the directory | Create/s | Stat/s | Unlink/s | Full listing, s | Names listed per s | Fill time to this size, s |
Read the store size per member as `efs-mgmt` reports it at each size (no directory walks).
 | Names | Store bytes, member 1 | member 2 | member 3 | Bytes per name |
One sentence per column: does it stay level, or does it change with the size, and by what factor from 1,000
to 1,000,000?

M3. FILE SIZE
Plain mount, one writer, then 8 writers each with its own file. Sizes 4 KiB, 64 KiB, 1 MiB, 16 MiB, 256 MiB,
4 GiB (the 4 GiB size with one writer only). For each size: write the file with 1 MiB calls (or one call if
smaller) and fsync at the end; detach the mount and attach it again; read the file back to the end and
compare its SHA-256 with the one of what you wrote. For sizes up to 1 MiB use 1,000 files per writer, for
16 MiB use 32, above that one.
 | Size | Writers | Write MiB/s | Files/s | Read MiB/s after a fresh attach | SHA-256 equal |
Then, for 4 KiB and 1 MiB only, the same write without the final fsync, close only.
 | Size | Writers | With fsync, files/s | Close only, files/s |
Two sentences: at which size does the rate stop being set by the per-file cost and start being set by the
bytes; and what does the final fsync cost per file?

M4. MORE MOUNTS
Plain mounts, 12 writers per mount, 10,000 empty creates per mount, each closed at once. Cells: 1, 2, 4, 8
and 16 mounts, all started together, once with one leader for both groups and once with two leaders.
 | Mounts | Writers in all | Creates/s in sum, one leader | Median ms | Creates/s in sum, two leaders | Median ms |
During the 8-mount cell with one leader, on fcstor012: `top -b -n 5 -d 5` limited to the three member
processes, and on fstor007 the same for the mount processes; keep the outputs.
 | Process | Mean CPU % over the five samples |
Two sentences: where does the sum stop rising, and which process is busiest at that point?

M5. FOUR HOURS OF STEADY WORK
One plain mount, 24 writers, one leader. For four hours each writer repeats: create a file of 4,096 bytes
with fsync, stat it, rename it, and unlink every second file it made, in a new directory every 10,000 files.
Each writer logs one line per minute with its counts. Every 10 minutes read `efs-mgmt raft-status` and the
store size of the three members.
 | Hour | Creates/s | Stat/s | Rename/s | Unlink/s | Slowest minute, creates/s | Fastest minute, creates/s |
 | Minute 0 / 60 / 120 / 180 / 240 | Store bytes per member | Files present |
One plot or one table of creates/s per minute for all 240 minutes (a table of 24 ten-minute means is enough).
Three sentences: does the rate drift over the four hours and by how much; does the store size follow the
number of files present or the number of files ever created; and were there minutes far below the mean, and
what did the members' own log lines say in those minutes (quote at most three lines).
At the end detach, stop the three members normally, start them once more, attach, and count the files:
 | Files expected | Files found | Members agree per `efs-mgmt raft-status` |

REPORT
Directory review-20261217/out/astra-next-20261231m/ with STATUS.md (one line per part, written when that
part ends), m1-operations.md, m2-directory-size.md, m3-file-size.md, m4-mounts.md, m5-four-hours.md and
paths.md, in the form of package L: the finding first in bold, the tables, then method and commands. Every
cell is a figure you measured or NOTRUN with its reason. Say beside the figures what else ran on the shared
hosts. When all five parts are written, give all holds back, leave the clusters stopped, and report
"Package M is complete" with the lines of STATUS.md.
