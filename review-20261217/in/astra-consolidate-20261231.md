From Mike and fable, Dec 31, 2026: one large package for one Astra worker. Expect three days or more.
Over the last days the work packages 1.0.5 to 1.0.19 each changed a few notes (K rows) on a branch of their
own, cut from an older release. None of that is in devel yet. Devel has meanwhile taken in the new metadata
database. This package brings all of that work together on ONE branch cut from devel, checks that each
change still does what its package showed, now on the new metadata database, and then goes on to the notes
those packages left open. It is housekeeping and development on Mike's own file system (EFS), in your own
worktree and on your own test clusters, as your normal login user. Nothing is pushed, you join nothing into
devel, no board messages, no messages to other sessions. After this text you get no further answers; if your
tooling declines a step, write NOTRUN with the reason in one line, do not try it in another form, go on with
the NEXT step. Each part ends with its page written and its commits made before the next part starts, so a
stop at any point leaves finished work. Never more than three things running at once.

WHERE YOU WORK
In /Users/mike/git/efs run once:
  git worktree add /Users/mike/git/efs-wt-astra-consolidate -b astra/consolidate-105 7a1711b8fcea
Work only in that directory, on that ONE branch. Create no other branch. Never switch branches or commit in
/Users/mike/git/efs itself; change nothing in other worktrees. 7a1711b8fcea is devel: release 1.0.4 plus the
new metadata database, protocol 33, store version 19 (older stores are declined at start, so every cluster
is fresh).

WHAT YOU MAY READ
The source and tests in your worktree; and for each package ONLY its STATUS.md under
review-20261217/out/<name>/ (names below), which says in the package's own words what each note is, what was
changed and which tests show it. Do not open the pages under docs/status/k/ or docs/status/2026-*; you do not
need them. Do not open or edit CLAUDE.md or AGENTS.md.

PART A. BRING THE TWELVE BRANCHES TOGETHER
Join them into your branch in exactly this order, each with `git merge --no-ff <commit>`, one join commit each:
  1  astra/105                    8950599332   K279 K588                       report out/astra-105
  2  grok/106                     a114a0f6e8   K608 K637                       report out/grok-106
  3  grok/108                     a12bb722b1   K604 K665 K667                  report out/grok-108
  4  astra/109                    ab98b98e3a   K380 K435 K439 K466 K478 K510 K517 K530 K534 K676 (holds all of
                                               astra/107)                      report out/astra-109, out/astra-107
  5  astra/111                    d9c442c5e4   K213 K408 K467 K479             report out/astra-111
  6  astra/113                    47bb8952a9   K429 K464 K467 K659             report out/astra-113
  7  grok/114                     05625ca1ad   K340 K355 K356 K380 K391 K435 K486 K504 K505   report out/grok-114
  8  astra/116                    ec6123d625   K271 K429 K439 K464 K483 K634 K638 K683        report out/astra-116
  9  astra/117 at 78b9d5c9cc      (NOT its tip) K413 K553 K564 K570     report out/astra-117
 10  astra/k-followups-20261230   b2e33e1dc3   K551 K592                       report out/astra-k-review
 11  grok/118                     d0ca254319   K568 K581 K670 K674             report out/grok-118
 12  grok/119                     59ccfe7aa3   K592 K677 K493                  report out/grok-119
Not part of this: grok/110 (no source change), astra/k684 (already in 1.0.4 in another form), the one commit
on top of 78b9d5c9cc on astra/117 (K572; it belongs to another owner, leave it where it is and do not open
its files).
Our trial joins against devel show: the source files (src/, include/) join without overlap; where two sides
meet it is in the bookkeeping files. Rules for those, the same every time:
- tests/budgets.tsv and the Makefile test lists: keep every line of both sides, no line twice.
- tests/test_make_test_recipe.py: keep both sides' entries; if its time bound is then exceeded, do not raise
  the bound: take the newly added long cells out of the timed list, name them in STATUS.md as "run by name".
- src/client/README.md and src/client/efs_fuse/README.md: the counts in them are derived; after the join run
  `make docs-check` and set the counts to what it prints.
- tests/test_k510_truncate_caller.py (joins 4): keep the branch's version, then make it compile against the
  joined source if a name moved.
- A test file that two packages both changed for the same note (our trial shows tests/k467_setattr.py at
  join 6, tests/live/k380_reclaim_rebuild.py at join 7, tests/live/k439_discard_wait.py at join 8): keep the
  version of the package being joined, the later one, then run it.
- If a SOURCE file does show two sides meeting after all: keep both changes if they are in different
  functions; if they are in the same function, stop that join (`git merge --abort`), mark the package
  NOTRUN "meets <file>:<function>" and go on with the next package.
After EACH join, before the next: build (`make all test-bins`), then run only the unit tests that package
added or changed (`git diff --name-only <before> <after> -- tests`), each once. Table, one row per join:
 | # | Branch | Join commit | Files where two sides met | Build | Package's own tests: passed / run | Names of those not passing |
