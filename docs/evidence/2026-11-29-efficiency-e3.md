# E3: sort packer references once

Purpose: resolve [E3](2026-11-29-efficiency-followup.md#e3--packer-selection-repeatedly-sorts-and-copies-large-rows)
without changing [K151's attempted cursor prefix](../status/2026-11/k151-packer-lag-20261122.md).
Focused verdict: PASS. Linux integration/full-suite gates remain NOTRUN here.

Tested product source: `ff05462f60c50503eb99653b5eea8c5d2b4d8f14`, based on
`08e7fd97ef0e098b537223c1547d1f96cd27dc26`. `src/server/packer.c` SHA-256:
`19c90bc398053bb1078c718826ee6ab546f47e5277df8bbb62a9a9e5e0dac140`.
Only the evidence page is added after that tested commit. No EFS binary was built.
The test compiles the extracted functions and actual candidate structure against
this checkout's packed-segment headers, using Apple clang 21.0.0, `-std=gnu11 -O1`,
on Darwin arm64 (macOS 27.2.1), Python 3.15.2. ASan/UBSan additionally uses
`tests/sanitize_env.py`; no cluster, transport, mount, I/O workload or quota.

`pk_attempt` now sorts pointers once, filters those references by original array
position for each binary-search probe, and gathers only the accepted original
prefix into the existing temporary row buffer before copying it back. The suffix
stays in cursor order; `after` is captured before gathering. No pass limits change.
The 4,096-entry pointer workspace is bounded (32 KiB on this 64-bit target):
`pk_group` caps `need` at `PK_SCAN_MAX`, selection stops at `need`, and dedupe only
shrinks it. The caller's checked temporary allocation and saved-cursor restoration
on allocation failure remain unchanged. Empty input returns without touching its
null temporary buffer. Inode dedupe makes the layout comparator's keys unique;
sorting references cannot change tie handling of surviving candidates.

The committed regression checks exact selected rows, order and `after` against
the previous algorithm across 180 deterministic cases: empty, all-fit (including
the 512-record boundary), zero/one/multiple-segment caps, mixed sizes/parents/epochs,
and duplicate inodes through caller dedupe. It checks every early attempt-stop
cursor, including stopping before all files and after all files. Existing K151
selection tests exercise failed packs and starvation end to end.

For 4,096 maximum-payload candidates of 1,584 bytes each, one segment selects
seven: **one pointer sort, zero full-row sorts, 22,176 row-copy bytes** (seven
row gathers plus seven rows copied back). `after=28` because this regression uses
orders `3*i+7`, testing cursor identity independently of array position. The review's
baseline measured 14 full-row sorts, 8,208 sorted rows and 12,990,384 memcpy bytes;
its byte count excluded row movement within qsort, whereas the new regression
counts both gather assignments and memcpy. These are operation counts, not
measured live latency, throughput or CPU savings.

Reproduce from the repository root with Python 3 and a C11 compiler; no private
capture is needed. Keep logs outside Git. Each test uses temporary compiler outputs
and removes them automatically; no daemon or runtime-store cleanup is required.

```sh
python3 tests/test_pack_attempt_cost.py
EFS_TEST_SANITIZE=1 python3 tests/test_pack_attempt_cost.py
python3 tests/test_pack_select.py
python3 tests/test_pack_budget.py
python3 tests/test_pack_compact_schedule.py
git show 08e7fd97ef0e098b537223c1547d1f96cd27dc26:src/server/packer.c > /tmp/e3-baseline-packer.c
python3 tests/test_pack_attempt_cost.py --source /tmp/e3-baseline-packer.c
rm /tmp/e3-baseline-packer.c
```

All five positive commands returned 0. The new regression kills both a mutant
that gathers the sorted prefix instead of the cursor prefix and a repeated-sort
mutant, in normal and ASan/UBSan modes. The existing selection test kills all 21
mutants. The baseline command must return 1: its compiled child aborts with the
operation-count assertion (rc -6), after the equivalence assertions pass.
`python3 tests/test_pack_dup_candidate.py` returned 1 because `tests/faults/efsd`
is absent: NOTRUN, requiring a Linux build. Initial local fixture-authoring errors
(missing unrelated extracted declarations, and the old-layout mutant helper placed
after its caller) were corrected before the recorded run; neither was a product
failure.

Raw text logs and `results.json` are outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/work/efficiency-fixes2-20261129/outputs/e3/`.
The baseline source there is reproducible by the command above. Remaining parent
integration: register `tests/test_pack_attempt_cost.py` in Makefile and a new
`tests/budgets.tsv` row; refresh the shared diagnostic extractor for
`pk_file_ref_cmp` and the new `pk_segcount` signature; rebuild/validate the graph;
run Linux product build, duplicate-candidate, full-suite and sanitizer gates.
No timeouts, budgets, attempt counts or sleeps were raised.

## Parent integration follow-up

The [combined qualification](2026-11-29-efficiency-fixes2.md) records the later
Linux native/sanitizer results, exact source identities, corrected rerun and
remaining scope limits. The local NOTRUN statements above describe this original
handback, not the final combined result. Raw authoring text formerly in temporary
paths is retained under the coordinator workspace
`outputs/efficiency-fixes2-20261129/agent-evidence/e3/`; see the combined
page for its absolute root and cleanup status.
