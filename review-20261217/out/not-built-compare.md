# Not-built rows: my verdicts against Codex's independent check

Compares my verdicts (stale-owed batches) with Codex's `561-corrected.md` (`/Users/mike/Documents/Codex/2026-12-16/ea/outputs/alpha-32/review-2414/561-corrected.md`, read only). Codex pinned `4a05f903d`, which is not an ancestor of devel `e34ed47b9`. Every commit Codex cites was checked here: all are ancestors of devel. So the pin difference does not change any verdict below.

Devel head `e34ed47b9`. No state is changed. Verdicts here are for the Owed line only.

## Summary

| Row | Blocks alpha | State on devel | My verdict (batch) | Codex verdict | Difference |
|---|---|---|---|---|---|
| K012 | yes | VERIFIED | not built (batch 1) | Partly evidenced | **Revise mine to partly built.** My grep used a guessed term (`separate-host`); the K12 name search returns 12 commits, incl. `d7ea6b00a`, `a9d89e2f0`, `88bcc6bb8`, `f46186655` (all on devel). Remaining combinations are still absent, as Codex says. |
| K020 | yes | VERIFIED | not built (batch 1) | Not built as owed | Agree. The one name hit is `bd067f9e1` (loopback PASS, real-host NOTRUN). |
| K174 | yes | VERIFIED | not built (batch 2) | Not built as owed | Agree on the residual. The rename-mark fix is **on devel**: `acc5047f0` (ancestor, yes). See the K174 note. |
| K219 | yes | VERIFIED | not built (batch 3) | Partly evidenced | **Revise mine to partly built.** `7cc5c4329` (fix: an aborted reservation/cleanup runs again, not EIO; on devel) and `465054789` (on devel). The K219 name search returns 35 commits. The late-PREPARE "decide" residual is still not built. |
| K374 | yes | OPEN | not built (batch 4) | Partly built as design | **Relabel to partly built (design only).** `1f5ad1eba`, `2b699e156`, `043f62a0e`, `5ca00bfd8` are docs-only (`git show --stat` shows docs and no src). No product code for B plus write age on devel. |
| K376 | yes | OPEN | not built (batch 4) | Not built as owed | Agree. `27dd242a6` is docs-only (`K376.md` and `K377.md` and the checklist); `git grep K376 e34ed47b9 -- src` returns nothing. The "truncate uses the client clock" claim is in a docs commit, not code. |
| K399 | yes | OPEN | not built (batch 4) | Not built in the documentary record | Agree. Name search: 4 commits, all opening, design, sighting or archive notes (`6ec80ace0`, `7be6d4869`, `1bef4184c`, `03ca53687`). No red-before or fix. |
| K036 | **no** (outside my blocks-yes scope) | VERIFIED | not built (first pass, batch 4; blocks no) | Not built as owed | Agree on the verdict. Name search: 43 commits, incl. `e8d25cc22` (efsd K36 verified recovery) and `fc3af9169` (merge, on devel); no one-pass commit. Compared as requested only. |
| K118 | **no** (outside my blocks-yes scope) | VERIFIED | not built (first pass, batch 4; blocks no) | Partly evidenced | **Revise mine to partly built.** `09e54f897` (port(w123): local fragment rebuild takes the wire path's fresh authority) and `105a97375` (one-host harness for K118) are both on devel. My `INVAL|leads` grep missed them. Codex's remaining gap (non-default geometry, fenced local PUT) is still open. |

Rows where Codex and I agree on the verdict: K020, K376, K399, K036 (and K174 on the residual). Rows where I revise: K012, K219, K374 (relabel), K118. Those corrections are recorded here; the batch files are not edited.

## Per-row detail

### K012
- Devel: State VERIFIED; Blocks alpha yes.
- My command: `git log e34ed47b9 --oneline -E --grep='(^|[^[:alnum:]])K(12|012)([^[:alnum:]]|$)'`: 12 commits. First lines: `f92110e86`, `88bcc6bb8` (Complete K12 rerun and cleanup record), `a9d89e2f0` (Record K12 integration qualification and remaining scenarios), `e20f415bc`.
- My earlier verdict: not built, from `--grep='separate-host'`, which is not a term the K12 history uses.
- Codex: partly evidenced. The K12 records check the state oracle after ordered transfer; the four named combinations are still not in the record.
- Difference: mine was wrong. Revised verdict: partly built.

### K020
- Devel: State VERIFIED; Blocks alpha yes.
- My command (`--grep='real-host'`): one commit, `bd067f9e1` (B1-B5 evidence: loopback PASS, real-host NOTRUN).
- Codex: not built as owed; `9bc1d4512` and `5a09fd938` supply B5 geometry; the real-host check is NOTRUN.
- Difference: none.

### K174
- Devel: State VERIFIED; Blocks alpha yes. Owed: the bench tool's create marks an empty file the same way; `efs_wb_pending` not counted by the unpublished-data check (untraced).
- Lane red at `36ea486db` (Nov 27, r3 page): it reproduced the stale size and mtime and says "no fix". It is an ancestor of devel. It is the reproduction page, not the fix.
- Fix: `acc5047f0` "client: a committed file rename leaves no REPORT mark (R3 stale size and mtime)" is an ancestor of devel. It touches `src/client/ops.c` (14 lines) and `tests/test_committed_directory_stage.py` (expects no mark for a regular file). Found by `git log -S` and the rename text; `-G` on test lines does not match.
- Residual (my check on devel): `src/client/write.c:1727` (`efs_client_ino_has_unpublished_data`) tests dirty and pinned state only. `efs_wb_pending` is not in write.c. `src/client/efs_fuse/append.c:179` (`efs_ino_has_unpublished`) combines `efs_wb_pending(ino)` and `efs_client_ino_has_unpublished_data(ino)` in a separate helper. That matches Codex's line citations.
- The test `tests/test_renamed_truncate_live.py` is on devel (test-long; reproducer for the row). Its residual (bench create) is not covered: no bench create path found on devel that marks an empty file. That is my narrowed check; I did not read the bench tool in full.
- Verdict: the rename-mark fix is built and on devel; the Owed's `efs_wb_pending` residual is not built. Codex agrees on "not built as owed". Difference: none on the verdict; the fix is now located.

### K219
- Devel: State VERIFIED; Blocks alpha yes.
- My command (`--grep='late PREPARE'`): one commit, `456282ce6` (the by-reading note). The name search returns 35 commits.
- Codex: partly evidenced; candidate 3 PASS at K219.md:21; mounted reservation and cleanup paths in `7cc5c4329` and the wave 188/190 records.
- On devel: `7cc5c4329` fix (`src/server/raft_host.c`, `scripts/evidence/k219/others.py`) and `465054789` tests are ancestors of devel.
- The late-PREPARE-accepted-after-ABORT decide residual is still not built (`456282ce6` says it is accepted by reading; no commit changes it).
- Difference: mine was "not built"; revised to partly built.

### K374
- Devel: State OPEN; Blocks alpha yes. Owed: B plus write age in one fix for alpha 1.0; conditions a-e; red-before; fix; ASan.
- My command (`--grep='^fix'`): 0 commits.
- Codex: partly built as design. Design and conditions commits are on devel (`1f5ad1eba`, `2b699e156`, `043f62a0e`, `5ca00bfd8`).
- Check: `git show --stat 1f5ad1eba` shows `docs/status/2026-12/k374-mtime-source-20261213.md` and two generated docs files (Bin); no src. So the design is on devel and no code is.
- Difference: wording only. Revised label: partly built (design only).

### K376
- Devel: State OPEN; Blocks alpha yes. Owed: send 0 so the member stamps its own clock; red-before with a faked process clock; plan line.
- My command: 0 `^fix` commits.
- Codex: not built as owed; `src/client/ops.c:2029-2040` derives truncate time locally.
- My check: `27dd242a6` ("K376 truncate stamps the client clock") touches only `docs/status/alpha-1.0-2plus1-checklist.md`, `docs/status/k/K376.md`, `docs/status/k/K377.md`. `git grep K376 e34ed47b9 -- src` returns nothing.
- Difference: none on the verdict. The commit subject claims a code change; it is docs only.

### K399
- Devel: State OPEN; Blocks alpha yes. Owed: red-before unit in tests/test_raft.c; mounted face; fix and effect on K367.
- My command: 4 commits, all documentary (`6ec80ace0` opened, `7be6d4869` sighting and design questions, `1bef4184c` design merge, `03ca53687` archive note).
- Codex: not built in the documentary record checked.
- Difference: none.

### K036 (blocks no; compared as requested)
- Devel: State VERIFIED; Blocks alpha **no**.
- My command (`--grep='one pass' --grep='twice'`): 0 commits. Name search: 43 commits.
- Codex: not built as owed. `src/server/recovery.c:354-366,534-548,912-919` still runs physical verification and later reference verification (Codex's citations; I did not re-read those lines).
- `e8d25cc22` (efsd: K36 verified recovery after an unclean stop) and `0f0a79eac` are on devel.
- Difference: none on the verdict.

### K118 (blocks no; compared as requested)
- Devel: State VERIFIED; Blocks alpha **no**.
- My command (`--grep='INVAL' --grep='leads'`): 0 commits. Name search: 2 commits (`105a97375`, `c518bc8d4`).
- Codex: partly evidenced. `09e54f897` (port(w123): local fragment rebuild takes the wire path's fresh authority) and `105a97375` (one-host harnesses) are on devel; `scripts/evidence/k118/local_rebuild.py` and `owed-harnesses-20261122.md` record a PASS with 144 local rebuilds.
- Difference: mine was wrong. Revised verdict: partly built. Gap: non-default geometry and fenced local PUT stay unproved live; the refusal controls in `tests/test_rebuild_local_authority.py` are stubbed.

## Notes

- Codex's pin `4a05f903d` is not an ancestor of devel, but every commit Codex cites is an ancestor of devel (checked by `git merge-base --is-ancestor`).
- The -G searches Codex gave were run on devel: `src/client` 35 commits, `src` (rebuild terms) 17, `recovery.c`/`put_upload.c` 2, `ops.c`/`write.c`/`append.c` 2, and `capacity|one.quota` 61. Counts only; the commits were not read one by one.
- Corrections to earlier batch files (K012 in batch 1, K219 in batch 3, K374 in batch 4, K118 in batch 4 first pass) are recorded here and not edited in place. Say if you want them edited.
