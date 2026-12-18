# Section B: branches without product code (9), revised after review

Read on devel `7cc9d6531` (the consolidation page used `3a6d9fd97`; devel has moved since). Mac only, no hosts. Nothing deleted, merged, pushed or checked out in the main checkout.

Commands: `git merge-tree --write-tree devel <b>` (rc 0 clean, 1 conflicts); `git cherry devel <b>` (`+` unique, `-` already in devel); per-file blob comparison against devel's path; `git log devel -- <path>` with blob lookups for the K387 pages.

## Verdicts

| Branch | Head | Unique commits | Merge with devel | Checks (Mac) | Verdict | Evidence |
|---|---|---|---|---|---|---|
| `claude/d127-fixed-count` | 177fafd57 | 9 | CONFLICT in `docs/status/README.md` only | `test_d4_driver.py` PASS; `py_compile` OK on 5 files; `test_qualify_driver.py` rc 1 on the branch **and on devel** (`/proc/<pid>/stat` missing on macOS), so a platform failure, not a branch regression | **ASK** | The D127 decision entry (user, Dec 13) is on this branch only: devel's `decisions.md` has no D127. The page has no open question: its "Tests only. No re-measure run yet" is the only owed item. Its `--load-s` line (page lines 25-26) reads as a scope note. Question for fable: is that note a ruling still owed, or may it land as written? |
| `claude/k378-devel` | 0acd40c61 | 1 | clean | `bash -n` OK; `py_compile rebuild_after.py` OK; `make docs-check` FAILS on the orphan `k378_series.sh` | **ASK** (split) | The commit has two parts. (a) `scripts/evidence/k256/rebuild_after.py` (+36/-17) generalises the K256 counter into the K378 one: per run, degraded acknowledgements, failed rebuild PUTs, seconds from acknowledgement to first failure and to rebuilt, chunks never rebuilt, client `efs_rc` lines, suite errno failures. That is what K378's Owed line asks the K342 rerun to count (`K378.md` line 15 and 81). Nothing on devel or `codex/astra-alpha-integration` does it, so keep it. (b) `k256/k378_series.sh` is the separate series; K378.md says "no separate series (fable)" (line 81), so drop it. Question for fable: keep (a), drop (b)? |
| `claude/k379-candidate-line` | 2535b61de | 2 | clean | `make docs-check` rc 0 | **ASK** | The K379M proposal is on the integration branch: `codex/astra-alpha-integration:scripts/candidate_groups.tsv` has `K379M`, `K379M6`, `K379C`. But the second commit (2535b61de, "where the proposed group's store comes from", 1 line: the line sets no `EFS_STORE_ROOT`, like K252) is **not** on Codex's page (0 hits in `codex/astra-alpha-integration:docs/status/2026-12/k379-fix-page-20261213.md`). Keep the branch until Codex piece E lands and its page carries that line; then DROP. |
| `claude/k387-design` | 4e23f32d9 | 1 `+` (9fee7e5be), 3 `-` | CONFLICT in `k387-design-20261213.md` (add/add) and `docs/status/README.md` | `py_compile` OK on 3 conn-cap scripts (byte-identical to devel) | **DROP** | The branch's page blob `48f6b7613` is exactly devel's blob at `0bd616302` ("docs(k387): kept connection is a requirement"). Devel then changed it on purpose: `67ceecae0` (probe a held connection before a mark), `05eed434c` (cap case needs the lowered cap, one added wait for fable). Scripts are on devel already. Note for fable: the (a)/(b)/(c) refusal options and "I recommend (a) for 1.0" were in `0bd616302`; devel's later page does not carry them. Confirm that is intended, but nothing needs landing from this branch. |
| `claude/k387-proofs` | 810bc2134 | 4 `+` (all) | CONFLICT in the proofs page (add/add), `scripts/evidence/k387/probe_only.py` (add/add) and `docs/status/README.md` | `py_compile` OK on `probe_only.py`, `restart_full.py`; `run8x3.sh` `bash -n` OK | **ASK** | The branch's proofs blob `b80362afb` and its `probe_only.py` blob `f55804b98` appear in **no** devel commit (13 commits touch the page, 3 touch the script). Devel's page (379 lines) is a different, later text. Seven lines exist only on the branch, including "restarted while the other two are full **does not rejoin** (6 of 6)" and proof 1's FAIL verdict ("`all_starved` 4 of 24 with the probe, 5 of 24 without"). Devel's page does not state the rejoin result. Question for fable: is that result retracted, or should those seven lines go onto devel's page before the branch is deleted? Nothing is re-added until that is answered. |
| `claude/k396-drain-unit` | ae166cb4e | 1 | clean | `tests/test_pressure_wait_budget.py` PASS (rc 0); `make docs-check` rc 0 (scratch, devel + branch) | **LAND** (flag) | K396.md line 15 (Owed on devel): "a stub that only answers BUSY and never commits: write() returns the error after one budget; green on devel closes the site". The test is that unit and is green on devel, so it is a regression guard, not a red-before. The consolidation page says "land with K396's fix as its red-before". That conflicts with the row; fable picks the order. |
| `claude/lucid-raman-abb17e` | 213e1e1b1 | 3 | CONFLICT, modify/delete: devel removed `tools/tracker/` and `tests/test_tracker.py` in `bd0316e4d` (Dec 11, "Move the session tracker out of efs") | `tests/test_tracker.py` PASS at branch head (not merged) | **ASK** (user) | The tracker is the user's. Its later work is in the separate repo `/Users/mike/git/efs-tracker`: commit `088ba7e` "Web pages are for review and edit only: no add forms", same subject as `213e1e1b1`. Landing here would bring tracker files back into efs. |
| `claude/san-runner` | c79a72735 | 17 `+` (all) | CONFLICT in `tests/sanitizer_run.py` (content) and `docs/status/README.md` | `py_compile` OK on `measure.py`, `rows.py`, `sanitizer_run.py`; `runs.sh`, `remeasure.sh` `bash -n` OK; `tests/test_sanitizer_run.py` PASS (rc 0) at branch head; docs-check not run (conflict) | **ASK** | Combining with Codex's sanitizer piece on `codex/astra-alpha-integration` (diff vs devel): `tests/sanitizer_check.sh` +8 (two catalogue entries: `statfs_refresh_order`, `k381_stage_hint_unhosted`; K393 and `put_reply_deadline` lines in two lists); `tests/budgets.tsv` +10 (rows for the new tests, K393, K395 evidence test and others); `tests/sanitizer_run.py` +2. The san-runner branch rewrites `sanitizer_run.py` (+113/-81) and `sanitizer_check.sh` (`EFS_SAN_RUN_JOBS` now 1 to 8, not 2). Proposed combination: land Codex's entries into `tests/sanitizer_entries.tsv` on the san-runner side, re-measure their budgets from eight copies, then land san-runner as one piece. Fable to choose: Codex piece E first (consolidation order) with san-runner rebased on it, or the reverse. |
| `claude/tracker-style-a75fee` | 2e7036ca3 | 2 | CONFLICT, modify/delete (as lucid) | `tests/test_tracker.py` PASS at branch head | **ASK** (user) | Subset of `claude/lucid-raman-abb17e`. Same answer: the tracker moved to `/Users/mike/git/efs-tracker`. Likely DROP once the user agrees. |

