# 1.0.4: the mounted run of each of the 33 rows (Dec 30, documents only, at claude/104 6cdfec2d37; no run)

"Row n" = by-hand list row in your run list. "p1" = a line of make test-all. MISSING = a mount can show the path and no run of the list does.
Looked at: the tests each row's commits changed and the tests that carry its number. A cell under another name could be missed.

Rule used: MISSING = a mount can show the path and today's tools can force it; unit only = nothing to see on a mount, or no hook forces the order.

## MISSING, a cell exists but no list holds it (7)
| row | cell | build, notes |
|---|---|---|
| K522 | tests/test_k522_rewind_mounted.py | plain; kept out, by hand |
| K589 | scripts/evidence/k589/stop_fsync_cell.py, stop_ns_cell.py mkdir and rename, stop_cut_cell.py | p1 holds only unit slices |
| K590 | scripts/evidence/k589/resend_unhosted_cell.py | fault build; p1 holds a slice |
| K614 | tests/test_k614_second_signal.py TERM, HUP | plain; needs gdb (77 without); kept out |
| K626 | scripts/evidence/k626/open_unlink.py | build A (tests/faults/symlink-replay-client, efsd) |
| K583 | scripts/evidence/k583/hop_cell.py | NOT on claude/104: on claude/102-k583-only and two others (40cad617bf). Page: "forced on a mount", its part 2 NOTRUN |
| K585 | tests/test_c3_both_holders.py part B, C3_FOUR=1 C3_SIZE=65536 C3_BASE=1 | NOT on claude/104: on claude/k585-cell (bfd5b16a0c) |

## MISSING, no cell (1)
| K652 | unlink/link/rename sent again after another process removed the parent | page: "Reproducer: none yet". Forcing it needs a stopped forwarder, as K589's cells do, plus a remove from a second mount |

## No commit names it (1)
K593 (parts c1, c5, D243): I find no commit on any ref that names it for code, and no test. store.c moved with D253, so ask its owner before calling it absent.

## Named line or row (11), and two that every mounted run passes through (K567, K579)
| row | mounted run | note |
|---|---|---|
| K461 | p1 test_k548_mounted.py (test-slow: catch-up by image) | the busy-store branch itself is unit only (test_snap_cut_unsynced, test_wal_failed_three) |
| K535 | p1 test_k432_k425_mounted.py race 20 | p1_judge.py still accepts this line red: it counts only if green |
| K550 | rows 17, 31, 46, 47, 57, 58 | |
| K559 | rows 13, 14 | |
| K567 | any mounted metadata write (apply loop); POSIX suites | the power-loss effect is unit only |
| K579 | any mounted run starts servers | the race itself has no mounted symptom |
| K587 | p1 test_p4_attach_after_recall.py | |
| K625 | rows 15, 16 | PROVISIONAL: read without its branch. It also adds scripts/evidence/k625/stopped_close.py, lane_close.py, close_open_time.py (on no list) and test_k625_older_mark.py; re-read at its final head |
| K664 | rows 33, 34, 35 | row 35 text: python3 scripts/evidence/k664/dirty_group_cell.py, build A, TCP, exit 0 with four PASS lines; the list page says "to come". rounds_cell.py (on no list) measures cost, not a changed path |
| K675 | p1 test_k675_fence_wake.py (test-slow) | p1 builds its client: tests/faults/flock-client and efsd are in TEST_SPECIAL_BINS |
| K681, K682 | rows 1, 3, 5-12 | |
| K684 | rows 60, 61 | |

## Unit only, no mounted path (11)
| row | reason |
|---|---|
| K577 | the test runner, no product code |
| K578 | efs-bench talks to the servers, not through a mount; p1 test_k578_room.py starts three daemons |
| K588 | a lost wakeup race in the RDMA ring, cannot be forced on a mount (the RDMA POSIX suites use the ring) |
| K591 | a recovery pass racing a PREPARE commit |
| K601 | needs a log cut and then a power cut of two members |
| K629 | a management command (raft-mkfs). ITS UNIT RUNS NOWHERE: test_k629_mkfs_formed.py is still kept out as "red until fixed", the fix d5366c2255 is in, and it PASSES on the Mac today |
| K630 | server.sh under a terminal; p1 test_server_processes.py runs server.sh |
| K653 | one log line |
| K679 | what changed is that nothing is proposed from an unread row (a log entry); a caller sees ENOENT either way |
| K662 | compaction when an allocation fails |
| K663 | a failed fstat()/read of raft.log at open |

Outside the 33 rows, source also changed (D253 pieces; commits naming K580, K576, K541, K631): whether they need a mounted run is yours.