A test of a package that does not pass after its join is not repaired in part A: name it and go on.

PART B. THE WHOLE LISTS ON THE JOINED BRANCH
On the head after join 12, on one ORCD host the tracker gives you for building (session and agent as you
use them, activity `cluster`, at most 8 jobs; bring the source the way you usually bring your branches):
  make -i -j8 test        (every line with "(ignored)" is a test that did not pass: list them all)
  make -i test-long
  make tsan-check         and    make asan-check
  make docs-check ; python3 tests/test_k_register.py if present ; python3 tests/test_make_test_recipe.py
and the same `make -i -j8 test` once on plain devel 7a1711b8fcea on the same host, as the comparison.
 | List | devel: passed / run | joined: passed / run | Not passing on joined only (names) | Not passing on both (names) |
Known on devel already, so not yours to explain: tests/test_d173_start_order.py, tests/test_k211_turn_content.py.
For every name in "joined only": which join brought it (check out that join commit, run the one test), one
line of what the test expected and what it got. Repair it if the cause is a name or count that moved in the
join (bookkeeping); otherwise leave it and name it in part D's list.

PART C. EVERY NOTE ONCE MORE, ON A MOUNTED CLUSTER WITH THE NEW METADATA DATABASE
A fresh cluster of three normal members built from the joined head, one mount over TCP: members on one host
among fcstor005, fcstor006, fcstor008, fcstor012 (three processes on it, as the packages did), the mount on
fstor007 or fcstor003, whichever the tracker gives; ports 26400 to 26499; stores under
/data1/NN/astra-cons-20261231/ (never /data1 itself, never a directory named m1 or m2), mount under
/data1/efs/mounts/astra-cons on fstor007 or /tmp/efs/mounts/astra-cons on fcstor003; all processes in
screens. Do not ask for fcstor004, fcstor009, fcstor011 (a large store rests there); nothing on fcstor010.
Remove nothing on any host; name what you leave in paths.md.
C1. For every note in the list of part A whose STATUS.md line says "changed": run the mounted test or the
program that package used to show the change, once, as its STATUS.md names it.
 | Note | Package | What the package saw before / after | What you see on the joined head | Same? |
C2. For every note whose line says "shown by a test", "finding" or "observed" (not changed): run that test
once on the joined head. It may now behave differently, because the metadata database is new.
 | Note | Package | What the package saw | What you see on the joined head | Still there? |
C3. The four POSIX suites under tests/posix through the mount, the way the 1.0.17 closing ran them (its
STATUS.md names the command; there: 322 passed, 1 skipped), once over TCP, and once over RDMA if the member
host and the mount host both show an RDMA device (mlx5_2 on fcstor hosts, mlx5_0 on fstor007); else NOTRUN.
 | Transport | Passed | Skipped | Not passed (names) |
Detach, stop the members normally, give the holds back.

PART D. THE NOTES THE PACKAGES LEFT OPEN
Now development, one note at a time, in this order. For each: first make the package's test show the
behaviour on the joined head (if part C2 says it is gone, write "gone with the new metadata database",
make no change, go on). Then find the cause by reading. Change the source only if the change stays inside
the files named for that note; otherwise write half a page (cause, which file would change, what the change
would be) and go on. One commit per note with the change and its test together; the test must not pass
before the change and must pass after it; then the unit tests of the touched files once
(`python3 scripts/tests_for.py <file>` lists them), and tsan-check if the file is under src/client or
src/server.
  D1  K674 (grok/118): the change left an empty statement, `if (ptab != dtab) ;`, in
      efs_export_unlink_name_ex in src/meta/metadata.c. Take that line out; behaviour stays. Files: that one.
  D2  K493 and the two new units of grok/119: they create their temporary files with a bare mkstemp();
      tests/test_tmpdir_hygiene.py asks for efs_test_mkstemp. Files: those two test files.
  D3  K553 (astra/117, test at 78b9d5c9cc): its STATUS line says the wanted edit needed stored key kind 70.
      Devel now has it (EFS_KV_KIND_DIR_LANE). Make the edit the package described. Files: src/meta/,
      src/server/raft_host.c.
  D4  K413 (astra/117): the fourth placement. The package stopped because an inner helper was outside its
      files. Files now allowed: src/client/.
  D5  K481 and K683 (astra/116): shown by a test there. Files: src/client/.
  D6  K568 (grok/118): after a member that was stopped comes back, 1 of 54 old fragment files was still
      there 120 s later. Find which step should have taken it away and why it did not. Files: src/server/reclaim.c,
      src/server/store.c. Report first; change only if the cause is one condition in one function.
  D7  K581 (grok/118): umount of a mount did not end within 12 minutes while two of three members were
      stopped. Find where the mount waits, by reading and by one run with the mount's own log
      at its most detailed setting. Files: src/client/. Report first; change only if one wait has no time limit.
  D8  From part B: every test still listed as "joined only".
 | Note | Shown on the joined head | Cause, one line with file and function | Changed / written up / gone | Commit | Tests of the touched files |

