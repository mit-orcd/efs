# Ready diagnostic integration — 2026-11-24

Base devel: `86a61fa18f214b2bc1aabc8bc50b0ce21c60d55f`.
Combined implementation before documentation/graph refresh: `8146e77f1`.
Environment: macOS, local Python 3 and native C compiler; no remote execution.

Selected original commits:
- EBUSY: 75f729137, 9e0c48085, 4dd281b46, ba4ba6ac5.
- Unlock: 5fb8b5771, 7ac90cf97.
- Coverage: 1144ed54e, 68fe340c7, 67dc238cf.
- ENOMEM capture only: 307bc778c, 27e6195c7.

Review scope: bounded parsers/identity checks, explicit refusal controls,
unchanged workload deadlines and diagnostic-only source-copy transforms.
One status-index conflict resolved by retaining both entries. No runtime
product behavior changed. Excluded ENOMEM backend/launcher commits 761234051,
0f5d0bfe1 and backend documentation 3ec0ce79f. Generated coverage artifacts
503a3ef1d replaced by regeneration on combined source.

Validation commands (all from repository root):

```sh
python3 tests/test_truncate_admission.py
python3 tests/test_truncate_read_reuse.py
python3 tests/test_truncate_prefix.py
python3 tests/test_truncate_capture.py
python3 scripts/evidence/unlock-refusal/check.py
python3 scripts/evidence/unlock-refusal/test_classification.py
python3 tests/test_soak_deep_phase_only.py
python3 tests/test_soak_names_phase_only.py
python3 tests/test_soak_mtime_phase_only.py
python3 tests/test_soak_listing_phase_only.py
python3 tests/test_soak_roundtrip_phase_only.py
python3 scripts/evidence/coverage-timeouts/native-controls.py
python3 scripts/evidence/enomem-admission/test_discriminator.py
python3 scripts/evidence/enomem-admission/test_capture.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

Initial coverage attempt failed under sandbox Unix-socket bind restriction;
rerun with local socket access required. Initial docs gate rejected stale
architecture output and six undocumented ENOMEM files; refreshed output and
explicit documentation references address these integration failures.
Final verification recorded below before integration.

Linux full-client build, mounted capture, natural failure reproduction and
launcher containment/lifecycle qualification: NOTRUN and OPEN. This is
preparation, not evidence that natural EBUSY/EAGAIN/ENOMEM or coverage timeout
causes are fixed. ENOMEM launcher chat stays open. Soak remains stopped:
INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES, with no restart or pruning.

Final result: all fourteen listed local regression/control commands PASS,
including all 38 socket marker/collector tests on the permitted rerun;
`make docs-check` PASS after regeneration. Canonical graph rebuild PASS
(23679 nodes, 97891 edges); all 13 graph tests PASS. No remote tests ran.
