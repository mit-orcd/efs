# Stage3 H full-file correlation instrumentation — November 27, 2026

Live continuation: [Linux build/workload PASS, G/H reduction FAIL](stage3-gh-live-xorinox-20261127.md). The original local verdict below is historical; acceptance remains unestablished.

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

## Final exact-source record

Tested implementation: `28ac83b1e7f7ab17c1f785cd585b732bfd06ac5b`.
All three final metadata records have `source_dirty=false`. Twelve H controls
PASS native, ASan+UBSan and Python 3.9.6 in 1.709/7.727/2.044 s respectively
(test duration, not performance). Environment: macOS 27.2.1 arm64, Apple clang
21.0.0. Exact compiler/build argv, source-file hashes, generated config hash and
participant/FileID rosters are retained in `final-*/metadata.json`. Each
`owner-build.json` additionally records the transformed real ticket-owner binary
and exact compile/link command; its original stdout/stderr are retained.

Fixture size: two synthetic FileIDs, twelve 16-byte request records and twelve
one-byte replies, 512 observer slots/process. No actual file payload, quota,
filesystem I/O mode or durability model is represented. The overflow control
attempts 1,000 events. A void-worker negative control retains its actual `-5`
job result on scope exit. The final writer count excludes RELEASE as well as
background SETTLE: five unique file commits, three foreground-request-awaited
rounds per file. Application/kernel scheduler blocking remains outside this
request-level observer.

| Lane | Observer binary SHA-256 | Ticket-owner binary SHA-256 |
| --- | --- | --- |
| native | `d4af3996d262455f60d086cd7bf4ee3b31f215cb43b55fac2ba28e59d9d52830` | `8ef96bfa6e29b04e1f10eae16e5d925171dbfbd71c623ba7fdfc2a08702939cc` |
| sanitizer | `8750d6a7f68f13b84763bf84e00906450f64935760d270b6cb637e9fe0ddbe48` | `f8fa0e030ce47cb8710ea0f81d2e7ea1bc0924716c94f626f8eb942581d6bd7c` |
| python39 | `e0af4d095164a61c614eda2a87e6d805a9bc406aa1e65cb3f3c1ea2e0c1b1bad` | `fa5cb780b940e677ae1b693c50b060e865a93f31694e78926c56cd60e9225bd4` |

Metadata SHA-256 (native / sanitizer / Python 3.9):

- `final-native/metadata.json`: `534eff78987805a593da44aaca148fd026f65d0844f194c7d11ab49db41e5d23`.
- `final-sanitizer/metadata.json`: `d09cfc5487a00229390b1f262c0dd0521fb063337cf701a8d8a94bf89ff335ef`.
- `final-python39/metadata.json`: `40d0654d31f2df6e229306dd3a1b48f8858ac045c6cde63015698fdd180a098c`.

Prepared-archive validation PASS: ten transformed C units and the private
Makefile match their manifest hashes; the final host and H config hashes match
too. No EFS executable was built or started. Source binding
`784f2fa7012c759ccf746e159222ffbcb8dbe0a4c5da6c03deb0fb1d19e07031`.
The exact manifest is `prepare-final.json`; `prepared-source-check.txt` records
the checks. Reproducible archive scratch was pruned, as recorded in `PRUNED.txt`.

Existing G controls eight PASS and prior Stage3 fixture nine PASS. Full
`make docs-check`, catalogue selector/tests and TMPDIR hygiene PASS. The initial
doc-link check reported five orphan observer source files; direct status-page
links fixed it. Canonical graph rebuild PASS: 24,619 nodes, 101,034 edges, eight
known-bug checks. Final graph tests 13 PASS, community labels four PASS. Existing
coverage gaps remain: protocol-header parse warning, 91 symbol-free files and
3,266 unresolved calls. No graph edge is treated as runtime coverage.

All live/acceptance gates listed above remain NOTRUN after this completion.
