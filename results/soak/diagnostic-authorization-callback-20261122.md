# Optional diagnostic authorization checks

Verdict: native runner controls PASS; live diagnostic launcher NOTRUN.
Repair base a1ee8f308, with the companion changes to
`scripts/soak/continuous_coverage.py` and its regression test. No EFS binary
or active deployment changes. macOS 26.6.2 ARM64, Python 3.15.2,
native temporary files and disposable Python children only.

`run_suite(..., allow_continue=check)` calls a nonblocking authorization check
before spawn and before each wait of at most 250 ms. False raises CoverageStop;
exceptions propagate after child termination and reaping. The inherited
absolute monotonic timeout is not renewed by polling. Existing callers omitting
the callback retain the existing wait behavior. This adds a prerequisite for
lease-aware diagnostics; it does not wire a new deployment mode or claim an
active-run safety defect.

Reproduce: `python3 tests/test_soak_continuous_coverage.py` (9 PASS, 2.102 s)
and `python3 tests/test_soak_deep_phase_only.py` (12 PASS with local socket
permission). Controls prove pre-spawn refusal leaves no marker, mid-run refusal
and callback exceptions reap a real child, success preserves return code, and
an always-authorized child still hits the original outer timeout. Temporary
fixtures are removed by test context managers. An initial sandbox run of the
collector tests failed Unix socket bind with EPERM; the permitted rerun passed.

Limits: callback must return promptly; no hard bound can be guaranteed for an
arbitrary blocking callback. Existing termination grace remains 10 seconds.
Suite workers can create nested sessions: process-group cleanup alone does not
prove they are gone. A future live launcher still requires manifest-owned
systemd cgroup containment, lease parsing, graceful cancellation, and verified
empty cgroup before fixture deletion. Linux callback controls and live EFS
launcher/attribution remain NOTRUN. No active guards, source or services changed.


## Bounded manifest and lease callback

Companion `diagnostic_lease.py` adds a callable for the optional runner callback.
It pins the full canonical manifest, exact root, diagnostic identity, source and
harness revisions, and unchanged 90-second lease guard. It refuses drain requests,
changed manifests, expired or overlong leases, non-boolean grants, non-finite
expiry, duplicate JSON keys, malformed or oversized data, symlinks and nonregular
files. Manifest reads cap at 64 KiB; lease reads cap at 1 KiB. FIFO opens use
nonblocking mode. Filesystem latency still has no hard real-time guarantee.
The caller supplies the trusted frozen manifest after ownership validation;
this helper does not establish ownership, authenticity or cgroup containment.

Repair base `207be70d4` plus companion implementation/tests; macOS ARM64,
Python 3.15.2, native temporary files and a disposable child only. Reproduce:
`python3 tests/test_soak_diagnostic_lease.py` (6 PASS, 0.308 s), covering
malformed/oversized files, FIFO/symlink refusal, exact expiry, immutable pinning,
drain, and a real child that revokes its lease and is terminated/reaped.
No generated payloads or processes retained. Linux tests for this reader and
manifest-owned live cgroup launcher remain NOTRUN. No active call site enabled.

The earlier optional runner callback separately passed all nine controls on
Linux efs3, Python 3.13.13, exact source
`bfaae59143d0f39d6faa5047607550e0927866a4`, in 0.685 s. Method: archive only
continuous_coverage.py and test_soak_continuous_coverage.py, validate regular-file
allowlist, execute in private temporary root under RLIMIT_AS 256 MiB and a
20-second outer timeout (MALLOC_ARENA_MAX=2 for native Python). Source and fixture
trees removed; no EFS services changed. Compact hashes/output are retained in
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/authorization-callback-linux-control.json`.


## Diagnostic unit containment preflight

Repair base `0d530f4b4` plus companion `diagnostic_containment.py` and tests.
The preflight queries only the identity-derived manifest coverage unit, with a
2-second systemctl timeout and an 8-KiB response ceiling. It verifies active
state, exact `/system.slice/<unit>` membership in the unified cgroup hierarchy,
control-group kill mode, SIGKILL fallback, unchanged 250-MiB MemoryMax,
Restart=no and 45-second stop grace, plus a diagnostic-only 1500-second runtime
limit (120-second startup +1200-second suite +margin). The launch-property tuple
is defined but not yet connected to a deployment mode. RuntimeMax formatting
other than the expected `25min`/`1500s` refuses rather than guessing.

Reproduce: `python3 tests/test_soak_diagnostic_containment.py`. Four deterministic
native controls validate exact snapshots, each property mismatch, unrelated
manifest unit, normal identity, nested/foreign cgroups, malformed/duplicate or
oversized replies and query adapter. No real unit started/stopped; the positive
snapshot is simulated, not evidence of actual diagnostic containment.
Environment: macOS ARM64 Python3.15.2; no EFS binaries, fixtures or payloads.
Existing active units were read-only inspected separately: control-group kill,
SIGKILL yes,45-second stop grace,0 restarts, unchanged memory limits; their
infinite continuous lifetime is expected and deliberately fails this diagnostic
preflight. No active run properties changed.

Linux lease reader controls at exact devel
`4592104356777b12f51f96486643e3bd88dbb8f9` passed six tests in0.255s on efs3
Python3.13.13. Archive the reader, continuous_coverage.py and its test into a
private temporary root; run tests/test_soak_diagnostic_lease.py under256MiB
RLIMIT_AS and10-second outer timeout. Temporary files/children removed. Compact
hashes/output: local run `diagnostic-lease-linux-control.json`.

Remaining: real contained diagnostic launch, stage allowlist/metadata wiring,
full-suite original denominator, lease callback connection and verified empty
owned cgroup before prune. This pre-launch check does not establish post-exit
emptiness, authenticate the caller-supplied manifest, or claim a product fix.
