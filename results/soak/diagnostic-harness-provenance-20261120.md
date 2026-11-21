# Explicit diagnostic harness provenance

Verdict: **local unit/integration PASS; Linux/live preparation NOTRUN**.
Supports [deep phase-only attribution](deep-phase-only-20261120.md), whose
normal-binary timeout gate remains OPEN. Code source `38829deffbe66d4df3014bd59f57e4aab017a49e`, based on
coordinator source `51dc2330b05d3d1c7d0b8864d602b86563883d08`. No product code,
binary, active fixture, deadline or profiling setting changed.

The existing preparation path reads harnesses from the product source. That
prevents unchanged normal `52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e` binaries
from using a later collector absent at that revision. Preparation now accepts
an explicit `--harness-source` exact 40-hex revision, only with a valid diagnostic
mode and fresh `mac-continuous-diagnostic-*` identity. It reads every remote and
local harness, including the POSIX suite, from that one declared revision.
There is no implicit overlay, fallback to working-tree files, or selective
mixing of suite/harness sources. Normal default records `harness_source=source`;
normal preparation rejects an explicit override, even one equal to product source.

Product `source`, `build.json`, and binary hashes remain unchanged. Both
`harness_source` and `harness_hashes` are recorded in prepared/run metadata and
prepare-attempt/startup controller receipts. Startup validates exact revision
and diagnostic scope before constructing its backend. Existing complete
local/remote preparation equality includes the new field, and existing SHA256
checks still verify every staged file and every local startup dependency.
A mismatched source/hash refuses rather than silently relabeling product bytes.
Fresh preparation and launch latches still prevent restaging or mutation of
an existing identity. The immutable preparation is not rewritten during startup.

After coordinator review, the new preparation interface is:

```text
python3 scripts/soak/prepare_continuous.py LOCAL FRESH_DIAGNOSTIC_ID BUILD_DIRECTORY \
  --diagnostic deep-phase-only --harness-source EXACT_HARNESS_COMMIT
```

`LOCAL/build.json` must continue to identify the unchanged normal product and
its three verified binary hashes. The declared harness commit must contain all
required harness files, including `deep_phase_only.py`. Selecting and reviewing
that complete revision also selects its exact POSIX suite; it is not permission
to alter case budgets or order. This command was not executed by this task.

Validation used macOS/Darwin arm64, Python 3.15.2, with fake staging/launch
backends and temporary local files; no SSH, cluster, mount, quota, transport or
live workload applies. Reproduce from the code commit:

```sh
python3 tests/test_soak_prepare_continuous.py
python3 tests/test_soak_start_continuous.py
python3 tests/test_soak_continuous_coverage.py
python3 tests/test_soak_deep_phase_only.py PhaseTests.test_manifest_and_normal_services_no_profile
python3 tests/test_refit_test_budgets.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

Preparation 11, startup 13, coverage six and phase-mode one tests PASS (31 total);
budget regression PASS. New tests verify that every harness read uses the
explicit revision, default reads remain at product source, the POSIX suite is
included, product hashes/build receipt remain unchanged, provenance survives
all preparation/run/controller receipts, normal overrides and non-exact revisions
refuse, restaging refuses, mismatched preparation metadata refuses, and a wrong
staged collector hash records PARTIAL_INSPECT_REQUIRED without starting services.
Graph rebuild's eight known-bug checks PASS; all 13 graph tests PASS (62.635 seconds). Existing graph parser
coverage gaps remain one partially parsed header, 85 symbol-free inputs and
2,453 unresolved calls. Generated graph bulk is not committed.

Temporary test files clean up automatically. Only the isolated checkout was
modified; parent owns integration, Linux verification, exact harness selection
and any subsequent fresh diagnostic. No old prepared manifest was upgraded,
no normal product was rebuilt/relabelled, and no live action occurred.
