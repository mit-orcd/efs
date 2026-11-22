# Concurrent-create 15s timeout: diagnostic ready, attribution OPEN

Purpose: investigate `concurrent_creates_same_dir` in
`mac-continuous-devel-24h-20261121-01`. **Native observer regression PASS;
live EFS attribution NOTRUN; product fix NOT ESTABLISHED.** No product source
or POSIX suite change is proposed. No backward-compatibility requirement added.

## Identity and evidence boundary

Implementation/test commit: `49c88472a5973a06e45447dbb32e639b6c60df52`.
Native tests exercised the identical final observer/test bytes before this commit;
the final amendment added only the graph route paraphrase.

Private clone base: `4280cd218e2ce68398d2bc7b51c00d564e755921`, branch
`investigate/concurrent-create-timeout`. Active deployed source and harness:
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`. Both have the identical POSIX suite
SHA256 `1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`.
The preparation tool refuses any other suite until its source is reviewed.
The clone's later K153 notifications are NOT deployed-run evidence.

Read-only context: Mac files `efs-soak-20261119/repair-state.json` and
`efs-soak-devel-24h-20261121-01/run.json` under `/Users/mike/Documents/Codex`.
The recorded round-5 snapshot reports this timeout in all six completed
rounds 0–5, detail `timeout after 15s`. Round 6 was running at delegation;
this investigation did not refresh or change its state. No case-local phase
or stack observation in that compact context establishes the cause.
Historical other-case CLOSE/PUT results are hypotheses, not attribution here.

Recorded deployment identity: daemon SHA256
`36d6084e86a56cf76860d7e3a25c194f20890356f838259ce823a1a324922b52`, FUSE
`b7a10cb820068b33598bef26144659163a61a6bb20d4459841daf39eb9c6eb36`.
Manifest topology: efs1/efs2 clients and workloads; nodes on efs1–efs3;
coverage on efs1, 2G quota, node MemoryMax512M, client/workload/coverage250M.
Transport and live mount/cache options were not established from these two
JSON files. No VM command, mount/service action, live workload or build ran here.

## Actual case and gate

`tests/posix/posix_suite.py:concurrent_creates_same_dir` starts eight threads.
Each serially calls `wr` twenty times on its own `t<i>-<j>` names, with one byte
`b"x"`. `wr` uses `with open(path, "wb") as f: f.write(data)`; Python buffering
means the write call can finish before the kernel write performed on exit.
After all threads join, worker exceptions become FAIL; then one `os.listdir`
checks **count 160**, not the names or contents. No fsync is requested by the case.

The original `_run_pool` starts its clock after worker spawn, polls every50ms,
and invokes its existing process-group termination/reaping at15s. This includes
worker startup and `invoke` directory setup; join has no separate timeout.
Termination/reaping adds elapsed time beyond the gate. Timeout alone proves
neither lost entries nor deadlock and can preempt the count assertion.

Source navigation: canonical query/explain led to the case, then
`client/efs_fuse.write`, `.open`, `.append` and `client/write`. CREATE routes
through `ll_create_run` / `efs_fuse_create_at`; FLUSH through `ll_flush_run` /
`efs_fuse_flush_ino` / `efs_append_flush_report`. On deployed5a0 the latter can
wait for writeback, acquire the append stripe, flush dirty data and REPORT.
The stripe spans flush/REPORT. This is a possible wait path, not measured cause.
Existing `CLOSE-PROF` records completed calls >=100ms only when enabled at client
startup; absence, early returns, and unfinished calls cannot provide a denominator.

## Delivered diagnostic

`scripts/soak/concurrent_create_observer.py prepare` verifies the exact suite,
copies it to a new directory and inserts only a worker-specific install call
before its main guard. The original case, `wr`, runner, thread starts/joins and
15s budget remain byte-for-byte in the copied suite. The install wraps that
worker's namespace, not global Python modules. No extra flush/fsync/unlink,
barrier, retry, alternate workload, or enlarged deadline is introduced.

The wrapper measures Python open, buffered write, file context exit and listdir.
Each worker emits cumulative completion/error/count/total/max timing plus a
boundary and sequence; the main thread emits case/list boundaries. Maximum
normal sequence:1124 nonblocking datagrams, each bounded by2048 receiver bytes.
Collector retains at most nine latest rows and processes at most1200 messages,
with a maximum30s lifetime (default25s). Missing/full socket cannot block the
case; dropped observations remain lower bounds. No paths, bytes or inode IDs
are transmitted. Worker times overlap and must not be summed as elapsed latency.
An unmatched begin is **not** proof of a stuck syscall. Context-exit includes
Python buffered flush and close; it does not distinguish EFS writeback/PUT/REPORT.
The main pre-list interval includes thread startup/joins; individual joins are not
timed. Missing rows can also mean startup/setup delay or lost observations.
The suite TSV, independently retained, remains the only case verdict.

## Local validation and cleanup

Native macOS Darwin25.6.0 arm64, Python3.15.2, local temporary filesystem,
no EFS or cluster transport; standard buffered I/O,160 one-byte payloads/run,
no native build products. Command from clone root:

```sh
python3 tests/test_concurrent_create_observer.py
```

PASS: exact copied-suite restoration; unknown suite/rerun refusal; quiet default;
actual eight-thread case produces160 correct names/bytes,1124 valid observations,
20 completions each for open/write/exit per worker and one listdir; original
exceptions survive open/write/exit; failed writes close, failed operations do
not claim successful wr; an unfinished context exit is visible; missing/full
socket is nonblocking; malformed messages/retention bound; actual subprocess
suite PASS and native payload cleanup; SIGTERM collector cleanup. Original
hold hook produced expected `FAIL timeout after 15s` (first run16.251s including
termination/reaping), not a live reproduction. Final run16.247s also PASS, including quiet-default and SIGTERM cleanup checks.

Initial sandbox run reached socket bind and was denied EPERM; rerun with approved
native socket/subprocess access passed. TemporaryDirectory removes all local
payloads, prepared copies, sockets and output; no raw output committed. The
private source clone remains for review (about1GiB including full local Git history).
Canonical `sh scripts/rebuild-code-graph.sh` PASS:22430 nodes,93495 edges,
eight known-bug checks. Existing coverage gaps: protocol.h parse warning,
86 symbol-less inputs and2668 unresolved calls. Initial rebuild refused source
edits during extraction; the stable rerun passed. Initial graph test found the
new route lacked a paraphrase; implementation commit adds it. Final `python3 tests/test_code_graph.py`:13 tests PASS in80.216s;
paraphrase coverage4/22 is reported, not asserted. Generated42MB graph snapshots are validation products,
excluded from this compact change and restored locally after validation; parent
must rebuild the canonical graph after integration. No runtime proof is inferred.

Navigation side effect: an early graphify query, while the clone was completing,
updated the main checkout's `graphify-out/cache/last_query_stamp`. Other dirty
graph files were already present; no attempt was made to overwrite shared state.
No main source or shared ledger edits were made. All code/tests are private.

## Parent-only controlled EFS run (NOTRUN)

Parent must first review, allocate an isolated diagnostic fixture/client and
confirm exact source/binary identity, transport, mount options, feature flags,
quota, free-space/memory guards, lease and workload concurrency. Do not attach
this observer to the active24h run or change its services. Use the same deployed
5a0 source first; any later build is a separate comparison. One diagnostic case
creates at most160 files/160 payload bytes (filesystem metadata overhead extra).
Use a short private local socket path and local evidence directory outside the
mount; generated suites and results must stay outside Git. Example on the chosen
host, with `SRC`, `DIAG`, `MOUNT` set by the parent:

```sh
python3 "$SRC/scripts/soak/concurrent_create_observer.py" prepare \
  "$SRC/tests/posix/posix_suite.py" "$DIAG/observer"
