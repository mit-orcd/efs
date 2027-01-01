# Stage 3 experiment review (November 23, 2026)

**Verdict: no product change qualifies; six of nine experiment branches are taken as documentation and tools after edits, three are parked. Stage 3 acceptance stays OPEN and NOTRUN.** Scope: [alpha 1.0 section P](../archive/alpha-1.0-checklist-history.md#p-stage-3-performance). Nothing here is a performance result: every measurement on the linked pages is a local fixture on one Mac.

- **Purpose:** review the nine archived Stage 3 experiment chats of November 22 (baseline, tickets, data, commit, proofs, rounds, admission, barrier, leases) against current code and merge only what is justified.
- **Reviewed source:** each chat's private clone head, all cut from devel `620c46c37`. The heads were read through local refs `refs/stage3/<task>`; the private clones were not changed and none of the refs is merged.
- **Compared against:** devel `c60946b3f` and the wave 117 branch as it moved during the review (`fd14c1cf3`, `9c54f8188`, `9df958e1f`); the finished branch was checked on a trial merge with `1e8670aa5`.
- **Method:** five independent read-only reviews. Each classified every changed file, re-read the page's statements on the current tree, ran what runs on macOS in exported trees, tried `git merge-tree` against the wave, and ran the repository's own checks (`tests/test_make_test_recipe.py`, `tests/test_tests_for.py`, `tests/test_tmpdir_hygiene.py`, `scripts/check_doc_links.py`, `docs/check-architecture.py`). Then the pages below were edited and the checks rerun on this branch.
- **Bar for a product change:** correctness tests, a measured before and after with pinned builds and an unchanged workload, and the affected Stage 2 gates. A fixture benchmark or a clean workload exit is not performance acceptance (P1 and P4 of the checklist).
- **Environment:** macOS arm64, Apple clang, Python 3.9.6 and a newer Python; no cluster, no remote host. Nothing in this review ran on Linux.

## Verdict table

| Task | Source commits | Already in devel | Taken | Validation in this review | Remaining limits | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (P1 preparation) | `be7bc9db5`, `4d332c15a`, `ec6817a77` | no | nothing | `plan.py` runs (42 rows); the manifest's workload scripts exist | The plan has no topology or transport axis and uses an A/B order where P1 asks for one candidate; the 3, 6 and 9 member comparison of D48 is not encoded; the manifest assumes distinct physical hosts; about half the page is a host-reservation log for hosts that new work may not use | PARK |
| tickets (P3-C) | `868ff2b5f`, `8000f066e` | no | nothing | Both tests pass on macOS, also under ASan, UBSan and TSan, and on a trial merge with the wave; 4 of 5 mutants killed; the new `settle_forget` read line by line: same behaviour as before apart from cost | Product change (`src/client/put_ticket_owner.c`). Only a fixture microbenchmark exists: fewer bytes copied and a shorter lock hold for batches of 8 to 32, with counterexamples in the tails; no end-to-end run, no Linux run, no Stage 2 gate. One branch of the new code (a duplicate sequence in one reply) has no test | PARK |
| data (P3-A/B) | `503966088`, `498ff10fa`, `934f263e3` | no | [page](../../../results/p3-ab-startup-local-20261122.md), `scripts/evidence/p3-ab/run_local.sh`, `scripts/evidence/p3-ab/startup_phases.py` | The fixture and its eight test programs pass against the wave tree; the source statements still hold | Virtual time only; macOS clang only; the fixture executes the C prefix of two existing tests and is not in `make test` | DOCS AND TOOLS |
| commit (P3-D) | `f99715194`, `428424d8b` | no | [page](../../../results/stage3/p3d-commit-20261122.md), `scripts/evidence/p3d/run.py`, `scripts/evidence/p3d/probe.c`, `scripts/evidence/p3d/mac-cond.h`, the inert hook in `tests/test_data_commit.c` | The probe passes natively and under TSan on the wave tree and reproduces the counts (3 workers and 3 COMMITs per fsync) | Not taken: the extra mount in `tests/test_k110_barrier_history.py` (never run live; its budget was measured without it). The timings did not reproduce closely and are a census. The "proof guards" are in the probe, so no gate runs them | DOCS AND TOOLS |
| proofs (P3-E/F) | `a829231a1`, `821ad29e2`, `41cc1438d` | no | nothing | The test passes on its own base and fails on the unchanged code, as intended; the change read against the proof owner: no group is skipped, client answers are unchanged | Product change (`server_raft_host_getchunks` in `src/server/raft_host.c`). Its test does not compile against the wave (two helpers of the K156 change are not stubbed) and is not wired into `make test`; the only numbers are a fake 2 ms RPC; a failed first proof now also waits for the second; two mutants survive | PARK |
| rounds (P3-G/H) | `fb70dfccf`, `a6abb6fd8`, `3e581763d` | no | [page](../../../results/stage3/p3-gh-20261122.md), `scripts/evidence/measurement/stage3_round_phases.py`, `tests/test_stage3_round_phases.py`, `tests/test_stage3_tiny_ticket_rounds.py` | Both tests pass against the base and the wave tree; the analyzer reproduces the G table from the external capture | The G table is a reanalysis of one capture of an older build; H counts calls, not committed entries. The branch left both tests out of `make test`; this review wired them in | DOCS AND TOOLS |
| admission (P3-J) | `88dd61433`, `bf995411d` | no | [page](p3j-admission-audit-20261122.md), `scripts/evidence/p3j/p3j_windows.py` | `--self-test` passes (7 cases) under Python 3.9; the audit re-read on the wave: holds | Nothing in the repository produces the tool's input yet; no measurement | DOCS AND TOOLS |
| barrier (P3-K) | `baf5d2da6`, `5de6b6225`, `957ed8a1c` | the premise is already in the checklist and the theory page | [page](p3k-barrier-window-20261122.md), `scripts/evidence/p3k/preflight.py` | `preflight.py` exits 2 as documented; the six variant hashes reproduced in a scratch clone | The page's first claim (that the checklist treats `EFS_PUT_SYNC_MS` as usable) was wrong and is corrected. Not taken: `prepare_variants.py`, which adds git worktrees to whatever repository holds it and builds a variant that raises a fixed bound | DOCS AND TOOLS |
| leases (P3-I) | `8c0415dac`, `a1cd33cdb` | its test already runs in `make test` | [page](p3i-lease-audit-20261122.md) | The open-path description re-read on the wave: holds | Not taken: `scripts/stage3/p3i-local.sh` (a macOS shim that leaves an untracked binary). The lease share that decides P3-I is not measured | PAGE ONLY |

## What was edited on the taken pages

- Chat bookkeeping removed: soak state, ledger snapshots, archive dispositions, private clone paths, relayed login status, and every statement about a reservation on an `fcstor` host.
- Pages that are audits or plans moved to `docs/status/2026-11/`; the admission page came from the repository root and its tool from `scripts/analysis/`.
- Each page carries a review note that says what was taken, what was not, and what was re-read or rerun on the wave 117 tree.

## Related branches, not merged

- `08f70f629` and `7bed2d6c8` (cgroup memory budget, SETTLE stack test) are ancestors of devel; nothing to integrate.
- `codex/merge-soak-devel-20261121`: one commit ahead of devel by count, but its only file (`results/soak/devel-put-diagnostic-preflight-20261122.md`) is already on devel and no commit of it is patch-unique; nothing to integrate.
- `codex/flock-full-client-diagnostic-20261122`: unfinished diagnostics with uncommitted work; not reviewed for merge.
- `codex/mac-soak-repair-20261120` and `codex/soak-four-timeouts-20261122`: not merged. Both carry `dc9e46a24` ("wake pressure admission on capacity and reclaim changes"), a second implementation of what K153 fixes in wave 117; whoever takes these branches up must drop or reconcile it.

## Reproduction

1. Read a branch: `git diff 620c46c37 refs/stage3/<task> -- . ':!graphify-out'` (the refs exist only in the checkout where the review ran; the chats' private clones hold the same commits).
2. Checks on this branch: `make docs-check`, `python3 tests/test_make_test_recipe.py`, `python3 tests/test_tests_for.py`, `python3 tests/test_tmpdir_hygiene.py`, `python3 scripts/check_guide_counts.py`.
3. Tools: `python3 scripts/evidence/p3j/p3j_windows.py --self-test`; `python3 scripts/evidence/p3k/preflight.py` (exit 2 is the documented result); `sh scripts/evidence/p3-ab/run_local.sh`; `python3 scripts/evidence/p3d/run.py --out <new directory outside the repository>`; `python3 tests/test_stage3_round_phases.py`; `python3 tests/test_stage3_tiny_ticket_rounds.py`.

## Limitations and remaining gates

- Nothing ran on Linux. The two new tests and the hook in `tests/test_data_commit.c` change what `make test` runs; they need a gate-host run (gcc 11, Python 3.9) and measured times for their budget rows before a wave takes the branch. The branch is one unit: the P3-D probe needs the hook and this page names the tests, so the pages cannot go in without the test commit.
- On a trial merge with wave 117 (`1e8670aa5`), on macOS: both new tests pass under Python 3.15 and 3.9.6, and `tests/test_make_test_recipe.py`, `tests/test_tests_for.py` and `tests/test_tmpdir_hygiene.py` pass. The architecture pages and the graph must be regenerated at the merge.
- The three parked branches stay in the chats' private clones. tickets and proofs can be reconsidered when a frozen baseline exists (P1), with a pinned end-to-end before and after and the affected Stage 2 gates; proofs also needs its test repaired against current code.
- Stage 3 acceptance gates that remain open: P1 (baseline on a frozen candidate at 3, 6 and 9 members), every P3 item, and P4 (keep or revert) for each candidate.
