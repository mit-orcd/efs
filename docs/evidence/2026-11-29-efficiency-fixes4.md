# W173 / W171 — fourth efficiency fixes and qualification

Purpose: implement E7, D5 and N1 from the
[fourth review](2026-11-29-efficiency-review4.md), based on devel
`d7529ac5aac908da18fec46b11508f4c4463978d`.
Current verdict: **implementation and local review complete; Linux qualification
IN PROGRESS, merge NOTRUN**. This page is the current qualification home;
the individual reports retain their source-specific attempts and limitations.
No live performance, broader Stage 3 or alpha acceptance is claimed.

| Finding | Reviewed handback | Change and local result |
| --- | --- | --- |
| E7 | `07fe285a7b8f3d133b14f91e61634c40d1b6cc6e` | Append-only entries, bounded AVL lookup, ancestor cursor, allocation-free final heapsort; [evidence](2026-11-29-efficiency-e7.md) |
| D5 | `fcceee539c880d6dfd6253fa9df797e258e2d709` | Seven local BE64 helpers replaced by existing shared helpers; [evidence](2026-11-29-efficiency-d5.md) |
| N1 | `366e560aea1ee841b1f4007d2c925d1553f2fc02` | 58-line status index, ten Current efforts, reversible preservation of the 243-line checkpoint and 154 links; [evidence](2026-11-29-efficiency-n1.md) |

Three Sol light agents implemented the changes in separate clones. Parent and
independent cross-reviews found two test gaps and corrected them: E7's real
fixture now proves incremental execution with a refolded-count assertion and
a forced-FULL negative control; N1's bound guard recognizes table structure,
so renaming its first column cannot bypass the ten-effort limit. Reviewed
source has no remaining identified blocker; actual Linux execution remains
necessary to qualify the new incremental fixtures.

E7's dirty entries grow from 328 to 344 bytes. Inline entry storage increases
by 16,384 bytes, and the unchanged 16 MiB heap limit still admits at most
32,768 entries with the existing doubling policy. Caller-budget boundaries
and simultaneous old/new heap charging are preserved and tested; the extra
metadata can cause earlier fallback at a tight caller cap. Synthetic 4,096-entry
ancestor closure now visits 4,096 entries, against 8,394,752 done-bit checks
in the original probe. AVL height and membership controls cover ordered,
permuted and duplicate insertion plus deep closure. These are bounded helper
work measurements, not live latency/throughput results.

D5 operation-byte tests include independent oracles, unaligned offsets,
canaries and five killed mutants; actual simulator integration remains part of
the Linux gate. N1 keeps K174 **VERIFY / blocks alpha: yes / candidate run owed**
and preserves the original unmerged R3 checkpoint as history. Other retained
failures and open gates are not closed by documentation cleanup.

The parent registers D5, E7's negative control and N1's parser controls in the
ordinary recipe, and N1 controls also run in `make docs-check`. New budget rows
are 10, 10 and 5 seconds respectively; existing budgets, selector lists,
timeouts, attempt counts and gate bounds are unchanged.

The original Linux candidate `fa8f5b7a2770` exposed a strict GCC array-parameter
mismatch in the new D5 fixture; matching its declaration to the public header
corrected it without changing warnings, assertions or product source. Both
original default sanitizer suites passed (84 TSan / 96 ASan), while the separate
D5 checks failed compilation. The first native fstor007 run retained K190's
zero-read failure and three overbudget query checks. These are original failures,
not passing gates. Its external observations were a waiting wave 160 controller;
raw monitor flags remain unchanged. AMD's original run also reported a K171
stepped-harness timeout. Full attempt identities and final counts will be sealed
in this qualification record.

The next candidate also includes devel wave 159 `3244243f0`. D5's correction
passed native, TSan and ASan focused checks on `ba019afff`; the latter's native
run was subsequently disturbed by another session's K201 workload. The new E7
fixtures had increased the ordinary IO test's cost from the earlier same-host
1.1–1.2 seconds to 6.4 seconds, and both negative controls repeated that work.
[Focused isolation](2026-11-29-query-negative-test-cost.md) retains each original
1,100/1,100/1,100/80-directory fixture as a separate five-second command and
runs only the relevant fixture in each negative control. Four explicit dirty
cases are added to both default sanitizer lists (89 TSan / 100 ASan selections).
No existing budget, deadline or assertion is relaxed. Fresh focused cost checks
and full qualification of this corrected source remain owed before merge.

Original local failures are retained: E7's macOS build lacks the existing
Linux `fopencookie` API; the first combined diagnostic had a C-string escaping
compile error, corrected without changing product source; the first recipe
check rejected the unregistered N1 parser test, then passed after registration.
N1's first documentation check found stale generated architecture mirrors;
regeneration corrected them. None of these failures is called a passing Linux run.

Reproduce focused portable checks with Python 3 and a C compiler:

```sh
python3 tests/test_sim_be64_d5.py
python3 tests/test_status_index_bounds.py
python3 scripts/evidence/efficiency/status_index_preservation.py
python3 scripts/evidence/efficiency/review4_cost_probe.py --output /tmp/efs-efficiency4-new-output
python3 tests/test_make_test_recipe.py
make docs-check
```

The review diagnostic delegates collection/admission checks to
[`e7_dirty_probe.py`](../../scripts/evidence/efficiency/e7_dirty_probe.py)
and codec checks to extracted actual D5 operation paths. It records source
hashes and compiler commands; use a fresh output directory. Temporary C
binaries are removed automatically. Native Linux checks must also execute
`./tests/test_query_disk_io`, `./tests/test_sim`,
`python3 tests/test_query_dirty_fallback_negative.py`, the existing query
negative controls, the full unchanged recipe through
`bash scripts/make_test_summary.sh`, and default
`bash tests/sanitizer_check.sh tsan` / `asan` selections. A helper diagnostic
does not replace these gates.

Raw original and corrected attempts, independent review records, source
identities and exact orchestration inputs are retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/`.
Local diagnostics ran on macOS 27.2.1 arm64, Python 3.15.2, Apple clang 21.0.0;
no mount, daemon, cluster or transport was involved. Exact Linux source,
environment, binaries, results, merge and cleanup receipts will be recorded
below when completed. Original K190 failure/attribution and broader release
gates remain open independently of this batch.
