# Repeated mtime case deadline: bounded phase attribution

Verdict: native diagnostic controls PASS; EFS cause OPEN; product fix and live
acceptance NOTRUN. Gate: `mtime_monotonic_many_writes`, unchanged 15 seconds,
initial one-byte `wr`/stat and 80 serial open-ab/write-one-byte/context-exit/stat
operations with the original nondecreasing `st_mtime_ns` check. No durability,
permission, assertion, operation count or deadline changes.

## Source, environment and existing evidence

Private clone based on `944a4cf4d0859cc355b48683285a81055d568026`; candidate code is
`725e06993b9c813237562c673ccb2d4d95cd13cc` (the tested edits, including the
separately rerun strengthened exception control). No EFS product binary was built or run.
Native environment: macOS 26.6.2 ARM64, Python 3.15.2 / Clang 21.0.0,
local temporary filesystem, one worker, Python buffered I/O, one 81-byte file.
No cluster, transport, EFS quota or runtime feature flags apply to these controls.
Unix datagram binding requires execution outside the desktop filesystem sandbox;
the initial sandbox attempt failed EPERM before native runner tests.

Read-only active `run.json` and `sample-0123.json` under
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01` confirm source
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`, hosts efs1/efs2/efs3,
2G/member quota and 8 completed rounds. Mtime has 8 failures, rounds 0..7,
example `timeout after 15s`. This is not a backward-mtime assertion failure.
The active run, repair-state ledger, VMs, services and mounts were not changed.

[Earlier evidence](mac-20261120-repair.md) records an isolated three-member
loopback TCP PASS at 8.8s, and source41836ece's distributed 60s diagnostic:
78 iterations, 79 closes totaling 49.506s, open7.358s, stat3.334s. Different
sources/topologies do not establish current causality. The older
`measure_mtime.py` cancels its alarm before cleanup and was not executed.

## Owning path and hypothesis limits

Canonical `graphify explain` navigation used `client/efs_fuse.write`,
`client/efs_fuse.append`, `client/efs_fuse.open`, `client/efs_fuse.getattr`,
and `client/write`, followed by source inspection. Missing `client/efs_fuse.inode`
node was not treated as a call edge. Added the exact mtime timeout route to
`tools/graphify/routes.json` for future navigation.

- Python `open(..., "ab")` includes open/context entry. `open.c`:
  `efs_fuse_open_ino_run` refreshes the row, checks caller access, opens the
  description and acquires the open lease. Removing refresh would threaten
  permission authority; no such optimization is proposed.
- The Python one-byte write is buffered. Context exit flushes that buffer,
  then closes it. `ll_write_run`/`ll_write_buf_run` call the FUSE write paths;
  the append path publishes a burst if needed, acquires the append stripe,
  reserves offset, then stores/queues the write.
- `ll_flush_run` calls `efs_fuse_flush_ino` and `efs_append_flush_report`:
  writeback sync, budgeted append lock, dcache PUT and synchronous dirty REPORT.
  The close contract is durable and visible. Removing its waits is not a fix.
  `ll_release` separately handles description/lease release; timing Python
  context exit cannot identify one FUSE callback or prove RELEASE completion.
- GETATTR may use an open row or one-shot lookup memo; otherwise it refreshes
  authority. `ll_getattr` returns attributes with zero timeout. An observed
  Python stat interval is not necessarily one RPC.

Existing `test_mtime_barrier.c`, `test_mtime_prepare_batch.py` and live
`mtime_barrier.py` concern explicit mtime fencing/utimens and publication races;
none supplies this loaded serial-append latency reproduction. Append flush,
lease and write-budget tests are relevant contracts, not evidence that this
failure is their bug. K153 notification work is in the candidate base but not
active source; there is no new evidence assigning mtime to it or the other
already-owned directory/write-pressure investigations.

## Minimal diagnostic and reproduction

