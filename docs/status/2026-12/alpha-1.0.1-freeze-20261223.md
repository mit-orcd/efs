# Alpha 1.0.1: what is in it, the landing order and the gate (Dec 23)

Scope frozen by the user on Dec 23 ([D198](../decisions.md)). Local devel 541a431b1. Nothing new enters. A new finding gets a row and
a later release, or a line in the notes; a finding that loses data goes to the user as a question.

## On devel already

[K474](../k/K474.md), [K475](../k/K475.md), [K488](../k/K488.md), [K494](../k/K494.md), [K498](../k/K498.md), [K500](../k/K500.md) with
[K514](../k/K514.md), [K503](../k/K503.md), [K399](../k/K399.md)'s step-down, [K508](../k/K508.md). Since wave 1901 (devel b7029ebb11):
[K491](../k/K491.md), [K398](../k/K398.md), [K497](../k/K497.md), [K465](../k/K465.md) with [K518](../k/K518.md) and [K470](../k/K470.md),
[K387](../k/K387.md) with [K484](../k/K484.md) and the first half of [K502](../k/K502.md); the scripts of the gate. Since wave 1902: [K501](../k/K501.md); since wave 1905: [K485](../k/K485.md) with [K482](../k/K482.md) and [K511](../k/K511.md); since wave 1922 (devel 9e18a758a6): [K520](../k/K520.md)'s unlock part.

## Still to land, in this order (evening of Dec 23)

| # | Rows | Branch and commit | Owed before it lands |
|---|---|---|---|
| 3 | [K473](../k/K473.md) | landed Dec 24, 01beda6a2b (`claude/k473-on-k485`) | shown: 35 of 40 reads EIO on the base, 0 of 84,218 with it; units, lists, member cells |
| 4 | [K531](../k/K531.md) (D201) | `claude/k531-bounded` 0161371fef | its conditions, on the head of 2; else a line in the notes |

[K489](../k/K489.md) went to 1.2 ([D202](../decisions.md)). [K508](../k/K508.md)'s gate cell runs on the VM efs4.

## Decided on Dec 23

- [K491](../k/K491.md) no longer holds the cut: a new write() gets EIO, it is not dropped. Its small repair still lands, `claude/fix-k491`, after 2 and before 8.
- [K520](../k/K520.md): an unlock can be refused and leave a lock held for 3 to 4 minutes. The user: it enters this release if the change is small ([D199](../decisions.md)); else a line in the notes.

## Not in 1.0.1

- [K480](../k/K480.md): only red units exist; its row already names it first among the 1.2 server items. The notes carry the limit in plain terms:
  4,096 connections per member, compiled in; about 64 busy mounts reach it; what an operator sees then, with K387's fix.
- [K522](../k/K522.md): rewinddir() gives an old listing; a line in the notes.
- [K523](../k/K523.md): a released 1.0 mount on a 1.0.1 cluster says only "Could not discover cluster from any bootstrap node"; the notes quote that line. With K398 a 1.0.1 mount says why.
- [K527](../k/K527.md): the narrow window K501's fix leaves; the user: ship with it, a line in the notes ([D200](../decisions.md)). K501's landing also carries the closure of K508's last case (STALE replay, never zeros).
- [K526](../k/K526.md).
- [K524](../k/K524.md) (comes with K387, a named limit) and [K525](../k/K525.md).
- [K520](../k/K520.md) part 2, [K517](../k/K517.md), [K510](../k/K510.md), [K478](../k/K478.md), [K507](../k/K507.md), [K509](../k/K509.md), [K519](../k/K519.md), K516's form B, [K395](../k/K395.md).
- After the cut, not before: C1b (D166), D173, [K506](../k/K506.md), [K505](../k/K505.md), [K265](../k/K265.md), [K378](../k/K378.md) b, [K515](../k/K515.md), [K521](../k/K521.md).

Work outside the list goes on only where it takes no host, landing place or attention from it.

## The gate, on one head that does not move

Alpha scope (user, Dec 19): the POSIX suites and the tests that qualify each fix; no soaks, no fuzzing, no repetition batches.

