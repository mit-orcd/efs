# Codex astra branch: src/include commits not in devel

Purpose: triage table for the tech lead. Read-only pass: no code changed, nothing run on hosts. Each row is a suggestion, not a ruling. Nothing from src lands without the tech lead's ruling and a failing test on devel first.

## Sources and state

- Branch: `codex/astra-alpha-integration`, head `4103c2893`.
- Devel head at the time of the pass: `f46e5689a`.
- Method: `git cherry devel codex/astra-alpha-integration` gives 364 `+` commits (not in devel by patch id). 45 of them touch `src/` or `include/`. The table lists those 45 in `git cherry` order (oldest first).
- Verdict sources: `review-20261217/out/` files `fix-1.md` to `fix-4.md`, `not-built-table.md`, `claude-c-verdicts.md`, and the C1/C2 validation notes `val-c1.md`, `val-c2.md`, `k379-1.md`, `k379-2.md`.
- Caller-effect column: taken from the commit subject and those review notes. Diffs were not all read line by line. A row marked "subject only" has no review note.
- Owned-file column: open-fix ownership from the brief (namespace.c, open.c, inode_rpc.c, write.c, raft_host.c, protocol.c, plock_init.c; node_cache.c and main.c belong to K414, merged). The brief does not name which open fix owns raft_host.c.
- Devel check: no `+` commit is already on devel by patch id. Devel has no src fix for K372, K379 or K393 on these lines. No devel commit was found that supersedes any row. So RULE-OUT is empty.

## Counts

| Suggestion | Count |
|---|---|
| LAND-CANDIDATE (needs a failing devel test first) | 1 |
| RULE-OUT | 0 |
| ASK | 44 |

Most ASK rows sit on `write.c` (owned by K388) or `raft_host.c` (owned), or lack a behavioural red on the parent. The tech lead must rule on the K393/K387 group as a whole, since several commits depend on each other (see Notes).

## By K row

State and blocks-alpha are read from `docs/status/k/<row>.md` on devel `f46e5689a`. "File owner" is from the brief's open-fix list. Sorted: RULE-OUT candidates first, then the rest by row.

RULE-OUT candidates (row VERIFIED on devel; the devel commit that closed each is named). Each needs the tech lead's confirmation that the devel fix covers the astra commit.

| K row | State | Blocks alpha | Astra commits (ASK) | Devel commit that closed it | File owner |
|---|---|---|---|---|---|
| K34 | VERIFIED | yes | c8541beef | row state set by ac0b30c31 (wave 382); code by 0392242be (K34 BUSY resend, K106 round 8) | write.c: K388 (open) |
| K35 | VERIFIED | yes | 72590fd47 | row state set by ac0b30c31 (wave 382); code by c11b2f76d (K35 resend gates, K106 round 7) | write.c: K388 (open) |

Other rows (not VERIFIED or CLOSED on devel, so no RULE-OUT):

| K row | State | Blocks alpha | Astra commits (ASK) | File owner |
|---|---|---|---|---|
| K106 | VERIFY | yes | c6425c60b (write.c), d2601361e (protocol.c) | write.c: K388 (open); protocol.c: open fix (not named in brief) |
| K282 | FIXED | yes | 1825c3cf2 (raft_host.c) | raft_host.c: open fix (not named in brief) |
| K372 | OPEN | yes | 10442669c (namespace.c), 50aeb4d69 (inode_rpc.c) | K372 open fix (claude/k372-fix) |
| K379 | VERIFY | yes | a8cdb1076 (namespace.c); a3197f4a8, d91e02e08, def959076, 55f22d7d8, d656be348, 4c13e2f57, babbf5c75, f42be3b51 (protocol.h, wire check), 8bb88be57, 2dc64b124, 04f0e54d2 (all raft_host.c) | namespace.c: K372 open fix; raft_host.c: open fix (not named) |
| K384 | VERIFY | yes | f1edfef7a, 1c5a1fc88 (write.c) | write.c: K388 (open) |
| K387 | OPEN | yes | 9930913d5, f988c50e4, 300c5d1aa (write.c, node_cache.c, network.c) | write.c: K388 (open); node_cache.c: K414 merged |
| K393 | OPEN | yes | 287326a9d, 1051b2878, 2f1cc0f33, f30b867f2, 2f82fd187, e5f1ec81d, 710f565e2, 31507a904, 120c6795d, d0b093bd1, 285d84030, bcf57e801, 2f424a3a5, 6ee67adba (write.c); 050166956, 779cbef66 (network_internal.h, node_cache.c, network.c); ad37f2608 (network.c) | write.c: K388 (open); node_cache.c: K414 merged |
| K397 | OPEN | yes | a3fe80cfe (raft_host.c) | raft_host.c: open fix (not named in brief) |
| no K row in subject | n/a | n/a | cc57f7bdb (network.c; review group C2, K387/K393); e39a8519b (raft_host.c) | network.c: none; raft_host.c: open fix (not named) |

