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
