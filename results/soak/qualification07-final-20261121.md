# Normal qualification07 final

Verdict: workload PASS within this window; coverage FAIL; fixture CLOSED/PRUNED.
Exact product b5462cf0350a4ef7bf007bba28a23620631e3d3a, normal binaries,
identity mac-continuous-qual-live-20261121-07. Three Linux VMs, TCP, two groups,
four buffered mounts, eight deleting/reusing workers and100 slots per host;
unchanged2GiB/member quotas and disk/memory/lease guards. Binary hashes and
build identity are in the local run's build.json; Linux build and six targeted
Linux tests passed before launch.

Final1,986/1,986 transactions PASS and cleaned: efs1 968, efs2 1,018. No workload
failures or exact retries. Full coverage214PASS7FAIL2SKIP/223. Failures:
dir_deep_nesting15s,dir_many_files75s,names_crazy_roundtrip15s,names_crazy_dirs15s,
concurrent_creates_same_dir15s,mtime_monotonic_many_writes15s,virt_stats_readable
helper deadline. Both large-truncate cases and beyond64 deep PASS. The stats
helper's remaining allowance was~1.54s; its root cause and reproducibility remain
unconfirmed. The FileID lookup removal did not meet the many-file deadline.

Full coverage completed before the next candidate Linux build started.
Subsequent background transactions overlapped that bounded build; do not infer
unloaded latency from this final workload total. No failure was erased or
restarted to obtain this result.

Reproduction: use the committed prepare_continuous.py/start_continuous.py
lifecycle on the exact source with normal build.json and a fresh identity,
following [candidate evidence](many-files-timeout-20261120.md). Full suite jobs1,
original case deadlines and1200s safety ceiling remain unchanged. For closure,
run closure_gate.py LOCAL until READY, close_continuous.py LOCAL until CLOSED,
then close_continuous.py LOCAL --prune. These steps completed here: monitor exited,
leases revoked, all owned services/mounts closed, raw stores/binaries/logs pruned.
Local compact receipts are retained at
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261121-07.

Next normal08 is prepared on52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e with
normal Linux build and five Linux checks PASS. It changes same-group STATUS proof
reuse and includes the future short-write diagnostics. Deep phase-only sidecar is
not in that frozen source and is not enabled. Live acceptance remains OPEN.

Normal08 subsequently passed unchanged preflight and is RUNNING on exact52c5c54a6, all ten owned units launched. Local08 run/startup/monitor-owner receipts preserve the revision boundary. No live acceptance claim yet.

Superseded build retention: after normal08 launch, `/data1/efs/evidence/mac-repair-20261120/open-fileid-src` and preceding `report-single-src` were removed after verifying no process command/executable/cwd or mount referenced them. Their source commits and reproduction methods remain; normal08 uses private copied binaries and its current status-proof build remains available. Compact cleanup receipt: original evidence root `superseded-builds-pruned-20261121.json`.
