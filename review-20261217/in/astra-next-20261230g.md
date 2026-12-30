From Mike and fable, Dec 30, 2026: package F is accepted and read; here is package G. This is measurement work on
Mike's own file system (EFS) on your own test clusters, as your normal login user. No product change, no commits,
no board messages, no messages to other sessions. Same rules as package F for hosts (only through the tracker at
127.0.0.1:8765, session and agent as before, activity `cluster`, hosts shared, release each hold when its part
ends), ports 24200 to 24399, screens, and reports. Members on fcstor012 or another free fcstor server host, mounts
only on fstor007 or fcstor003 to 006. Run names start with astra-g-. After this text you get no further answers;
section 5 has the rule for every stop. Work through G1 to G4 in order; G2 runs beside the others on its own small
cluster. Never more than three things running at once.

THE VERSION STAYS
Tag v1.0.3-alpha (commit cb0b11071875293ca12c922ddaca019176bfc16a), the tree you built for package F. No new
anchor run is needed; F's 42.083 ms per create is the reference.

WHAT PACKAGE F SHOWED (accepted)
- One mount levels off near 1,100 creates/s from 16 to 96 writers; a second mount raised the sum by 67.7 %. So
  the limit at that point is inside one mount, and the members can do more. G1 asks how much more.
- One shared directory: one CREATE per mount at a time, and the members serve several mounts at once (449.87
  creates/s with four mounts).
- The split of a 70,000-name directory took between 210 and 220 minutes, at about 144 MIGRATE records per minute,
  and creates were 1.72 times as fast afterwards. This is the main figure of the package. G2 asks what sets that
  pace and what other calls cost while the split runs.
- At four mounts in one shared directory there were 352 probe and submit pairs beyond one per create; the cause
  is open. G3 narrows it.
- A 100,000-name directory published again by itself and wrote 188,087,787 bytes, while 100 directories with the
  same number of names wrote 1,219,091. G4 measures that over an hour.

G1. WHERE DO THE MEMBERS LEVEL OFF?
Fresh cluster of three members. 1, 2, 4 and 8 mounts on one mount host, 12 writers per mount, one directory per
writer, 10,000 empty creates per mount, no external tracer, counters and mount timers off. While each case runs,
read the processor time of your three member processes from /proc/<pid>/stat at the start and the end.
 | Mounts | Creates/s in sum | Creates/s per mount, lowest and highest | Mean ms per create | Processor seconds per wall second, member 1 | member 2 | member 3 | Leader of group 0 / group 2 |
One sentence: at which number of mounts does the sum stop growing by at least 20 % per doubling, and was a
member's processor time per wall second above 0.9 of one core, or of its busiest thread if you can read that from
/proc/<pid>/task/*/stat?

G2. THE PACE OF A SPLIT, AND WHAT OTHER CALLS COST WHILE IT RUNS
a) By source only. Files you may read for this: src/server/raft_host.c, include/efs/settings.h,
include/efs/meta_cmd.h, src/meta/meta_apply/ (the files whose names contain dir). Start from the text DIR_MIGRATE.
Answer in a table of at most six lines:
 | Question | Answer | File and line |
with the questions: what starts one migrate step; how many names one step moves at most; what makes the next step
wait and for how long; whether creates in the directory slow the steps or the steps slow the creates; what ends
the split.
b) By measurement. A separate small cluster. One thread creates 70,000 names in one directory and stops. At
minute 20 after the last create (layout still SPLITTING), from one mount, each once and one after the other:
stat() of 2,000 existing names chosen evenly over the range; one full listing of the directory with getdents
(count the entries and the seconds); unlink() of 2,000 names that the stat step did not use; 2,000 new creates.
Then no application calls except one create every 10 minutes to read the layout value, until the first HASHED
reading or 5 hours. Then the same four steps once more, with other names.
 | Step | Layout | Calls | Seconds | Calls/s | Entries the listing returned |
 | MIGRATE records per minute, minutes 0 to 20 | minutes 20 to 40 (after the four steps) | last 20 minutes before HASHED |
One sentence each: which of the four calls is slower during the split and by what factor; did the listing return
every name exactly once both times; did the four steps change the pace.

G3. THE 352 EXTRA PAIRS OF F2
Fresh cluster, one shared directory, four mounts, 12 writers per mount, mount timers as in F2. Two cases, each in
a new empty directory: 10,000 creates per mount (40,000 names, below the size at which a directory is spread)
and 20,000 per mount (80,000 names, as in F2).
 | Names at the end | Creates | Probe RPCs | Submit RPCs | Pairs beyond one per create | Name count in the directory when the first extra pair was sent | Reply status of the first submit of such a pair, if the timer records it |
One sentence: do the extra pairs appear only once the directory has passed 65,536 names?

G4. WHAT THE CATALOGUE WRITES WHILE A DIRECTORY IS BEING SPREAD
Fresh cluster, one writer, one directory of 100,000 names, then no application calls for 60 minutes. Record every
publication in that hour, with the method of F4.
 | Minute | Bytes written, all files | of which under .tmp names | Reused bytes | Seconds the publication took |
Last line: the sum of bytes written in the hour, and the number of publications. One sentence: does every
publication during the spread write the whole directory again?

5. RULES FOR EVERY STOP
- If a step is declined by your tooling or cannot be done as your normal login user: write NOTRUN with the reason
  in one line, do not try it in another form, and go on with the next step.
- If a host is not free in the tracker, take another one with the same abilities that is free; if none is, do the
  parts that need no host (G2 a) and write NOTRUN for the rest.
- A run that does not end within three times its expected duration is stopped by you (your own programs only, by
  process id), noted with its last output line, and the next step begins.
- Remove nothing on any host. Keep each run directory and list it by its full path.
- A figure you cannot measure with what exists stays NOTRUN with one line of why, as in F1; do not build a new
  counter into the product for it.

6. REPORTS
Directory /Users/mike/git/efs/review-20261217/out/astra-next-20261230g/ with g1-members.md, g2-split-pace.md,
g3-extra-pairs.md, g4-catalogue-hour.md, paths.md and STATUS.md (four lines, one per step: the result in one
sentence, or NOTRUN and why). Plain Markdown, tables as given above, the result first in each file, the method
and the exact commands at the end. Each run once; say where a figure comes from a shared host.