# Terminal A: bounded25s collector; wait for READY before terminal B.
python3 "$SRC/scripts/soak/concurrent_create_observer.py" collect \
  "$DIAG/events.sock" "$DIAG/summary.json" --seconds 25
# Terminal B: exactly one case, original15s gate, suite owns its worker group.
EFS_CONCURRENT_OBSERVER_SOCKET="$DIAG/events.sock" \
python3 "$DIAG/observer/posix_suite.py" "$MOUNT" \
  --filter concurrent_creates_same_dir --jobs 1 --timeout-s 15 \
  --results "$DIAG/case.tsv"
```

Controller requirements: own the suite and all worker process groups in its
existing cgroup/service lifecycle, MemoryMax250M/swap0 and a bounded outer stop
budget (e.g.45s) covering cleanup. Collector is local-only and deliberately does
not launch or supervise a live workload. Its25s expiry does not stop the suite.
Do not use a bare shell timeout that kills only the suite leader. Preserve the
original suite's non-reaped-worker refusal, mark such a run incomplete, and
never remove payloads/mounts while any owned worker remains. On success the suite
removes its unique case tree; otherwise verify no owners before deleting only
that run's tree. Collector unlinks its socket on normal/SIGTERM exits; after
SIGKILL, owner verifies inactivity before removing a stale socket. Retain compact
manifest/TSV/summary with hashes; prune prepared copies and payloads after summary.

Interpretation/next gate: compare a single uninstrumented case on an equivalent
controlled fixture with the observed case, both15s. If timeout reproduces, use
per-worker last cumulative totals to choose the next internal diagnostic. If
context exit dominates, parent may use a dedicated client with existing bounded
CLOSE-PROF/internal counters; profile window/source identity must match this case.
Do not equate observer-ON PASS with release acceptance, or treat unrelated PUT,
fsync/admission or directory investigations as this case's fix. A scoped product
change needs distinguishing reproduction and its own regression plus uninstrumented
live acceptance. All live attribution and those acceptance gates remain NOTRUN.

## Parent review and integration

Reviewed implementation `49c88472a` and evidence `c9e249462` on devel base
`4280cd218`. Found and reproduced acceptance/retention of undeclared JSON fields.
Parent correction rejects every undeclared field and validates aggregates with
explicit checks (not removable Python assertions), bounds received/ignored
counters, checks dropped-count monotonicity and count/duration consistency.
The normal Makefile test target now invokes the observer regression.

Parent native macOS regression PASS: actual8x20 case,1124 events, error identity,
missing/full sockets, collector interruption cleanup, unexpected-field refusal
also under Python `-O`, bounded flood counters, and unchanged15s gate (injected
hold produced expected FAIL after16.126s including cleanup). Temporary native
fixtures removed. This is diagnostic validation, not a live timeout repair.
Linux execution and controlled EFS attribution remain NOTRUN for this revision.

## Linux native validation and portability correction

Linux efs3/Python3.13.13 initially failed the regression's assumption that500
unread Unix datagrams fill every host's socket queue. This was a test assumption,
not an EFS failure. Replaced that check with deterministic sendto EAGAIN injection;
real sockets remain exercised by the collector and actual suite subprocess tests.

The first corrected Linux run hit its private RLIMIT_AS256MiB while starting
threads (glibc arena reservations). Repeated with `MALLOC_ARENA_MAX=2` for the
native test process only, keeping RLIMIT_AS256MiB and the40s subprocess timeout.
PASS: actual8x20 case, parser/exception/backpressure controls, collector cleanup,
and original15s watchdog expected failure (16.092s including cleanup). Native
macOS corrected test also PASS (16.211s watchdog). This is not an EFS setting or
memory-guard change. No service or mount was changed.

Reproduce on a native Linux filesystem with the three source files below in
repository-relative positions: `ulimit -v 262144; MALLOC_ARENA_MAX=2 python3
 tests/test_concurrent_create_observer.py` (one command line). Parent invocation
used an allowlisted archive of only those files in an automatically removed
private temporary directory. All source copies, sockets and test payloads removed.
Input identities on base1273a4d26 plus the deterministic test correction:

- observer SHA256 `3ad495dcbb17b0087805db09991284aa8281cf2199fd5f1e5dca94ae58963e98`
- test SHA256 `fe6e67c102b2c15892051d101f46a28837dbb371b4820cbfcd2c6c12b0b06ee3`
- suite SHA256 `1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`

Compact receipt: active run's local `concurrent-create-linux-control.txt`.
Live EFS attribution and product fix remain OPEN/NOTRUN.
