# val-c1: C1 (K393 PUT wait) validation hand-over, PARTIAL (stopped by a src/ dependency)

Verdict: NOTRUN for the full group. The series stopped at a src/ commit that is not in the brief. Linux gate, tsan, experiment and per-commit answers for the rest of the group are not done.

## Scratch head
- `claude/val-c12` at `a37ed2387` (devel base `46f4a5f09`), 13 picks as follows (integration-log order).
- Brief commits picked: 287326a9d (C1), 9930913d5 (C2), 1051b2878 (C1), f988c50e4 (C2), 300c5d1aa (C2), 2f1cc0f33 (C1), f30b867f2 (C1), 2f82fd187 (C1), e5f1ec81d (C1), 710f565e2 (C1), 31507a904 (C1).
- Test-only dependencies added in integration position, per the tech lead's rule: cc9d2bd69, 197fc4a42, 3805562d9, 3801eefa9, c365b17a2.
- Conflicts: every conflict was in `tests/test_put_reply_deadline.py`. Each one was resolved by adding the next test-only commit, not by rewriting code.
- Stop point: 1d9b2eec0 (test-only, K393 "exercise socket caps under a real K171 progress scope") conflicts on top of c365b17a2. The conflict is caused by `f70160513` ("Retry a live unsent TCP slot after quorum even when EINTR exhausts its socket window"), which is an ancestor of 1d9b2eec0 and changes `src/client/write.c` and `docs/status/k/K393.md`. It is not in the brief and touches src/, so the rule says stop and name it. `f70160513` contains an earlier version of the 120c6795d experiment. `120c6795d` is its ancestor.
- Not picked: 120c6795d (experiment, as briefed), fa0cd6786 (touches src/client/write.c, not in brief), 319e56ccf (Makefile, not in brief).
- Brief's C2 order is stale. The integration log puts `c6425c60b` (pos 337), `d2601361e` (359) and `cc57f7bdb` (365) before `779cbef66` (374), `050166956` (389) and `ad37f2608` (398). The log is the ground truth.

## Mac checks on the head a37ed2387
- `scripts/gen_settings.py --check`: PASS (rc 0).
- `tests/test_sanitizer_run.py`, `tests/test_env_inventory.py`, `tests/test_make_test_recipe.py`: PASS (rc 0) on the head from before the test-only additions. Re-run after the final head not done.
- `tests/test_put_reply_deadline.py`: rc 0. Output includes "K393: 22 reply controls ... PASS", "K393 local polling: 8 persistent, 4 partner readiness, 4 mixed/expiry PASS", and "parallel ticketed PUT ... PASS".
- Other sliced tests (`tests/test_put_retry_budget.py` and others listed by `grep put_fragments tests/*.py`): NOT run.

## Not done
- Linux gate on `claude/val-c12`: NOTRUN (series incomplete).
- tsan on the changed client code: NOTRUN.
- `make -i test` against devel: NOTRUN.
- `claude/val-c1-exp`: NOTRUN.
- Per-commit (a)–(e) answers: NOT done.
- Experiment facts: NOT done.

## For the coordinator
1. Decide whether `f70160513` (and whatever else it needs) joins the group. It is a src/ change outside the brief, so the rule says stop until it is named and approved.
2. After that decision, the remaining commits to pick are d0b093bd1, 285d84030, bcf57e801, 2f424a3a5, c8541beef, 6ee67adba, 72590fd47, c6425c60b, d2601361e, cc57f7bdb, 779cbef66, 050166956, ad37f2608.
3. `val-c2` (`local_dd7b8330-26f6-4d31-9ac1-d4db6c09f1fe`) should use this head only as a partial read; the full head is not yet built.

