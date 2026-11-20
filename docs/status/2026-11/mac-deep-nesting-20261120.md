# Mac continuous soak: deep-directory timeout investigation

Verdict: **OPEN / product fix NOTRUN**. Gate: both original POSIX deep-directory
cases must finish within their unchanged 15-second deadlines under the guarded,
loaded distributed topology. Observer regression: **PASS**; not a product fix.

## Reproduction evidence

Coordinator-frozen source `4b80e36f27d5a70526f3bc24592e07cd9cf8ef30`, normal
binaries, no product fault injection. Identity
`mac-continuous-qual-live-20261120-01`: three VMs (`efs1`/`efs2`/`efs3`), TCP,
two Raft groups with voters `0x7`, 2 GiB quota/member, four buffered mounts,
eight deleting/reusing workload workers. The bounded rerun on `efs1` mount-b
at 2026-11-20 20:52:17 UTC used the committed `posix/posix_suite.py` with
`--filter dir_deep_nesting --jobs 1`: both selected cases failed at 15 seconds,
complete denominator 2, service exit 1. This establishes repeatability, not cause.
Compact coordinator receipts: local
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-01/repro-deep.json`
and remote `/data1/efs/evidence/mac-continuous-qual-live-20261120-01/`
(`repro-deep.tsv`, `repro-deep-attempt.json`, `repro-deep.exit`). No payload/store
copy is needed. The historical batching change is not causal evidence here.

## Diagnostic coverage correction

Based on repair commit `42676f5875ad9410daa857faf3a03b9c462c2a86`, the observer previously matched only `dir_deep_nesting/dNN`.
It silently omitted `dir_deep_nesting_beyond_64/d`, including descriptor-relative
setup. It now matches both exact case names, counts only components below the
case root, and emits the case name with each datagram. It preserves native
arguments, return/exception identity, OS capability sets, nonblocking socket
behavior and the original suite/deadlines. Diagnostics remain opt-in.

Validation on macOS, Python 3, no cluster or mount access:

```sh
python3 tests/test_deepsteps_transparent.py
python3 tests/test_mkdir_committed_reply.py
python3 tests/test_committed_directory_stage.py
```

All three PASS. The expanded observer regression fails against the base observer
(set `EFS_DEEPSTEPS_SOURCE` to a file from `git show 42676f587:scripts/evidence/intel/deepsteps_sitecustomize.py`).
The MKDIR regressions confirm existing committed-reply/staging behavior; they
are not timeout acceptance. A local `make -j4 libefs.a` attempt fails at the
Linux-specific `fopencookie` API in `src/common/log_ts.c`; no product binary was
built or deployed by this investigation.

For an explicitly coordinated diagnostic window, copy the committed observer
as `sitecustomize.py` into a private local-filesystem directory on the Linux
client and invoke `scripts/evidence/intel/posix_phase_runner.py OUTPUT OBSERVER_DIR
POSIX_SUITE` followed by the original mount/output/filter/jobs arguments. The
runner preserves worker arguments/deadlines and removes its socket on exit.
Keep the runner under the coordinator's bounded service and existing resource
guards. Summarize enter/exit/error durations by case, operation and depth; prune
raw output and the temporary observer directory after summarizing. Never count
an observer run as normal-binary performance acceptance.

Remaining: coordinated phase attribution, targeted product change if justified,
regression proof, and normal diagnostic-off loaded validation. The coordinating
chat owns fixture closure, repair-branch integration and redeployment. No live
services, guards, binaries, leases or coordinator ledger were changed here.
