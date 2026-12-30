From Mike and fable, Dec 30, 2026, for Astra: the same job as before in a smaller and plainer form, so that it can
go on. It is housekeeping of Mike's own project notes for his file system (EFS). The project keeps a list of
numbered notes ("K notes"), each one sentence about how the software behaves, mostly about speed and about the
size of stored metadata. Many were written weeks ago. Your job: for each of 78 notes, say whether the sentence
still describes the code as it is today. That is all. Go through it to the end by yourself; no board messages,
no messages to other sessions, you get no answers while you work.

If a step is declined at any note: write NOTRUN in that note's line, do not try it in another form, and go on
with the NEXT note. One note never stops the list.

1. WHERE
- Go on in the worktree and on the branch you already made: /Users/mike/git/efs-wt-astra-kreview, branch
  astra/k-review. Bring it up to date once: `git -C /Users/mike/git/efs-wt-astra-kreview merge devel`. Nothing
  is pushed; you join nothing into devel; stage files by name.
- If the code graph is not built there yet: `sh scripts/rebuild-code-graph.sh` once.
- The notes are in review-20261217/in/astra-notes-check-list-20261230.tsv (number, mark, area, the sentence).
  It replaces the earlier list. Use only this file and the source; do not open pages under docs/status.
- K126 is done; its line in results.tsv stays.

2. ONE NOTE, ABOUT 15 MINUTES, BY READING ONLY
 a) Find the place: `graphify explain "<function or part>"`, or `graphify query "<question>"`; then read the
    source there.
 b) Write one line with one of these words, and file and line:
    CURRENT     the code still does what the sentence says.
    OUTDATED    the code no longer does it. Give the lines that show it, and one sentence why the case in the
                note cannot come about through another caller. Without that sentence: PARTLY or OPEN.
    PARTLY      part of the sentence is still so; say in one sentence what a program sees today.
    SAME AS     another note of the list says the same thing; name it.
    OPEN        reading does not decide it; say which measurement would.
 c) A note with a figure (a rate, a time, a share): say only whether what causes it is still in the code, and
    write "figure not checked". Measure nothing. No clusters, no mounts, no hosts.
 d) Write the line into the result file at once, then take the next note.
Never decide from the name of a function alone; read its body. When in doubt: OPEN.

3. MARKS
 read only   work on this note exists elsewhere. Give your word as for any note; change no code for it.
 not built   K302 to K308 describe telemetry still to be built: one line for the block, "not built" or what
             exists today.

4. ORDER
In the order of the file, in blocks of twelve. After each block: commit the two result files, then go on.

5. SMALL CHANGES
For a note that is CURRENT and has an empty mark you may improve the code when ALL of this is true; else write
"change: not small, because ..." in one line and leave the code alone:
 - at most about 40 lines in one or two files, no new request type, no changed layout of requests, replies or
   stored data;
 - not in one of these files, which release 1.0.4 is changing: src/client/efs_fuse/open.c, release.c,
   delegation.c, ll_run.c, append.c, main.c, namespace.c, getattr.c; src/client/read.c, write.c, inode_rpc.c,
   put_ticket_owner.c, node_cache.c, data_commit.c, stop_control.h, efs_bench.c; src/common/rdma.c;
   src/server/raft_host.c, handler.c, store.c, server_health.c, efsd.c and the files named meta_*.c there;
   src/meta/append_plan.c, src/meta/meta_apply/append.c and lookup.c; everything under src/kv and src/raft;
 - what the program should get is not in doubt (POSIX, and where Linux is laxer than POSIX, Linux);
 - a unit test shows it: the test first, committed alone and red; then the change as its own commit; then
   `python3 scripts/tests_for.py <each changed source file>` and the unit tests it lists, once; every tests/*.py
   that cuts a changed function out of its file by name; `sh scripts/rebuild-code-graph.sh` and
   `python3 tests/test_code_graph.py`.
At most one hour for one change; if it is not done then, take it out again and write what is missing. Changes
wait until the block of twelve has its lines.

6. RESULTS
As before, in /Users/mike/git/efs/review-20261217/out/astra-k-review/, written again after every block:
 results.tsv: K, word, file:line, one sentence of what a program sees today, change (none / commit id / not
   small, because ...), minutes.
 STATUS.md: the counts per word; then three short lists: notes that are OUTDATED, notes with a change and its
   commits, notes that are SAME AS another; then what you did not do.
Your lines are proposals; a second person reads every OUTDATED and every change before a note is altered. A
clear OPEN is worth more than a quick OUTDATED.
