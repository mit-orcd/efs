# 1.0.4 release run: every part against the test process (D261)

**Decided (D263, Mike, Dec 30): every BEYOND part below is dropped.** The release run on S is p2, p3, the old-store
cell once, and the citation of level 2 on the same commit; the Mac static lines and `make docs-check` stay as the check of
the commit. p2 and p3 are in by the same decision (address and thread checker lists, decided Dec 19), and level 2's own
cuts are in D263. What is below is the record of the sorting as sent before the answer.

Dec 30, 2026. Sorting of the [release plan](release-run-104-plan-20261230.md) as it then stood; nothing run.
**IN**: level 3 of the chart, the alpha set on the final commit S over TCP and RDMA, read as the POSIX suites and the
tests that qualify a fix of 1.0.4. **CITED**: level 2 runs it on S. **BEYOND**: the rest; Mike decides.
No release part was found to name a 1.0.4 row (the fixes' own tests are the by-hand rows and the make lists, level 2);
this was read from the parts' headers and `part7-rows.tsv` row ids, not by opening every cell.
Minutes: M measured in 1.0.3, P 1.0.1's part time, T a trial, planned = never measured (labels as in the start list).

## Level 2 as the plan lists it

| part | host | what | min | sort | reason it was there; note |
|---|---|---|---|---|---|
| POSIX four suites, TCP and RDMA | two hosts | the chart's level 2 and level 3 | 111 s M over RDMA, TCP not timed | IN | the plan's level 2 list lacks them; it had them inside p4 and p5 |
| p1 | fstor007 | `make test-all`, group G | 27 M | level 2: `test`, `test-long`. BEYOND: `test-slow` (minutes not split) | 1.0.3 ran G whole |
| p1b | fstor007 | G part 2, the fault-build gate | 33 T | BEYOND | 1.0.3 ran it; the test plan counts it in G |
| p1c | fstor007 | commands G leaves NOTRUN | 2 M | BEYOND | same |
| p2 | fcstor006 | address checker, whole list | 17 P | BEYOND | the test plan: "full sanitizer lists are at the release gate only" |
| p3 | fcstor006 | thread checker, whole list | 33 T | BEYOND | same |
| by-hand rows 1 to 36, 38, 39, 41 to 43, 46 to 54, 56 to 61 | five hosts | mounted runs of changed paths | not measured | CITED | one mounted run of each changed path. Row 35 (K664) is one of them |
| of these, row 59 | node9900 | `test_k106_inflight_live.py`, all kinds | not measured | BEYOND for `commit`, `report`, `reportrewrite` | `test-long` runs those three; the row runs them a second time |

## Release parts

| lane | part | what | min | sort | reason it was there; note |
|---|---|---|---|---|---|
| Mac | static lines, `make docs-check`, `test_cluster_stop.py`, `check_rows.py` | checks before the run | not measured | BEYOND | in every start list; `check_rows.py` is bookkeeping, not a test |
| A | p8c | 1.0.1 stores taken over | 10 T | BEYOND | 1.0.3 ran it; opens 1.0.1 stores |
| A | p6a, p6c, p6d, p6e | K22 admission, K106 with truncate, K109, K111 | 28 P | BEYOND | older rows in the test plan's alpha table. K106 runs again in p10a, K111 too |
| A | pcells k14c5 | K14 torn read, forced stop of a fenced mount | 8 M | BEYOND | older rows |
| A | p7 d | row cells of 1.0.1 | 32 T | BEYOND | older rows |
| B | p1 | G a second time, on an fcstor host | 25 P | BEYOND: twice on S | the test plan asks "once on an fcstor host" |
| B | p7 g | row cells of 1.0.2 | 90 planned | BEYOND | older rows |
| B | p10a | short groups, K403, K106, K111 | 35 T | BEYOND: K106 and K111 twice | older rows |
| B | p7k121 | K121 arms | 20 planned | BEYOND | older row |
| C | p5 | the whole qualification cell over RDMA | 90 M | IN: the four POSIX suites (111 s). BEYOND: the cell's other gates | test plan: Q3R kept whole, its other gates qualify older rows |
| C | a13 again | the expected red card line, run alone | 1 M | BEYOND: a planned repeat | 1.0.3 did it |
| C | p7 a, b, c | row cells of 1.0.1 | 27 P, 5 T, 22 T | BEYOND | older rows |
| C | old-store cell | 1.0.4 opens a 1.0.3 store | 10 M (the Dec 30 trial) | kept by Mike's word, Dec 30 | D253's sentence "1.0.4 opens the stores of 1.0.3"; once, on S, an exception to D261 for this release only (relayed by the tech lead) |
| D | p7 f | K465 pairs over RDMA | 32 T | BEYOND | older row |
| D | p7k122 | K122 one run; over 1.00 s it builds 1.0.1 and runs 50 pairs | 1 T | BEYOND | older row; the 50 pairs are a second series |
| X | p6b | K22 snapshot import | 105 P | BEYOND: long group, no 1.0.4 row | older rows |
| Y | p4 | the whole qualification cell over TCP | 85 M | IN: the four POSIX suites. BEYOND: the other gates | as p5 |
| Y | p4b | rest of one gate, only if p4 stops at K587's allowed red | 1 T | BEYOND unless p4 (kept whole) stops there | never ran to its end |
| after C | p8, p9, p8b | 1.0.1 stores and take-over | 15 T, 6 T, 2 T | BEYOND | 1.0.3 ran them; p8 and p8b open 1.0.1 stores; p9 is K475, an older row |
| last | p7 e | K508 on the VM efs4 | 4 (start list) | BEYOND | older row |

## Duration

- **IN and the old-store cell:** about 10 min, the cell's own time (10 M), if S is the commit level 2 ran on and the four
  suites ran there over both transports. Otherwise the four
  suites over TCP and over RDMA side by side, about 5 min planned (111 s measured over RDMA; build and cluster start not
  timed), beside the cell on another host, so still about 10 min. `p5.sh` takes `P5_GATES`; `p4.sh` has no such selector, so TCP runs as the `qualify.py` line of the
  [test plan](../../testing/test-plan.md) or `p4.sh` gets that one line.
- **The plan as written:** about 3 h.
- **If S is not level 2's commit:** the chart cites only the same commit (the plan said "same trees"), so what level 2 ran
  has to run again on S: the make lists and the by-hand rows, whose minutes are not measured.
- **The other reading of "alpha set"**, the test plan's alpha tables (G, both whole cells, the older rows' cells), is
  about what the plan has now. Which reading holds is Mike's.
