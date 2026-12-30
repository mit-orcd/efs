From Mike and fable, Dec 30, 2026, for the metadata database session (branch astra/meta-102): your package 4
report is read as far as it goes (join 747bb2319b, the retired code taken out in b1fea3191a, the four-part
table), thank you. Mike has decided where the work goes: as much of it as possible goes into release 1.0.4,
not necessarily all. This text says what that means for you. It is development work on Mike's own software, on
your own branch and your own test clusters, as your normal login user. No board messages, no messages to other
sessions; results go into files. The rules of section C of the eight-step text hold for everything here. This
text comes BEFORE the rest of your night steps: do P0 (one small commit) first, then P1 to P4, then go on where you were.

P0. THE COUNT OF 200,002 IS EXPLAINED; STEP 5 IS REPLACED BY ONE SMALL COMMIT
Another session read cluster B's three stopped stores with a read-only reader: directory 1328 holds exactly
200,000 different names, all of them planned, the same on all three members. The directory was still being
spread (66,988 names in the old place, 133,013 in the lanes). Listed page by page on a copy: when no name moves
between two pages the sum is 200,000; when three names move, the sum is 200,002 with 200,000 different names.
So fill_count() in efs_bench.c adds up pages and counts a moved name twice, as the comment in
src/meta/meta_apply/readdir.c allows; the mount drops such repeats. Nothing is wrong in the store or the listing.
Step 5 of the eight-step text (5.0 to 5f) is therefore NOT done. Instead, one commit in efs_bench.c:
fill_count() counts different names, and names that are not in the loader's plan, beside the plain sum; the
self-check passes when different names equal the planned number and unplanned names are 0, and it prints all
three figures. A unit for it with a listing that repeats two names. After that commit cluster B's fill may go on
to its 2^22 checkpoint, and step 7 (cluster A to 2^27) as written. Nothing beyond 2^27 is started: that stays
Mike's decision, and his word today is "not yet".

P5. TWO THINGS THE 1.0.4 LINE DOES DIFFERENTLY; TAKE ITS FORM AT YOUR NEXT JOIN
- host_formation_complete(): 1.0.4 carries it in the form of commit 952871702c on branch claude/104-meta
  ("formation_complete reads the store until it has answered 1"). Your form reads the store four times under
  h->mu at every status request. When you join next, keep the 1.0.4 form and drop yours; do not merge the two.
- --meta-fill stays out of 1.0.4. It is a loader for your track and stays on your branch, with the corrected
  count of P0.

WHAT HAPPENS WITH YOUR WORK
- First, by another session, from your branch as it is: what leaves a normal server, its stores and its
  messages unchanged: part A (the moves into libefs-meta.a), formation_complete, reading a stopped store, and
  the metadata calls of efs-bench. You do nothing for this; do not reorder or rewrite your history.
- Second, only if it is ready and read in time: the metadata-only server (parts B, C and D). One thing stands
  in its way today, and it is yours to repair: P1.
- devel now holds release 1.0.3 (`git merge-base --is-ancestor v1.0.3-alpha devel` answers yes). So step 9 of
  the night text applies: one more join of devel, as P3 below.

P1. PART C MUST LEAVE A NORMAL SERVER'S STORE AS IT IS
What is there today, read on your branch at 778daed321: a spread directory's lane rows are written and read
under stored key kind 70 (EFS_KV_KIND_DIR_LANE) on EVERY server, whatever its kind:
    src/meta/meta_apply/attr.c   lines 179 and 245
    src/meta/meta_apply/lanes.c  line 407
    src/meta/meta_apply/mtime.c  lines 57 and 121
    src/meta/meta_apply/rows.c   lines 211 and 267
Release 1.0.3 wrote those rows for directories under the older kind, EFS_KV_KIND_LANE. A store written by
1.0.3 and opened by your branch would therefore show an older st_mtime for such a directory in stat(), and a
log entry written by 1.0.3 and applied by your branch would produce other rows than 1.0.3 produced. A repair
release must open the stores of the release before it and give the same answers.
Wanted:
 a. A normal server (data and metadata) keeps EFS_KV_KIND_LANE for directories, exactly as 1.0.3 does. Only a
    metadata-only server uses EFS_KV_KIND_DIR_LANE. The two kinds of cluster are already kept apart when
    servers greet each other, so no store ever holds both.
 b. ONE place chooses the kind (one function that the seven sites above call), not seven conditions.
 c. First, alone, as its own commit: a unit that is red on 778daed321. It takes a store written by the tag
    v1.0.3-alpha (build the tag's programs in a tree of their own; create one directory, spread it past its
    split threshold or use the smallest case in which 1.0.3 writes lane rows for a directory, set its times,
    stop the servers in the normal way), opens it with your branch's normal server, and asserts: stat() of the
    directory returns the same st_mtime and st_ctime as before the stop; and the stored keys of that directory
    are still of kind EFS_KV_KIND_LANE after one more create in it.
 d. Then the change as its own commit, and the unit green. Beside it, your own tests of part C on a
    metadata-only server still green: there the kind stays 70.
 e. In the report, a table of every place in src/ that names EFS_KV_KIND_DIR_LANE (there are about 15, among
    them kv_lsm.c, txn.c, query_catalog.c, query_disk.c, raft_host.c line 6580):
       | File and line | What it does with the kind | On a normal server after your change |
    Places that only accept both kinds when reading may stay as they are; say so per line.
 The identity file needs nothing: a full store keeps version 16.

P2. WHAT A NORMAL SERVER RUNS DIFFERENTLY, LINE BY LINE
The reader starts with src/server/efsd.c, because every server starts and stops through it and your branch
changes 547 lines there. Write for that file, and then for handler.c, raft_host.c, cluster.c and store.c:
    | File | Function | Lines changed | Runs on a normal server (yes / only metadata-only) | What changes for a normal server, in one sentence, or "nothing: moved text" |
For every "yes" line that is not moved text: the test that covers it, by name. If no test covers it: say
"none", do not write one now.
One paragraph at the end: the order of steps when a normal server starts and when it stops, on devel and on
your branch, and every difference between the two orders.

P3. ONE MORE JOIN OF DEVEL
After P1: `git merge devel` once (write down `git rev-parse devel` first; that commit goes into the first line
of the merge message). Expected stops: documents only. Then the checks of step 9c of the night text, once. Name
the newest green joined commit as "ready to read" at the top of the report.

P4. SAY WHAT IS NOT READY
At the top of the report, three lists, each line with its reason: what of parts B, C and D you consider ready
for a release that existing clusters are upgraded to; what is not; what was never run on a cluster with mounts.
A short honest list is worth more to the reader than a long one.

REPORT
/Users/mike/git/efs/review-20261217/out/astra-meta-102-partc.md for P1, P2 and P4 (plain Markdown, the tables
as given, every statement about the source with file, function and lines); P3 goes into the join table of
status-4. When P1 to P4 are written, go on with the steps of the eight-step text and the night text where you
left them. No push, no join into devel by you, no change to release notes, row files or
docs/status/decisions.md.