| Part | What | Host | Minutes (earlier runs) |
|---|---|---|---|
| 1 | `make test-all`, group G | one | 30 or more; `make test-long` alone took longer on Dec 23 |
| 1, again | `make test-all` once more on a processor without AVX-512, as in 1.0's gate: `src/kv/kv_seg.c`, which has processor-specific code (the CRC of the block hash), changed since 1.0, though not in those lines, and every build uses `-march=native`: 79 files of src and include changed | fcstor004 or fcstor006 | 30 or more |
| 1b | the fault-build tests, G part 2: `scripts/run_fault_gate.py`, 54 commands and one plain control ([test plan](../../testing/test-plan.md)); missing here until Dec 24 (wave 1943) | one with mounts | 10 (579 s on fcstor003, Dec 22) |
| 1c | what part 1 cannot run on node9901 (strace, LeakSanitizer, a git checkout, RDMA hardware) | fstor007 | not measured |
| 2 | AddressSanitizer list, 181 entries on devel Dec 24 (count grows with the fixes) | fcstor or fstor007 | 10 |
| 3 | ThreadSanitizer list, 174 entries on devel Dec 24 | x86 ORCD host | 15 |
| 4 | POSIX suites, three members, TCP (Q3T) | one | 79 |
| 5 | POSIX suites over RDMA (Q3R), once (fable, Dec 23), because 1.0.1 changes the client's waits | hardware RDMA | 78 |
| 6 | Member cells: frozen (also with truncate()), stalled, one killed; K22, K108, K109, K111, K113 (SIT) | one | 189, the longest |
| 7 | One cell for each row of the list above, on plain builds; for K508, K501 and K465 with K518 the mounted cell that was red before the fix, with the number of tries | two | about 60 |
| 8 | 1.0 and 1.0.1 refuse each other in every pairing, nothing written; a 1.0 cluster opens under 1.0.1 (rehearsal running now) | one | 30 |
| 8b | 1.0.1 takes over 1.0's stores after a clean stop and after kill -9 with the fence (`compat101/gate.sh 9`); TCP; over RDMA only with the user's word | four | 30 |
| 9 | [K475](../k/K475.md)'s take-over on distinct hosts with hardware RDMA, in run directories of its own, nothing wiped (not on a standing cluster); the user, Dec 23: "yes, run part 9 over RDMA" | four | 30 |
| 10 | groups of the 1.0 gate that this plan left out without a decision (found by fable, wave 1944), by `scripts/candidate_run.py --groups`: a, the short groups of single rows, the H groups, IN PN RH RN ML LF SC E3 and what of SIT is not in part 6; b, OT over TCP and OR over RDMA; c, Q6 and Q9 on both transports | three or more | a about 80 without SIT, b 73 and 86, c 107 and 106 |

- Part 10: the user's rule of Dec 19 (POSIX suites and the tests that qualify a fix, over TCP and RDMA) has a and b in the alpha set; c is added on fable's advice, since 1.0.1
  changes join and member waits. Out: SIR (8 h), the soaks, decoder fuzzing, Hh (in 1.2), and Hg: one hour of load on one host with
  a series of space readings (K17), an endurance run by the same rule, though 1.0's gate ran it. A page maps every group to its part before the first run.
- Side by side on seven hosts the wall time is that of part 6, a bit over three hours. The parts do not depend on each other.
- A red is compared with the same test on 1.0 or on the head before the fix, and named. Every NOTRUN has its reason; known now:
  `tsan_tsd_destructor` (the toolchain cannot show its case), `test_cluster_stop.py` (no cluster scripts), `test_rdma_memcheck.py` (no valgrind header),
  `k249` and `k252` of `test-long` on a plain build (they need the fault build; part 1b runs them there).
- A NOTRUN of part 1 counts as covered only if the same test passes in part 1b or 1c. What is left stands on a list committed before the final run: the tool or
  right that is missing, that no allowed host has it, and the commit and host of its last green run. Any other NOTRUN fails the part (fable, Dec 24).
- Part 3 passes when every entry passes but `tsan_tsd_destructor`, and that one says NOTRUN with its toolchain reason ([K343](../k/K343.md): gcc 11.5 does not show the
  case; the host that shows it, amd, is not allowed until Jan 10). `p3.sh` checks the name and the text; any other entry that is not a pass fails the part.
