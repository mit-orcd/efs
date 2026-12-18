# Section C verdicts (Dec 17, 2026)

Devel head read: `7cc9d6531`. Branch heads as listed. Each verdict names where the result sits on devel, or what is owed.

| Branch | Head | Verdict | Evidence on devel, or what is owed |
|---|---|---|---|
| `claude/k300-gap-diag` | `d68323781` | RECORDED | `docs/status/k/K300.md` line 23 (wave 913): the gated head `0a793250e` FAILS and is not landable. Caveat: the current head differs from the gated head in 65 files and was never gated. Its per-call table of K342 is owed on `claude/k393-k342-diag` (see below), not here. **Hold:** worktree `quirky-noether-bde701` is checked out, and linked session `local_4a3cee2c-6323-4d6f-83a3-8eda99c3381c` (k300-k342-seven-mount-te) is working; check it before deleting. |
| `claude/k342-loop-arm` | `e024288a1` | RECORDED | `docs/status/k/K342.md` line 31 (wave 913): loop arm 33 of 36 red against lines arm 27 of 36; loop arm refused 1,007 REPORTs and cut no reds or EIOs. Evidence path recorded there (intel1). |
| `claude/k342-rerun-diag` | `72af442e7` | PAGE OWED | Result is on devel: `docs/status/2026-12/k342-rerun-20261213.md` (357 lines, newer than the branch's 67-line copy; its run-29 section supersedes the branch's "1,024 records" wording). Method was not on devel: the deferred fsync() EIO read-back, the put-result, step-down and read-back timing and `EFS_READ_PROF` cost sections, in the branch's `docs/status/2026-12/k347-put-busy-20261213.md`. **Written on `claude/c-pages` at `59cec3816`** (K347 page, plus seven scripts under `scripts/evidence/k342/`). Delete this branch only after `claude/c-pages` lands. |
| `claude/k387-proof1-diag` | `cbc5d6882` | RECORDED | `docs/status/2026-12/k387-proofs-20261214.md` line 38, table row `(c) probe + kept` (34-159 s); arms and scripts named at lines 22-24. Scripts `kept_request.py`, `probe_only.py`, `run_alternating.sh` are on devel under `scripts/evidence/k387/`. |
| `claude/k393-k342-diag` | `d7f030a65` | STILL NEEDED | K393 row, Owed (line 15): which deadline, and for a sample of the 2,025 single-attempt uploads, how long the third member took to answer and where. The rerun page says the lines do not name the operation. Needs one run with the upload-given-up and slow-PUT lines (`ca553ae13`, `f15baae1a`). Also owed: K342's per-call table of calls of 30 s or more (K342 row line 31: "Not produced"), which needs the `reply-slow` lines approved on this branch (K300 row line 37). The lines arm was read in wave 913 and is recorded (K342 row line 31). |
| `claude/k386-trace` | `a46f9cd04` | RECORDED | `docs/status/2026-12/k386-trace-20261213.md` on devel (131 lines; first 30 lines identical to the branch's). Traced run `a1872b7e04ff` is there; the K386 row's Owed (one run with the rerun-diag lines naming the call) is answered by it. Reproduction of the timing lines still needs the branch: keep the bundle. The row's Owed line is stale; fable to confirm. Its K347 page copy is the same as on `claude/k342-rerun-diag`, covered by `claude/c-pages`. |
| `claude/k367-gstamps` | `940e3c281` | STILL NEEDED | K367 row line 23: the first cause is not stamped (no per-pass stamps, followers do not log AppendEntries receipt). K347 page line 143: "A rerun with both (stamps on `claude/k367-gstamps`), when called." Only the pump-pass counter from this branch is on devel (rerun page: 0 pump passes of 200 ms or more). Note: the K342 per-call table does not need these stamps, so the consolidation's "can go once K342's table is done" does not hold. |

## Deletion list

`review-20261217/out/claude-delete-C.txt`: RECORDED lines only (`k300-gap-diag` with its hold, `k342-loop-arm`, `k387-proof1-diag`, `k386-trace`).

`review-20261217/out/claude-delete-C.bundle`: `git bundle create ... claude/k300-gap-diag claude/k342-loop-arm claude/k387-proof1-diag claude/k386-trace ^devel`. `git bundle verify` says okay. `list-heads` matches the list branch by branch and head by head. The bundle requires five prerequisite commits, all in devel history (`ece321032`, `39cd22a0c`, `ec3712f28`, `b94b9d9b7`, `57d1a54ba`).

## Owed page

`claude/c-pages` at `59cec3816` (from devel `7cc9d6531`): `docs/status/2026-12/k347-put-busy-20261213.md` (+203 lines, gated by `make docs-check`, rc 0) and `scripts/evidence/k342/{cut_readback,driver_readback.sh,healthy_put_result,mounted_put_result,read_prof_cost,readback_timing,stepdown_lines}`. Those scripts need the diagnostic harness of `claude/k342-rerun-diag`, which is not on devel; the page says so. No src, include or test change.

## Not done

- No merge, push, deletion or branch change of any existing branch. Only reads, a bundle, and new branch `claude/c-pages`.
- `make docs-check` log went to `/tmp/claude-c-docs-check.log` (scratch, not committed).
- The read-back and `EFS_READ_PROF` timing numbers are quoted from the branch's page text; they were not re-run.
