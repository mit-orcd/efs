# Normal qualification08 final

Verdict: workload and coverage have unresolved failures; owned fixture CLOSED/PRUNED.
Identity mac-continuous-qual-live-20261121-08; product52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e, normal binaries.
Three Linux VMs, TCP, two groups, four mounts, eight deleting/reusing workers,
100 slots/host, unchanged 2GiB/member and disk/memory/lease guards.

Final 3428PASS1FAIL/3429 transactions: efs1 1707PASS1FAIL/1708,
efs2 1721/1721PASS. Successful transactions cleaned. The sole failure is
unlink_open seed431 slot82 final fsync EIO after initial262144-byte write;
time-aligned client error inode41755 append-lock rc=-13. Exact retry PASS.
Natural cause and independent reproduction remain OPEN. Deterministic tests
show expired/free and contended locks can both produce the old diagnostic;
new failure-only attribution is merged but was not deployed into this run.

Coverage 215PASS5FAIL3SKIP/223, full ordered single-worker suite with original
case deadlines and1200s outer ceiling. Failures: dir_deep_nesting15s,
dir_many_files75s,names_crazy_dirs15s,concurrent_creates_same_dir15s,
mtime_monotonic_many_writes15s. Same-group STATUS proof reuse did not resolve
the many-files timeout. No profile sidecar or tracer was enabled.

Monitor closure gate READY, normal owned unmount/service shutdown CLOSED,
then fresh ownership verification and allowlisted raw deletion PRUNED.
Compact run/build/closure receipts preserved at
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261121-08.
No unrelated processes or mounts changed. No snapshots or disk enlargement.

Next diagnostic identity mac-continuous-diagnostic-deep-phase-20261121-01
uses exactly the same product binaries; harness38829deffbe66d4df3014bd59f57e4aab017a49e
is explicitly separate in prepared/run receipts with hashes of every staged
harness and POSIX suite. Attribution-only full-suite phase collection; one round,
unchanged workload and guards. This is not a new normal acceptance result.
Reproduce using prepare_continuous.py --diagnostic deep-phase-only
--harness-source 38829deffbe66d4df3014bd59f57e4aab017a49e with exact52 build.json,
then start_continuous.py after full preflight. Initial preflight refused TCP
TIME_WAIT without any launch receipt; no port guard was bypassed.

Diagnostic startup subsequently passed full unchanged preflight and all ten owned
units reached RUNNING. Monitor leases granted; startup is not a completed case
result. Product52 source and harness38829 source are preserved separately.
