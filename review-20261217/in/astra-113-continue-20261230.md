From Mike and fable, Dec 30, 2026, for Astra: how package 1.0.13 goes on. It is development work on Mike's own
file system (EFS), on your branch astra/113 in /Users/mike/git/efs-wt-astra-113. Your work so far is good and is
kept as it is: K467 changed with its two commits, K464 and K429 shown by a test and stopped because their file
waits for release 1.0.4, K659 not shown. Thank you. This text replaces the rest of the first one; its rules on
files, hosts (session id astra-113, ports 25500 to 25599, run names a113-) and commits stay as they were.

If your tooling declines a step: write NOTRUN with the reason in one line, do not try it in another form, and
go on with the NEXT step of this text. One step never stops the package.

STEP 1. K655 IS NOT YOURS ANY MORE
Write one line for K655 into STATUS.md: "NOTRUN, handed back". Do nothing else for it; somebody else takes it.

STEP 2. THE TWO NOTES THAT WAIT FOR RELEASE 1.0.4
Run `git -C /Users/mike/git/efs tag -l v1.0.4-alpha`.
If it prints nothing (expected today): for each of the two notes below write half a page by source, with file
and line, on where the behaviour comes from and which change would be needed, as K481.md and K439.md in your
report directory. No test, no code, no host. Then step 3.
If it prints the tag: `git merge v1.0.4-alpha` once into astra/113, then work each note as the first text says
(test first and alone, then the change, then the tests once).
 K481  fsync() when the stores have no room left: most callers get EIO after 30 s, where ENOSPC at once is
       what POSIX and Linux give. Your tests for it are on astra/107.
 K439  a write() in blocking form, on a file whose earlier save did not complete and whose buffered data the
       mount is still giving up: it can return EIO or EAGAIN where a byte count is what POSIX gives
       (src/client/write.c). Your control case is on astra/109.

STEP 3. ONE COMPARISON, ONCE
On one host from the tracker, your branch head and its starting commit v1.0.3-alpha: `make -i test` on both,
then the list of tests whose result differs, each with its lines. Then the POSIX suite once over TCP on your
head, and once over RDMA if a host with RDMA is free. No further runs. While the tag of step 2 does not exist:
not fcstor004, 005, 007, 008 or 009; activity `cluster` or `build` only; at most 8 jobs; give the host back
after each run.

STEP 4. TIDY UP YOUR EARLIER PACKAGE CHECKOUTS
As section 6 of the first text says, unchanged: for astra/105, astra/107, astra/109, astra/111,
astra/k-followups-20261230 and astra/keep-4-20261228, remove a worktree only if
`git -C <worktree> status --porcelain` prints nothing (`git worktree remove <worktree>`, plain); remove a branch
only if `git merge-base --is-ancestor <branch> devel` says yes (`git branch -d <branch>`, small d). Everything
else stays as it is. Not astra/k-review, not astra/k684, not any astra/meta-... branch. Write the table.

STEP 5. THE LAST STATUS.md
The table as you have it, with the lines for K655, K481 and K439 added; the result of step 3; the table of
step 4; every path left on hosts; what you did not do. Then you are done with 1.0.13.
