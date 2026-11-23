# K129: dead appender, release of OPEN append rows (findings, Nov 20)

- Purpose: [K129](../k/K129.md), alpha 1.0 Stage 1, task W6. Decision (user, Nov 21): **option A, operator only**; no waiter-triggered fence, no session lease. Verdict: operator path **PASS** on fstor007 (test 5 of 5; mutants and sanitizer gates as stated in "Option A" and "Linux checks" below, with what is red there and why).
- Source: devel `5a0ecccca` plus this branch. Changes: `tests/test_k129_dead_appender.py` (new), its budgets row and `Makefile` line, `scripts/evidence/k129/mutants.py`, route `append-foreign-open` in `docs/how-it-works/failure-routes.md`, and one diagnostic line in `append_reserve_offset` (`src/client/efs_fuse/append.c`: the waiter's `append-foreign-open`; no new wait or retry). The release itself needed no code: it already existed, what was missing was proof, a name and a cause line.
- Basis: the reading below plus the earlier design note, [k129-idle-appender-20261112.md](k129-idle-appender-20261112.md), section "K129: the dead owner (design note)". Its one measurement (variant `k`: A SIGKILLed, B refused for the whole 900 s cap) stands; it was not repeated.

## Answer to the question: how should a dead session's OPEN rows be released

With the mechanisms that exist, only by a **session fence**; nothing starts one by itself.

| Existing mechanism | Releases the dead owner's OPEN rows? | Trigger |
| --- | --- | --- |
| Clean-unmount revoke (`efs_client_session_end`) | yes, but needs a live client | the owner |
| `efs-mgmt raft-session fence UUID`, then `cleanup-leases` / `cleanup-appends` (`cmd_raft_session_fence`) | yes: rows retire as `FENCED_HOLE` (`efs_meta_collect_append_completion`), the file is writable again | an operator |
| Newer session supersedes the old one | yes | a restart of the same client identity, not another client |
| `efs_meta_apply_append_drop_session` / the append drop path | not a trigger: it is the cleanup step the fence reaches, it needs the session already fenced | the fence |
| Any liveness, TTL or last-heard stamp | none exists (the server keeps no client table; `include/efs/expiry.h` is file-policy expiry; op-id acks are not stamped) | none |

So the gap is exactly the trigger. Every automatic variant needs either a timestamp on the OPEN row (waiter-triggered fence, option B) or a per-session last-heard stamp plus a silence bound (option C). Both choose a bound after which a **live but partitioned or stalled owner is fenced and its acknowledged, unpublished bytes become holes**. That is the "session-expiry design decision" the brief says to stop at. I did not choose.

## Options, with costs (restated; details in the Nov 13 note)

| | What it adds | New bound? | Dead owner | Live but slow or partitioned owner | Code cost |
| --- | --- | --- | --- | --- | --- |
| A. Operator only | runbook in `failure-routes.md` for `append-open-by-other-session` plus EIO after 25.7 s | none | stuck until a human runs fence and cleanup-appends, then B's append succeeds | never fenced automatically; no data loss | docs only |
| B. Waiter-triggered fence | reserve timestamp in the 48-byte OPEN row (proposer stamps it; the apply path reads no clock); a waiter refused for the full 25.7 s call budget asks the leader and runs `efs_session_revoke` on the owner when the row is older than that budget | reuses the waiter's 25.7 s; no timer thread | freed after about 26 s plus the revoke (15 s per barrier step, 20 s per shard cleanup) | fenced if its row stays unpublished more than about 26 s: mount goes read-only (`mount session fenced`), unpublished bytes become holes; a connected owner normally publishes within about 1.2 s, but a failing publication keeps re-arming | row encoding (fresh cluster only), waiter path in `inode_rpc.c` / `write.c`, leader check, a test per verdict; touches W5 and W6 areas |
| C. Session lease | per-session last-heard stamp on every request, leader fences a silent session | new TTL and, for idle clients, a keepalive timer in every client | freed after the TTL | an idle but connected client is fenced unless it keeps alive | highest: hot-path state, or leader memory with a grace period after leader change |

Recommendation (unchanged): A now, B only if the coordinator accepts that a live owner whose rows stay unpublished past about 26 s loses them. Not C.

## What the yes produced

- A: the runbook, the waiter's cause line, and a live test of the operator path (below). The risk named in the Nov 13 note, that the fence's `FENCE_LOC` could stall on a dead owner's standing guard, did not show: the fence exited 0 in every run, inside the test's 120 s bound; its duration is not recorded, so a shorter stall than that is not excluded.
- B (waiter-triggered fence), not built (user decision: A only). Its mutants stay a list for whoever builds it: reserve stamp ignored, age compared against a shorter bound, live owner fenced, fence by a waiter not refused for the full budget.

## Option A: what was built and measured (Nov 21)

**Waiter side.** The write already fails closed and bounded: `efs_fuse_write` sets a 30 s deadline (`src/client/efs_fuse/write.c`, the literal in `stats_now_ms() + 30000`, unchanged), the reserve loop in `append_reserve_offset` ends at it or at its 400 attempts, and the write returns `EIO`: measured 25.5 to 25.6 s. New: when that loop ends without a reservation after FOREIGN_OPEN, the waiter logs `append-foreign-open ino=N len=L rc=R: another session holds OPEN appends; fence it if it is dead (docs/how-it-works/failure-routes.md)` once. The route of that key carries the whole operator procedure. Which waits get the line (third review): the flag is set when a FOREIGN_OPEN refusal is seen (probe or reserve) and cleared by an error of the waiter's own (any non-BUSY reserve error, e.g. its own fence); the line is skipped when `efs_client_session_fenced()` is true. A wait that ends at the deadline inside `wb_lock_budget` keeps the flag, so it still names the owner. These two cases are **not covered by a test**: a test that fences a waiting client's own session does not stop its wait (the client learns nothing of its fence while it waits; the attempt ran 26 s to the same end and logged the line with `rc=0`), so the own-fence path cannot be produced end to end; it rests on code reading. A first attempt that cleared the flag at every non-FOREIGN reply hid the line in the main case (B's last reply before the end is not FOREIGN_OPEN), which the test caught.

**Operator path (named, tested).** `efs-mgmt raft-session <node:port> fence <uuid>`, resumed with `cleanup-leases <uuid> <E> <S>` and `cleanup-appends <uuid> <E> <S>` when it prints `session cleanup incomplete: epoch=E shard=S`; the dead owner's uuid is the `session uuid=` line of its mount log. Before fencing, confirm the owner is dead from its host (no `efs-fuse` process for the mount and `stat` of the mount point fails with `Transport endpoint is not connected`; the `/proc/mounts` entry of a SIGKILLed client stays until `fusermount -u` and proves nothing; an unreachable host is not proof; the runbook has the full check). Fencing a LIVE owner loses its acknowledged, unpublished appends (zero-filled holes) and turns its mount read-only; it stays a human decision.

**What a fenced owner's ranges become (checked by the test).** Published records stay intact; unpublished ranges become holes (`FENCED_HOLE`: zeros, the size still counts them) because those bytes were dirty memory of the dead client; the next append lands after them.

**Test** `tests/test_k129_dead_appender.py` (3 loopback daemons, TCP, two mounts; about 30 s; budget row 40 s = 1.25 x 28.4 s rounded up to 5 s). A appends 2 records and fsyncs, appends 2 more and is SIGKILLed. B's append fails with `EIO` after more than 5 s (a live owner publishes within about 1.2 s) and before the product deadline plus one attempt's own RPC bound. The deadline is the `+ 30000` literal in `efs_fuse_write` (`src/client/efs_fuse/write.c:368`, read by the test, unchanged); the reserve loop checks it only before each attempt, so an in-flight reserve can run past it by at most `EFS_IO_TIMEOUT_MS` (`include/efs/common.h:75`, 30000, also read by the test), a bound of 60 s that the measured 25.5 to 25.7 s sits far under (the loop ends on its 400 attempts, not on the deadline). After the kill the test also checks that `stat` of A's mount point fails with `ENOTCONN`, the runbook's check that the client is dead; B's mount log has `append-foreign-open`. The fence exits 0. B appends; the whole file is read back: size 5 records, records 0 and 1 are A's bytes, slots 2 and 3 are zeros, slot 4 is B's record. fstor007, uptime load average 2.6 at the start; 5 of 5 runs pass (B refused after 25.5 to 25.6 s, then appended in 0.01 s); logs `~/efs-artifacts/k129-20261120/f/run1..5.log`.

**Mutants** (each alone, `scripts/evidence/k129/mutants.py TREE OUTDIR`, rebuilds `efsd` and `efs-fuse`, restores the file; logs and `SHA256SUMS` in `~/efs-artifacts/k129-20261120/f/` with the test runs, build and checks; tree: `git archive` of head `cab7e0dfc` plus the pattern fix of `mutants.py` in the head that carries this page):

| Mutant | Killed by | Result |
| --- | --- | --- |
| `append_foreign_open` returns 0 (other sessions' OPEN rows ignored) | the "B appended behind a dead appender" check | killed |
| session cleanup does not retire the rows (`efs_meta_collect_append_completion` skipped in `append_plan.c`) | the fence's exit code (rc=3, `uncertified-busy`) | killed |
| waiter's `append-foreign-open` line removed | the cause-line check on B's log (`cause line missing`) | killed |
| retire as COMPLETED instead of FENCED_HOLE; `hole = 0`; base_size not extended by the cleanup; frontier advanced by half a range; `cur.watermark = rsv.off` in the hole branch of `meta_append_resolve` (the second review's suggestion, about `append.c:1099`) | the byte and size read-back | **survive**, all five, each alone, in the script as expected survivors: B's offset is `max(phys, cur.watermark)` (`src/meta/meta_apply/append.c:826`) and a retired range reads as zeros however it is retired; the fence retires every row and the last resolve deletes the cursor, so a rewound watermark leaves nothing to read |

The read-back therefore pins what the user sees after a fence (A's published records intact, the holes zero, B's record at the right offset, size 5 records) but not how the server retires the rows; no mutant of the fence's server side is killed by data. A killer would need to read the reservation rows (a meta_apply unit test); not built.


The mutant script as committed ran to exit 0 on fstor007 (Nov 22, head of this round): the three kill mutants killed by their assertion text (`B appended behind a dead appender with no fence`, `('fence'`, `cause line missing`), the five survivors (`watermark-rewound`, `retire-as-completed`, `hole-zero`, `base-size-not-extended`, `frontier-halved`) all pass the test, unmutated passes; log `~/efs-artifacts/k129-20261120/p/mut.out`. The test the watermark mutant would have to fail is the size and slot 2 check; it does not, because the hole branch's cursor is deleted with the last resolve and B's offset is `max(phys, cur.watermark)` with `phys` already extended by `base_size`.

Reproduce: `git archive` the head to a host, build `make -j16 all efsd tests/faults/efsd` (fstor007: `EFS_FUSE_PREFIX` per the rules file), run `python3 tests/test_k129_dead_appender.py` and the mutant script.

## Linux checks on this head (fstor007, Nov 22, third review round)

Tree: this branch on devel `65cc5b54f` (wave 111 included; wave 112 had not landed). Logs and `SHA256SUMS`: `~/efs-artifacts/k129-20261120/p/` on fstor007. `make -j16 all efsd tests/faults/efsd` rc 0; `test_k129_dead_appender.py` 5 of 5 rc 0 (B refused with `EIO` after 25.5 s, appended in 0.01 s after the fence); `scripts/evidence/k129/mutants.py` rc 0 with every mutant in its expected class (see above); `make test` rc 0; `sanitizer_check.sh tsan` PASS (70 run, 0 failed, 863 s); `asan` PASS (84 run, 0 failed, 571 s); `tests/test_make_test_recipe.py` rc 0. The previous head (`f12167e2d`, before the cause-line change) also passed all of these (logs in `h/`). Mac: `make docs-check`, graph rebuild and `test_code_graph.py` rc 0.

Rerun on devel `6defa9283` (wave 113) plus this branch (code and test unchanged, generated docs and graph regenerated): build rc 0; test 5 of 5 rc 0; `mutants.py` rc 0 (same classes); `make test` rc 0; tsan PASS (70 run, 0 failed, 829 s); asan PASS (84 run, 0 failed, 529 s); recipe rc 0. Logs and `SHA256SUMS`: `~/efs-artifacts/k129-20261120/q/` on fstor007 (it replaced the invalid run `q` on devel `add6c334a`).

## Not verified

Run only on fstor007 (not node9900), TCP only, no RDMA. If the client host and its log are gone, nothing on the server names the holder of OPEN rows (gap stated in the runbook, to become a K row). A live owner that is merely slow was not fenced in any test (that case is the documented warning, not a measured one). The full `make test-all` gate was not run. The earlier 900 s measurement (A killed, nothing ends it) is from the Nov 13 note and was not repeated.
