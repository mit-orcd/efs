# Mtime close attribution — 2026-11-22

Status: diagnostic prepared, live NOTRUN. Original15s mtime timeout remains OPEN.
This follows the [retained synthetic latency model](cgroup-buffer-budget-20261122.md),
where80 append/open/close/stat iterations completed in20.174s, with13.029s
charged to Python `close`. That measurement includes Python's implicit buffer
flush and does not isolate kernel close, FUSE FLUSH, RELEASE, or REPORT.

Source remains deployed `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`;
no product binary changes. That source's `efs_fuse_flush_ino` invokes
`efs_append_flush_report`; its existing `EFS_RPC_PROF` emits `CLOSE-PROF` only
when the measured call lasts at least100ms. Fields separate writeback,
append-lock wait, dcache PUT and REPORT. Shorter calls are absent: this is not
an exhaustive request census. OPEN refreshes the inode and acquires its lease;
RELEASE may close the lease under the inode edge lock. The trace must not
attribute all Python-close latency to any one of these paths.

The diagnostic adds explicit Python `flush()` before `close()` without adding
fsync, changing payload, removing barriers or modifying the original gate.
It records the diagnostic inode,80 samples per phase and bounded aggregate
counts/total/median/max. `scripts/evidence/cgroup-budget/measure-mtime-close-profile.py`
runs with a60s diagnostic bound; local ordinary-filesystem smoke80/80 PASS
checks instrumentation only. `scripts/evidence/cgroup-budget/mtime-close-profile.py`
uses the existing private fcstor013 fixture and baseline binaries, four mounts,
eight background workers,20s warmup, three loopback TCP/O_DIRECT daemons,
2GiB/member,512MiB daemons/250MiB clients. The prior16ms-before-real-fsync/fdatasync
shim remains a synthetic model, never evidence of VM causality. Client profiling
is enabled only in this private fixture; no active-soak settings change.

Prerequisites and commands: owned root `/tmp/efs-four-timeouts-20261122`,
owner marker and renewable90s write lease, source under `source/`, private FUSE
prefix and previously built `sync-delay.so`. Copy the measure script and
`store_inspection.py` beside the controller; run
`python3 mtime-close-profile.py baseline-mtime-close-profile` in an owned600s
unit while refreshing the lease every20s. Output is uniquely created under
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/baseline-mtime-close-profile/`.
Guard thresholds stay5GiB data/1GiB OS free,200MiB available memory and6GiB
fixture data. The controller drains and stops only its own units and checks
mount absence. Preserve failures and receipt files. No profiler or diagnostic
run counts as formal timing acceptance.
