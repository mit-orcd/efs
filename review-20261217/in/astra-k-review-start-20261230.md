From Mike and fable, Dec 30, 2026: a review package for Astra. It is development work on Mike's own file system
(EFS): you compare a list of 109 open notes about the software ("K rows") with the code as it is today, and say
for each whether it still holds. Mike expects that a good part of them no longer holds. Small repairs are
allowed (section 5). Go through it to the end by yourself; everything you need is in this text. No board
messages and no messages to other sessions; results go into files (section 7). You get no answers while you
work. If your tooling declines a step, write NOTRUN with the reason in one line, do not try it in another form,
and go on with the next row.

1. WORKSPACE
- One worktree and one branch for the whole package, made in /Users/mike/git/efs:
  `git worktree add /Users/mike/git/efs-wt-astra-kreview -b astra/k-review devel`
- The new worktree has no code graph yet: run `sh scripts/rebuild-code-graph.sh` in it once, before the first
  `graphify explain`.
- Never switch branches or commit in /Users/mike/git/efs itself. Stage files by name. Nothing is pushed. You join
  nothing into devel. No second branch.
- The code you judge is that worktree as it stands (release 1.0.3 plus documents). Release 1.0.4 is being
  finished elsewhere; where a row is about a file on the list in section 5, say in your line "1.0.4 changes this
  file" and judge 1.0.3 all the same.

2. THE LIST
The rows are in one file: review-20261217/in/astra-k-review-list-20261230.tsv (number, mark, area, what the row says
in one sentence). That sentence and the source are your material. Do not open the row pages under docs/status and
do not write into them; the tech lead carries your results over. Rows that other packages are working on are
already left out of the list.
The mark column is empty for most rows. Three marks exist:
 judge only  work on this row exists elsewhere (a parked change, a design or a decision by Mike) that you cannot
             see from here. Give your verdict as for any row, but make no repair, whatever its size; write
             "work exists elsewhere" in the repair column.
 sighting    the row was seen once or a few times and nobody can make it happen on demand. HOLDS is not a
             possible verdict here unless one line of code shows the wrong behaviour by itself; else UNCLEAR, or
             GONE under the rule of section 3.
 not built   K302 to K308 describe telemetry that is still to be built. One line for the whole block is enough:
             look whether any of it exists today and write "not built" or what exists. No 15 minutes each.

3. HOW ONE ROW IS CHECKED
About 15 to 20 minutes a row, by reading; no cluster is needed for a verdict.
 a) Find the place: `graphify explain "<function or part>"`, or `graphify query "<question>"` when you do not
    know the owner; only then search and read the source.
 b) Follow the path the sentence describes and decide, with file and line:
    HOLDS       the code still does what the sentence says. Name the lines.
    GONE        the code no longer does it. Two things are needed: the lines that show it (and the commit that
                changed it if `git log -S'<name>' --oneline -- <file>` finds it in a minute), AND one sentence
                why the case the row describes cannot reach the old behaviour through another caller. If you
                cannot write that sentence, the verdict is CHANGED or UNCLEAR.
    CHANGED     part of it holds; say in one sentence what a program would see today.
    DUPLICATE   another row of the list describes the same cause; name it.
    UNCLEAR     reading does not decide it; say in one line which measurement or test would.
 c) A row that carries a figure (a rate, a time, a share): reading decides only whether the cause is still
    there. Do not measure; write "cause still there, figure not checked".
 d) Write the row's line into the result file at once (section 7), then the next row.
Never write HOLDS or GONE from the name of a function alone; read its body. If you are not sure, it is UNCLEAR.

4. ORDER
In the order of the file, in blocks of twelve rows. After each block: commit the result file, then go on.

5. SMALL REPAIRS
For a row with verdict HOLDS and an empty mark you may repair it when ALL of this is true; else you leave the code alone and write
"repair: not small, because ..." in one line:
 - the change is at most about 40 lines in one or two files and needs no new request type, no changed request or
   reply layout and no changed format of stored data;
 - it is not in a file that release 1.0.4 is changing: src/client/efs_fuse/open.c, release.c, delegation.c,
   ll_run.c, append.c, main.c, namespace.c, getattr.c; src/client/read.c, write.c, inode_rpc.c,
   put_ticket_owner.c, node_cache.c, data_commit.c, stop_control.h, efs_bench.c; src/common/rdma.c;
   src/server/raft_host.c, handler.c, store.c, server_health.c, efsd.c and the files named meta_*.c there;
   src/meta/append_plan.c, src/meta/meta_apply/append.c and lookup.c; everything under src/kv and src/raft;
 - what the program should get is not in doubt (POSIX, and where Linux is laxer than POSIX, Linux);
 - a unit test can show it: the test first, committed alone and red; then the change as its own commit; then
   `python3 scripts/tests_for.py <each changed source file>` and the unit tests it lists, once; every tests/*.py
   that cuts a changed function out of its file by name; `sh scripts/rebuild-code-graph.sh` and
   `python3 tests/test_code_graph.py`.
Fix the code, never a time limit of a test. At most one hour for one repair; if it is not done then, take it out
again (`git revert` or drop the uncommitted change) and write what is missing. Repairs wait until the block of
twelve is judged, so that the review does not stall on one row.

6. HOSTS
The review needs none. For a repair whose unit test must run on Linux: only through the tracker,
http://127.0.0.1:8765, session id `astra-kreview`, activity `build`; go on only on HTTP 200 from /api/checkout and
give the host back with /api/release after the run. While `git tag -l v1.0.4-alpha` prints nothing: not
fcstor004, 005, 007, 008 or 009, at most 8 jobs (`make -j8`), no hold under `performance`. Nothing on fcstor010.
Enter a host only with /Users/mike/git/efs/.claude/coord-scripts/orcd <host> '<command>', runs in a screen, at
most one look in three minutes; source with
`EFS_SRC_HOST=<host> /Users/mike/git/efs/.claude/coord-scripts/send-src.sh <full commit id>`. Ports 25800 to
25899 if a test needs one. Work only as your login user; install nothing; change no clock. No mounts and no
clusters in this package.

7. RESULTS
Directory /Users/mike/git/efs/review-20261217/out/astra-k-review/ (in the main checkout, so that Mike can read
it), two files, written again after every block:
 results.tsv: K, verdict, file:line, one sentence of what a program sees today, repair (none / commit id / not
   small, because ...), minutes spent.
 STATUS.md: first the counts per verdict; then three short lists: rows that are GONE (candidates to close),
   rows repaired with their commits, rows that are DUPLICATE with their partner; then what you did not do.
Plain Markdown and plain tab-separated text. Your results are proposals: nobody closes a row on them without a
second read, so a clear UNCLEAR is worth more than a quick GONE.
