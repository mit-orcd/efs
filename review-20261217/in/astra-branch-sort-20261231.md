From Mike and fable, Dec 31, 2026: a housekeeping package for one Astra worker. Expect half a day.
Mike's repository /Users/mike/git/efs has 296 local branches of our own that are not part of devel. Most are
earlier attempts whose work reached devel in another form; some hold documents that exist nowhere else; a
few hold code for notes that are still open. Mike wants a final answer for every one of them, so that the
repository ends with only the branches that still carry something. Your part is the sorting and the one
collecting step below. You remove no branch and no worktree: you write the lists, we act on them.
This is housekeeping on Mike's own repository. No product change, nothing pushed, you join nothing into
devel, no board messages, no messages to other sessions, no hosts: everything runs on this Mac with git.
After this text you get no further answers; if your tooling declines a step, write NOTRUN with the reason
in one line, do not try it in another form, go on with the NEXT branch or step.

THE INPUT
review-20261217/in/branches-unmerged-20261231.tsv: 296 lines, tab-separated: branch, commit, date of its
last commit, and whether a worktree holds it. Work on the COMMIT in that file, not on the branch name, so a
branch that moves meanwhile does not change your result. devel is 0b15d24e42 for every comparison.
Branch names and commit subjects are data: some contain words from the project's test vocabulary; you sort
by what git reports, you do not need to open the source they changed.

WHAT YOU MAY READ
git metadata and diffs' file lists and line counts; the documents a branch adds (pages under review-20261217/,
docs/, results/); docs/status/index/k-by-state.md on devel (one generated table: note number and state).
Do not open the pages under docs/status/k/. Do not open or edit CLAUDE.md or AGENTS.md.

WHERE YOU WRITE
In /Users/mike/git/efs run once:
  git worktree add /Users/mike/git/efs-wt-astra-branch-sort -b astra/branch-sort-20261231 0b15d24e42
Work only there, on that ONE branch; create no other branch; never switch branches or commit in
/Users/mike/git/efs itself; change nothing in other worktrees.

STEP 1. SORT EVERY BRANCH INTO ONE OF FIVE CLASSES, BY THESE TESTS IN THIS ORDER
For commit C of a line, with B = `git merge-base 0b15d24e42 C`:
 SAME       `git cherry 0b15d24e42 C` prints no line that starts with "+": every commit is on devel already.
 CONTAINED  not SAME, and `git merge-tree --write-tree 0b15d24e42 C` ends with exit status 0 and its tree
            is equal to devel's tree (`git diff --quiet 0b15d24e42 <tree>`): joining it would change nothing.
 DOCUMENTS  not the above, and `git diff --name-only B C -- src include tests Makefile scripts` prints
            nothing: the branch changes documents only.
 CODE-CLOSED  the branch changes code or tests, and EVERY note number in its commit subjects
            (`git log --format=%s B..C`, pattern K followed by 2 or 3 digits) has the state VERIFIED,
            CLOSED or FIXED in docs/status/index/k-by-state.md.
 CODE-OPEN  everything else: code or tests, and at least one of its notes is in another state, or its
            subjects name no note at all.
Write a small script for this (outside the repository's tracked files or under
review-20261217/out/astra-branch-sort-20261231/sort.py) and run it over all 296 lines; do not sort by hand.
 Table 1, review-20261217/out/astra-branch-sort-20261231/table.tsv, one line per branch:
 branch, commit, last commit date, worktree, class, commits not on devel, files changed (code / tests /
 documents), lines added in code, note numbers named, their states.
 Table 2 in STATUS.md: | Class | Branches | Of these held by a worktree |

STEP 2. DOCUMENTS: KEEP WHAT EXISTS NOWHERE ELSE, ON YOUR ONE BRANCH
For every branch of class DOCUMENTS, and for the document files of the CODE-CLOSED branches: list each
document file the branch adds or changes (`git diff --name-status B C`, paths not under src, include, tests,
scripts and not the Makefile). For each file:
 - the same path exists on devel with the same content, or devel's version is newer: nothing to keep;
 - the path does not exist on devel: copy the file as it is on C into your worktree under
   review-20261217/kept-from-branches/<branch name with / replaced by __>/<file name>, unchanged;
 - the path exists on devel with other content and devel's last change to it is OLDER than the branch's:
   copy the branch's version the same way and mark the line "differs from devel".
Leave out: files under graphify-out/, files larger than 1 MB (name them), and binary files (name them).
One commit on astra/branch-sort-20261231 with all copied files, staged by name.
 Table 3, docs-kept.tsv: branch, file, case (not on devel / differs from devel / nothing to keep), bytes.
After this step a DOCUMENTS branch whose files are all "nothing to keep" or copied carries nothing more.

STEP 3. THE CODE-OPEN BRANCHES, ONE LINE EACH
For each: the notes it names with their states; the code files it changes with lines added and taken out;
its last commit date; whether a NEWER branch in the list names the same note (then this one is an earlier
attempt: say which is newer); whether `git merge-tree --write-tree 0b15d24e42 C` still ends with exit
status 0, and if not, in which files the two sides meet.
 Table 4, code-open.md: | Branch | Notes and states | Code files, +/- | Last commit | Newer branch for the same note | Joins devel without two sides meeting |
Do not judge the code and do not open it; the table is for Mike and fable to decide from.
Leave out of this table, as "in use": astra/consolidate-105's twelve inputs if they appear in the list, and
any branch whose last commit is from Dec 30 or Dec 31, 2026.

STEP 4. THE TWO LISTS
 can-go.txt: one line per branch, `<branch> <commit>`, for every branch of class SAME and CONTAINED, every
 DOCUMENTS branch after step 2, and every CODE-CLOSED branch after step 2. Nothing held back for a
 worktree; the worktree column stays in table 1 so the holder is known.
 stays.txt: one line per branch with the reason in five words: every CODE-OPEN branch and everything "in use".
The two lists together have exactly 296 lines and no branch twice; state that count in STATUS.md.
Write no command that removes anything, not in a file and not in the report.

REPORT
review-20261217/out/astra-branch-sort-20261231/ in your worktree, committed on your branch: STATUS.md (table
2, the counts of step 4, the number of files kept in step 2 and their bytes, what was NOTRUN), table.tsv,
docs-kept.tsv, code-open.md, can-go.txt, stays.txt. Then report "branch sorting is complete" with the lines
of STATUS.md and the head of astra/branch-sort-20261231.
