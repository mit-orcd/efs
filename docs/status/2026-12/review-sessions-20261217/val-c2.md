# Validation C2: local failure kept apart from peer failure (K387, K393, K106, K34)

Scope: the ten C2 commits on `codex/astra-alpha-integration` (pin 4103c2893). Read-only facts. No scratch branch, no host gate, no tracker hold, nothing landed. Verdicts in (e) are proposals for fable and the user, not rulings.

Environment: Mac (Darwin 27.2, arm64), Python 3.15 from Homebrew, clang via `cc`. Detached scratch worktrees only: `val-c2-wt` (red/green and sliced runs) and `val-c2-dep` (cherry-pick experiment), both under the session scratchpad.

## 0. Things the brief got wrong or that need a decision

1. **Commit order.** The brief's C2 tail order does not match the log. Log order (`git log --reverse devel..codex/astra-alpha-integration`, position in brackets): 9930913d5 [38], f988c50e4 [47], 300c5d1aa [73], c8541beef [310], c6425c60b [337], d2601361e [359], cc57f7bdb [365], 779cbef66 [374], 050166956 [389], ad37f2608 [398]. The brief lists 779cbef66 050166956 ad37f2608 cc57f7bdb d2601361e c6425c60b before c8541beef, which is wrong. I followed the log.
2. **Non-group commits interleave with C2.** Between C2 commits the log holds commits the brief does not list: 1df014dfa [306], 9250309ec [332], 2cfd1201d [341], a4ad88c50 [349], 94358ab31 [371], b36a1831d [381]. Several C2 test patches need them (section 4).
3. **C1 list is incomplete.** The log also holds K393 commits not in the C1 list: 3805562d9 [237], fa0cd6786 [258], 1d9b2eec0 [271], 197fc4a42, c365b17a2, 3801eefa9, bc6f9db3e and others. `claude/val-c12` includes some of them. The C1 session should confirm.
4. **Named summaries do not cover C2.** `out/fix-3.md` and `out/fix-4.md` are board-thread slices (K-rows from other work). They cite none of these commits. I used the K rows and the commit diffs. `docs/status/k/K34.md` does not exist; K34 appears only in other pages.
5. **`claude/val-c12` is not final.** At my check it held C1 and C2 commits only up to 31507a904 (16 commits, head a37ed2387). I did not use it. The C1 session is still building it.
6. **Output location.** The brief asks for `review-20261217/out/val-c2.md` in the main checkout. This session runs in a worktree, and the write hook refused the main-checkout path, so the file is in this worktree: `/Users/mike/git/efs/.claude/worktrees/dreamy-carson-0ef2ae/review-20261217/out/val-c2.md`. Copy it to the main checkout if the coordinator needs it there.

## 1. Answers (a) to (e), per commit

"Not run" = no mounted or host check for this statement.

