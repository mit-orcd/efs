# Devel attributes flock EAGAIN

Compact evidence; OPEN, not reproduced by one separate-prefix replay.

```json
{
  "source": "5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15",
  "run": "mac-continuous-devel-24h-20261121-01",
  "verdict": "OPEN_UNREPRODUCED",
  "purpose": "Investigate first background attributes EAGAIN in restarted devel soak",
  "host": "efs1",
  "seed": 6973,
  "slot": 43,
  "signature": "24a016bc98707761",
  "failure_epoch": 1795295404.0789247,
  "errno": 11,
  "statement": "fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); fcntl.flock(f,fcntl.LOCK_UN)",
  "line": 58,
  "written": 262144,
  "aligned_client_error": "2026-11-21T21:10:04.073Z efs-fuse release-flock: resource busy (efs_rc=-13) ino=621200 off=0 len=0",
  "exact_immediate_retry": "PASS; completed exact_retry_attempts=1, cumulative fail=1",
  "separate_prefix_replay": {
    "result": "PASS",
    "rc": 0,
    "written": 262144,
    "deleted": true,
    "command": "python3 ROOT/workload.py op ROOT/mount-a ROOT/mount-b repro-flock-24a016bc 43 6973 attributes",
    "guard": "valid allow_write lease checked before one subprocess with timeout=45",
    "user": "efs"
  },
  "environment": "Existing 3 ARM64 Linux Tart VMs; TCP; 2 writer groups; 2GiB quota/member; 4 FUSE mounts; 8 background workers; normal binaries; unchanged guards. See devel-24h-redeployment-20261121.md for exact hashes/build/configuration.",
  "limitations": "Flock acquire and unlock share one source line; traceback does not distinguish them. Aligned release-flock BUSY is correlation, not established cause. Separate namespace replay passed under ongoing background load; not isolated-cluster proof. No code fix or duplicate fix chat; preserve for recurrence. No raw payload retained."
}
```

## Failure attribution preparation (2026-11-22 UTC)

PASS: the harness now places flock acquire, flock unlock, lockf acquire and
lockf unlock on separate source lines. No operation, flags, order, retry policy
or deadline changed. This is diagnostic preparation, **not a fix** for EAGAIN.
The running 24-hour deployment remains at `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`;
this change is not deployed during that window.

Tested base `f9d006374` plus this commit's workload/test changes on the macOS host,
using Python and native file-lock calls, one sequential 256-KiB temporary fixture
per phase, no EFS cluster or network. Run:

```
python3 tests/test_soak_lock_failure_attribution.py
python3 tests/test_soak_workload_accounting.py
```

The first test injects an invalid descriptor into each of the four calls in turn,
executes the real workload, checks the failure record identifies exactly that
call and checks payload cleanup. All four cases PASS; all three accounting tests
PASS. Temporary fixtures are automatically removed. Native EBADF injection tests
attribution only; it does not reproduce the live EAGAIN or establish its cause.
Three natural EAGAIN events remain open (seeds 6973, 8006, 8007); their immediate
retries passed. A controlled EAGAIN reproduction and a separate reviewed fix
remain required before declaring the issue fixed.

## Phase-observed replays (2026-11-22 00:17 UTC)

PASS for three bounded replays; EAGAIN remains OPEN_UNREPRODUCED.
`python3 scripts/soak/replay_attribute_locks.py REMOTE_RUN_ROOT` runs as `efs`
on efs1 against the existing deployed `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`
workload and binaries. Use the remote root above. Stage the helper in a temporary
owned directory and remove it afterward. It checks the write lease before each
child, preserves the 45-second timeout, and wraps native flock/lockf solely to
record which call fails. Do not rerun a timed-out namespace until its ownership
and outstanding operations are inspected.

Seeds 6973, 8006 and 8007 each PASS with 262144 bytes written and deleted, no lock
failure recorded, exit zero. Transaction directories, empty replay parents,
temporary helper and failure-record directories were removed. No service or
running harness was changed. Compact output is local
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/attribute-lock-phase-replays.txt`.
The live cluster configuration is unchanged from the deployment section above;
background workload and coverage remained running. This sequential replay does
not reproduce the original concurrency/timing or prove absence of a lock defect.
