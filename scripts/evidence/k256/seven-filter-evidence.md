# Seven-mount diagnostic capture

Base a4f72ff5727a0f15ff6370c3f97bdb19b75675be, Darwin arm64 Python 3.15.2.
Run `python3 scripts/evidence/k256/test_seven_filter.py` with only the test
added, then with the driver change. The test executes the driver with inert
common, clock and subprocess replacements and real temporary TSV files.

Baseline produced 15 failures and four errors (missing verdict fields).
Prefix, duplicate and PASS with child exit 1 each printed seven PASS strings
and exited 0. FAIL read followed by a tab and EIO lost the EIO detail.
The corrected three methods pass all 19 cases. Seven waits on the fake
clock take 1.75 seconds. In the mixed case m2 retains FAIL read and EIO,
m6 records exit 124 and NO-RESULT, and capture exits 1 as INCOMPLETE.

## Interpretation

- tests/posix/posix_suite.py:77 selects substrings. This one-test driver
  requires exactly the requested full name in both selection and row.
  Lines 4080–4082 keep tabs in detail. Lines 5351–5379 distinguish an
  incremental snapshot from the final one. Require the correct mount,
  suite, single selection, row, matching summary and completion marker.
- Lines 4516 and 5607 report a case timeout as FAIL with exit 1.
  A complete PASS needs exit 0. SKIP and NOTRUN cannot establish execution.
  The children array retains exit, TSV path and available detail or error.
- scripts/evidence/v1/common.py:58–87 returns 1 for empty verdicts as well
  as failures. Register a capture verdict instead of translating every 1
  to 0. seven_filter.sh:12–14 consumes the last JSON line regardless of
  status. A complete seven-case diagnostic still exits 0 even with a FAIL.
  Require verdict PASS for seven passes. Incomplete evidence exits nonzero.
- No historical reclassification of docs/status/2026-12/k256-leader-cost-20261211.md:216.
  No actual processes, placement, hang containment, cleanup or mounted
  behavior validated. Live qualification and integration remain outstanding.

## Integration check

Astra repeated the 19 controls on 5a3b053885bddddc503fbeb79f23ce5af195da91
with the proposed changes. A twentieth case removes only the final newline
from m6 after the completion marker. The initial parser still credited PASS.
With the terminator required, the same command passes all 20 cases. The cut
snapshot yields INCOMPLETE and a nonzero exit. The real producer writes that
newline in flush_tsv. This check concerns receipt completeness only.
