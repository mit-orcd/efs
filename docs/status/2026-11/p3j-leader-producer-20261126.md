# P3-J private leader-window producer — November 26, 2026

Verdict: local recorder, generated-core and adapter compile controls PASS;
production-host execution and Stage 3 acceptance NOTRUN. Purpose: fill P3-J's
private instrumentation implementation gap recorded in
[measurement preparation](stage3-measurement-20261125.md), without promoting
synthetic windows or core fixtures to a real leader workload measurement.
P1 frozen baseline, real private optimization A/B, affected Stage 2 (K13/K14),
Linux, transport, host concurrency/leader-change and performance gates remain
NOTRUN. Soak remains stopped. No push or remote run.

Base: `19bdc27db5ad9fa86ecfce9b14e4d32cb517590d`, self-contained clone under this
chat's `work/efs`; no shared checkout edited. Normal product `src/` and public
headers are unchanged. Makefile changes only wire the local test. The
[private producer and complete reproduction contract](../../../scripts/evidence/p3j/private/README.md)
materialize exact checked instrumentation into a new clone. Parent integration
should select tooling/tests/docs only; generated private source is not a normal
product patch. Source/build identities for final controls are recorded below.

## Implemented boundary and limitations

Actual host submit arrival, proposal-path readiness, the two actual Raft
proposal call boundaries, final request outcome/leader view, and real apply-wait
deadlines/extensions/timeouts are instrumented. Window open/member/close records
identify an explicit ready cohort of a group/leader/term. Existing analyzer
partitions session/epoch and caps at 32. Refused, uncommitted or leader-changed
attempts cannot become modeled batching opportunities. Request/proposal IDs are
unique; retries preserve full ticket identity and encoded-ticket hashes.

The private Raft-core hook sees committed-entry reads before config/no-op/host
apply dispatch. Final core cursors require a complete observed committed prefix;
apply retries deduplicate, and snapshot/restore skips or undrained tails refuse
analysis. This is broader than the old host-only opaque-tag fixture, but still
needs real host execution before a live measurement claim. One daemon's stream
is not a cluster-wide or phase-aligned result. No WAL adjacency or client RPC
inference is used.

The denominator is deduplicated admitted logical object bytes
`2 * fragment_len`, for successful leader-local requests with an observed local
committed proposal. Zero-delta full-object tickets therefore still contribute
bytes. This is explicitly not IOR/user-write bytes. Existing batch masks control
per-ticket accounting. Successful outcomes without local commit evidence are
reported separately. All entry kinds count in the observed prefix; zero bytes
give null ratios. No G/H per-file/phase producer or admission optimization.

Storage is fixed: 8,192 records of 768 bytes and 256 request slots; no hot-path
output or allocation. A bounded scan and private mutex add observation overhead
that is unmeasured and disqualifies this build from P1 performance comparison.
Only graceful exit writes the exclusive PID-named capture; terminal/loss/active
counts and final core cursors are mandatory. The collector rejects overflow,
lost/reordered/duplicate records, conflicting identities and unfinished state.

## Local evidence

macOS arm64, Apple clang, memory-only controls: no FUSE, disk workload, transport,
daemon or remote host. Two recorder threads test serialization and simultaneous
ready cohort membership. The generated real core runs three synchronous
in-memory peers in one process. The adapter compiles against real headers with a
minimal enclosing host layout, not the full Linux-only host translation unit.

Sixteen tests PASS native (Python 3.15 and 3.9.6) and ASan+UBSan.
The same native recorder/core controls also PASS with TSan; real host TSan
remains NOTRUN. Recorder controls cover singleton,
existing batch, duplicate retry, timeout, changed term, refusal before and at
proposal, not-yet-ready arrivals, concurrent ready arrivals, 32-ticket model
partition, all-kind census, record/slot overflow and every-record deletion.
Core control: four accepted proposals, three committed opaque command tags
(39/90/91), one election no-op and one uncommitted no-quorum proposal. Its
admitted-byte denominator is zero: opaque tags do not prove ticket admission.

Original failures retained, not converted into passes:

- First negative test FAIL: changing the term of a single commit could describe
  replacement of an uncommitted index, so it correctly did not raise. The test
  now conflicts with a previously observed committed identity.
- First core control compile FAIL: missing `assert.h` and wrong memory-store
  free function name. Second compile FAIL: unused inherited fixture failure
  counter under `-Werror`. Both corrected; original compiler output retained.

Raw output (outside Git):
`/Users/mike/Documents/Codex/2026-11-26/efs-stage3-j-leader-windows-20261126/work/evidence/`.
`initial-negative-test.txt` is a transcription of the original first failure
(the tool transcript retains its output); `first-core/` and `second-core/`
retain exact compiler failures; later directories retain successful controls.
No raw payloads or build trees are committed. Scratch control builds clean up
on exit; generated private smoke clones remain local and unused by any daemon.

Reproduce via the linked README and committed control runner; each compile is
bounded to 60 s and each case to 15 s. Future Linux build is two jobs with a
600 s deadline. The future diagnostic P1 command is deliberately tiny and not a
baseline: 3 members, 1 repetition, 2 ranks, 1 mount, 2 MiB easy blocks, one hard
segment, 1 GiB quota, 60 s startup and 30 s per phase. Even that may overflow;
keep the refusal. Frozen untraced 3/6/9-member P1 repetitions and unchanged-workload
A/B remain separate coordinator gates. No resource grant, cluster launch,
process cleanup, soak restart or performance acceptance is supplied here.

## Source map and navigation validation

Reproducer sources: [materializer](../../../scripts/evidence/p3j/private/instrument.py),
[Linux build recorder](../../../scripts/evidence/p3j/private/build.py),
[recorder](../../../scripts/evidence/p3j/private/recorder.h),
[host adapter](../../../scripts/evidence/p3j/private/host_adapter.h),
[reducer](../../../scripts/evidence/p3j/private/reduce.py),
[control runner](../../../scripts/evidence/p3j/private/control.py),
[recorder control](../../../scripts/evidence/p3j/private/control.c),
[core control](../../../scripts/evidence/p3j/private/core_control.c), and
[adapter compile control](../../../scripts/evidence/p3j/private/adapter_compile.c).
Initial tracked-file documentation check FAIL reported these nine orphan script
references; direct links resolve them. The earlier untracked-file check did not
see the new files. Graph query preceded owner/source inspection; the initial
wording missed the host owner, so a dedicated route/paraphrase was added.
Canonical graph edges remain navigation, never runtime proof.

Canonical graph rebuild PASS: 24,584 nodes, 100,935 edges and eight known-bug
navigation checks. Thirteen graph tests and four community-label tests PASS.
Coverage gaps remain: protocol-header parse warning, 91 symbol-free source
files and 3,270 unresolved calls. Test recipe/catalogue, TMPDIR hygiene,
tracked-file documentation links, existing nine Stage3 fixture tests and seven
existing synthetic window cases PASS. No gap is promoted to runtime coverage.
