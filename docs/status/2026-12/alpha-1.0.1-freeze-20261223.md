# Alpha 1.0.1: what is in it, the landing order and the gate (Dec 23)

Scope frozen by the user on Dec 23 ([D198](../decisions.md)). Local devel 541a431b1. Nothing new enters. A new finding gets a row and
a later release, or a line in the notes; a finding that loses data goes to the user as a question.

## On devel already

[K474](../k/K474.md), [K475](../k/K475.md), [K488](../k/K488.md), [K494](../k/K494.md), [K498](../k/K498.md), [K500](../k/K500.md) with
[K514](../k/K514.md), [K503](../k/K503.md), [K399](../k/K399.md)'s step-down, [K508](../k/K508.md). Since wave 1901 (devel b7029ebb11):
[K491](../k/K491.md), [K398](../k/K398.md), [K497](../k/K497.md), [K465](../k/K465.md) with [K518](../k/K518.md) and [K470](../k/K470.md),
[K387](../k/K387.md) with [K484](../k/K484.md) and the first half of [K502](../k/K502.md); the scripts of the gate. Since wave 1902: [K501](../k/K501.md); since wave 1905: [K485](../k/K485.md) with [K482](../k/K482.md) and [K511](../k/K511.md).

## Still to land, in this order (evening of Dec 23)

| # | Rows | Branch and commit | Owed before it lands |
|---|---|---|---|
| 3 | [K473](../k/K473.md) | `claude/k473-on-join` | shown: 35 of 40 reads EIO on the base, 0 of 84,218 with it; units, lists, member cells |
| 4 | [K531](../k/K531.md) (D201) | `claude/k531-bounded` 0161371fef | its conditions, on the head of 2; else a line in the notes |
| beside, if small (D199) | [K520](../k/K520.md) | `claude/fix-k520` c2ff3dce7a | fable's go; the merge onto devel |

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
| 2 | AddressSanitizer list, 178 entries (count grows with the fixes) | fcstor or fstor007 | 10 |
| 3 | ThreadSanitizer list, 171 entries | x86 ORCD host | 15 |
| 4 | POSIX suites, three members, TCP (Q3T) | one | 79 |
| 5 | POSIX suites over RDMA (Q3R), once (fable, Dec 23), because 1.0.1 changes the client's waits | hardware RDMA | 78 |
| 6 | Member cells: frozen (also with truncate()), stalled, one killed; K22, K108, K109, K111, K113 (SIT) | one | 189, the longest |
| 7 | One cell for each row of the list above, on plain builds; for K508, K501 and K465 with K518 the mounted cell that was red before the fix, with the number of tries | two | about 60 |
| 8 | 1.0 and 1.0.1 refuse each other in every pairing, nothing written; a 1.0 cluster opens under 1.0.1 (rehearsal running now) | one | 30 |
| 9 | [K475](../k/K475.md)'s take-over on distinct hosts with hardware RDMA; on one of the standing medium clusters; the user, Dec 23: "yes, run part 9 over RDMA" | four | 30 |

- Side by side on seven hosts the wall time is that of part 6, a bit over three hours. The parts do not depend on each other.
- A red is compared with the same test on 1.0 or on the head before the fix, and named. Every NOTRUN has its reason; known now:
  `tsan_tsd_destructor` (the toolchain cannot show its case), `test_cluster_stop.py` (no cluster scripts), `test_rdma_memcheck.py` (no valgrind header),
  `k249` and `k252` of `test-long` on a plain build (they need the fault build).
