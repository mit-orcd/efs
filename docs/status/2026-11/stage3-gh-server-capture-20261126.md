# Stage 3 G/H private server capture — November 26, 2026

Verdict: **PARTIAL tooling**. Local native controls PASS; live G/H, per-file
committed-round correlation and actual writer waits NOTRUN. No normal product
behavior change, remote execution, push, soak restart or performance claim.
This narrows the missing server producer in the
[measurement map](stage3-measurement-20261125.md), not the full H gap.

Base devel: `19bdc27db5ad9fa86ecfce9b14e4d32cb517590d`. Work is in a standalone
private clone under the owning chat, not shared devel. Canonical graph query and
`graphify explain harness/stage3`, `server/raft_host` and
`client/efs_fuse.writeback` preceded source inspection. Owner docs establish that
fsync kicks asynchronous settlement without waiting; server commits and server
verdict waits must not be presented as file attribution or writer rounds.

[Reproducer and future admitted commands](../../../scripts/evidence/stage3/gh/README.md),
[generator](../../../scripts/evidence/stage3/gh/prepare.py),
[bounded producer](../../../scripts/evidence/stage3/gh/capture.h),
[reducer](../../../scripts/evidence/stage3/gh/reduce.py), and
[controls](../../../tests/test_stage3_gh_capture.py).
The generated archive instruments real `host_apply`, `wprof_add` and
`host_wait_verdict`; normal sources are unmodified. Commits use group/index/term/tag;
phase windows remain separate/nonadditive; server waits preserve original returns.
Buffer overflow, contention loss, clock failure, incomplete shutdown, missing
records, conflicting identity and duplicate source instrumentation fail closed.
The source binding covers the complete archive and producer/generator bytes.

Local environment: macOS arm64, Apple clang, Python 3.15 and system Python 3.9.6;
no cluster, disks, mounts, TCP/RDMA or buffered/direct workload. Two native fixture
threads emit eight callbacks for four unique entries plus one server wait and
one phase sample. The 32-slot overflow control attempts 100 events. Real verdict
function source is separately compiled with stub dependencies to check success
and early-error return preservation. These are local controls, not a complete
host or daemon build. Eight tests PASS native and sanitizer/current-Python lanes
as recorded in the final source-bound evidence below.

Original failures retained: initial test command ran from the chat root (no test
file); initial C fixture macro substitution altered the `GH_SOURCE` identifier;
first generator double-application negative control failed until an explicit
already-instrumented guard was added. Review also identified and closed an
in-flight-finalization race with an atomic active-producer counter. No failure
was promoted to a live gate result.

Raw local evidence is outside Git under
`/Users/mike/Documents/Codex/2026-11-26/efs-stage3-gh-live-producer-20261126/work/validation/`.
No bulk runtime payloads are committed. The tests accept `GH_TEST_EVIDENCE` to
retain exact tested source commit/dirty state, per-file hashes, native binary and
generated-source hashes, compiler/build argv, platform and event streams; no
private capture is required to reproduce.

Remaining: complete Linux daemon build, source/build/roster-bound live capture,
observation overhead, scheduler traces, client create/admit/PUT/publish/settle/
close correlation, exact cross-RPC entry links, actual writer waits. The reducer intentionally emits null per-file/blocked-round
fields. No J queue changes and no K171/K172 deadline or K173 drain changes.
Frozen P1 three repetitions per topology (including 3/6/9), private A/B, affected
Stage2, K13/K14, K1, TSan, leader-change/slow-follower and P4 remain NOTRUN.
