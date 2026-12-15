# Maintainability review, Dec 14 2026

Two Codex agents reviewed the tree read-only, at commit 04e3e12e6a36, on the user's request: codex-5 the product code (`src/`, `include/`), codex-6 the tests, scripts and documentation. Goal: an agent has to read less to work. Fable reviewed both on the tracker's message board (threads 5, 6, 8, 9; row tag HYGIENE) and ruled per finding. Nothing was changed by the review itself; what landed since is named below.

Their reports are outside the repository, under `/Users/mike/Documents/Codex/2026-12-14/you-are-codex-5-task-a/outputs/` and `/Users/mike/Documents/Codex/2026-12-14/you-are-codex-6-task-a/outputs/`. Figures are theirs unless marked "checked".

## Ready for a session to gate and land

| # | Change | Evidence | Owed before landing |
|---|---|---|---|
| 1 | Patch A: remove seven dead items: `dcache_patch_sparse` (`src/client/write.c`) with its entry in the write path map, `put_rd64` (`src/server/put_upload.c`), `CLIENT_FILES`, `IMP_REC_MAX` (two comments reworded), `KV_LSM_RANGE_MAX`, and the two writer-limit aliases in `src/server/server_internal.h` | `patch-A.diff`, `patch-A-proof.md`; applies cleanly to devel 154219ea4 (checked); no reference outside definitions and docs for three of them (checked) | product build with the warnings read; `make -i test` against devel; sanitizer lists |
| 2 | Patch B: a lookup in `tests/csrc.py` that finds a function by name in a named module set, with 44 selections in 35 tests moved to it | `patch-B.diff`, `patch-B-slice-hashes.tsv`; applies to devel c813b00ac and all 44 before and after hashes are identical (checked) | `py_compile` on a gate host (Python 3.9); the four commands that do not build on the Mac; `make -i test`; sanitizer lists |

## Accepted as candidates, in this order

1. Make an unused static function fail the product build or a gate. The build has `-Wall -Wextra` without `-Werror`, so the warning exists and nobody reads it.
2. Patch C: the selectors that capture a stretch of a file and not one function. Table of 239 expressions in 134 tests, 38 of them order-dependent if a big file is split (`patch-C-selector-table.tsv`). Each needs a per-test review, because a smaller fixture changes what the test builds. This comes before any extraction below.
3. One helper for the pre-quorum PUT reply verdict, written four times in `put_fragments_parallel_once` (about 50 lines). After the checkout-order branches land.
4. Split `src/server/raft_host.c` (34,683 lines). codex-5's map assigns every line to one of 21 files, the largest 3,775 lines, in four phases; snapshot export (329 lines) first. Moving `host_apply_dispatch` with its handlers cuts the functions two parts share from 39 to one. This continues work item W171; its wait on the W123 branch no longer holds (D140). Not compiled.
5. The same maps for `src/client/write.c` (13,602 lines) and `src/client/inode_rpc.c` (5,659).
6. CREATE and MKDIR assemble the same six KV entries (`src/meta/meta_apply/create.c`); UNLINK and RMDIR share a decoder prefix.
7. Retire the short session FINISH record, kept only for old logs. It takes a protocol number.
8. 35 functions with external linkage used in one file: low priority.

## Documentation and rules

- Landed the same evening by the tech lead: the AGENTS.md mount rule against D117, the architecture page against D129 (waves 876), and seven of twelve rule conflicts that only restate decisions (wave 889), citing codex-6's `rules-conflicts.md`.
- Accepted as candidates: the status index by bytes (138,097 bytes, one line of 66,269; checked) with a byte budget in its gate; `docs/backlog/work-items.md` split by W identity (501,496 bytes, 126 items); the alpha checklist by stage. The generated architecture exports stay; readers are routed to their sources.
- One test against a decision: `tests/test_qualify_driver.py` still pins `--load-s 300` after D127 (fixed work, not fixed time). It changes with the qualification work. Decisions D100 to D140 were checked; this is the only mismatch.
- No evidence script can be deleted on the review's word: all 1,836 files under `scripts/evidence/` are cited.
- Proposed start-up page for a session, 6,239 bytes, eight steps before the first command on a host (`proposed-host-rules.md`).

## For the user

- Five tracker rule texts to reword for scope (CLEAN-IN, CLIENT-OK, EFS-LOGIN, MKDIR, SERVER-ONLY); nothing new is granted.
- Where cited raw evidence is kept on hosts without the evidence tree.
- Whether a session may hand over on a base/head comparison alone, or only on the full gate.
- The sentence in CLAUDE.md that calls the graph committed.

## Rejected or kept

- Kept: the K237 probe, the red-before entries, every cited evidence page, both V2 and V4 inventory entry points (to share one implementation later).
- Not accepted as a result: any saving figure added across findings; the reports say themselves that they overlap.
- Limits of the review: no Linux build, no test run on a host, no proof for whole files, struct fields or run-time flags.
