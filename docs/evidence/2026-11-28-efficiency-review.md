# Four efficiency and duplication findings

Integrated runtime and tests at `e877ebf5cbc9aa175b4d29d80f6cd977bb36c08b`,
from devel wave 155 `199f48cd0b28ff02355fcb9e4519aca3c6ee5676`.
Local focused checks PASS; combined Linux and full sanitizer gates are pending.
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

Reproduce the local checks with Python 3 and a C compiler:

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
