# Four efficiency and duplication findings

The four fixes and local tests were integrated at
`e877ebf5cbc9aa175b4d29d80f6cd977bb36c08b`, from devel wave 155
`199f48cd0b28ff02355fcb9e4519aca3c6ee5676`. The combined Linux candidate is
`f01db61654a60542b88ac21a830b2907fb656647` (tree
`2639f303df85658b38ae37244b94298eeb845747`), which also includes the incoming
wave-156 runtime at `897ee745a16bd6c67fd66b7ca12c49d3f7968c25`.
Graph follow-up `d6e8e303db73473c2568fda6da149f9174c8726c` changes only four
`graphify-out/` files; it does not change the tested runtime or tests.
Local focused checks PASS; combined Linux and full sanitizer gates are pending.
This candidate must be reconciled with accepted devel before merging.
No live throughput improvement or broader Stage 3 acceptance is claimed.

- E1: REPORT written ends are aggregated once per claim, rebuilding on retry.
  2,048 files and 4,096 interleaved records require 4,096 record inspections
  instead of 8,388,608, including a second claim with changed ends. This is an
  extracted-code operation count, not a measured cluster speedup. The index
  preserves caps, owed epochs, zero/duplicate keys and held-file removal.
  Allocation failure retains the prior allocation-free scan.
- E2: [locked no-unit fast path](../../results/e2-report-units-fast-20261128.md)
  eliminates four allocations, one sort and two explicit copies for reports
  without applicable units. The decision and gate release share the unit mutex;
  applicable spans retain the existing full path.
- D1: [ACK refresh](../../results/efficiency/d1-ack-refresh-20261128.md) shares
  implementation while preserving normal and WAIT sequence spaces.
- D2: [store directory creation](2026-11-28-d2-store-mkdir.md) shares a bounded
  helper, retaining caller scratch limits, mode and error behavior.

Reproduce the local checks with Python 3, a C compiler and Git. The repository
must contain base object `199f48cd0b28ff02355fcb9e4519aca3c6ee5676`: the
E2 negative-control script extracts the baseline with `git show`. D1's linked
baseline comparison also requires that object.

```sh
python3 tests/test_k188_written_end.py
python3 tests/test_report_units_fast.py
python3 scripts/evidence/e2/report_units_mutants.py
python3 tests/test_opid_refresh_ack.py --mutants
python3 tests/test_store_mkdir.py
python3 tests/test_pub_units.py
python3 tests/test_k171_unit_gate.py
python3 tests/test_report_retry_eof.py
python3 tests/test_k122_report_loop.py
python3 tests/test_w155_report_resolve.py
python3 tests/test_client_memory.py
python3 tests/test_make_test_recipe.py
make docs-check
```

The [E2 negative controls](../../scripts/evidence/e2/report_units_mutants.py)
require the specific runtime assertion, not merely a failing process. The
baseline rejects the allocation count; a read-before-lock mutant misses a
writer registered by another thread immediately before the lock. D1 and D2
mutants also require their semantic assertions. No sleeps or production fault
switches were added.

Local environment: macOS arm64, Python 3.15, Apple clang. Tests compile
production source into temporary harnesses, use in-memory stand-ins and small
temporary filesystem fixtures, and remove them on exit. No cluster, transport,
quota, direct I/O or sustained workload is involved. Existing budgets remain
unchanged. Source ownership, timing and allocation assertions are scoped to
these tests. Raw parent results are under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-local-tests/`.

The first combined documentation check rejected the E2 reproducer as an orphan
script; this page records its method and link. The original failure remains a
documentation failure, not a product-test failure. Full Linux and sanitizer
qualification will be recorded separately before merge.

Historical sanitizer qualification on the earlier candidate
`c59ec0be77ed80de8d3bd504f16f648b6cf83e6d` passed 83/83 default TSan and
96/96 default ASan/UBSan selectors, plus each of the four focused harnesses
under both modes. The parent independently verified all 227 sealed files,
exact selector lists, command return codes and process-monitor coverage.
This is evidence for that earlier runtime; it does not qualify the later
wave-156 combination. Its local evidence directory is
`/Users/mike/efs-artifacts/efficiency-20261128/efficiency-20261128-c59ec0be77ed-fcstor003-attempt1`,
with `SHA256SUMS` SHA-256
`08678314b7310c39da381e5dd591a3925b0e3d3318ac4a0d0435d38d56a853d5`.

The first fstor007 attempt on `f01db616` built successfully, then its wrapper
rejected 33 expected untracked generated test executables. The full suite was
NOTRUN in that attempt. This was a source-cleanliness wrapper failure, not a
failed product test. The original attempt is retained separately at
`/Users/mike/efs-artifacts/efficiency-20261128/efficiency-20261128-f01db61654a6-fstor007-attempt1`,
with `SHA256SUMS` SHA-256
`403dd7d6279cb047b3667f33de3104adadb061c9ca48d716a859a76bd7029307`.