Counts for the 44 ASK rows: K34 1, K35 1, K106 2, K282 1, K372 2, K379 12, K384 2, K387 3, K393 17, K397 1, no K row 2. Total 44. 0683d4508 (K379, mgmt) is the LAND-CANDIDATE and is not counted here.

## Table

Errno and bytes are given where the review notes give them. "Touches owned" lists open-fix files only.

| # | Commit | Files | Caller effect (POSIX terms) | Verdict from review-20261217 | Touches owned file | Suggested |
|---|---|---|---|---|---|---|
| 1 | a3fe80cfe 2026-12-16 K397 rotate equal-rank probes | src/server/raft_host.c | Leader pick rotates probes per window; the stuck-leader pattern 2,2,2 becomes 2,3,4. No wire or errno change. | fix-4 row 339: native red 2,2,2, fix 2,3,4; native unit only | yes, raft_host.c | ASK |
| 2 | 287326a9d 2026-12-16 K393 retry interrupted PUT drain polls | src/client/write.c | EINTR in the drain poll is retried inside the original deadline; write(2) bytes and errno on success unchanged. | fix-1 row 340: 13/13 controls; val-c1 picked | yes, write.c (K388) | ASK |
| 3 | e39a8519b 2026-12-17 count unhosted publication stage hint refusals | src/server/raft_host.c | Counts and logs refused hints. No decision change, no return change. | none | yes, raft_host.c | ASK (no red; logging only) |
| 4 | 9930913d5 2026-12-17 K387 pool checkout timeout is local | src/client/client_internal.h, node_cache.c, write.c | Expired local pool wait ends as failed=4; attempt returns BUSY (EAGAIN via FUSE) instead of a peer NET/NO_QUORUM failure. Errno a program sees under load changes. | val-c2: behavioural red on parent (test_put_retry_budget, line 699) | yes, write.c (K388); node_cache.c is K414, merged | ASK (K387 owner) |
| 5 | 1051b2878 2026-12-17 K393 charge pending watch setup to PUT deadline | src/client/write.c | PUT returns at its deadline, not later (2000 ms requested, 1875 left). | fix-1 row 345: in pin | yes, write.c (K388) | ASK |
| 6 | f988c50e4 2026-12-17 K387 classify expiry before wait and send | src/client/client_internal.h, node_cache.c, write.c | Expiry before any wait or dial returns local; no connect past the budget, no peer count. | val-c2: 3 behavioural reds on parent | yes, write.c; node_cache.c merged | ASK (K387 owner) |
| 7 | 300c5d1aa 2026-12-17 K387 socket creation pressure | include/efs/network_internal.h, src/client/client_internal.h, node_cache.c, write.c, src/common/network.c | socket() ENOMEM, ENOBUFS, EAGAIN, EMFILE, ENFILE become local; lookalike connect errors stay hard. Errno unchanged; peer health changes. | val-c2: compile-only red on parent; no behavioural red | yes, write.c | ASK (no behavioural red) |
| 8 | a8cdb1076 2026-12-17 K379 order statfs publication by refresh reservation | src/client/efs_fuse/namespace.c, namespace.h, README.md | statfs(2) keeps the newer sample; a stale refresh no longer overwrites it. | k379-2 row 353: UNIT and HOST pass; mounted NOTRUN | yes, namespace.c | ASK (mounted NOTRUN) |
| 9 | 0683d4508 2026-12-17 undefined utilization ratio at zero bound | src/mgmt/efs_mgmt.c | Management output shows a finite percentage instead of nan%. Output text only, no errno. | k379-1 row 365: red on Mac unit (nan% printed twice); Linux NOTRUN | no | LAND-CANDIDATE (needs a failing devel test first) |
| 10 | 10442669c 2026-12-17 K372 report EIO for exhausted FUSE CREATE waits | src/client/efs_fuse/namespace.c | Exhausted CREATE wait returns EIO where devel returns EBUSY (create(2) errno changes). Pending ownership unchanged. Overlaps the open K372 fix. | fix-4 row 358; devel red 65903ad97 and 167b08d8f: EBUSY at 30 s, name appears after release | yes, namespace.c (K372) | ASK (K372 owner: claude/k372-fix) |
| 11 | 50aeb4d69 2026-12-17 K372 check deadline before first retained CREATE | src/client/inode_rpc.c | A CREATE past its deadline returns without submitting; no new timeout. Overlaps the open K372 fix. | fix-4 row 374 | yes, inode_rpc.c (K372) | ASK (K372 owner) |
| 12 | 2f1cc0f33 2026-12-17 K393 retire failed local PUT watches | src/client/write.c | Failed local watch retired after valid replies are harvested; spin of 7/8 cases becomes one poll. | fix-1 row 375 (in pin); item 3 | yes, write.c (K388) | ASK |
| 13 | f30b867f2 2026-12-17 K393 recheck PUT budget after TCP write readiness | src/client/write.c | Late send after POLLOUT: 4 of 4 before, 0 after. | fix-1 item 4 (in pin) | yes, write.c | ASK |
| 14 | 2f82fd187 2026-12-17 K393 retry interrupted TCP PUT readiness | src/client/write.c | EINTR in TCP writability wait retried within the original poll window. | val-c1 picked; no own verdict | yes, write.c | ASK |
| 15 | e5f1ec81d 2026-12-17 K393 keep local TCP PUT poll failures out of peer health | src/client/write.c | Local poll failure no longer charges the peer: 18/18 charged before, 0/18 after. Peer health only. | fix-1 item 5 (in pin) | yes, write.c | ASK |
| 16 | 710f565e2 2026-12-17 K393 sample TCP PUT expiry after send poll timeout | src/client/write.c | Expiry sampled after the send poll times out: 12/12 degraded success before, 0/12 after. | fix-1 item 2 (in pin) | yes, write.c | ASK |
| 17 | 31507a904 2026-12-17 K393 isolate local allocation failures in PUT reply drain | src/client/write.c | Local allocation failure during the reply drain is not charged to the peer. | val-c1 picked; no own verdict | yes, write.c | ASK |
| 18 | 120c6795d 2026-12-17 K393 experiment: retry unsent slot after quorum | src/client/write.c | Experiment: an unsent live slot after quorum goes to a bounded local retry and can return EFS_OK. Not in pin. | fix-1 line 80: narrowed by r1651, terminal EINTR still degraded; val-c1: experiment | yes, write.c | ASK (experiment, not in pin) |
| 19 | d0b093bd1 2026-12-17 K393 recheck PUT progress after post-quorum BUSY pause | src/client/write.c | Recheck after the post-quorum pause. | val-c1 stopped here: test scaffolding comes from the experiment line | yes, write.c | ASK |
| 20 | 285d84030 2026-12-17 K393 recheck after pre-quorum BUSY pacing | src/client/write.c | Recheck after pre-quorum pacing. | val-c1: not built | yes, write.c | ASK |
| 21 | bcf57e801 2026-12-17 recheck PUT wait after FULL pacing | src/client/write.c | Recheck the PUT wait after FULL pacing and hard backoff before another attempt. | val-c1: not built | yes, write.c | ASK |
| 22 | 2f424a3a5 2026-12-17 K393 check PUT progress before invalidating | src/client/write.c | Progress checked before invalidating for an immediate hard-slot retry. | val-c1: not built | yes, write.c | ASK |
| 23 | c8541beef 2026-12-17 K34 bound down-mark reprobes | src/client/write.c | Reprobe answering after the deadline returns ENOSPC (QUOTA) or EAGAIN (BUSY) instead of sending; stale unreachable mask cleared. | val-c2: red on parent (test_put_retry_budget, line 1005) | yes, write.c | ASK (K34 owner) |
| 24 | 6ee67adba 2026-12-17 K393 retain QUOTA when FULL replacement exhausts the wait | src/client/write.c | FULL replacement that exhausts the wait keeps ENOSPC (QUOTA). | val-c1: not built | yes, write.c | ASK |
| 25 | 72590fd47 2026-12-17 K393 refuse expired K35 spare admission | src/client/write.c | Expired spare admission refused after the old ticket is released. | val-c1: not built | yes, write.c | ASK |
| 26 | c6425c60b 2026-12-17 K106 check once for a PUT reply during down lookup | src/client/write.c | One nonblocking re-check after the down lookup; a complete reply in that window now counts as an ack (was: connection dropped, slot failed). | val-c2: red on parent (test_put_reply_deadline, line 1693) | yes, write.c | ASK |
| 27 | a3197f4a8 2026-12-17 K379 reject stamp reply with unrequested lanes | src/server/raft_host.c | Whole stamp reply rejected if either mask includes unrequested lanes. | none | yes, raft_host.c | ASK |
| 28 | d91e02e08 2026-12-17 K379 refuse stamp request without generation or target | src/server/raft_host.c | Stamp request without generation or target refused before the read index. | none | yes, raft_host.c | ASK |
| 29 | d2601361e 2026-12-17 K106 bound EINTR retries in TCP PUT watch | src/common/protocol.c | Second EINTR in the watch returns "no reply yet" (same as EAGAIN); no errno change. | val-c2: red on parent (test_put_tcp_frame, line 156); only protocol.c change in C2 | yes, protocol.c | ASK |
| 30 | def959076 2026-12-17 K379 defer truncate proposals on read errors | src/server/raft_host.c | Truncate proposal deferred on inode or history read error instead of RETIRE: 4 of 4 RETIRE before, 0 after. | k379-1 row 389 r1781: UNIT, inert transport | yes, raft_host.c | ASK |
| 31 | cc57f7bdb 2026-12-17 check TCP deadline after socket setup and flag restore | src/common/network.c | Connect completing after the deadline returns -1, errno ETIMEDOUT, socket closed (was: late success). | val-c2: red on parent (test_connect_deadline, line 139); needs 779cbef66 and ad37f2608 | no | ASK (dependency) |
| 32 | 55f22d7d8 2026-12-17 K379 probe bounded truncate age slots | src/server/raft_host.c | Two inodes in one slot: 0/61 each before; 59/61 after (fake clock). | k379-1 r1792: UNIT | yes, raft_host.c | ASK |
| 33 | 779cbef66 2026-12-17 K393/K387 local TCP flag deadlines | include/efs/network_internal.h, src/client/client_internal.h, node_cache.c, write.c, src/common/network.c | Flag-restore expiry and EINTR on fcntl become local (failed=4), not peer; errno returned unchanged. | val-c2: compile-only red on parent; depends on 2f1cc0f33 | yes, write.c | ASK |
| 34 | 1825c3cf2 2026-12-17 K282/K379 keep unfinished sweep targets across collisions | src/server/raft_host.c | Unfinished sweep target kept when a work slot collides. | none | yes, raft_host.c | ASK |
| 35 | d656be348 2026-12-17 K379 spread colliding truncate ages | src/server/raft_host.c | 16 colliding IDs all served (parent 59/56 at 1 s, fixed). | k379-1 r1805: UNIT, fake clock | yes, raft_host.c | ASK |
| 36 | 4c13e2f57 2026-12-17 K379 keep colliding active sweeps on their targets | src/server/raft_host.c | Colliding active sweeps keep their targets; the selector runs inside GC. | none | yes, raft_host.c | ASK |
| 37 | 050166956 2026-12-17 K393 interrupted flag ops out of cooldown | include/efs/network_internal.h, src/client/node_cache.c, src/common/network.c | EINTR on flag set or restore excluded from peer cooldown (before: streak 4 gave a 30000 ms cooldown). | fix-1 item 6 (in pin); val-c2: compile-only red, depends on 779cbef66 | no (node_cache.c is K414, merged) | ASK (dependency) |
| 38 | babbf5c75 2026-12-17 K379 reject partial lane stamps on read errors | src/server/raft_host.c | Read error returns an error instead of rc 0 with index 5/0/1. | k379-1 r1816: UNIT, inert transport | yes, raft_host.c | ASK |
| 39 | f1edfef7a 2026-12-17 K384 fail incomplete REPORT snapshots | src/client/write.c | Allocation failure leaves marks live; sync no longer returns success with zero REPORT work. | fix-2 row 377 and section 2: written by astra; loss not proved | yes, write.c (K388) | ASK |
| 40 | ad37f2608 2026-12-17 K393 spent entry budget is local | src/common/network.c | Budget spent before any socket: ETIMEDOUT local, no socket, no connect, no poll (was counted as peer failure). | val-c2: red on parent in two tests; uses origin from 779cbef66 | no | ASK (dependency) |
| 41 | 1c5a1fc88 2026-12-17 discard shared write marks without REPORT snapshot | src/client/write.c | Shared write marks discarded without allocating a snapshot; no alloc failure path. | fix-2 row 1832: in pin | yes, write.c (K388) | ASK |
| 42 | f42be3b51 2026-12-17 K379 keep pending truncates visible across empty GC pages | include/efs/protocol.h, src/server/raft_host.c, src/server/server_internal.h | Pending truncates stay visible across empty scan pages. protocol.h is a wire header: check for a wire change. | none | protocol.h not listed; raft_host.c yes | ASK (wire header) |
| 43 | 8bb88be57 2026-12-17 K379 advance past full truncate callback page | src/server/raft_host.c | GC scan advances past a full callback page even when all inodes are deferred. | none | yes, raft_host.c | ASK |
| 44 | 2dc64b124 2026-12-17 K379 count failed truncate scans in GC error counter | src/server/raft_host.c | Failed scans counted in the existing GC error counter. Counter only. | none | yes, raft_host.c | ASK |
| 45 | 04f0e54d2 2026-12-17 K379 reject malformed truncate markers | src/server/raft_host.c | Malformed marker rejected while valid GC work continues. | k379-2 row 390: unvalidated; not stated if it changes src | yes, raft_host.c | ASK |

