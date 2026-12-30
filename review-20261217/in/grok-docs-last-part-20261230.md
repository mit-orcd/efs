From Mike and fable, Dec 30, 2026, for Grok: the documentation package, last part. Your work on grok/docs
(head c9b1f8a425) is good: the entry page, the four pages and the indexes read well, and you named the one
open point yourself. Thank you. This text closes that point. Same branch and worktree
(/Users/mike/git/efs-wt-grok-docs), same rules: documents and your generator only, nothing pushed, nothing
joined into devel, no hosts. New commits go on top; the step 5 commit stays as it is.

1. THE GENERATOR FILES A ROW UNDER A RELEASE THAT ITS TRACK LINE ONLY MENTIONS
scripts/gen_status_index.py lists a row under every release or package its Track line names. A Track line also
names a release to say that the row is NOT in it. Change releases(row) so that a release counts only where the
line places the row there. A name does not count when the words before it say otherwise, for example:
 "after 1.0.4", "not in 1.0.6", "dropped from 1.0.5", "was 1.0.6", "was 1.2", "until 1.0.4 has ended",
 "not in 1.0.5 unless reproduced", "no release planned", "release not named", "release not decided".
Read the Track lines of all 685 row pages once and make the list of such forms from what is really there
(`grep -h '^- Track:' docs/status/k/K*.md | sort | uniq -c | sort -rn`), not from this text alone. A line whose
meaning you cannot decide by rule goes under "no release" and into a short list in your report.
Tests first, as their own commit and red: one made-up row page per form above, each expected under the right
table. Then the change. Then `make status-index` and commit the pages it rewrites.

2. THE FIGURES ON YOUR PAGES
After step 1, the table for 1.0.4 will hold fewer rows. Compare its count with what release-roadmap.md says for
1.0.4 (33 today). If the two still differ, do NOT adjust either: write the rows that make the difference into
your report, by number, with their Track line. Then bring where-we-stand.md and open-by-area.md to the new
counts, each figure with its link to the generated table. The five groups of the open-row table on
where-we-stand.md may stay five.

3. CHECKS
`python3 tests/test_gen_status_index.py`, `python3 scripts/gen_status_index.py --check`, then `make docs-check`
after the last commit. If you changed docs/status/README.md (you should not need to), run
`python3 gen-architecture-full.py` in docs/ again and commit what it rewrites.

4. REPORT
Add a section "Last part" to review-20261217/out/grok-docs/STATUS.md: the forms you found with how many Track
lines each, the counts per release before and after, the difference to the roadmap row by row, the commits, the
result of docs-check, what you did not do. The 479 row pages without a Track line and the 30 with a task name
as title stay as you listed them; they are for the tech lead, you change no row page.
Then you are done with this package. Leave the branch and the worktree as they are.
