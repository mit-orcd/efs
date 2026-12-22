# test-long cell times and the over-budget rows (Dec 22)

**Status:** measured; no budget row changed. The proposal to move the slowest cells to a separate target (`test-slow`, still run by `make test-all` and the nightly sweep) is the user's decision.

## Measurement

- **All cells:** one `make test-long` on fstor007 at 901f874c5 plus the fdc8868e2 delta, `EFS_TEST_JOBS=8` (test-k205-k426, Dec 21-22): 513 commands, 1,163 s wall, 76 cells over 15 s totalling 4,452.6 s (66 need a mount, 4,207.8 s; 50 need the fault build, 2,653.3 s). fstor007 carried four other cluster holds during that run, so its figures are from a shared host and are not budget evidence.
- **The five failures of that run:** cells 209, 210 and 212 failed only because the cells ran one by one without the `test-fault-units` prerequisite (all pass through `make test-fault-units` on a clean 901f874c5 tree: 36 harnesses, 0 failed); k249 refused for a tree without `.git`; k211 is K388. None is a finding.
- **The eight over budget, rerun alone:** fcstor003, performance hold, 8 copies at once, 1 round, `git archive 901f874c5af7` on stdin (stream sha256 ed86d122...), `EFS_GIT_ID` set.

| Cell | Slowest of 8 (s) | Budget (s) | Reading |
|---|---:|---:|---|
| `test_k33_growth` | 64.1 | 85 | within budget |
| `test_d4_progress` | 81.3 | 115 | within budget |
| `test_e3_catchup 3` | 92.7 | 120 | within budget |
| `test_e3_catchup 4` | 110.2 | 140 | within budget |
| `test_e3_catchup 5` | 130.5 | 165 | within budget |
| `test_k38_shared_chunk_pressure` (no arguments) | 186.1 | 20 | the row was never an eight-copy figure |
| `test_w159_apply_wait` | 96.9-102.7 | 70 | depends on leader placement |
| `test_pump_logging` | 130.9 | 95 | over; one red copy read |

## The three over

- **k38, no arguments:** 186.1 s now (8 of 8 pass) and 218.0 s at aeee88448 (Dec 7, where all 8 copies failed the older test's 'no client ran under dcache pressure'); the `--clients 1 --writers 48` line is 51.4 s now and 48.5 s then. No regression: the no-argument line's 20 s row came from gate maxima (w60-65), never from eight copies at once. It needs its own row fitted from eight copies; at about 186 s it joins the proposed `test-slow` list (16 cells). Until that target exists the row stays and the gate reports it OVERBUDGET.
- **w159:** the time follows leader placement in every copy: with different leaders for the two metadata groups 60.4-61.3 s (4 copies); with one member leading both 96.9-102.7 s (4 copies). Its 70 s row holds only with split leaders. This is [K256](../k/K256.md)'s effect, not w159's.
- **pump_logging:** 8 of 8 pass on the second round (91-130 s). The earlier red copy failed `test_pump_logging.py:63` ('no role-change evidence') because n2's log had no role or term record, only prevote lines; the test reads the whole log after the run, so it did not look early. Whether n2 legitimately logged nothing or missed a record is being read from source.

## Running a paired make test-all on a gate host (Dec 22)

The K427 paired gate on fcstor006 (devel ccf934ed7 against the fix, D F F D) carried nine failing lines in every run that never tested the code. Both causes are setup, not the tree:

- **AppleDouble files:** trees packed with macOS `tar` carried 7,604 `._*` files; six tests that read `tests/*.c` (`test_apply_unsupported`, `test_cli_docs`, `test_node_left_refused`, `test_publication_writeback`, `test_rdma_trace`, `test_tmpdir_hygiene`) die with UnicodeDecodeError at byte 0xa3. Pack trees with `git archive` or `COPYFILE_DISABLE=1 tar`.
- **Fault units not built:** `test_fault_units`, `test_fault_linked` and a gcc -O3 compile line fail when `K416_CC` and `K416_CPPFLAGS` are unset; `scripts/make_test_summary.sh` does not export them. After `make test-bins`, export them from the Makefile (`K416_CC` = `CC`, `K416_CPPFLAGS`) and build `$(FAULT_UNITS_DIR)/test_raft` and `libefs.a`, as the K433 gate script did.

With both, all nine are green on devel and on the fix (four alternated runs). The 37 to 41 OVERBUDGET lines in those runs come from the shared pool at 8 jobs.
