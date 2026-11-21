# Qualification06 normal run closure

Exact normal source a6071ad352df9402a3f64c509349d0e4f122b147, single-record
REPORT outer-hold repair. Final3452/3452 transactions PASS/cleaned (efs1 1712,
efs2 1740),zero failures/retries. Fullcoverage216PASS4FAIL3SKIP/223. Both deep
and large-truncate cases PASS; manyfiles75s,namesdirs15s,concurrentcreates15s,
mtime15s FAIL. This is scoped progress, not full acceptance or causal proof for
all previous failures. No concurrent product build during this normal window.

Three VMs,two groups,four buffered TCP mounts,eight workload workers,100slots
per host,2GiB/member and original guards unchanged. Original suite jobs1 and
case deadlines retained. Exact hashes/build instructions and private native
attribution limits are in many-files-timeout-20261120.md. Native diagnostic
in this window timed out at its outer limit; it is not another complete verdict.

Reproduction: scripts/soak/prepare_continuous.py then start_continuous.py with
fresh identity and exact normal build. Closure via closure_gate.py then
close_continuous.py and --prune after CLOSED. All owned services exited, four
mounts normally unmounted and process/mount absence verified on all hosts.
Owned raw stores/binaries/logs removed; compact receipts retained under
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-06.

Next identity mac-continuous-diagnostic-many-close-20261120-01 retains the same
product bytes but enables EFS_RPC_PROF only on efs1/client-b at startup.
Controller429f49a30 passed41lifecycle checks and13graph checks. Its explicit
manifest is attribution-only; its outcomes must not be relabeled normal
acceptance. No environment or binary in normal run06 was modified in place.
