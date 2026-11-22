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

## Real native systemd containment control

PASS on efs3 (Fedora ARM64, Python3.13.13), exact devel source
`ce2c3a5ed5a2b5c500d414a34b166b8e5ec9ba0c`, containment helper SHA256
`8b5c9ee3f0d2c407932c86cc5131d604979282203d644279f1f1a54b438dd5fa`.
Fresh native-only identity `mac-continuous-diagnostic-native-containment-20261122-02`;
no EFS binary, mount, workload or store. `verify_current` accepted the real unit's
properties and current membership. Probe parent1098507 started child1098509
with `start_new_session=True` (distinct session IDs1098507/1098509), wrote a compact
receipt, then exited0. systemd completed successfully, runtime40ms, peak8.7MiB.
After `systemd-run --wait`: unit inactive/not-found/MainPID0, cgroup absent,
neither PID present. Only then was the exact temporary source/result root pruned.
This proves this native child was contained across a separate session; it does
not qualify EFS cleanup, a child ignoring SIGTERM, or a runtime-limit expiry.

Reproduce with a fresh identity/unit: create an owned temporary source root;
extract the helper above via `git show REV:scripts/soak/diagnostic_containment.py`.
Write a manifest with that identity and `units.efs1.coverage` set to its canonical
`efs-continuous-diagnostic-<suffix>-coverage.service`. Probe Python:

```python
r = Path(sys.argv[1])
result = verify_current(json.loads((r/'manifest.json').read_text()))
p = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'],
                     start_new_session=True)
result.update(parent_pid=os.getpid(), child_pid=p.pid,
              child_session=os.getsid(p.pid), parent_session=os.getsid(0))
(r/'result.json').write_text(json.dumps(result))
```

Import json/os/subprocess/sys, pathlib.Path and helper.verify_current. Grant the
root efs-group access (group efs, mode0770; copied source readable), preserving
SSH-account ownership. Launch `sudo -n systemd-run --wait --unit=UNIT --uid=efs
--gid=efs -p MemoryMax=250M -p Restart=no -p StandardOutput=null
-p StandardError=append:ROOT/error.log -p KillMode=control-group
-p SendSIGKILL=yes -p TimeoutStopSec=45s -p RuntimeMaxSec=1500s
/usr/bin/python3 ROOT/probe.py ROOT`, with55-second caller timeout. On caller
timeout, stop only that exact owned unit and verify closure. Query unit state,
check `/sys/fs/cgroup/system.slice/UNIT` is absent or has no process occupants
in it or descendants, and verify both recorded PIDs gone before pruning ROOT.
Keep a compact receipt; do not keep copied sources or payloads.

First attempt identity ending01 failed before probe execution: the SSH admin's
mode0700 temporary root was inaccessible to uid efs. It returned exit2 with no
probe receipt, no remaining cgroup/PIDs. Its temporary root was pruned only after
closure; its failed-unit record was subsequently reset and verified not-found.
The mode0770/group-efs correction applied only to the fresh native test root.
Receipts: local active-run `native-unit-containment-control.json` and
`native-unit-containment-control02.json`. Active EFS units and guards unchanged.
Full names diagnostic contained run and live EFS attribution remain NOTRUN.

## Real native launcher lifecycle controls

PASS for revocation and one-round drain, using actual coverage, collector,
lease and containment modules from exact source
`04e0f9ed5fea9d1f344dd156972edc072a367dfd` on efs3, Fedora ARM64/Python3.13.13.
These use synthetic suite programs; their PASS rows are fabricated inputs to
receipt handling, not POSIX or EFS correctness results. No EFS binary, mount
or runtime store participates.

Reproduction uses the same native-only unit properties, directory permissions,
55-second caller timeout and closure procedure in the preceding section.
Copy the exact five modules `continuous_coverage.py`, `names_phase_only.py`,
`deep_phase_only.py`, `diagnostic_lease.py`, `diagnostic_containment.py` into
ROOT. Write run.json with fresh diagnostic identity, matching canonical unit,
source/harness_source set to the revision, mode continuous, end null,
remote_root ROOT, start now-1, guards.lease_seconds90, and diagnostic metadata
from names_phase_only.metadata(). Write lease.json with boolean allow_write true
and valid_until now+60. Create empty native mount-a and posix directories.
Launch `/usr/bin/python3 ROOT/continuous_coverage.py ROOT` in that owned unit.
The synthetic program at ROOT/posix/posix_suite.py must implement one of:

- Revocation: start a Python60-second sleeper with start_new_session=True;
  save suite/child PID and session IDs. Write false/expiry0 lease to a new
  ROOT/lease.native.tmp, atomically replace ROOT/lease.json, then sleep60s.
  Expected: CoverageStop authorization revoked, HALTED_HARNESS, zero rounds,
  empty totals, launcher exit1; both PIDs gone after systemd stops the unit.
- Success: increment ROOT/calls; write a TSV to the argv --results path with
  `# select` lines for names_crazy_dirs and native_sentinel, the standard
  test/result/detail header, two PASS rows, and `# complete`. No operation
  markers are emitted; their absence remains unknown. Expected: one invocation,
  two declared rows retained, then DRAINED/one round and launcher exit0 after
  the ordinary10-second loop interval. No extended case deadlines or filters.

Revocation identity `mac-continuous-diagnostic-native-revocation-20261122-02`:
PASS expected refusal,0.304s caller elapsed; suite1100063 and child1100064 had
separate sessions and were absent after exit. Unit failed as expected, cgroup
absent, no occupants; exact temporary root pruned and failed unit reset to
not-found only after compact evidence was captured. Prior identity01 could
not overwrite an admin0644 lease, so it tested only incomplete-result refusal
and cleanup, not revocation. The fresh02 atomic replacement matches monitor
publication and passed. Both initial and corrected outcomes are retained.

Success identity `mac-continuous-diagnostic-native-drain-20261122-01`:
PASS lifecycle,10.137s caller elapsed, exactly one invocation, DRAINED/rounds1,
two synthetic PASS rows. The observed argv retained --suite all --jobs1.
Unit inactive/not-found/MainPID0, suite PID1101954 gone, cgroup absent before
pruning the exact owned native root. Peak unit memory12.4MiB; fixed cap250MiB.

Compact module hashes and receipts in local active-run directory:
`native-launcher-revocation-control.json`,
`native-launcher-revocation-control02.json`, and
`native-launcher-drain-control.json`. Source, socket, result and fixture trees
removed after closure; active EFS run settings and guards unchanged.
Real full POSIX/EFS diagnostic attribution, loaded comparison and original
latency acceptance remain NOTRUN. These controls do not test a SIGTERM-ignoring
child, forced runtime expiry, or full EFS store/mount cleanup.
