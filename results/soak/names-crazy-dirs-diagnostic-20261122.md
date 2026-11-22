# Filename-directory timeout: bounded operation diagnostic

Verdict: **diagnostic native controls PASS; EFS original-deadline gate OPEN / NOTRUN**.
This addresses the recurring `names_crazy_dirs` 15-second soak failure, not a
product defect fix. No EFS binary was built, fixture launched, service changed,
mount accessed, or live deployment performed. `names_crazy_roundtrip` remains a
separate unresolved case.

## Source and observations

Private clone baseline and exact active source:
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15` (devel reference `3dcd30184`).
Baseline `tests/posix/posix_suite.py` SHA256:
`1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`.
The changes in this commit are Python diagnostic markers, a bounded collector,
and tests; product C and binary identity are unchanged/not tested here.

Read-only active evidence root:
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01`.
`run.json` confirms exact source above, hosts efs1/efs2/efs3, quota 2G;
node memory limit 512M and client/workload/coverage limits 250M.
Samples 0003, 0019, 0035, 0051, 0067, 0083, 0099, 0115 each retain one
completed round 0..7: directory case FAIL in all eight; roundtrip FAIL only
0,4,7. Original 15-second timeout and loaded multi-host topology are the
coordinator's reported context, not a new execution in this investigation.
The older isolated three-member single-host TCP success (~5.7 s) reported by
the coordinator does not close this loaded gate. No common cause is inferred.
Read-only repair ledger still marks directory/name timeouts OPEN.

Navigation: canonical `graphify query 'names_crazy_dirs timeout'`, then
`graphify explain efs:file:tests/posix/posix_suite.py`; added an exact symptom
route to harness after the original broad query lacked an owner route.
Read the failure routes, deep parent-authority design, and existing phase
collector. Deep creation attribution is not reused as filename attribution.

## Operation mix and discriminating observation

Thirty names are processed serially (indices 00..29, no name bytes in events).
The first loop performs 30 mkdir, 30 buffered open/write/close sequences with
one byte each, 30 buffered open/read/close sequences with content assertions,
and 30 listdir/assertions. The second loop performs 30 unlink and 30
`rmdir_rideout_sillyrename` calls. The final assertion evaluates listdir twice.
Setup creates the scratch directory; worker publication and runner cleanup are
outside case-complete. These are Python regions, not syscall or RPC counts.

Rmdir permits 200 ENOTEMPTY retries with 5 ms sleeps and one final attempt:
up to 201 rmdir attempts and one second of requested sleeps **per directory**,
plus syscall/scheduling time. That existing behavior can consume the case
budget, but has not been observed as the actual cause here. Write-close also
includes buffered flush/close work, not merely a one-byte write's cost.

New indexed markers bracket mkdir, write-close, read-close, list, unlink and
rmdir-retry, preserving operation order, helpers, assertions, payload, default
15-second deadline and retry policy. Setup, worker-entry and parent spawned
markers join by worker PID using existing machinery. Only adjacent observed
markers with valid identity/order produce durations. An unpaired last marker
is an observed region; it cannot prove a stuck syscall, RPC or deadlock.
Datagram loss can hide progress even with zero collector error counters.
Spawn timestamp is post-Popen, not total process startup. Native success is
not an EFS performance result.

## Bounds and reproduction

`names_phase_only.Collector` reuses `deep_phase_only` socket/identity/order
machinery with a fixed schema: 187 worker phases plus one spawn (188 expected),
256 retained records maximum, 512 bytes/datagram, 4096 total receives,
50 ms socket timeout, at most 256 final drain attempts. Output fields are
fixed labels, indices, PIDs, timestamps, durations and counters; unknown labels
and arbitrary input bytes are not retained. The sender remains nonblocking,
best effort, and opt-in through EFS_POSIX_PHASE_SOCKET. No payload/path bytes
are introduced in diagnostic output. Existing suite failure text is unchanged.

Local prerequisites: Python 3, POSIX native filesystem, permission to bind a
private Unix datagram socket under /tmp and launch local child process groups.
From the repository root:

```sh
python3 tests/test_soak_names_phase_only.py
python3 tests/test_soak_deep_phase_only.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

Tests use temporary native directories; all generated test files, injected
suite copies, result TSVs and sockets are removed. Raw tool output is not
committed. The graph rebuild's scratch log is external at
`/tmp/efs-names-graph.log` and is not required to reproduce.

For a future **coordinator-authorized** full loaded round, import
`scripts/soak/names_phase_only.py`, enter `Collector() as c`, pass `c.env` to
the existing owned suite runner without changing command, concurrency or
budgets, then call `c.result()` after context exit. Keep the ordinary suite
verdict/receipt and exact source/harness hashes beside the diagnostic.
Do not treat this module as a deployment mode: manifest validation, staged
harness allowlist and one-round lifecycle integration remain the parent's
responsibility. No new service mode or autonomous launcher is added here.

## Results and limits

Local environment: macOS 26.6.2 arm64, Python 3.15.2 / Clang 21, native temporary
filesystem, one local worker, buffered Python I/O, 30 bytes payload total;
no cluster, transport, EFS features, EFS quota or direct I/O exercised.

- Six new controls PASS in 19.991 s. Native disabled/enabled cases preserve
  assertions and leave empty directories. Real runner with original default
  deadline PASS; all 188 records received, zero missing/invalid/overflow.
- Injected 30 ms delays in write, read, and rmdir are discriminated in their
  corresponding regions. Three injected ENOTEMPTY responses preserve retries
  and appear inside the rmdir region. Parser caps, privacy, reversed ordering,
  missing successors and foreign cases are checked.
- Disposable worker copy stalls inside `wr` for 30 s: actual original runner
  reports FAIL `timeout after 15s`, finishes in 15.283 s, last observed marker
  write-close-00, and no invented duration for that unfinished region.
  This is an injected diagnostic control, not reproduction of the EFS cause.
- Existing deep collector suite: 12 tests PASS (1.789 s), including worker
  joins, bounds, foreign records, cancellation and socket cleanup.
- Initial sandbox run could not bind Unix sockets (EPERM); rerun with approved
  local socket/process permissions passed. This was an environment restriction.

At initial delivery, NOTRUN: Linux validation, normal EFS build, live phase attribution, loaded
multi-host full suite, concurrency/topology comparison, and original soak
acceptance. No product optimization is justified by these controls. If future
records isolate write-close, read-close or rmdir-retry, independently reproduce
and test the owning product behavior before changing it.

Canonical graph rebuild PASS: 22,267 nodes, 92,916 edges and eight known-bug
navigation checks. Coverage gaps remain: protocol.h parser warning, 86 files
without extracted symbols and 2,626 unresolved calls; graph links are navigation,
not runtime proof. Adding the route initially exposed a missing paraphrase in
the graph test catalogue; the companion paraphrase was added before final checks.
Final graph regression: 13 tests PASS in 74.181 s; all exact route questions
name their owners first. Paraphrase coverage is only 4/22 (reported, not a
passing runtime inference). Final staged/working diff whitespace checks PASS.


## Parent Linux validation (November 22)

Integrated devel source `9c5314893c8e68cd4fade554bea6bc1d3e5176c4`:
`python3 tests/test_soak_names_phase_only.py` PASS, six tests in 15.508 s
(15.724 s including Python launch). Fedora efs3 ARM64 VM, kernel
6.14.0-63.fc42.aarch64, glibc 2.41, Python 3.13.13; native temporary
filesystem, no EFS fixture. The original-deadline injected failure completed
in 15.154 s with last marker `write-close-00`; native control received all
188 records with zero missing, invalid or overflow records.

Method: `git archive` only `scripts/soak/{deep_phase_only,names_phase_only}.py`,
`tests/posix/posix_suite.py`, and `tests/test_soak_names_phase_only.py` from the
exact revision. Transfer over SSH into a private TemporaryDirectory on efs3;
accept only the four allowlisted regular files. Run the command above in that
root with a 40-second outer subprocess timeout, RLIMIT_AS 256 MiB and
MALLOC_ARENA_MAX=2 for the native Python control. The test retains its original
15-second worker deadline; no active service configuration changes. Temporary
source, socket and payload trees were removed. Compact hashes and output:
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/names-phase-linux-control.json`.

Linux diagnostic portability is now PASS. Normal EFS build, controlled live
phase attribution, loaded topology comparison and original latency acceptance
remain NOTRUN. Active soak source remains `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`.


## Parent launch-mode wiring

Repair base `cac5c5bd8` plus companion changes. `prepare_continuous.py` now
accepts explicit `--diagnostic names-phase-only`, stages the collector and lease/
containment helpers, and pins exact attribution-only one-round metadata. Existing
preparation identity/hash checks remain. Only that diagnostic's coverage unit
gets explicit KillMode=control-group, SendSIGKILL=yes, TimeoutStopSec=45s and
RuntimeMaxSec=1500s; existing 250-MiB MemoryMax remains. Normal continuous units
retain their unlimited lifetime. Runtime allowance covers120s scheduled startup,
1200s original suite ceiling and stop/drain margin; no case deadline changes.

Coverage verifies exact current unit/cgroup properties before spawn and uses
DiagnosticLease as the optional runner callback. It runs the full `--suite all
--jobs 1` command, preserves its complete declared denominator and ordinary
verdicts, requires names_crazy_dirs in the receipt, and drains after one completed
round. Refusal/revocation leaves HALTED_HARNESS with zero completed rounds and
no invented PASS; partial observer summary remains attribution-only.

Reproduce on macOS ARM64 Python3.15.2: `python3 tests/test_soak_names_launch.py`
(4 PASS0.120s), `python3 tests/test_soak_prepare_continuous.py` (11 PASS),
`python3 tests/test_soak_start_continuous.py` (13 PASS),
`python3 tests/test_soak_continuous_coverage.py` (9 PASS), and
`python3 tests/test_soak_deep_phase_only.py` (12 PASS). These tests use temporary
native files/sockets, simulated systemd membership and fabricated test verdicts;
they verify wiring/denominator handling, not an actual EFS suite result.
No services were started or stopped; temporary fixtures removed.

Real Linux contained launch, post-exit empty-cgroup verification and live EFS
attribution remain NOTRUN. Do not deploy on the current normal 24h identity.
A future diagnostic requires fresh manifest identity/source boundary and verified
owned closure before payload pruning. Active normal source remains5a0ecccca.