| Commit | (a) caller-visible change, POSIX terms | (c) new bound, default, retry, sleep or timeout | (e) proposed verdict |
|---|---|---|---|
| 9930913d5 K387: pool checkout timeout is local | A PUT fragment whose local pool wait expires is marked `failed=4` (local), not `failed=1` (hard, peer-counted, invalidate and retry). When no hard slot exists, attempt rc NET or NO_QUORUM becomes BUSY, retried within the existing 128-attempt budget (write.c ~6150 at this commit). The FUSE layer maps BUSY to `-EAGAIN` (efs_fuse/write.c:232). Before, the same path surfaced as a peer failure. Linux on a local file system has no equivalent: a local queue does not return an errno. Which errno a program sees under load: not run. | none | Land with the held C group, after the group's gates. Behavioural red (section 3). |
| f988c50e4 K387: classify expiry before wait and send | Expiry after reserving a slot but before dialling (`dial_from >= admission_end`) returns NULL with local classification and does not dial. Expiry before any wait is now local (the `waited` condition is removed). Caller: no connect past the budget, no peer count. | none | Land with the group. Three behavioural reds. |
| 300c5d1aa K387: socket-creation pressure | errno ENOMEM, ENOBUFS, EAGAIN, EMFILE, ENFILE at `socket()` are local (`failed=4`), not hard. Lookalike errnos from resolver or connect stay hard. Adds `include/efs/network_internal.h` (hidden visibility, internal). | none | Land with the group. No behavioural red (compile-only at parent). |
| c8541beef K34: bound down-mark reprobes | A down-marked member is reprobed once (as before). If the reprobe answers after the deadline, the PUT returns QUOTA (-ENOSPC) or BUSY (-EAGAIN) instead of sending. If still down and expired, the unreachable mask is cleared so K35 cannot start a replacement placement after scope expiry. Acks already held are kept. | none new (existing `reprobed` flag) | Land with the group. Behavioural red. |
| c6425c60b K106: reply during the down lookup | After a watch, if the member is now marked down, one nonblocking re-check of the watch (`efs_conn_put_reply_watch(conns[i], 0)`) runs before drop. A complete reply that arrived in that window is now counted as an ack, where before the connection was dropped and the slot counted failed. Bytes: one more ack in that race. | one extra nonblocking call, no sleep | Land with the group. Behavioural red. |
| d2601361e K106: EINTR bound in TCP PUT watch | `efs_conn_put_reply_watch()` previously retried every EINTR (unbounded). Now one retry; a second EINTR returns `c->fd`, the same "no reply yet" value as EAGAIN, so the caller's deadline loop decides. No errno or peer-error change. | one retry per watch call (replaces unbounded) | Land with the group. Behavioural red. Only protocol.c change in C2, internal (section 2). |
| cc57f7bdb deadline after socket setup and flag restore | A connect that completes after `end` is now `-1`, errno ETIMEDOUT, socket closed. Before it returned success late. Intermediate state: this ETIMEDOUT is not local (origin not yet set), so the dial path counts it as a connect failure when it returns before `admission_end` (node_cache.c:1108 branch; ETIMEDOUT is not in the local-errno list at this commit). Fixed by 779cbef66 and ad37f2608. | none (reuses `end`) | Land only with 779cbef66 and ad37f2608 in one piece, or fold the origin fix into it. Behavioural red. |
| 779cbef66 K393/K387: local TCP flag deadlines | Flag-restore expiry and EINTR on `fcntl` get origin `EFS_TCP_LOCAL_EXPIRY` or `EFS_TCP_FLAG_INTERRUPTED`; PUT classifies them as local `failed=4`. Before: peer failure. Adds an extra deadline check after a late connect (network.c, returns ETIMEDOUT). | none (reuses `end`) | Red not shown: compile-only at parent (enum added here). Hold until a behavioural red exists, or land with ad37f2608. |
| 050166956 K393: interrupted flag operations out of cooldown | EINTR on flag set or restore gets origin FLAG_INTERRUPTED, excluded from peer cooldown. Before: a generic connect failure. | none | Red not shown: compile-only at parent (`EFS_TCP_FLAG_INTERRUPTED` introduced here). Hold, as 779cbef66. |
| ad37f2608 K393: spent entry budget is local | If the entry budget is spent before any socket or peer attempt: origin LOCAL_EXPIRY, errno ETIMEDOUT, no socket, no connect, no poll. Before: ETIMEDOUT counted as a peer failure. | none | Land with the group. Behavioural red in two tests. |

Caveat for every row: none of these was observed on a mount. The errno-to-caller statements follow the FUSE mapping in efs_fuse/write.c:225-233 and the code at each commit, not a run.

## 2. Wire question

**No C2 commit changes what goes on the wire.** No frame, message, field, or `EFS_PROTOCOL_VERSION` change in any of the ten (checked against the stat lists and the source diffs: no `include/efs/protocol.h` or `EFS_MSG_*` edits). `src/common/protocol.c` changes only in d2601361e (EINTR loop inside `efs_conn_put_reply_watch`). `include/efs/network_internal.h` is new, hidden-visibility, internal. So C2 does not take the next protocol number.

Queued bumps: `claude/k398-fence` (26) and `claude/times-fix` (27) are unaffected by C2 for wire purposes. They do touch the same source neighbourhood (section 5).

## 3. (b) Red and green, per commit