- Parts 2 and 3 as full trials (Dec 24, devel 781232bcd450, by the session's report): ASan 183 of 183 on fcstor005, 17 min; TSan 175 of 176 on node9900, 25 min, the one
  being that entry. Not the release head, so neither counts as the gate.
- Known reds that are named, not cleared: `test_k211_turn_content.py` ([K388](../k/K388.md), wrong bytes when one mount appends beside another's write(); a limit of 1.0 too),
  and `k106_accept_starved`, scenario all_starved, under a sanitizer. This page asked for ten of ten once K387 was in; that is withdrawn (Dec 24): after
  K387 it is red in 2 of 20 runs alone under AddressSanitizer, from an older cause ([K538](../k/K538.md)), not from K387. Rule (fable and the coordinator, Dec 24):
  - Before parts 2 and 3 the entry runs 40 times under AddressSanitizer on the release head plus K538's repair, on a host held alone. Both commits stand
    here, and `git diff HEAD REPAIRED -- src include` shows the repair only. One red of the 40 is another cause and fails the part.
  - 40 green show that the repair takes this red away at a rate of one in ten (about 1.5 % by luck). They do not show that the entry has no
    second, rarer cause.
  - Then a red of this entry in part 2 or 3 is named K538 if its log has the plain lines (silent dial, leader marked down, `fsync()` EIO at about 35 s). It
    runs once more and must be green; two reds, or any other red, fail the part.
  - A second shape was seen once (K480's tree, ThreadSanitizer, fstor007): no silent dial, `node-waiter-cut` marks members 3, 1 and 2 within
    1.4 s, `fsync()` EIO at 30.3 s. It is **not** K538 by its lines and fails the part, until a unit shows that the cause is the same.
  - **Dec 24, wave 1952: this rule is on hold.** The repair does not clear the entry: plain, on node9901, 1 red of 20 without it and 1 of 20 with it, and the red with it has another shape
    (one unanswered dial, no down mark, a LOOKUP or REPORT without an answer for 30 s). Two causes at least stand behind the one assertion. The reds of 1.0 and of devel are being
    sorted by shape on one host; the new rule names each allowed shape by its lines and shows it on 1.0, before parts 2 and 3 run on the release head. Until then a red of this entry fails the part.
  - Owed before the 40 start: the exact lines as a build without trace prints them. Without them this red is not a named one.
- `k171_progress` under AddressSanitizer was the test's fault (it needed two writers to meet by chance); repaired on devel since wave 1877.
- Part 1 meets `test_k211_turn_content.py` red every time (wave 1954). `p1_judge.py` fails on any red today; it may let exactly this command pass, with exactly
  K388's assertion lines in its log, and the RESULT names it. Any other red, or this one with other lines, fails the part.
- A red of `tests/test_put_retry_budget.py` without an assert line and with a run time near 5 s is its harness's limit (a whole run takes about 4 s on the Mac): run it alone again. The limit is not raised; a shorter sweep is 1.2.
- `tests/test_posix_phase_trace.py` failed once in a parallel run on the Mac and the failing line was not kept; it then passed 27 of 27 there and 3 of 3 on fcstor006. If it shows again, keep the line and open a row.
- With `GATE_RELEASE` set, no part starts while a row of `scripts/evidence/gate101/part7-rows.tsv` names a commit that is not in the release head.
- Then the notes, the tag and the push, each on the user's word.

## Trials on devel 355ecfd277 (Dec 24, evening)

| Part | Host | Form | Result | Wall time |
|---|---|---|---|---|
| 2 | fcstor004 | ASan, three entries (k171_progress, k106_accept_starved, k383_recovery_forward) | RESULT failed (rc 1): PASS k383, PASS k171, FAIL k106_accept_starved (two fsync() EIO, started at 5.1 s and 9.1 s, 30 s each); VERDICT FAIL, 3 run, 1 failed | about 4 min (141 s build, 85 s the run) |
| 1 | node9901 | full | not started: held alone by another session | not measured |
| 3 | node9900 | TSan, three entries | not started: held alone by another session | not measured |
| 4 | fcstor003 | Q3T, one cell | not started: no allowed host free | not measured |
| 5 | fstor007 | Q3R, one cell | not started: no allowed host free | not measured |
| 6 | fcstor005 and fcstor003 | one SIT row and one K106 run | not started: no allowed host free | not measured |

The k106_accept_starved failure under AddressSanitizer is not in the freeze page's list of known reds (only its ThreadSanitizer case is named). Another gate ran on that host at the time, and the entry passed in K485's list on the same source; it is being repeated on a quiet host before a row is opened.
The part scripts 1 to 6 now take `COMMIT HOST [--small]`; each keeps its measured host as the default. The commit is 6024ec6464.

## Host plan for the gate (Dec 24)

The servers fcstor008 to fcstor013 take no mount, not even for a moment: make test-all, the sanitizer lists, the POSIX suites
and the member cells mount. fcstor013 refuses sessions; fcstor014 and fcstor015 are down; the tracker's "free" is not a host to use.
Mount hosts only: fcstor003, fcstor004, fcstor005, fcstor006, fstor007, node9900, node9901. Servers without mounts may use fcstor007 to fcstor012
(not the m1 volumes of fcstor007 to fcstor009).

| Part | Host | Note |
|---|---|---|
| 1 `make test-all` | node9901 | the long one; first to start |
| 2 AddressSanitizer | fstor007 | ASan does not run on node9900 or node9901 |
| 3 ThreadSanitizer | fcstor003 | x86 with libtsan; may share a host with activity sanitizer |
| 4 Q3T (TCP) | fcstor004 | |
| 5 Q3R (RDMA) | node9900 | members on the same host, as in 1.0's gate; `qualify.py` cannot place them elsewhere |
| 6 member cells | fcstor005 | |
| 8 refusals | fcstor006 | |
| 7 and 9 | after the first parts are done | |

Holds on the tracker at this writing: every host above is held (fcstor003 to fcstor006 and fstor007 by other sessions; node9900 and node9901 each
for one `make -i test`). K473 has landed; K531 and K527's step 1 wait for the user and would go before this gate.

## Collecting the part results

`scripts/evidence/gate101/collect_results.py DIR [DIR ...]` reads each part's run directory (`result.txt` and `log.txt`) and prints one table:
part, commit, host, status, rc, trial, minutes, counts, "(ignored)" lines, NOTRUN reasons. A part passes only with a `passed` RESULT line and rc 0.
A missing, empty or cut-off result reads as failed. Its test is `scripts/evidence/gate101/test_collect_results.py` (run it by hand: `python3 test_collect_results.py`);
it runs on made-up files, including a cut-off one.
