# 1.0.4 level 2 against the chart "How code changes are tested" (D261). Dec 30, documents only; nothing run or dropped

Chart, level 2: make test, test-long; one mounted run of each changed path; the four POSIX suites over TCP and RDMA.
Sources: release plan 1f8eae6752, by-hand list and gate101 parts on claude/104, gate103-run-20261229.md (NOTRUN table), test-plan.md on d0d503330.
BEYOND/R = not the chart's level 2, but in the test plan's alpha set: the release keeps it. BEYOND/N = in neither: drop candidate.
Minutes: M measured in 1.0.3, P/T from the plan, "-" not measured.

## Parts
| part | what | min | verdict | reason |
|---|---|---|---|---|
| p1, test + test-long lines | fstor007 | <=27 M (whole test-all) | IN | release plan lane B runs p1 again on fcstor006, because the test plan asks G once on an fcstor host. Level 2's is on fstor007. Lead's choice: cite or run |
| p1, test-slow lines (58; new since 1.0.3: k578_room, k675_fence_wake, k559_read_retry) | inside p1 | - | BEYOND/R | alpha G is test-all. The 3 new lines: IN where they are a changed path's only mounted run |
| p1b, 2 lines: k249_close_slot_put, k252_mounted | fault build | - | IN | make test lines that p1 leaves NOTRUN (1.0.3) |
| p1b, other 52 of 54 | G part 2 (fault build) | 33 T for the part | BEYOND/R | 46 of the 54 are list commands run again on a fault build, 8 are in no list. One line names a 1.0.4 row (k161_fault_hooks) |
| p1c, 12 items: declaration_gate, rdma_xprt, rdma_segmented x7, k136_removed_parent, efs_build, rdma_memcheck | | 2 M for the part | IN | list commands that p1 leaves NOTRUN (1.0.3). What p1 prints NOTRUN this time decides |
| p1c, 9 items: 8 PLAIN commands, test_qualify_rdma_live | | (in the 2) | BEYOND/N | repeat p1's passes (they were for a p1 on node9901) |
| p2 | whole ASan list | 17 P | BEYOND/R | SANA. The release plan has no lane for it (it cites level 2): if dropped here, add it there |
| p3 | whole TSan list | 33 T | BEYOND/R | SANT, same |
| POSIX suites, 4, TCP and RDMA | NOT in level 2's list | 111 s measured over RDMA + build | IN, MISSING | release parts 4 and 5 (85 M, 90 M: whole cells, 28 and 31 gates) run them on S; at the same commit run once and cite |

## By-hand rows (56 not struck: 18 IN, 1 conditional, 9 BEYOND/R, 28 BEYOND/N). Minutes not measured (60, 61 about 2 each)
| rows | what | verdict | reason |
|---|---|---|---|
| 1,3,5-12 | rename over directory: create, link, mkdir, rename, unlink; hashed, local | IN (10) | one per operation and layout (by name, cells not read) |
| 13,15,17,60 | K559, K625, K550, K684, TCP | IN (4) | the changed path's mounted run |
| 31 | K550 twice.py, RDMA | IN | only transport that shows that path. Exit 2 is NOTRUN, 2 of 5 runs; whether to try again is yours |
| 33,34,35 | K664 replaced reply, report unit, lagging member | IN (3) | three changed paths |
| 36 | K675 fence wake | conditional | IN if test-slow goes; otherwise p1 runs the same file |
| 14,16,18,61 | K559, K625, K550, K684, RDMA | BEYOND/R | alpha: fix tests on both transports where an RDMA form exists |
| 38,39,48,49,50 | halt-and-fsync variants (META, TRUNC; TCP and RDMA) | BEYOND/R | alpha K106 group holds that test; whether these variants, not read. 39 also in release 6c |
| 2,4 | the create cell, odd side | BEYOND/N | second variant of one path |
| 19-30 | test_k106_backlog_full arms (function) | BEYOND/N | level 1 tests, in no list or group |
| 32 | K550 cell, all members | BEYOND/N | second arm of row 17's path (judgement) |
| 41-43,46,47,59, 51-54,56-58 | other K106 member-fault cells | BEYOND/N | qualify no 1.0.4 row. For keeping 46/47/57/58: K550 changed node_cache.c, which they exercise |

## Duration, IN only
p1 (at most 27 min as measured with test-slow in it; less without, not measured) + p1c's items 2 min + the two fault-build lines (-)
+ POSIX about 2 min plus builds + 18 or 19 rows (not measured; if 2 min each, under 40 min on one host, less over three).
So roughly 1 hour on fstor007 alone, a guess for the rows. Today's list: 62 min fstor007, 50 min fcstor006, plus 56 rows.

Not checked: that every changed row (K589, K652, K591, K626, K653, K663 ...) has a mounted run in the lists or rows.