Method: for each commit, its own test files were checked out onto its integration parent (`c^`, Codex history) and run (red), then onto the commit (green). Detached scratch worktree. The harnesses are sliced Mac tests (they compile C snippets from source text).

"Compile" = the harness does not build; not a red. "Slice" = the harness cannot find the function text; not a red.

| Commit | Red at parent (behaviour) | Parent but not a red | Green at commit |
|---|---|---|---|
| 9930913d5 | `tests/test_put_retry_budget.py`: `Assertion failed: (PUT(&t)==EFS_ERR_BUSY && stepped==deadline && calls==2), function main, file t.c, line 699` | `test_conn_checkout_budget.py`: compile (undeclared `efs_client_conn_checkout`). `test_put_reply_deadline.py`: compile (undeclared `efs_client_conn_get`). `test_declaration_gate_handler.py`, `test_k387_checkout_order.py`: slice (`ValueError: substring not found`). `test_resolver_deadline.py`: passes at parent (no red) | all six pass; `PASS test_k387_checkout_order` |
| f988c50e4 | `test_conn_checkout_budget.py`: `Assertion failed: (!efs_client_conn_checkout(1,&local)&&local), function main, file t.c, line 435`. `test_k387_checkout_order.py`: `Assertion failed: (acks==2 && !reachable && !failed[0] && !failed[1] && failed[2]==4), function put, file t.c, line 497`. `test_put_reply_deadline.py`: `Assertion failed: (rc==EFS_OK && a[0] && a[1] && !a[2] && failed[2]==4), function main, file t.c, line 970` | none | all three pass |
| 300c5d1aa | none | compile: `fatal error: 'efs/network_internal.h' file not found` (test_conn_checkout_budget, test_connect_deadline, test_k387_checkout_order). `test_node_waiter_cut.py`: `IndexError` (needs a case argument; fails at the commit too) | test_conn_checkout_budget, test_connect_deadline, test_k387 pass. node_waiter_cut is not evidence |
| c8541beef | `tests/test_put_retry_budget.py`: `Assertion failed: (!wrong), function main, file t.c, line 1005` | none | `PUT retry: admission inside the budget ...` pass |
| c6425c60b | `tests/test_put_reply_deadline.py`: `Assertion failed: (!wrong_mark), function main, file t.c, line 1693` | none | `K393: 22 reply controls ... PASS`, `K393 local polling: 8 persistent ... PASS` |
| d2601361e | `tests/test_put_tcp_frame.py`: `Assertion failed: (!wrong), function main, file t.c, line 156` | none | `PUT TCP frames: ... PASS` |
| cc57f7bdb | `tests/test_connect_deadline.py`: `Assertion failed: (!wrong), function main, file t.c, line 139` | none | `connect: parent deadline, EINTR, late success, flag restoration and errno cleanup PASS` |
| 779cbef66 | none | compile: `declaration of 'enum efs_tcp_origin' will not be visible outside of this function` (test_conn_checkout_budget); `use of undeclared identifier 'EFS_TCP_OTHER'` (test_connect_deadline); `undeclared identifier 'EFS_TCP_SOCKET_PRESSURE'` (test_k387). `test_node_waiter_cut.py`: `IndexError` | conn_checkout, connect_deadline, k387 pass; node_waiter_cut not evidence |
| 050166956 | none | compile: `use of undeclared identifier 'EFS_TCP_FLAG_INTERRUPTED'` (test_k387, line 229) | `PASS test_k387_checkout_order` |
| ad37f2608 | `tests/test_connect_deadline.py`: `Assertion failed: (fd==-1&&errno==ETIMEDOUT&&origin==EFS_TCP_LOCAL_EXPIRY&&!sockets&&!connects&&!polls&&!closed), function main, file t.c, line 149`. `tests/test_k387_checkout_order.py`: `Assertion failed: (*local==(stage==CREATE?EFS_TCP_SOCKET_PRESSURE: ...` | none | both pass |

Reading: behavioural reds exist for 7 of 10 commits (9930913d5, f988c50e4, c8541beef, c6425c60b, d2601361e, cc57f7bdb, ad37f2608). For 300c5d1aa, 779cbef66 and 050166956 the only parent failures are compile errors, because each adds the symbol its own test needs. A red needs a parent that already has the symbol; I did not add code to make one, so **no behavioural red exists for those three**.

