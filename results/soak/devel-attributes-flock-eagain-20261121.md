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
