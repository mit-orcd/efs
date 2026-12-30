From Mike and fable, Dec 30, 2026: a documentation package for Grok. It is work on the documents of Mike's own
file system (EFS). Mike's words: the status pages are a mess, no human can read them. Your job is to make the
status part of the documentation readable for one person: a system and storage administrator who knows POSIX
and Linux, has not followed the daily work, and wants to know in ten minutes where the project stands. Go
through it to the end by yourself; everything you need is in this text. No board messages and no messages to
other sessions; you get no answers while you work. If your tooling declines a step, write NOTRUN with the reason
in one line, do not try it in another form, and go on.

1. WORKSPACE
- One worktree and one branch, made in /Users/mike/git/efs:
  `git worktree add /Users/mike/git/efs-wt-grok-docs -b grok/docs devel`
- Never switch branches or commit in /Users/mike/git/efs itself. Stage files by name. Nothing is pushed. You
  join nothing into devel. No second branch. No hosts, no clusters, no source changes under src/, include/ or
  tests/ (one new test for your generator is the exception, section 4).
- This is documents only. Change no figure, no verdict, no decision and no state of a row: you arrange and
  explain what is there. Where two pages disagree, you do not choose; you list the pair (section 6).

2. WHAT IS THERE TODAY (so that you do not have to find out)
- docs/status/ holds 38 pages at the top, about 540 dated pages in 2026-12/, about 350 in 2026-11/, more in
  2026-10/, and 685 row pages K###.md in k/. Each row page has the lines `- State:`, `- Track:` and `- Kind:`.
- docs/status/README.md is the entry page: 117 lines but 138 KB: long paragraphs of sentences and links added day by day, not changed since Dec 21.
- docs/status/decisions.md is the register of Mike's decisions (D numbers), 2,150 lines, newest at the TOP, directly under the heading "Release scope".
- Released: alpha 1.0, 1.0.1, 1.0.2, 1.0.3 (notes under docs/release-notes/). 1.0.4 is being finished.
- `make docs-check` runs the link checker, tests/test_status_index_bounds.py (size limits of index pages),
  scripts/gen_ledger.py and other checks. It sees only files that git tracks: run it after each commit.

3. FILES YOU MAY CHANGE, AND FILES YOU MAY NOT
- Yours to write, all NEW files: docs/status/where-we-stand.md, docs/status/releases.md,
  docs/status/open-by-area.md, docs/status/glossary.md; a new directory docs/status/index/ with the generated
  pages and the three month indexes (section 4); one script scripts/gen_status_index.py and its test; one new
  target `status-index` in the Makefile. Existing files, in the last step only: docs/status/README.md and the
  generated files that `python3 gen-architecture-full.py` rewrites from it.
- Not yours: everything under docs/status/k/, decisions.md, the checklists (alpha-*.md), release-roadmap.md,
  known-errors.md, every dated page in the month directories, everything under docs/release-notes/ and
  docs/testing/ (test-plan.md among them), scripts/candidate_plan.tsv, scripts/check_k_register.py, and every
  other file that exists today. Other sessions write to them every hour; a change of yours there would collide
  with theirs. Your scripts only READ those files.
- Nothing is removed and nothing is moved in this package. Pages you think should go to the archive are listed
  for Mike (section 6); he decides.

4. THE WORK, IN THIS ORDER
Step 1. Inventory, half a day at most. One table in your report (section 7): for each of the 38 top pages, the
date of its last change (`git log -1 --format=%cs -- <file>`), what it is about in one line, how many other
pages link to it, and one of: CURRENT, HISTORY (true once, no longer a guide to today), DUPLICATES <page>.
For the month directories: no table per page; group the pages by the row or the topic in their name and count.

Step 2. The generator, scripts/gen_status_index.py. It reads the three lines of every row page and the first
heading, and writes these pages; `--check` exits 1 when a written page differs from what it would write:
 - docs/status/index/k-by-state.md: counts per state, then one table per state that is not a closed state.
 - docs/status/index/k-by-release.md: one table per release or package the Track line names, and one for "no release".
 - docs/status/index/k-by-area.md: rows that are not closed, grouped by the first words of the Kind line (client,
   server, metadata store, transport, test tool, ...); you choose at most twelve groups and say how.
 Each table: row, state, the row's title as it is written and WHOLE (never cut to a width), release. No
 sentence is reworded by the script. scripts/check_k_register.py already reads the row pages for the checklist:
 read it for the format, do not change it. A small test with three made-up row pages in a temporary directory, which also
 runs `--check`. In the Makefile: one new target `status-index` that writes the pages. Do NOT add anything to
 the docs-check target: row pages change many times a day on many branches, and a check there would turn every
 one of them red. The tech lead runs `make status-index` after each of its updates.

