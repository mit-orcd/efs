# Mtime close attribution — 2026-11-22

Status: diagnostic completed80/80 with unchanged baseline binaries. EVIDENCE_ONLY;
original15s mtime timeout and active-VM causality remain OPEN.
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

## Closed diagnostic result

The fresh run completed80 append iterations in35.845s. Aggregate phase totals:
Python buffered write0.132ms; explicit buffer flush7764.578ms;
close16697.698ms; open10951.414ms; stat26.012ms. Background work passed98/98
transactions. No resource guard fired; primary client exit0 and no owned mounts
remained. The script cleaned its single-file fixture. All raw logs are retained.

Diagnostic inode7699 has69 `CLOSE-PROF` records, all rc0. Their totals are
15793ms overall,5532ms dcache PUT and10261ms REPORT, with wb_ms and
append_lock_ms both0 at the profiler's millisecond resolution. REPORT is65.0%
of the time in these sampled slow calls. The records include the inode's initial
write/close if it crossed100ms; they are not a one-to-one census of the80 measured
closes. Calls below100ms are omitted. Thus the totals cannot be subtracted from
Python close totals as an exact unexplained residual.

This narrows slow close in the modeled run to publication work (PUT/REPORT),
not a measured append-stripe wait or writeback queue wait in those records.
It does not distinguish REPORT admission/receipt work from network/server/Raft
persistence latency, prove repeated RPCs unnecessary, or identify the active
VM incident's cause. The old20.174s unprofiled aggregate and new35.845s run are
not a controlled before/after: profiling and explicit buffer flush changed the
diagnostic, and the surrounding background interleaving differed. No performance
regression or improvement is claimed. No ReadIndex, durability barrier, deadline
or product code was changed.

Next discriminator: attribute the REPORT stage internally (identity admission,
RPC attempts and committed-apply response) using a bounded, inode-correlated
observer on the private model; preserve ambiguity and retry outcomes. Independently,
correlate the existing passive VM phase evidence when its owner finalizes it.
Do not replace the15s acceptance gate with the60s diagnostic or deploy tracing
into the active soak.

Stable remote captures: `retained-mnt.log` plus other client/daemon logs,
`mtime-attribution.log`, `result.json`, `close-profile-inode-summary.json`, and
`capture-manifest.json` under the evidence directory above. SHA256:

```
retained-mnt.log                 81a6263a65e2ab000773b570d21f73901300b4df9ada8bac06db6a62e0e92c79
mtime-attribution.log            9ce6f60108d907b0a184496b3140a1123230e942720fb38bc1ab1ba53deb7072
result.json                     249a618bfbb1a5ebfd03e209fd1a41898aca9b6b3a8d0ac300c3219684b38b7d
close-profile-inode-summary.json 335d3a8db58d863f4eef1f21c59a7ce28c729a90d46aec0e0eb603968ca20348
```

Exact baseline binary/shim SHA256 (efsd, efs-fuse, efs-mgmt, sync-delay.so):

```
2c1e95b06b7b76ad296615fa491fbafad4cb7c42842135e1e016cadd63d8fa10
563a9471aa226d9060911d61b3c49917e548c4c20de6c02ea00a91c233e1f5fb
cab7ca7fbe69bc8ab5f48f64ee7491e47c4f734ac57801cc7e59be47ae633ab8
03ad203c1eb005372ce5dd8edd1c8c6a6ce5c1db73761612e5667d8ea67e060e
```

`mtime-profile-closure.json` confirms no owned processes/mounts and the write
lease withdrawn. Logs were copied and hashed into stable evidence before
closure. The diagnostic stores remain retained for this OPEN investigation;
no failed evidence was removed or exported to the Mac.