## Per-file table (brief step 2)

Column "devel": SAME = branch blob equals devel's blob at that path; DIFFERS = not equal. Architecture files are generated (`docs/how-it-works/architecture-full.md`, `architecture.html`), regenerate rather than merge.

- `claude/d127-fixed-count`: `docs/how-it-works/architecture-full.md` DIFFERS (generated); `architecture.html` DIFFERS (generated); `docs/status/2026-12/d127-fixed-work-20261213.md` A, not on devel; `docs/status/README.md` DIFFERS (conflict); `scripts/d4_progress.py`, `scripts/qualify.py`, `scripts/qualify_matrix.json`, `scripts/stage2_helpers.py`, `tests/test_d4_driver.py`, `tests/test_qualify_driver.py` DIFFERS.
- `claude/k378-devel`: `scripts/evidence/k256/k378_series.sh` A, not on devel; `scripts/evidence/k256/rebuild_after.py` DIFFERS (the K378 counter, see verdict).
- `claude/k379-candidate-line`: `docs/status/2026-12/k379-fix-page-20261213.md` DIFFERS (+22 lines: the K379M proposal and the store line).
- `claude/k387-design`: `architecture-full.md`, `architecture.html` DIFFERS (generated); `k387-design-20261213.md` DIFFERS (devel newer, branch blob = devel's `0bd616302`); `docs/status/2026-12/conn-cap-20261213.md` SAME; `scripts/evidence/conn-cap/client_marks.py`, `scripts/evidence/conn-cap/trace.py` SAME; `scripts/evidence/conn-cap/idle.py` SAME (A on branch, already on devel); `docs/status/README.md` DIFFERS.
- `claude/k387-proofs`: `architecture-full.md`, `architecture.html` DIFFERS (generated); `k387-proofs-20261214.md` DIFFERS (no devel commit has it); `scripts/evidence/k387/probe_only.py`, `restart_full.py` DIFFERS (not in devel history); `scripts/evidence/k387/run8x3.sh` SAME; `docs/status/README.md` DIFFERS.
- `claude/k396-drain-unit`: `tests/test_pressure_wait_budget.py` DIFFERS (branch adds the new unit).
- `claude/lucid-raman-abb17e`: `tests/test_tracker.py`, `tools/tracker/README.md`, `tools/tracker/tracker.py` DIFFER; devel has deleted all three paths.
- `claude/san-runner`: `architecture-full.md`, `architecture.html` DIFFER (generated); `k369-flush-thread-20261213.md` DIFFER; `sanitizer-entry-classes-20261213.md` A (not on devel); `scripts/evidence/san-runner/*` (5 files) A; `docs/status/README.md`, `tests/README.md`, `tests/budgets.tsv`, `tests/sanitizer_check.sh`, `tests/sanitizer_run.py` and 7 `tests/test_*.py` DIFFER; `tests/sanitizer_entries.tsv` A.
- `claude/tracker-style-a75fee`: `tests/test_tracker.py` DIFFERS (devel deleted it); `tools/tracker/tracker.py` DIFFERS (devel deleted it).

## Deletion list (DROP only)

- `review-20261217/out/claude-delete-B.txt`: one line, `claude/k387-design`, head `4e23f32d93a0951ba2ea6d0580f84e48d10186c0`, worktree `-`.
- `review-20261217/out/claude-delete-B.bundle`: `refs/heads/claude/k387-design` with `^refs/heads/devel`. `git bundle verify` rc 0; `list-heads` matches the list.
- The earlier DROP candidates `claude/k378-devel` and `claude/k379-candidate-line` are now ASK, so they are not in the list.

## Questions for fable / the user

1. **k387-design**: confirm DROP, and that devel's later page (no refusal options) is intended.
2. **k387-proofs**: the seven branch-only lines, including "does not rejoin (6 of 6)": retracted or to land?
3. **k378**: keep `rebuild_after.py` (K378 counter) and drop `k378_series.sh`?
4. **k379**: keep the branch until Codex piece E lands and carries the store line.
5. **d127**: is the `--load-s` line a note or an owed ruling? The D127 entry must land with the branch.
6. **san-runner**: which goes first, Codex piece E or san-runner (the rewrite that Codex's entries must join).
7. **k396**: LAND now (regression guard), or with K396's fix as its red-before, as the consolidation page says? The test is green on devel, so it cannot be the red-before.
8. **Tracker** (lucid, tracker-style): the user decides; likely DROP, since `/Users/mike/git/efs-tracker` already has the work.

## Scratch worktrees (all under the session scratchpad `chk/`; safe to remove after the review)

Registered as worktrees of this repository: `chk/k378-devel`, `chk/k379`, `chk/k396` (devel plus branch merged, clean); `chk/d127`, `chk/k387-design`, `chk/k387-proofs`, `chk/san-runner`, `chk/tracker-lucid` (branch heads, not merged); `chk/devel-q` (devel, for the `test_qualify_driver.py` comparison). Nine in total. Their removal is for the user to order.

## Not run

- `make docs-check` on the conflicted branches (not merged, so not a fair check).
- `tests/test_qualify_driver.py` on a Linux host (fails identically on devel on macOS).
- No branch deleted, merged, pushed or checked out in the main checkout.