Step 3. The four pages a person reads, written by you, by hand:
 - where-we-stand.md, one screen, with its date in the first line ("State of Dec 30, 2026"): what is released
   and when; for the release in work, 1.0.4, only what release-roadmap.md and decisions.md say about it, no list
   of missing steps (it is being finished these days, and the tech lead brings this page up to date at each
   release); how many rows are open, in three or four groups; the five things a storage
   administrator must know before using the latest release (take them from the latest release notes and from
   known-errors.md, with links; do not invent any).
 - releases.md: one short section per release 1.0 to 1.0.4 and per planned one (1.1 to 1.4 and the packages
   1.0.5 to 1.0.15): what it is for in two sentences, its state, the link to its notes or its plan page.
 - open-by-area.md: for each of your area groups, three to six sentences on what is open there, in words a
   person who does not know the code understands, then the link to the generated table.
 - glossary.md: every project word a reader meets on these pages and cannot know, one line each: K row,
   D decision, wave, gate, level 2, cell, member, mount, lane, publication, hold, and those you find.

Step 4. The three month indexes, new files docs/status/index/2026-10.md, 2026-11.md and 2026-12.md: the pages
of that month grouped by row or topic, one line per group with what it was about and its pages as links, newest
group first. The ledger pages that scripts/gen_ledger.py writes stay as they are; link to them.

Step 5, last, as ONE commit of its own so that it can be taken or left. Just before it, join devel into your
branch once (`git merge devel`).
 a) Copy the entry page as it is to a new file docs/status/index/entry-page-until-20261230.md, with its
    relative links adjusted to the new place and nothing else changed. Its sentences are kept that way; the
    number of links in the copy equals the number in the old page, and you show both counts.
 b) Write docs/status/README.md new, at most 60 lines: one sentence on what this directory is; a table "I want
    to know ... / read ..." of at most ten lines that leads to your four pages, the decisions, the known errors,
    the release notes, the month indexes and the kept old entry page; nothing else. It does NOT lead to
    work-queue.md, in-flight.md or catalog.md: they describe the middle of December and belong in your HISTORY
    list. Keep the size limits of tests/test_status_index_bounds.py; read that test first.
 c) docs/gen-architecture-full.py takes this page into a generated full document. Run
    `python3 gen-architecture-full.py` in docs/ and put the generated files it changed into the same commit;
    then `make docs-check`.

5. HOW THE PAGES ARE WRITTEN
- Short sentences, the result first. What a program or an operator sees, in POSIX terms: the call, the
  condition, what is returned. No names of sessions or agents, no wave numbers, no "as discussed".
- Dates as "Dec 28, 2026". Figures only with their link to the page they come from.
- A table where things are compared; else plain paragraphs. No page of yours longer than 150 lines, the
  generated tables excepted.
- After each step: commit, then `make docs-check` in your worktree; a red line of your making is repaired before
  the next step. A line that is red on devel too is named in the report and left alone.

6. WHAT YOU LIST FOR MIKE AND DO NOT DO
In the report, three tables; nothing in them is carried out:
 | Page | Last change | Why it could go to docs/status/archive/ | Pages that link to it |
 | Page A | Page B | What they disagree on, with both lines quoted |
 | Row page | What is missing or unreadable in it (no State line, a title nobody can understand, ...) |

7. REPORT
Directory /Users/mike/git/efs/review-20261217/out/grok-docs/ (in the main checkout), file STATUS.md, written
again after every step: the step table (step, done or not, commits), the inventory of step 1, the three tables
of section 6, the result of the last `make docs-check`, and what you did not do. Plain Markdown.
When all five steps are done, read your where-we-stand.md once as the administrator named at the top would: every word
that needs the glossary is either in the glossary or replaced.
