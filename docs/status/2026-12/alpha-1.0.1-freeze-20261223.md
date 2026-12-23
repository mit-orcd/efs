# Alpha 1.0.1: what is in it, the landing order and the gate (Dec 23)

Scope frozen by the user on Dec 23 ([D198](../decisions.md)). Local devel 541a431b1. Nothing new enters. A new finding gets a row and
a later release, or a line in the notes; a finding that loses data goes to the user as a question.

## On devel already

[K474](../k/K474.md), [K475](../k/K475.md), [K488](../k/K488.md), [K494](../k/K494.md) and [K498](../k/K498.md),
[K500](../k/K500.md) and [K514](../k/K514.md), [K503](../k/K503.md), [K399](../k/K399.md)'s step-down.

## Still to land, in this order

| # | Rows | Branch and commit | Owed before it lands |
|---|---|---|---|
| 1 | [K508](../k/K508.md) | `claude/k508-landing` 725779400 | on devel since wave 1892. Its cut line lands apart (`claude/k508-cut-line`) |
| 1b | [K491](../k/K491.md) | `claude/k491-landing` ed8887ca82 | next; a row in tests/budgets.tsv, make -i test again with the list of failing lines; fable's go on the new head |
| 2 | [K501](../k/K501.md) | `claude/k501-landing`, being made | piece 2 only (wave 1890); the deciding unit, then the user's word on the scope; the cell on two mounts; lists |
| 3 | [K465](../k/K465.md) with [K518](../k/K518.md) | `claude/pair-k465-k518` | the load pairs over RDMA; one slower kill to explain; lists are clean |
| 4 | [K485](../k/K485.md) step 1, with [K482](../k/K482.md) and [K511](../k/K511.md) | `claude/k485-step1-landing` ac2fd847f | its gate (running) |
| 5 | [K497](../k/K497.md) | `claude/k497-landing` 090d3684f | fable's go is given; one test's red explained; may land first |
| 6 | [K470](../k/K470.md) | `claude/k465-k470` 2af15e9cf | two points; lists on 3 |
| 7 | [K387](../k/K387.md) with [K484](../k/K484.md) and the first half of [K502](../k/K502.md) | `claude/trial-k387-k484-k500` 434bd8121 | lists and member cells (running); 12 mounts at one connection; the restart measure |
| 8 | [K485](../k/K485.md) step 2 | `claude/k485-step2` 8f5c70c64 | the floor raised only when a row left; the run with counters; lists |
| 9 | [K473](../k/K473.md) | `claude/k473-on-step2` 8be68b9da | on hold: the mounted run hung, cause not known |
| 10 | [K489](../k/K489.md) | `claude/k489-queue-expiry` 6f759d554 | the rebase on 5; lists; in only if green when 9 lands, at any place after 5, never after 9; else 1.2 |
| beside | [K398](../k/K398.md) (server) | `claude/k398-landing` 4b5722542 | lists and cells beside devel (running); it lands when they are clean |
| beside, if small (D199) | [K520](../k/K520.md), an unlock is never refused | `claude/fix-k520` | one condition, it fits; the cell with several unlocks; make -i test; fable's go |
| beside, if shown | [K516](../k/K516.md), no second send | `claude/k516-no-resend` 3eefad6e9 | decided Dec 23: not taken, the limit is still reached; only a line in the notes |

The long way is 4, 8, 9: step 2 and K473 have code since Dec 23, not tested on Linux. The others can land while they are built.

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
| 2 | AddressSanitizer list, 159 entries (count grows with the fixes) | fcstor or fstor007 | 10 |
| 3 | ThreadSanitizer list, 151 entries | x86 ORCD host | 15 |
| 4 | POSIX suites, three members, TCP (Q3T) | one | 79 |
| 5 | POSIX suites over RDMA (Q3R), once (fable, Dec 23), because 1.0.1 changes the client's waits | hardware RDMA | 78 |
| 6 | Member cells: frozen (also with truncate()), stalled, one killed; K22, K108, K109, K111, K113 (SIT) | one | 189, the longest |
| 7 | One cell for each row of the list above, on plain builds; for K508, K501 and K465 with K518 the mounted cell that was red before the fix, with the number of tries | two | about 60 |
| 8 | 1.0 and 1.0.1 refuse each other in every pairing, nothing written; a 1.0 cluster opens under 1.0.1 (rehearsal running now) | one | 30 |
| 9 | [K475](../k/K475.md)'s take-over on distinct hosts with hardware RDMA; needs one of the standing medium clusters, so the user's word | four | 30 |

- Side by side on seven hosts the wall time is that of part 6, a bit over three hours. The parts do not depend on each other.
- A red is compared with the same test on 1.0 or on the head before the fix, and named. Every NOTRUN has its reason; known now:
  `tsan_tsd_destructor` (the toolchain cannot show its case), `test_cluster_stop.py` (no cluster scripts), `test_rdma_memcheck.py` (no valgrind header),
  `k249` and `k252` of `test-long` on a plain build (they need the fault build).
- Known reds that are named, not cleared: `test_k211_turn_content.py` ([K388](../k/K388.md), wrong bytes when one mount appends beside another's write(); a limit of 1.0 too),
  and `k106_accept_starved` under ThreadSanitizer until K387 is in; then it must be green ten times of ten.
- `k171_progress` under AddressSanitizer was the test's fault (it needed two writers to meet by chance); repaired on devel since wave 1877.
- The placeholder groups `K387C` and `K398C` in `scripts/candidate_groups.tsv` get their real commands when the fixes land.
- Then the notes, the tag and the push, each on the user's word.
