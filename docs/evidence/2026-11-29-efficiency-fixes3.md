# Third efficiency fixes — integration qualification

Purpose: qualify E5, E6 and D4 from the
[third efficiency review](2026-11-29-efficiency-review3.md).
Current verdict: local focused tests and cross-review **PASS**;
combined Linux native and sanitizer qualification **PENDING**.
No live latency, throughput, hardware-RDMA or broader Stage 3 acceptance is claimed.

Three Sol light agents worked in isolated branches from
`5ec3693989295a24b49e492b0bf647ba2171d67d`. Parent source review and independent
cross-review found no blockers. Reviewed handbacks:

| Item | Handback | Change and focused evidence |
| --- | --- | --- |
| E5 | `22648521bd09a7dfe800c59e0f18cf9b36002731` | Ordered captured-slot cursor preserves exact frame checks and one compaction; [ReadIndex evidence](2026-11-29-efficiency-e5.md) |
| E6 | `1dcfeba9cd260c8e446c7677e97fa9f3fdd01860` | Build the path backwards within caller storage and move once, including partial error strings; [path evidence](2026-11-29-efficiency-e6.md) |
| D4 | `83e1822d0203a75b249c213334d23230380c7666` | Replace 77 simulator codec calls with established shared BE64 helpers; [codec evidence](2026-11-29-efficiency-d4.md) |

E5 extends its existing registered regression. The parent adds E6 and D4
regressions to `make test`, each with a new 10-second budget row. Existing
timeouts, budgets, attempt counts, bounds and sanitizer selectors are unchanged.
The parent also updates the source-extracted review diagnostic for the fixed
algorithms and actual simulator call sites.

Combined local checks pass: all three focused regressions, the diagnostic,
recipe validation, all 13 graph tests, four community-label tests and the
complete documentation gate. The rebuilt graph has 27,383 nodes and 112,512
edges; all 2,529 input hashes match. Existing parser/unresolved-call gaps are
retained in its report. Counts are 256 ReadIndex candidate checks at full occupancy;
4,096 moved plus 2,048 copied bytes for a 4,096-byte path; and 40 unaligned
value/offset codec cases plus simulator command/envelope checks. E5/E6 baseline
operation bounds fail as expected. D4 baseline byte behavior passes, while the
structural duplicate-elimination requirement distinguishes the refactor.
Guard, separator, endian, width and call-offset mutants are killed. These are
synthetic/source-extracted checks, not measured production speedups.

Original local failures remain in the individual reports: E5's Apple clang
unused-inline refusal, D4's unsupported macOS `fopencookie` build, and corrected
fixture-development assertions. None is classified as a passing Linux gate.

Reproduce the focused checks from the repository root with Python 3 and a C
compiler; temporary C build directories are automatically removed:

```sh
python3 tests/test_raft_pending_reads.py
python3 tests/test_query_path_linear.py
python3 tests/test_sim_be64.py
python3 scripts/evidence/efficiency/review3_cost_probe.py --output /tmp/efs-efficiency3-new-output
```

The diagnostic requires a fresh output path. Raw evidence and exact source,
environment, commands, compiler/binary identities and qualification receipts
are retained outside Git under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes3-20261129/`.
The final native/sanitizer source pins, results and cleanup disposition will be
recorded here after the combined gates finish.
