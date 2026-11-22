# Devel PUT diagnostic preflight

Purpose: prepare attribution for the unresolved distributed close/PUT/REPORT
latency gate without interrupting the requested normal 24-hour window.
Verdict: local regression PASS; Linux instrumentation build and live attribution
NOTRUN for this revision. No timeout or flock issue is declared fixed.

Tested source: `9193c13efdcc67ad8a24ff35af7a552607dd0229`. Tests ran on the macOS
host with Python and the native compiler, temporary fixtures, deterministic
clock/I/O controls, and no FUSE mounts, VM workload or production binary build.

```
python3 tests/test_soak_put_attribution.py
python3 tests/test_put_phase.py
```

Lifecycle: 8 tests PASS in 0.405 seconds. Observer: 8 tests PASS in 4.449 seconds.
Coverage includes manifest/provenance controls, entered/completed/inflight
accounting, errno preservation, return classes and histograms, concurrent writer
rows, thread-exit row retention, nesting/overflow/clock failures, bounded reader
output, schema/mixed-counter rejection, and actual PUT-flow equivalence with
negative controls. Fixtures are temporary and removed by the tests. These tests
are not current Linux binary validation or live performance measurements.

The previous prepared identity `mac-continuous-diagnostic-put-phase-20261121-01`
has product source `48300a2bca69ac3b18d40f0d149555e533787dc8`, harness source
`084d152f8f3c477211244d9985ff4e631befa255`, and services_started=false in its
prepared manifest. Its local directory has no run/startup receipt. Substantial
client/write/open/RPC and server changes separate it from deployed devel. Do not
use those old binaries as an instrumentation-only comparison with current devel.
Preserve its historical manifest and validation separately.

The active normal run is `mac-continuous-devel-24h-20261121-01`, product/harness
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`; see
[deployment evidence](devel-24h-redeployment-20261121.md) for exact binary hashes,
three ARM64 Linux VMs, TCP topology, direct I/O, quotas, limits and guards.
Neither these tests nor this evidence changes that deployment or its start time.

Next diagnostic deployment requires a fresh distinct identity and a validated
instrumentation build/reader from the selected devel source, exact hashes, and
unchanged resource guards. Keep its profiled outcome separate from the full
normal 24-hour outcome. Reuse existing issue/chat mappings.
