# Stale-Owed review, batch 4 of 4 (blocks-yes rows 76 to 81: the last six of 81)

Scope (tech lead, cross-session message): blocks-yes rows only, from `review-20261217/out/stale-owed.md` (86753827d). Blocks-no rows are for Codex and are not read here. Batches of 25: batch 1 (rows 1 to 25), batch 2 (26 to 50), batch 3 (51 to 75), batch 4 (76 to 81). The batch 1 to 3 files hold only blocks-yes rows and are unchanged in scope; batch 5 is withdrawn (all its rows were blocks-no).

Source only. Devel head `e34ed47b9`. Verdicts as in batches 1 to 3. No state is changed.

Name search: `git log e34ed47b9 --format='%h %ad %s' --date=short -E --grep='(^|[^0-9A-Za-z])K0*NNN([^0-9]|$)'`.

| Row | Owed (short) | Commits on devel that name it (hash, date, subject) | Verdict | Missing or note |
|---|---|---|---|---|
| K298 | candidate groups G, K298, SK and SR on either transport; chmod, utimensat, fallocate and stat across a stop use the same cancel path (fable) | `e253eda54` 2026-12-13 Merge claude/c4-owed (candidate 4 owed parts); `898c1e6db` 2026-12-11 candidate 3 soak rerun: ftruncate() EBUSY again without the K298 fix | cannot tell | the row is FIXED, but no merge subject in the search names the fix; candidate runs are not in git |
| K301 | candidate run; the give-back's three serial commits are K334 (alpha 1.1) | `1552e6ccb` 2026-12-11 Merge 6b2ab5aed: K301 a call that waited for its own close runs afresh; `89e69e518` 2026-12-11 wave 416: K301 FIXED, K334 open question. `grep K334` returns 2 commits, both naming it as open | partly built | fix merged; candidate run not in git; K334 is open with no fixing commit |
| K363 | nothing beyond the candidate's run; 64-bit fragment checksums built in merge d94c7f1f4 | `d94c7f1f4` 2026-12-13 Merge claude/k363-hash64 (3c90de5c2): 64-bit fragment checksums; `64dcc93b3` 2026-12-13 Merge claude/k363-frag-record-test | built and on devel | the Owed already says only the candidate run remains. Proposed stale line below |
| K374 | open: B plus write age in one fix for alpha 1.0 (fable): conditions a-e on the page first, then red-before, fix, ASan | design and conditions merges only: `453336629` 2026-12-13 Merge claude/k374-both; `74aa215b8` 2026-12-13 Merge claude/k374-conditions; `1effe8376` 2026-12-13 Merge claude/k374-write-age (design). `git log e34ed47b9 --oneline -i --all-match -E --grep='(^\|[^0-9A-Za-z])K0*374([^0-9]\|$)' --grep='^fix'` returns 0 | not built | no fix commit names K374; the merges are design only |
| K376 | folded into K374's fix: send 0 so the member stamps its own clock; red-before with a faked process clock | `74aa215b8` 2026-12-13 Merge claude/k374-conditions (K376 design). `^fix` search returns 0 | not built | design only; no fix commit |
| K399 | a red-before unit in tests/test_raft.c; a mounted face (a leader its followers cannot dial); the fix and its effect on K367 | `1bef4184c` 2026-12-14 Merge claude/k387-m2 (K399 check-quorum design). `^fix` returns 0; `red-before` returns 0 | not built | design only; no red-before unit named in any commit |

## Proposed stale line for the built row

- **K363**: `Built: merge d94c7f1f4 (Dec 13, claude/k363-hash64 3c90de5c2): 64-bit fragment checksums; test_frag_record follows in 64dcc93b3. Remaining: candidate run only.` (about 160 characters, no "|")

## Notes for fable

- Batch 4 (six rows): built K363; not built K374, K376, K399; partly built K301; cannot tell K298.
- Totals for the blocks-yes set (81 rows): built and on devel K164, K166, K285, K286, K287, K288, K363; not built K012, K020, K174, K219, K374, K376, K399; cannot tell among them K011, K016, K161, K280, K298, K136.
- The blocks-no rows I had read earlier (batch 4 and 5 from the first pass) are withdrawn from this record; their verdicts are not carried here.
- Not checked: diffs behind each merge; verdicts rest on subjects and Owed text.
