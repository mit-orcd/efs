# U5: append-failover writer lifetime and settled final fsync

Purpose: K110's settled combined-2k harness, tests/docs only. Local regression
PASS; live acceptance NOTRUN (AMD network unreachable). No K110/K129 policy,
status, ledger or product change. This page does not supersede historical runs.

## Source and operation order

Pinned base `00d306feaf35400913ce9c24749470b11b858164`, isolated branch
`u5-writer-settle`. Candidate identity is the Git commit containing this page;
raw `candidate/` copies, diff and full SHA256SUMS below identify exact tested bytes.
There is no successfully built product binary from this session.

The apparent conflict is resolved by distinguishing **close** from **final
fsync**. Close must precede the ready gate; final fsync must follow it. At the
pinned base Task GH already closes before the gate, but reopens before signaling
ready. A failed reopen raises out of `writer_main` before ready/result delivery.
This change defers reopen until the go event and includes reopen in the final
operation's error handling. A failed reopen records its errno in
`final_fsync_errno`, names the failed operation in errors, and returns the writer
result; it cannot be counted as a successful fsync.

Order with `--settle-before-fsync`:

1. Complete the original writes, injected reservation losses and configured
   intermediate fsyncs; preserve their accounting.
2. Close the append descriptor, retaining a close error as a writer error.
3. Signal ready and wait with no descriptor. Other writers can finish without
   this writer retaining append ownership. The controller stops only after all
   writers signal ready, joins the failover loop, checks recovery counts against
   kills and checks leaders. Existing failure checks/bounds remain intact.
4. After go, reopen, call the actual final fsync, record errno/duration, then
   close. A reopen failure is an explicit failed final operation.
5. Preserve both post-fsync observations and warm-primary/warm-peer/cold exact
   content/accounting checks, including SHA256 equality. Post-fsyncs remain
   observations, as in the original recipe; they do not excuse a failed final call.

Current source trace: `efs_fuse_flush_ino` in `src/client/efs_fuse/write.c`
flushes/reports and retains errors; `efs_fuse_fsync_ino` also calls
`efs_client_data_commit(file)` for per-inode durability proof. Publication is not
that proof. `append_foreign_open` in `src/meta/meta_apply/append.c` refuses foreign
OPEN reservations. `efs_fuse_release_ino` in `release.c` handles the last-open
lease edge. The historical mechanism and runs are in
[k110-rdma-kill-20261112.md](k110-rdma-kill-20261112.md), especially “Idle appender”
and step 5. No claim is made that the historical stall was reproduced on this
base or that merely opening a fresh descriptor creates an OPEN reservation.

## Deterministic checks

`python3 tests/test_append_failover_settle.py [path/to/append_failover.py]`
executes real `writer_main` with syscall/gate doubles; no cluster, sleeps or
scheduling race. Cases cover reopen failure, success, close failure, final-fsync
failure and the unsettled path. It asserts writes/acknowledgements, gate ordering,
actual final fsync invocation, descriptor cleanup and result/error delivery.
A five-second catalogue ceiling was added; no existing bound changed.

Final regression: base FAIL (unhandled injected ESTALE at pre-gate reopen),
candidate PASS. Three source mutants compile and fail behavioral assertions:
retaining the writer descriptor at ready, omitting the final fsync, and hiding
its operation errno. No hangs or compile failures count as mutant kills.
Original and final logs are retained independently after refining the regression
case order. The doubles establish harness behavior, not EFS runtime correctness.

Passed: accounting regression; settings generator check; test recipe coverage and
budget check; test selector check; `make docs-check`; canonical graph rebuild and
`python3 tests/test_code_graph.py` (13 tests). Graph regenerated again after the
last regression refinement; final graph checks are retained separately.

Attempted once each: `make all`, `make test`, `make asan-check`, `make tsan-check`.
All return 2 on this macOS workstation because Linux `cookie_io_functions_t` /
`fopencookie` are unavailable in `src/common/log_ts.c`. Sanitizer build logs are
retained; no sanitizer runtime test passed. These setup failures do not qualify
the candidate. No workaround, budget increase or repeat-until-green was used.

## Owed live recipe and safety prerequisites

NOTRUN: original combined-2k settled TCP, relevant live K110 tests, Linux full
build/test and sanitizer runs. AMD inspection through approved SSH failed with
`Network is unreachable` before any remote command. No source was transferred;
no remote cooperative gate or host reservation was acquired. U1 retains first
AMD priority. RDMA and distinct-host runs are NOTRUN without an approved host plan.