`mtime_phase_only.py` subclasses the existing `deep_phase_only` transport and
parser. No new generic collector, syscall hook, process launcher or deployment
mode. At most512 records,512 bytes/datagram and4096 received datagrams; only
fixed phase names, numeric IDs/timestamps and bounded timing aggregates are
retained. All fixture names, payloads and mtime values are absent from phase
records. Only adjacent received endpoints of the same spawned worker produce
intervals. Missing/duplicate/out-of-order endpoints cannot manufacture timing.

Markers separate worker entry, mkdir setup, the initial combined `wr`, initial
stat, then each append's open, buffered write, context exit, stat and check.
All80 successful checks precede `case-complete`. Initial `wr` stays combined to
preserve its exact helper call. Intervals include scheduling/observer cost and
are neither syscall traces nor RPC attribution. Datagram loss remains possible.

Run from the private clone on a native filesystem (Python3, no EFS fixture):

```sh
python3 tests/test_soak_mtime_phase_only.py
python3 tests/test_soak_deep_phase_only.py
python3 tests/test_soak_names_phase_only.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

The mtime test creates only temporary directories and disposable native suite
copies. Its injected context-exit stall lasts30s if uncontained; the unchanged
suite watchdog kills the worker at15s, with a25s subprocess safety bound.
Normal success uses one81-byte file; all native temporary fixtures and sockets
are removed by test completion. Five other controls cover unchanged AST,
observer-disabled bytes, complete phase order, injected setup/open/write/exit/stat
latencies, backwards-mtime failure, close-error propagation, identity join,
missing endpoints, record bounds and privacy.

The parent still owns any future EFS launch. Before live use, adapt the existing
lease/containment and single-round coverage machinery to `Collector`, passing
its environment to the unchanged suite. The collector owns only its socket and
thread, not processes or fixtures; importing it does not authorize or implement
launch. The original case deadline excludes parent cleanup, which occurs after
worker reaping and can itself block. Keep the independent outer runtime limit,
cgroup/lease verification and cleanup accounting; do not run the old bare
60s probe or treat collector exit/case-complete as cleanup proof. This candidate
intentionally does not add a partially validated deployment mode.

## Validation and remaining gate

- Mtime native6/6 PASS,23.217s. Real runner success1.419s,407 markers received,
  zero missing phases. Injected context-exit stall FAIL as expected at original
  15s gate (15.293s wall including cleanup),9 markers, last`context-close-00`;
  no fabricated close duration. Native mount directories empty and socket gone.
- Strengthened append-context exception assertion separately PASS after that
  full run (1test,0.039s); production diagnostic source unchanged.
- Shared deep controls12/12 PASS1.665s; filename controls6/6 PASS21.904s,
  including expected15s timeout (15.288s wall) and native188/188 markers.
- `test_posix_phase_trace.py` FAIL at the existing filename AST checksum before
  exercising collector code. Baseline and candidate `names_crazy_dirs` ASTs
  are identical. Baseline shape digest on Python3.15.2 is
  `ee4ddf68927c96d463871700bc3d752e98ad8bfa2a2b0ee68b3bb839b4e6a894`,
  while the test expects`c76963682dc2fb2ce8341ed18441ee2cd99496ac7c59ad4c91581401ac057668`.
  This pre-existing regression limitation is not hidden by changing its oracle.
- Canonical rebuild PASS:22548 nodes,93868 edges,8 known-bug checks;
  graph regression13/13 PASS83.897s. One protocol.h syntax warning,86 files
  without extracted symbols and2675 unresolved calls remain navigation gaps.
  Exact mtime route selects harness as first node. Generated graph outputs
  were restored after validation to keep this patch small; parent must rebuild
  after integration. No generated captures or payloads are committed.
- NOTRUN: Linux portability control, EFS local/distributed reproduction,
  current-source live phase attribution, live launch authorization/containment,
  product C tests and the full suite. No EFS timeout fix is claimed.

Remaining gate: coordinator-controlled current-source run at original15s,
with complete phase/cleanup evidence, then independent product-cause
reproduction and a durability/permission-preserving regression before a fix.
Native success cannot close the recurring EFS issue.