## Follow-up answers (Dec 18, Mac only)

**A. Caller effect, one sentence each**

1. **protocol.h wire check (f42be3b51 and neighbours).** There is no wire check in these commits. f42be3b51 changes one comment in `include/efs/protocol.h`, and the astra file is identical to devel's. Devel already has the same logic as `b64542c29` (same subject, `trunc_scan_nonempty` present, `if (c.n || (!scan_rc && !h->trunc_scan_nonempty[gi]))` at `src/server/raft_host.c:13843`). So nothing is refused, and devel does not crash or send a wrong reply; the `trunc_pending` field is the reading the caller sees. f42be3b51 is therefore RULE-OUT, closed on devel by `b64542c29`.
2. **cc57f7bdb (network.c).** A TCP dial whose connect or descriptor-flag restore finishes after the absolute deadline returns success with a connected descriptor (late); after this commit it closes the descriptor and returns -1 with errno ETIMEDOUT. Matching row: **none** (grep of `docs/status/k/*.md` and `docs/status/known-errors.md` for ETIMEDOUT, late success and late descriptor found no row about this); the commit's evidence is a simulated fixed-clock run.
3. **e39a8519b (raft_host.c).** A caller sees no change: the commit adds a counter and a rate-limited log line where an unhosted coordinator's stage hint is refused, and makes no decision change. This is observability only. It is already on devel as `5f10a5fa2` (same subject; the stage-hint code in `src/server/raft_host.c` matches devel with zero differing lines). The defect the hint relates to is K381 (OPEN, blocks alpha: no), which this commit does not fix. e39a8519b is therefore RULE-OUT, closed on devel by `5f10a5fa2`.