## 4. C1 dependency and test context

Source level, checked by applying each commit's `src/include/Makefile` patch in order onto devel without C1 (detached scratch):
- **779cbef66 depends on C1 2f1cc0f33.** The write.c hunk's context (the `put_poll_local_failure` comment, "local poll failure") is introduced by 2f1cc0f33 (also touched by 31507a904). Pair: (779cbef66, 2f1cc0f33). The patch fails at src/client/write.c:5305.
- **050166956 and ad37f2608 depend on C2 779cbef66.** 050166956 fails on `include/efs/network_internal.h` once 779cbef66 is absent. ad37f2608 applied textually without 779cbef66 but uses the `origin` parameter that only 779cbef66 introduces; I did not compile that state.
- Other C2 src commits (9930913d5 through cc57f7bdb) apply without C1 on devel.

Test level (apply each commit's `tests/` patch onto devel): every C2 test patch except d2601361e fails on devel, because its context includes earlier commits. Context pairs seen: (9930913d5, 287326a9d) for test_put_reply_deadline; (c8541beef, 1df014dfa) for test_put_retry_budget; (c6425c60b, 9250309ec, 2cfd1201d) for test_put_reply_deadline; (cc57f7bdb, 94358ab31) for test_connect_deadline; (ad37f2608, b36a1831d) for test_connect_deadline and test_k387. These are test-file dependencies on C1 and non-group commits, not code dependencies.

Answer to "whether any C2 commit depends on a C1 commit": **yes, one source pair, (779cbef66, 2f1cc0f33).** Test context needs several C1 and non-group commits.

## 5. (d) Overlap with the held branches

Line ranges are from `git diff -U0 devel...<branch>` (branch-side hunks). The C2 side is named by function.

- **claude/k398-fence**: node_cache.c hunks at branch lines 1029 (insert after devel 1005) and 753 sit in `efs_client_conn_get`'s dial block, which C2 edits at 9930913d5, f988c50e4, 300c5d1aa, 779cbef66, 050166956. Textual conflict expected at the dial insert. protocol.c hunks at branch lines 829 to 987 insert just after `efs_conn_put_reply_watch` (ends near line 828), which d2601361e edits (796 to 820). Adjacent, conflict likely. Tests: test_conn_checkout_budget.py and test_node_waiter_cut.py are edited by both. Its protocol 26 change is in its headers, not in C2.
- **claude/times-fix**: client_internal.h and include/efs/protocol.h change. Every C2 commit touches client_internal.h near the `efs_client_conn_checkout` declaration; check the textual merge. write.c hunks at branch lines 4223 to 4247 (report_refused_end), 6418 to 6625 (chunk_put_job, dcache) and 13390 (chunk_put_worker). The C2 write.c functions are put_attempt_futile and put_fragments_parallel_once/run (about 5283 to 6260). No range overlap; same file.
- **claude/k403-latch**: write.c hunks at 329 (efs_wb_loss_cleared) and 12002 to 12070 (dcache_given_up_drop). No overlap with C2 write.c ranges.
- **claude/k387-get-order**: read.c hunks at 202 to 224 (get_two_parallel_run). C2 does not touch read.c. tests/test_k387_checkout_order.py is edited by six C2 commits and by this branch: a textual conflict is certain (fable's rulings section 4 names it too).
- **claude/k385-mask**: write.c hunks at branch lines 5996, 6007, 6048 (`*unreachable_mask = 0` moved inside put_fragments_parallel_run). C2's 9930913d5 hunk (6035 to 6054) and c8541beef (6234 to 6261, which reads `*unreachable_mask`) are in the same function, a few lines away. tests/test_put_retry_budget.py is edited by C2 and by this branch. Semantic overlap: k385 changes when the unreachable mask resets, which c8541beef's new code reads.

## 6. Sliced Mac tests (last C2 commit state, ad37f2608)

Run in a detached worktree at ad37f2608 (Codex history, all earlier integration commits included). This is not the C1 gate.

- `scripts/gen_settings.py --check`: PASS.
- `tests/test_sanitizer_run.py`: PASS (rc 0).
- `tests/test_env_inventory.py`: PASS (rc 0).
- `tests/test_make_test_recipe.py`: PASS (rc 0; 1761 commands, 282 budget rows).
- 52 sliced tests that read functions C2 changes (`put_fragments_parallel`, `efs_client_conn_get/checkout`, `efs_conn_put_reply_watch`, `connect_sockaddr`, `efs_connect_tcp`, `put_attempt_futile`, `put_poll_local_failure`, or the files node_cache.c, network.c, protocol.c, write.c): 48 exited 0, 7 did not.

Of the 7:
- `tests/test_node_reprobe.py`: **FAILS at 9930913d5** (`AssertionError: cooldown checkout must request a reprobe`). `git bisect run` on this test's exit code (devel good, ad37f2608 bad) found 9930913d5 as the first bad commit; its parent passes. Cause: the harness slices the body of `efs_client_conn_get(` and asserts it contains `node_probe_maybe_start(idx, now);`. After 9930913d5, `efs_client_conn_get` is a one-line wrapper and the call sits in `efs_client_conn_checkout` (node_cache.c:896 at 9930913d5; the parent has the same call in its checkout body). The behaviour is still there; the harness slice points at the wrong function. **This is a harness break that needs the test retargeted** (a test change, not a timeout or bound change). Not a code regression shown.
- `tests/test_create_retry_identity.py`, `tests/test_get_integrity.py`: **NOTRUN on Mac**: `clang: error: no such file ... libefs.a`. `make libefs.a` fails on this Mac (`src/common/log_ts.c:134`, `fopencookie` is glibc-only). Same at devel. Not a pass.
- `tests/test_k106_halt_fsync_live.py`, `tests/test_put_drain.py`: fail at devel too (live or Linux harness). Not caused by C2.
- `tests/test_k114_read_sites.py`, `tests/test_node_waiter_cut.py`: `IndexError` (need a case argument); fail at devel too.
- `tests/test_k106_inflight_live.py`: exits 0 but prints `NOTRUN: needs FUSE`. Not a pass.

So: 47 real passes, 1 harness break introduced by C2 (node_reprobe, fixed by retargeting the slice), 3 NOTRUN or Linux-only, 2 argument-harness failures shared with devel.

## 7. Facts for the user's decision (no ruling)

1. **Intermediate state at cc57f7bdb** (section 1): a late connect with no local origin set is counted as a peer connect failure within the budget. Only 779cbef66 and ad37f2608 fix it. If the group lands in pieces, land those three together.
2. **test_node_reprobe.py slice**: retargeting the slice to `efs_client_conn_checkout` would be a test change inside C2. Is that acceptable as part of C2?
3. **Three commits have no behavioural red** (300c5d1aa, 779cbef66, 050166956). Whether they land on compile-only evidence is the user's call. The fable ruling already says no landing without a live cause and tsan.
4. **Not run here:** tsan, mounted runs, rate comparison, Linux `make -i test`. Those belong to the C1 group gate on `claude/val-c12` and the coordinator's call.

## 8. Reproduction

From a detached scratch worktree (no branch needed):

```bash
git worktree add --detach /path/to/scratch devel
git -C /path/to/scratch checkout --detach <commit>^
git -C /path/to/scratch checkout <commit> -- $(git show --format= --name-only <commit> -- tests)
(cd /path/to/scratch && python3 tests/test_put_retry_budget.py)    # red at 9930913d5^ would be line 699; run on the commit for green
```

The sliced set is the `tests/*.py` that read the changed functions (grep the test sources for `put_fragments_parallel`, `efs_client_conn_get`, `efs_connect_tcp`, `efs_conn_put_reply_watch`). Scratch output is under the session scratchpad and is not committed.

## Hand-over

- Scratch heads: no branch. Detached `val-c2-wt` at ad37f2608 (last C2 commit state, Codex history). Detached `val-c2-dep` at 46f4a5f09 (devel) with cherry-pick experiment commits left unreferenced. Both can be deleted by the coordinator.
- Not committed. Nothing pushed. No tracker hold taken. No `codex/*` branch touched.
