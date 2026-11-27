# Stage3 H full-file correlation instrumentation — November 27, 2026

Verdict: instrumentation and local causal controls implemented; all live P1,
private A/B, affected Stage2, P3-G/H and P4 gates **NOTRUN**. This completes the
missing client/file and writer-wait tooling from the
[partial server step](stage3-gh-server-capture-20261126.md), without promoting
local fixtures to production proof. No normal product behavior, wire/log command,
public tuning switch, remote execution, push or soak restart.

Base: private branch `aae171fd0`, implementation ancestor
`66c1e33deb4f815e66df27c266b2e9db0dbb87ea`, originating devel
`19bdc27db5ad9fa86ecfce9b14e4d32cb517590d`. Shared devel and other owners' checkouts
were not modified. Graph navigation used `client/write` and
`client/put_ticket_owner` before source inspection; owner contracts distinguish
landed PUT, publication acknowledgement and asynchronous ticket retirement.

[Full contract, limits and runnable commands](../../../scripts/evidence/stage3/gh/H-CORRELATION.md).
[Runtime](../../../scripts/evidence/stage3/gh/correlate.c),
[interface](../../../scripts/evidence/stage3/gh/correlate.h),
[reducer](../../../scripts/evidence/stage3/gh/correlate.py),
[source hooks](../../../scripts/evidence/stage3/gh/h_hooks.py), and
[native control](../../../scripts/evidence/stage3/gh/native_control.c).
The private archive now instruments foreground create/write/fsync/flush/close,
retained create results, exact per-ticket admission and settlement masks/prefixes,
PUT quorum outcomes, REPORT FileID/sequence outcomes, WB/PUT-pool completion edges,
client cohort dependencies, raw/connection requests, server dispatch, proposals
and committed callbacks. A single observer is shared across translation units.
No source under `src/` or normal build default changes in this repository.

The fail-closed reducer requires admitted process and exact workload FileID
rosters. It links request digest/endpoint identity to dispatch and accepted
proposal, then joins group/index/term/tag to committed callbacks. Repeated scoped
request identities are ambiguous and refused. Background commits remain unassigned;
unlinked inbound traffic is reported as a coverage limitation. Explicit FileID
and UUID/epoch/ticket sequence identify asynchronous settlement without a writer
edge. REPORT's sequence must resolve uniquely in the same client process.

Actual client reply and exact job-completion wait calls are timed. Writer-blocked
rounds are unique committed results actually awaited through those explicit
edges, not all file commits or all server waits. Worker/server waits do not become
foreground wait calls. Missing dependency edges, cyclic/impossible lifetimes,
partial settlement masks, unfinished tickets, failed calls, source/session/roster
mismatches, overflow and missing observations are distinguished or refused. G
phase windows remain separate/nonadditive; no handoff latency is inferred.

Local controls use macOS arm64/Apple clang, Python 3.15 and system Python 3.9.6,
with two native processes and an ephemeral loopback TCP socket, two files, 12
request/reply pairs, actual pthread condition waits, explicit worker dependencies,
and background SETTLE after close. No daemon, mount, storage durability, real
EFS protocol workload or RDMA is exercised. Native results are five committed
rounds/file and three foreground-request-awaited rounds/file; asynchronous RELEASE and SETTLE are excluded from writer counts, and one unrelated background entry
stays unassigned. A shared-entry mutation counts once globally, once per file.
These are fixture counts, not small-file performance measurements.

The transformed real ticket owner passes its existing public-interface tests
with mocked RPCs, including cohort batching, partial masks, ambiguity retention
and settlement. All generated int-returning wrapper signatures compile against
real repository headers with stub function bodies/FUSE pointer types. This is
not a complete Linux daemon or FUSE translation-unit build, which remains NOTRUN.

Original local failures retained under
`/Users/mike/Documents/Codex/2026-11-26/efs-stage3-gh-live-producer-20261126/work/validation-h/`:
first fixture attempts failed because the sandbox disallowed loopback bind;
re-running with local socket access passed. The first signature-only compile
failed because the test lacked a `chunk_put_job` declaration; adding its test
shape fixed the harness. No remote access was used. Native/sanitizer/Python and
final source/build hashes are recorded below after the clean-source run.

Reproduction needs no private capture. Raw outputs and binary/build metadata stay
outside Git; generated archive scratch is pruned after its manifest is retained.
Keep independent expected-file and process rosters, exact binary/compiler/build
identities and unchanged-workload disabled/enabled attempts for future observer
overhead. Foreground `-f` client mode is required; forked children disable the
inherited observer. One foreground writer/FileID is the bounded contract;
overlapping file work without explicit dependency fails closed.

Remaining gates: complete Linux build, real TCP/RDMA workload validation, scheduler
traces and measured overhead, frozen P1 three repetitions at each required topology
(including 3/6/9), measured private A/B, affected Stage2, K13/K14, K1 stop,
leader-change/slow-follower, TSan and P4. None was executed. J leader admission
queue producer and K171/K172/K173 fixes remain outside this work.