- Known reds that are named, not cleared: `test_k211_turn_content.py` ([K388](../k/K388.md), wrong bytes when one mount appends beside another's write(); a limit of 1.0 too),
  and `k106_accept_starved` under ThreadSanitizer until K387 is in; then it must be green ten times of ten.
- `k171_progress` under AddressSanitizer was the test's fault (it needed two writers to meet by chance); repaired on devel since wave 1877.
- A red of `tests/test_put_retry_budget.py` without an assert line and with a run time near 5 s is its harness's limit (a whole run takes about 4 s on the Mac): run it alone again. The limit is not raised; a shorter sweep is 1.2.
- `tests/test_posix_phase_trace.py` failed once in a parallel run on the Mac and the failing line was not kept; it then passed 27 of 27 there and 3 of 3 on fcstor006. If it shows again, keep the line and open a row.
- With `GATE_RELEASE` set, no part starts while a row of `scripts/evidence/gate101/part7-rows.tsv` names a commit that is not in the release head.
- Then the notes, the tag and the push, each on the user's word.

## Host plan for the gate (tracker facts, Dec 24 evening)

Holds on the tracker at that time: fcstor012 and fstor007 (E0), fcstor003, fcstor006 and fcstor007 (D10), fcstor003 (w159), fcstor005 (K408).
Free on ORCD: fcstor004, fcstor008, fcstor009, fcstor010, fcstor011, fcstor013, fcstor014, fcstor015, node9900, node9901.
The user's rule (Dec 21): ORCD hosts only until Jan 10, 2027, and the Mac VMs when started. The tracker decides; check again before each checkout.

Seven parts run at once, one host each:

| Part | Host (free today) | Why |
|---|---|---|
| 1 `make test-all` | fcstor013 | one build and unit host |
| 2 ASan list | fcstor010 | sanitizer build, x86 |
| 3 TSan list | fcstor011 | x86 ORCD host with libtsan |
| 4 Q3T (TCP) | fcstor008 | three members on one host |
| 5 Q3R (RDMA) | node9900 | hardware RDMA (mlx5_2) |
| 6 member cells | fcstor009 | three members on one host, slots 02 to 13 |
| 8 refusals | fcstor014 | one cluster per pairing |

Part 7 (two hosts) and part 9 (four hosts, RDMA) start when the first hosts finish, on fcstor004, fcstor015 and node9901. K508's cell runs again on the release head, on the VM efs4, once it is up.

Not done in this section: the scripts of parts 1 to 6 are not yet parameterized for commit, host and TMPDIR (their current forms take the host from the file), and no trial run of the short parts has happened on this head. Each part's script is still to be run once before the real gate.

## Trials on devel 355ecfd277 (Dec 24, evening)

| Part | Host | Form | Result | Wall time |
|---|---|---|---|---|
| 2 | fcstor004 | ASan, three entries (k171_progress, k106_accept_starved, k383_recovery_forward) | RESULT failed (rc 1): PASS k383, PASS k171, FAIL k106_accept_starved (write()/fsync() EIO, errno 5, at 5.1 s and 9.1 s, 30 s each); VERDICT FAIL, 3 run, 1 failed | about 4 min (141 s build, 85 s the run) |
| 1 | node9901 | full | not started: held alone by another session | not measured |
| 3 | node9900 | TSan, three entries | not started: held alone by another session | not measured |
| 4 | fcstor003 | Q3T, one cell | not started: no allowed host free | not measured |
| 5 | fstor007 | Q3R, one cell | not started: no allowed host free | not measured |
| 6 | fcstor005 and fcstor003 | one SIT row and one K106 run | not started: no allowed host free | not measured |

The k106_accept_starved failure under AddressSanitizer is not in the freeze page's list of known reds (only its ThreadSanitizer case is named). It is a finding to open a row for, not a script error.
The part scripts 1 to 6 now take `COMMIT HOST [--small]`; each keeps its measured host as the default. The commit is 6024ec6464.

## Corrected host plan (Dec 24, lead's rule and proposal)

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
| 5 Q3R (RDMA) | node9900 as client | members on a server-only host over RDMA; `qualify.py` has no option for members on another host yet, so this layout is not runnable |
| 6 member cells | fcstor005 | |
| 8 refusals | fcstor006 | |
| 7 and 9 | after the first parts are done | |

Holds on the tracker at this writing: every host above is held (fcstor003 to fcstor006 and fstor007 by other sessions; node9900 and node9901 each
for one `make -i test`). K473, K531 and K527's step 1 go before this gate.

## Collecting the part results

`scripts/evidence/gate101/collect_results.py DIR [DIR ...]` reads each part's run directory (`result.txt` and `log.txt`) and prints one table:
part, commit, host, status, rc, trial, minutes, counts, "(ignored)" lines, NOTRUN reasons. A part passes only with a `passed` RESULT line and rc 0.
A missing, empty or cut-off result reads as failed. Its test is `scripts/evidence/gate101/test_collect_results.py` (run it by hand: `python3 test_collect_results.py`);
it runs on made-up files, including a cut-off one.