**B. Codex commit tests on devel `f46e5689a`** (Mac, `git archive` export, the commit's own test file run with `python3 -B`, no cluster)

| Commit | Row | Test file (from the commit) | Devel result | Control: same test on its own commit tree |
|---|---|---|---|---|
| c8541beef | K34 | `tests/test_put_retry_budget.py` | FAIL: `Assertion failed: (PUT(&t)==EFS_OK && calls==3 && admits==prior+1 && held==3)`, t.c:744 | PASS (rc 0) |
| 72590fd47 | K35 | `tests/test_put_retry_budget.py` | FAIL: same assertion, t.c:755 | PASS (rc 0) |
| 1825c3cf2 | K282 | `tests/test_k_trunc_pick.py` | FAIL: `Assertion failed: (!trunc_sweep_due(7, extra, t + 2*SEC))`, test.c:158 | PASS (rc 0) |

Reading: each test passes on its own commit and fails on devel. That fits "the behaviour the commit adds is not on devel". It does not separate that from a dependency on earlier astra commits the test needs; that check was not run. Note that K34 and K35 are VERIFIED on devel, so the two K34/K35 FAILs need the tech lead's read before any RULE-OUT is taken.

**Also:** `docs/status/k/K372.md` line 30 records user ruling D144 (wave 924): an exhausted create wait returns EIO, not EBUSY. That supports 10442669c's EIO change; the row is still OPEN.

## Failing assertions: classification (Dec 18, Mac only)

Method: each FAIL re-run on a devel export (`f46e5689a`) with one scratch copy of the test that prints the values before the failing assertion. Control: the same test on the commit's own tree. No src change, no host.

**c8541beef (K34), t.c:744 and 72590fd47 (K35), t.c:755.** Same assertion text in both (the K35 file has it at line 359 of the Python source):

`assert(PUT(&t)==EFS_OK && calls==3 && admits==prior+1 && held==3);`

- POSIX: a write(2) through the PUT path returns full success (EFS_OK, bytes accepted) after three fragment attempts, with all three fragments acknowledged (`held` counts acknowledged fragments in the last recorded stripe).
- Devel, measured: `rc=0 calls=2 held=2` (K34 and K35 alike). The PUT succeeds with 2 of 3 fragments acknowledged and never resends the third. Control on the commit tree: `rc=0 calls=3 held=3`.
- Classification: **BEHAVIOUR.** The fake fragment sequence is: attempt 1, member 1 acks, members 2 and 3 fail locally (`failed=4`, NO_QUORUM); attempt 2, member 2 acks and member 3 still fails locally. Devel then returns EFS_OK. The resend decision that should catch this is `src/client/write.c:6143`: `if (failed[mi] == 3 && nodes[mi] != 0 && ...)`. It resends only for `failed == 3` (BUSY member). A member at `failed == 4` (local admission pressure) falls through, so two acks are accepted. The K34 comment above that line says two acks with a live third member must not be a degraded stripe. The astra commit extends the same test to `failed == 4` (`failed[mi] == 4 ||` in its tree), which is why it resends.
- Smallest input I ran: 3 members; attempt 1: member 1 acks, members 2 and 3 return local failure; attempt 2: member 2 acks, member 3 returns local failure again. Devel: `EFS_OK`, 2 fragments. Expected per the K34 rule: resend member 3 and ack all three, or report BUSY. This is the sequence the harness drives; I did not prove it minimal.
- Caveat for the ruling: whether local admission pressure (`failed == 4`) should be treated like BUSY (`failed == 3`) is a K387 question. K387 is OPEN, and its row is owned by the K393 session per the devel wave 1039 note. K34 is VERIFIED on devel for the `failed == 3` case only.

**1825c3cf2 (K282), test.c:158.** Assertion: `assert(!trunc_sweep_due(7, extra, t + 2*SEC));` (Python source line 71).

- POSIX: not a syscall. It is the truncate sweep scheduler's per-inode age check: `extra` is an epoch whose first sighting is at `t`, and the test expects it not to be due at exactly 2 s.
- Devel, measured: probe slot 1 already holds `(ino 7, target 17982, first t)`, so `trunc_sweep_due` returns due (`now - first >= TRUNC_SWEEP_MIN_AGE_NS`, `src/server/raft_host.c:13601-13630`).
- Classification: **HARNESS.** The test picks nine epochs that share home slot 4095 and expects them to fill one 8-slot window by linear probing, `(home + i) % TRUNC_AGE_SLOTS`. Devel probes with `(home + i * stride) % TRUNC_AGE_SLOTS` (`src/server/raft_host.c:13596` and `:13609`), so the nine epochs spread out and the saturation the test builds never happens. The commit's own tree (linear probe) passes. The stride change is `d656be348` (K379, odd stride), which sits later in the astra branch than `1825c3cf2`, so this test predates the probe layout devel uses. The failure says nothing about the "keep unfinished sweep targets" rule on devel.
- Smallest input: none needed. The mismatch is the probe step.

## Notes

- Dependencies: 779cbef66 needs 2f1cc0f33. 050166956 and ad37f2608 need 779cbef66. cc57f7bdb needs 779cbef66 and ad37f2608 to land as one piece.
- Test patches: most C2 test patches depend on C1 and non-group commits (val-c2). Applying a commit alone to devel fails for the test patch.
- Overlap: 10442669c and 50aeb4d69 overlap the open K372 fix (claude/k372-fix). The devel K372 red (65903ad97, 167b08d8f) shows EBUSY, which 10442669c would change to EIO.
- Experiment: 120c6795d is not in the pin and is only an experiment line. f70160513 (merge) and 1d9b2eec0 conflict on it (val-c1).
- Not built: 285d84030, bcf57e801, 2f424a3a5, 6ee67adba, 72590fd47 (val-c1).
- Wire: only d2601361e touches protocol.c; f42be3b51 touches protocol.h. Check both against the wire rules before any landing.

## Reproduction

`git cherry devel codex/astra-alpha-integration | grep '^+'` gives the 364 commits. The src filter is `git show --name-only --format= <sha> | grep -E '^(src|include)/'`, run per commit. The file was written by hand from that output and the review notes above.
