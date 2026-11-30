# W173 / E7 — isolate existing query negative controls

Verdict: local Python 3.9 grammar and isolated C fixture syntax **PASS**.
Linux negative-control execution and unchanged-budget qualification **NOTRUN
here**, owed by the parent. This is a test-only correction, not a product fix.

Baseline source `d7529ac5aac908da18fec46b11508f4c4463978d`; original Linux
candidate `fa8f5b7a277079f35f7ba52d19ca792c2c6a40a6`. This correction is based
on D5 branch `bd9025938a57c7e14422011cfa2918ac227ac505`; the parent applies it
with the separately owned E7 real-fixture selection correction. No budget,
timeout, warning flag, mutant or failure assertion changes.

On fstor007 the original candidate completed all 943 native commands but
recorded these three overbudgets (all returned zero): subtree negative index
917, 10.1 s against 5 s; sort-peak negative 918, 10.5/5 s; query IO 933,
6.4/5 s. Earlier same-host batch-three original and independent a3 runs
recorded about 2.5 s, 2.6 s and 1.1–1.2 s respectively. Those are adjacent
source `0ed0690fd80f`, not an exact timed `d7529ac5a` control. Original failed
qualification remains failed; no later observation waives it.

The new E7 dirty-directory fixture originally added three 1,100-directory
star cases and an 80-directory chain, corresponding files, four sentinels
and twelve real snapshot builds. Both existing negative harnesses copied the
entire IO test main and repeated all that work although their mutations target
other behavior. This is strong source evidence for added test cost, not a
controlled Linux attribution of every timing increase. Sampled queued-controller
observations, other users and scheduling cannot establish an exclusive host.

[Subtree negative](../../tests/test_query_subtree_negative.py) now replaces
only the copied main with `subtree_page_test()` and failure-count return.
[Sort-peak negative](../../tests/test_query_sort_peak_negative.py) selects
`sort_budget_test()`, which owns the existing `peak_disk` byte-charge oracle.
All helper/fixture definitions remain available. Production-source mutant
edits, compile/link command, temporary path confinement and specific expected
rejection markers remain unchanged. Positive coverage stays in the ordinary
IO suite. Failure accumulation still produces a nonzero exit; an unrelated
error alone cannot satisfy each script's specific marker assertion.

Reproduce on an ordinary Linux build host with `libefs.a`, libibverbs and the
existing test dependencies available:

```sh
python3 tests/test_query_subtree_negative.py
python3 tests/test_query_sort_peak_negative.py
./tests/test_query_disk_io
```

Run through the ordinary recipe to measure the unchanged five-second budgets;
standalone success alone is not budget qualification. The parent owns the
positive E7 fixture selection and full Linux/sanitizer gates. No test-host
runtime or process was changed by this local correction.

Local environment: macOS 27.2.1 arm64, Apple clang 21.0.0, Python 3.15.2.
Both Python files pass `ast.parse(..., feature_version=(3,9))`. Temporary C
copies with the selected main pass `cc -fsyntax-only -std=gnu11 -D_GNU_SOURCE`
with repository include, meta/common, blake3 and test directories. No linked
product binary, cluster, transport, quota or direct/buffered I/O workload ran.
A single isolated `-O1 -g -c` comparison of baseline and original candidate
IO test/source/header on this Mac took 0.899/0.906 s; that supplies no Linux
GCC timing claim. Temporary compile files are removed automatically.

Raw records outside Git:
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/overbudget-review/`
(`review.json`, `mac-compile-comparison.json`, `isolated-negative-syntax.json`).
The original native logs, timings, failures and monitor flags remain sealed
under sibling `linux/efficiency4-20261129-fa8f5b7a2770-fstor007-a1/`.
