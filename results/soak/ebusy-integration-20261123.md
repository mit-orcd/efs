# EBUSY selective integration qualification

Purpose: qualify the stopped-soak truncate EBUSY test/comment correction and a
separately assigned bounded capture validator. Natural EBUSY cause remains
OPEN; product fix, full observer and Linux/FUSE reproduction are NOTRUN.
Stopped run outcome remains `INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES`.

## Source and scope

Base devel: `23cdb52a6e5134e94881805c01a9fd1460c5a139`.
Private repository:
`/Users/mike/Documents/Codex/2026-11-23/efs-ebusy-integration/outputs/efs`.

- `75f72913783791a13b27276ad05b469ce25e980d`: selective adaptation of prior
  `87a9ea35491f3f7747dca0daaf267f6e89a586ba`, with header comment line wrapping.
  Three files only: namespace header and truncate admission/prefix tests.
  Actual adapter maps BUSY to negative EBUSY; expired admission yields negative
  EAGAIN. Tests compile the production adapter and check refusal at access,
  flush, REPORT, GETATTR and SETATTR, with no local invalidation after refusal.
  No executable product code, deadline, retry or errno behavior changed.
- `9e0c48085c7d4576ca6211de037393a57dcbdab1`: separate helper requested by ENOMEM
  integration owner `01a20b64-0ea6-7a10-aaa7-553d145410c8`. Exact, bounded frozen
  JSON schema; independently supplied capture/build/source/process identity;
  operation envelopes and phase spans; explicit loss, count, clock and domain
  validation. Nine synthetic tests and Makefile registration. No launcher or
  live reader dependency, and no reproduction classifier. ENOMEM coordination
  aligns build_digest to the frozen build-input manifest; supervisor separately
  pins binary SHA256, avoiding a circular embedded self-hash.
- `4dd281b468893c69e8f4a023a359f3b6332580c0`: registers the helper and contract
  in the testing guide after an initial orphan-script documentation gate failure.

The original observer design was reviewed at
`be677b1c572821888351ff7b147857b92e34b712` in the prior private repository
`/Users/mike/Documents/Codex/2026-11-23/efs-truncate-ebusy-20261123/outputs/efs`.
It was not transplanted as a claim of implemented instrumentation. The helper's
[contract](../../scripts/evidence/truncate-ebusy/README.md) explicitly limits
v1 to frozen structural validation. Future producer work must prove phase
completeness/order, nested context restoration, unchanged product behavior,
bounded atomic concurrency and operation/syscall correlation. Wire mutation
identity is required before claiming a server or SETTLE cause.

## Environment and reproduction

Darwin arm64; Python 3.15.2; Apple clang 21.0.0
`clang-2100.3.34.2`, target `arm64-apple-darwin27.2.0`.
No cluster, transport, mounted I/O, direct/buffered workload, daemon binary,
fixture quota or persistent payload. C fixtures compile extracted production
bodies with deterministic dependencies; temporary sources/executables are
removed by their existing TemporaryDirectory lifecycle. No full EFS build.
Python controls use in-memory synthetic data, including 1024 envelopes; they
do not run real concurrent producers or claim production memory accounting.

From the private repository, with Python, C compiler and the repository's
graphify environment installed:

```sh
python3 tests/test_truncate_admission.py
python3 tests/test_truncate_prefix.py
python3 tests/test_truncate_read_reuse.py
python3 tests/test_truncate_capture.py
python3 -O tests/test_truncate_capture.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
make docs-check
git diff --check
```

The three C tests ran with individual 30-second outer limits at `75f729137`:
PASS in 0.242, 0.248 and 0.288 seconds respectively. Nine parser tests PASS
under normal and optimized Python at `9e0c48085`; test assertions use unittest,
while production validation uses explicit exceptions rather than Python assert.
The helper refuses wrong identities, loss, unjoined/incomplete counts, duplicate
keys/spans/operations, unknown fields, invalid integers, clock regressions,
overlap, out-of-envelope phases, mismatched domains and byte/span overflow.
Absent deadline and expired deadline remain distinct. This is deterministic
validation, not a natural EBUSY recurrence.

At `9e0c48085`, docs-check initially FAILed because both new script files had
no docs-page reference. `4dd281b46` repairs registration; docs-check then PASS.
Failure log is preserved, not relabeled as success.

At `4dd281b46`, canonical rebuild PASS (23497 nodes, 97278 edges, eight
known-bug checks), graph tests 13/13 PASS, and final docs-check PASS. The
[qualification receipt](ebusy-integration-20261123.json) records logs and hashes.
Partial protocol-header parsing, 89 files without symbols and 3020 unresolved
calls remain graph coverage limitations, not runtime evidence. Generated graph files are rebuilt locally for checks
but excluded from candidate commits. Integration must rebuild against its own
combined head. `tools/graphify/routes.json` is unchanged.

## Evidence and remaining gates

Compact local logs are retained outside Git under
`/Users/mike/Documents/Codex/2026-11-23/efs-ebusy-integration/work/`:

- `targeted-tests.json`, SHA256 `82e374d9ab0f3ad0440a199a6a77ef9b9a6fbd73d24e9a1dfde2a129ffc6ab68`.
- `docs-check-helper.log` (initial failure), SHA256 `99c86ca53ff04d0139dbe8d8eb6b5d5a9c467d83457efb4563dcea42a21535d7`.
- `docs-check-helper-fixed.log` (PASS), SHA256 `e78e86c92b1961a5d16a17e8282beb6a5a2e592b95a2a4a57696f4ded66a34b3`.

No historical raw evidence, payload or storage was copied, changed or pruned.
This summary and reproduction require no private runtime capture.

Integration alone owns shared devel merges. The correction has no new runtime
dependencies; the helper is independently selective with its guide-link commit.
No whole-branch or old generated-output import is needed. Parent retains
resource/deployment authority. Remote reservation is not execution permission.

Remaining NOTRUN gates: truncate producer and atomic live snapshot reader;
independent supervisor identity/join verification; full-client build and
disabled-path/overhead controls; Linux lifecycle, lease/cgroup/input accounting,
normal unmount and owner-only cleanup; admitted control/overlap trials;
phase-attributed natural failure and baseline/candidate product comparison.
No remote diagnostics, push, soak restart, snapshot, disk change or deployment
was performed. No product-cause or readiness closure is claimed.