Use only fresh `~/efs-U5/` and `~/efs-artifacts/U5-20261118/`, TMPDIR outside
Git. Before transfer/execution inspect all-user workloads, mounts, ports and
six-task/investigation gates; atomically acquire
`/tmp/efs-five-tasks-20261118-amd.lock` with task/PID/path identity and recheck.
This gate is not an exclusive reservation. Do not run timing with overlap;
monitor overlap throughout. Do not use /data1, /data2, ports 17432–17435 or foreign
trees/processes/stores. Build fresh ordinary and `EFS_FAULTS=1` trees from this
commit, recording complete source/binary/compiler/library hashes. Retain detached
runner exit records; preserve failures; stop only exact owned PIDs and use
`edelete` only on exact owned trees after mount/process checks and evidence save.
Do not reuse historical runners that delete taskGH paths.

Original command from `scripts/evidence/task-gh/k110-settled-tcp.cmds`, with
`F=$HOME/efs-U5/faults` and a fresh non-Git `T=$HOME/efs-U5/tmp/combined-2k-N`
for each of its three prescribed runs, `TMPDIR=$T EFS_TRANSPORT=tcp`:

```sh
python3 tests/live/append_failover.py --root "$T/run" --port 19500 --rel "$F" --records 2000 --writers 4 --peer-writers 1 --lose-reserve-every 97 --lose-reserve-max 4 --failover kill --interval 4 --first-event 3 --down 5 --settle-before-fsync --post-fsync
```

Retain the existing documented 600-second settled command cap, every exit code,
stdout, daemon/client logs, report JSON and writer progress. Do not reduce records,
faults, outage/hold duration or raise bounds. Expected: 400 records attempted per
writer (four main and one peer), injected losses accounted, every final fsync
errno 0, both post-fsync errno 0, and exact warm-primary/warm-peer/cold contents
with equal hashes, all original availability/latency/failover checks passing.
Any surviving dead-owner refusal is reported, not fixed by automatic fencing.

## Evidence, conflicts and cleanup

Raw evidence outside Git:
`/Users/mike/Documents/Codex/2026-11-18/U5/evidence/`.
`SHA256SUMS` records full hashes of logs, commands/results, baseline source archive,
exact candidate source/test, mutant sources and Python executable identity.
The reusable handoff alongside it records final branch/base/head and manifest hash.
Raw product binaries: unavailable (build setup failure), not substituted by old
binaries. The immutable base archive preserves the original source.

Symbols touched: `writer_main`, `main`'s settle option help; new regression's
`run` and syscall/gate doubles. Shared edits: one Makefile test command and one
`tests/budgets.tsv` row, plus canonical generated graph files. Siblings may touch
those catalogues/graph outputs; the lead should regenerate the graph after any
integration. No `raft_host.c`, namespace/apply, opid or K129 product change;
no sibling dependency or merge. No K-row, README or ledger edits.

No remote process/mount/store was created. Local commands completed; no cluster
was started on macOS. Shared `/Users/mike/git/efs` remained read-only, including
its pre-existing uncommitted files. Own failed-build objects remain in the
isolated ignored build tree and sanitizer-created temporary build directories
(named in the retained sanitizer logs); raw evidence is retained. No deletion, push, devel
merge or foreign-process cleanup was performed.

## Resume review: availability and combined failures

The follow-up commit extends only the deterministic regression and generated
graph. The harness implementation remains byte-identical to `ce77cae0a` (SHA256
`27604d4d6c8c6463da353683b627a7b959003bd0313e738652853116fb530e7c`).
Nine cases now feed each writer result through real `account` and `availability`:
correct contents cannot excuse a pre-gate close, final close, reopen or fsync
error. Combined pre-gate-close plus reopen/fsync failures preserve both errors;
operation-specific errno strings are checked. Additional executable mutants
that always pass availability or suppress final-close errors both fail assertions.
Base still fails with unhandled injected ESTALE; candidate passes. Raw follow-up
commands/results, test/source/interpreter hashes and logs are preserved under
`evidence/resume-1/`, separate from all initial evidence.

Two bounded approved AMD preflight retries, separated by local regression,
mutation, graph and recipe work, failed before remote execution with
`Network is unreachable`. No ORCD alternative or remote workload was used.
Known macOS product-build failures were not repeated. Live qualification and
product gates remain NOTRUN/setup-failed as above. An immutable archive/hash and
bounded Linux command plan is retained externally with the reusable handoff;
it is preparation, not evidence of Linux execution or a host allocation.