Scratch branch is local only: nothing pushed, no codex/* branch touched, nothing landed. Worktree: `/Users/mike/git/efs/.claude/worktrees/val-c12`.

## Test-only commits added to the scratch head (come along with any landing)
All five touch only `tests/test_put_reply_deadline.py`. Each was added in its integration-log position, to get past a conflict in that file. Scratch head copy hash in brackets.

| Integration commit | Scratch copy | Needed by |
|---|---|---|
| cc9d2bd69 K393 reproduce unchanged local PUT reply polls with an inert clock | 524536b2d | 2f1cc0f33 (first conflict) |
| 197fc4a42 K393 follow wave 723 third replies through retry and degraded recording | f1cc3547e | attempted for 710f565e2; the conflict stayed until 3805562d9 was added, so it is a dependency of the later picks, not proven as the direct cause |
| 3805562d9 K393 pin caller outcomes after local TCP send pressure | bc153f80b | 710f565e2 (resolved the conflict) |
| 3801eefa9 Synchronize the simulated member down mark in the threaded PUT regression | bc6f9db3e | 31507a904 path, before d0b093bd1 (added with c365b17a2) |
| c365b17a2 K393 pin caller decisions after a TCP send cap with budget left | a37ed2387 | d0b093bd1 path, before 1d9b2eec0 (added with 3801eefa9) |

Note: 197fc4a42 was not needed by the first conflict. The conflict-driven attribution above is from the pick order used, not from a proof of dependency. A landing should check each one against the final series.

## Update: series continued per tech lead (later message)
- Skipped per instruction: f70160513 and 1d9b2eec0 (experiment-dependent), not on val-c12.
- Picks after 300c5d1aa, cc9d2bd69 … c365b17a2 as above. Next brief commit d0b093bd1 CONFLICTS in tests/test_put_reply_deadline.py. Its src/client/write.c hunk applies (uses `local_wait`, already present). Its test hunks need the `cap_case` harness, which was introduced by 1d9b2eec0, 120c6795d and c365b17a2 (the `pause_class` harness is introduced by d0b093bd1 itself). Because the test scaffolding comes from the experiment line, this is treated as experiment-dependent: STOP here per the rule.
- val-c12 stays at a37ed2387 (13 picks). Nothing after d0b093bd1 was picked: 285d84030, bcf57e801, 2f424a3a5, c8541beef, 6ee67adba, 72590fd47, c6425c60b, d2601361e, cc57f7bdb, 779cbef66, 050166956, ad37f2608 are NOT built.

### What the skipped/stopped commits do
- fa0cd6786 (not picked, src): adds a `put_poll_local_failure(...)` call on `poll()` returning ENOMEM/EAGAIN in the drain loop (write.c, +6 lines); the rest is docs, K379 scripts, tests/test_candidate_run.py and tests/test_put_reply_deadline.py. No brief commit needs it (not checked in detail; the stop above happens before it would matter).
- 319e56ccf (not picked, Makefile): adds `python3 tests/test_k393_pool_submission.py` to the `test-report-pressure` recipe, plus sanitizer catalogue entries (tests/budgets.tsv, tests/sanitizer_check.sh, tests/sanitizer_run.py, tests/test_sanitizer_run.py). No brief commit needs it.

### Linux gate (fcstor003, tracker hold granted to session val-c1-gate)
- Source: `git archive` of a37ed2387 into ~/efs/src/a37ed2387821; devel 46f4a5f09 in ~/efs/src/46f4a5f09825.
- Build on fcstor003 (build group A): `make libfuse LIBFUSE_VERSION=3.18.3 && make`: rc 0 (the first detached build died with its ssh session; the rebuild completed).
- `make -i test` on the head: started detached, log /tmp/efs/logs/a37ed2387821/make-test.log on fcstor003, TMPDIR /tmp/efs/runs/val-c1-a37ed2387821. Result pending at the time of writing.
- devel `make -i test` and tsan: NOT yet run.

### claude/val-c1-exp (experiment line): NOT BUILT AS REQUESTED
- Created from val-c12 + 120c6795d (picked cleanly, 129a48dfb).
- f70160513 is a MERGE (parents 67e1946d "Require complete readback evidence for remaining shared manifest…" and 120c6795d). `cherry-pick -m 1` conflicts in docs/how-it-works/put-lifecycle.md, docs/status/k/K393.md, src/client/write.c and tests/test_put_reply_deadline.py; the first parent's line is unrelated, so resolving means rewriting code, which is not allowed. Not picked.
- 1d9b2eec0 conflicts in tests/test_put_reply_deadline.py on top of 120c6795d.
- So the experiment questions (degraded-ack return values, retry frequency in K393 runs) are NOT answered here. Needs the coordinator to say how f70160513 should be brought in.

## Second and third round (tech lead messages)

### Linux gate (fcstor003, hold granted; build group A)
- Head `a37ed2387821` (val-c12 at a37ed2387, before the test-only commit 3a562d27e): build rc 0 (`make libfuse LIBFUSE_VERSION=3.18.3 && make`). `make -i test` rc 0.
- Ignored lines on the head (`grep "(ignored)"`), 11 in total, all with Traceback or Error 1 in a target that already fails on its own:
  - `test-report-pressure` (Makefile:301)
  - `test-stop-control` (Makefile:504, 505, 506)
  - `test-wb-runtime` (Makefile:572, 573, 574)
  - `test` (Makefile:710, 715, 717, 718)
- No `Aborted (core dumped)` lines. The targets named above are the ones to compare with devel.
- Devel `46f4a5f09825`: build rc 0; `make -i test` started (log /tmp/efs/logs/46f4a5f09825/make-test.log). The ORCD shared socket dropped during the run (`orcd: shared socket absent, not dialing`), so the log could not be read again. The comparison with devel is NOT DONE.
- tsan: NOTRUN.

### claude/val-c1-exp (experiment line), built as the tech lead corrected
- Base `val-c12` (a37ed2387), then `120c6795d` (picked cleanly, 129a48dfb), then the three-line remerge of f70160513 as its own commit `1b045f4b3` ("K393 experiment: retry unsent slot after EINTR exhausts the socket window (remerge of f70160513)"). The three lines: the comment, and the condition changes from `if (pr == 0 && now < end && failed_out[i] == 2)` to `if (pr == 0 && failed_out[i] == 2)`.
- `1d9b2eec0` (test-only): conflicts in tests/test_put_reply_deadline.py on 2 hunks; NOT applied (no hand resolution).
- `fa0cd6786` and `319e56ccf` stay out (gate tooling merges).

Experiment layers, tested with tests/test_put_reply_deadline.py:
- head a37ed2387 (no experiment): run rc 0. Cap cases printed: `cap=1 at=100 sent=3 class=2 ack=110 attempts=1 sends=2 fails=0 ... degraded=1 rc=0`, `cap=2` the same, `cap=3 ... rc=-13`, `cap=4 ... rc=0`, `cap=5 ... rc=0`, `cap=6 ... rc=-11`, `cap=7 ... rc=0`.
- head plus 120c6795d plus 1b045f4b3: run FAILS, `Assertion failed: (failed[2]==(outer==2?2:4) && releases==1 && !fails), function main, file t.c, line 1785`, then SIGABRT. Its cap output is not printed, so the per-case values are not available for this state.
- Question: what write() and fsync() return with the two layers, per source: source-only, NOT MEASURED on a mount.
  - Without the experiment: with two acknowledgements and a third slot that is unsent by the socket cap, the code reaches `if (acks >= 2) return EFS_OK;`. The test shows rc 0 with `degraded=1`, so write() returns success for a degraded stripe.
  - With 120c6795d: after quorum, an unsent live slot (not down) is routed to the bounded local retry (`failed_out[slot] = 4`). With 1b045f4b3 the condition no longer requires `now < end`. The test aborts before printing results, so the retry count and the return value are not measured.
  - fsync(): not traced.
  - How often the retry path runs in K393 measurements: NOT RUN.

### Reverse check (src/ reverted, tests kept), on claude/val-c12
- 300c5d1aa (on head): reverted its src files to the parent (client_internal.h, node_cache.c, write.c, network.c):
  - test_conn_checkout_budget: BEHAVIOURAL red: `Assertion failed: (!efs_client_conn_checkout(1,&local)&&local==creation&&!g_client.conn_busy[0][0]&&deadline==saved), function main, file t.c, line 495`.
  - test_connect_deadline: compile error (`too many arguments to function call, expected 2, have 3`, t.c:108–110). Not a red.
  - test_k387_checkout_order: link error (undefined symbol). Not a red.
- 779cbef66 and 050166956: NOT RUN on the head. `cherry-pick 779cbef66` onto a37ed2387 conflicts in src/common/network.c, tests/test_connect_deadline.py and tests/test_k387_checkout_order.py, because the commits between d0b093bd1 and c6425c60b are not on the head. Not covered by this check.

### test_node_reprobe retarget (commit 3a562d27e on claude/val-c12)
- Only the assertion's slice start moved to `struct efs_conn *efs_client_conn_checkout(`. The assertion text is unchanged. The probe slice keeps its original end (`efs_client_conn_get`). The first attempt also moved the probe end; that pulled in the wrapper and failed to link (`_efs_client_conn_checkout` undefined), so it was reverted.
- Result: `client node reprobe: background only, rate-limited, keeps cooldown on failure, ends it on an answered declaration PASS`, rc 0. Before the change: `AssertionError: cooldown checkout must request a reprobe`.

> **WITHDRAWN Dec 17 (fable, verified in source):** the "Errno under load" finding below is wrong. Line 232 is an inner return; `fuse_write_errno` (`src/client/efs_fuse/write.c:560-565`, called at 743 and 1033) maps `-EAGAIN` to `-EIO` unless `O_NONBLOCK`, on devel and on val-c12; inside a wait scope a drain's BUSY waits (204). A blocking `write()` returns EIO, not EAGAIN; C adds no caller-visible errno.

### Errno under load (source; a forced run was not done)
- FUSE layer, identical on devel and the head (`git diff devel claude/val-c12 -- src/client/efs_fuse/write.c` is empty):
  - line 204: a BUSY from a drain inside a scope waits (`efs_wait_current()`), it is not returned.
  - line 232: `rc == EFS_ERR_BUSY ? -EAGAIN`; `EFS_ERR_NET` with the deadline past gives `-ETIMEDOUT`; anything else is `-EIO`.
- Devel: a pool-wait expiry is counted as a peer failure (hard), so the PUT ends as NET or NO_QUORUM. Mapped at 232, that is `-ETIMEDOUT` (past deadline) or `-EIO`.
- Head (9930913d5, c8541beef): the same expiry is local and ends as BUSY, which maps to `-EAGAIN`.
- So it is NOT the same as devel. A blocking write() that the FUSE layer answers with -EAGAIN is a caller-visible change. This is from source; the forced case (pool expired on every attempt until the 128-attempt budget) was not run. fsync() and close(): not traced.

### f423acd77 (not on val-c12; the object is in the repository, the bundle path in the message does not exist)
- (1) Source, head: the wrapper-allocation branch (node_cache.c:1020–1022) sets `local_failure = 1`, which only skips the health streak (1108). `*pool_timeout` is set only when `socket_pressure` is true, and the connect succeeded, so it stays 0. So at the head a failed `efs_conn_wrap_tcp` after a successful dial reaches PUT as local=0, which means a peer failure. Tests on this were not run against a passing build; see (3).
- (2) Does not apply cleanly on val-c12: conflict in tests/test_k387_checkout_order.py. Its src hunk (`local_origin = true;`) names a variable the head does not have, so the src hunk alone would not compile.
- (3) Claimed red: on the head the two tests (with f423acd77's versions) fail to COMPILE (`EFS_TCP_SOCKET_PRESSURE` undeclared; `enum efs_tcp_origin` visibility). That is a compile red, not a behavioural one. The behavioural red the commit claims is at its base 381318b60, which was not checked here.

## Fourth round: the 2 s third-reply window and the one-line experiment change
Input read (read only): `/Users/mike/Documents/Codex/2026-12-16/ea/outputs/alpha-32/K393-third-PUT-deadline.md` (Codex, devel a897c3651). Its line numbers are at devel a897c3651; the head numbers below are at a37ed2387 (val-c12 before the test commit).

### Where the 2 s literal sits (head, source)
- Post-quorum drain: `left = deadline_ms - now`, capped at the literal `2000` (`write.c:5749-5750`). A drain timeout, or any negative poll result, breaks out. The loop that marks the unanswered slots (`write.c:5676-5686`) sets `failed[i] = efs_client_rpc_past_deadline() ? 2 : 1`. So a third reply that misses the window with RPC time left is class **1 (hard)**, not class 2.
- The pre-send readiness poll (`write.c:~5476`, the `pr == 0 || !(p.revents & POLLOUT)` branch) is a different window: 100 ms per eligible socket (Codex's table agrees). The experiment's one-line change lives there, not in the drain.

### What the experiment's one-line change does, and what it does not do
- `120c6795d` plus the remerge: when a send-readiness poll times out (`pr == 0`) and the failure is class 2, the slot is recorded in `unsent_cap`. At the end of the attempt, with quorum, that slot is set to `failed = 4` (local) and the attempt returns `EFS_OK`.
- It does NOT touch the 2 s drain window. A slot that misses the 2 s window is still class 1 (or 2 past RPC deadline) at head and with the experiment.
- `local_wait` (class 4) only changes the outcome when `rc != EFS_OK` (`write.c:6134`). With quorum, `rc == EFS_OK`: the missing slot gets no `unreachable` bit (only class 1 sets it, `write.c:6149-6150`), and `write()` returns `rc` after recording the stripe degraded. So with quorum the experiment does not produce a retry of the unsent slot at all. The "retry" in the commit message is not reached on the quorum path. This is from reading the code; the K393 test aborts before it prints the per-case results, so it is not confirmed by a run.

### Answers to the two questions
1. **Does a slot that missed the 2 s window get retried within the caller's deadline?** At head (and with the experiment, since the change does not affect this path), a class-1 slot gets one K35 resend on a fresh connection (`write.c:6139-6146`), gated by `!efs_client_rpc_past_deadline()`, so yes, only inside the RPC deadline, and at most once (`resent`). The experiment's change does not add a retry for it.
2. **If that retry also misses, what errno does the caller see?** The second drain also misses, quorum still holds (the two acknowledgements are kept across attempts), so `rc == EFS_OK`. `resent` is already 1, so there is no second resend. `write()` returns **success (0)**, with the stripe recorded degraded. No errno. Errno only appears if quorum fails (`EFS_ERR_NET`, `NO_QUORUM`, `BUSY`, `QUOTA`, `STALE`), which this path does not reach.

Test evidence at head: the K393 drain-expiry controls pass (`K393: 22 reply controls ... drain expiry ... PASS`). The experiment layer aborts the same test before printing its results. Neither was a measurement of the errno on a mount.

## Fifth round: devel gate result and comparison (fcstor003)
- Devel `46f4a5f09825` (fcstor003, `/tmp/efs/logs/46f4a5f09825/make-test.log`): build rc 0, `make -i test` rc 0. Ten `(ignored)` lines.
- Head `a37ed2387` (same host, same procedure): build rc 0, `make -i test` rc 0. Eleven `(ignored)` lines.
- Pairing each `(ignored)` line with the test that ran just before it:
  - On both: `test_env_removed.py` (test, Makefile:710); `test_direct_io_required.py` (715); `test_transport_select.py` (717); `test_retired_root_markers.py` (718); `test_k38_swept_hint_live.py`, `test_k190_swept_base_live.py`, `test_k88_chunk_hints_live.py` (test-wb-runtime, 572–574); `test_k90_unmount_enospc.py`, `test_k102_removed_inode_flush.py`, `test_b6_room_claimant.py` (test-stop-control, 504–506). Same tests, same lines on both, so these are not introduced by the C1/C2 group.
  - Head only: `test_node_reprobe.py` (test-report-pressure, Makefile:301). Cause: the slice assertion looked for the reprobe call in `efs_client_conn_get`, which is a wrapper since 9930913d5 (`AssertionError: cooldown checkout must request a reprobe`). This is the break fixed by commit 3a562d27e. The fix passes on the Mac; it was not re-run on fcstor003 (the gate ran on a37ed2387, before that commit).
- No `Aborted`/core-dump lines on either side.
- tsan: still NOTRUN.
- Result of the comparison: the head adds no new ignored failure beyond the reprobe slice, which the retarget commit removes. The devel-only set is empty.