PART E. THE RELEASE RUN OF THE TEST PROCESS, ONCE, ON THE FINAL HEAD
Mike wants the branch taken through the whole test process as for a release (level 3 of
docs/testing/test-plan.md: the alpha set, TCP and RDMA at the same time, no speed comparison). Start part E
only when part D is written. Call the branch head at that moment H. Make no commit after H until part E is
written; if you must repair something, the plan's rule "After a late repair" applies: only the test that did
not pass and the tests of the touched files run again, the other results stand with H named beside them.
What part B and part C already ran on H itself is not run again; cite it. What they ran on an earlier head
runs here once, on H.
Read for this part: docs/testing/test-plan.md (the table of the three levels and the four paragraphs after
it) and docs/testing/release-gate-run-book.md sections 2, 3 and 4 (which groups are in the alpha set, how a
tree is laid out and built on a host, where run, store, TMPDIR and mount directories go, the order of the
run). That page was written for an earlier head: wherever it names a commit, read H; wherever it names a
host, the tracker decides (below); fcstor005 is usable again.
Hosts, only through the tracker, activity `cluster`, at most 8 jobs on a host, each hold given back when its
lane ends: for the TCP lanes any of fcstor003, fcstor005, fcstor006, fstor007, node9900; for the RDMA lanes
any of fcstor003, fstor007, node9900, node9901 with their RDMA device; no unit or mounted test on fcstor007 to fcstor015 (members only there). Not fcstor004, fcstor009, fcstor011, fcstor010. If a host is held, take another of
the same kind; never wait more than one hour for a lane, then NOTRUN. Never ports 17000 to 17999, 1981,
29641, 27432, 27433; where a group lets you choose a port base, 26400 to 26499. On node9900 and node9901
touch nothing under /data1/efs except your own /data1/efs/src/<H>-astra, /data1/efs/runs/astra-cons-* and
/data1/efs/mounts/astra-cons-*; on node9900 leave /tmp/efs alone. Remove nothing; name what you leave.
Change no setting of any host. If a group needs a host setting the host does not have, or a tool that is not
installed, that group is NOTRUN with that one line; install nothing.
E1. The unit lists (`make -i -j8 test`, `make -i test-long`, as in part B): if part B ran them on H, cite
that result and run nothing; otherwise once on H on the host of the TCP lanes. No second host. Known not to
pass on devel, to be named and not counted as passed: tests/test_k211_turn_content.py,
tests/test_d173_start_order.py, test_k106_accept_starved; tsan_tsd_destructor is NOTRUN there (toolchain).
 | Host | Passed | Not passed (names) | NOTRUN (names, reason) |
E2. Owed by name on the joined head, once each on H, on a host that may carry mounts: the twelve test lines
that commit 60551c5df8 took out of the Makefile (`git show 60551c5df8 -- Makefile` lists them), and the lines of tests/budgets.tsv whose text names K675.
 | Test line | Result on H |
E3. The groups of the alpha set with scripts/candidate_run.py, as the run book's step 4 writes the command:
`--list` shows the groups; the TCP groups and the RDMA groups run at the same time on different hosts, one
`--dir` per attempt outside Git, each lane with its `--skip` list. Out of the set, as section 2 says: SK, SR,
DC, MT, Hh and the placeholder groups. Leave out as well what the run book repeats: the three solo runs of
its step 1, its step 3 (the second unit run) and its step 8. Any cell that starts from a store of an older
release is out: this version declines such stores. The script takes two trees, `--src` and a second one that
section 3 builds alone with its own make target; build both as written there. If your tooling declines the
second tree, run every group that needs only `--src`, and list the others as NOTRUN "needs the second tree:
for the gate sessions"; do not build it another way.
E4. The sanitizer lists on H, unless part B ran them on H: make tsan-check, make asan-check, on an fcstor
host (not node9900).
E5. `python3 scripts/candidate_run.py --combine <every dir>` and the combined table as it prints.
For every group or test that did not pass: its name, its lane and host, the first line of its log that says
what was expected and what came, and whether the same test passes on a plain devel build 7a1711b8fcea on the
same host (that one test alone, once: placing a result is the one allowed reason for a second run). Two
attempts of one group on H must agree; a pass and a non-pass of the same group is a finding, written as such.
 | Group or test | Lane, host | Result on H | Result on devel | First line saying what differed |
One line at the end: H, the number of groups passed / not passed / NOTRUN, and the run directories kept.
This run counts for a release only if H itself becomes the head that is released; say H in every table.

REPORT
Directory review-20261217/out/astra-consolidate-20261231/ in your worktree, committed on your branch:
STATUS.md (one line per part, written when that part ends, with the branch head at that moment),
a-joins.md, b-lists.md, c-mounted.md, d-notes.md, e-release-run.md and paths.md: the finding first in bold, the table, then the
commands as run. Every cell is a result you saw or NOTRUN with its reason. When part E is written, stop your
clusters, give all holds back, and report "consolidation is complete" with the lines of STATUS.md and the
final head of astra/consolidate-105.
