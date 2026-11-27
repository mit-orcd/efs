# P3-J private leader-window producer — November 26, 2026

Historical handoff below; see [November 27 Linux results](p3j-linux-live-20261127.md) for subsequent scoped live execution.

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

## Final source-bound capture — November 27, 2026

All three final runs tested clean source `cf284e5d425c0377c817e20d0444cf1beb676254`
(`source_dirty=false`). Compiler: `Apple clang version 21.0.0 (clang-2100.3.34.2)`;
platform: `macOS-27.2.1-arm64-arm-64bit-Mach-O`. Commands are the README controls with
output directories `work/evidence/final-native`, `final-asan` and `final-tsan`.
Each `result.json` retains argv, complete source hashes, generated-core/fixture
hashes, binary hashes and exact stream hashes; no payload is committed.

| Lane | Recorder binary SHA-256 | Generated-core binary SHA-256 |
| --- | --- | --- |
| Native | `f988e352872cc26cdb1cdbd2e6fa58ddc5aae6e22afb92b5b322b920daa18b43` | `964c4a8e2eb06b9d906ab70bcca6bc851cc03d092eaee46259b9497991bf4bd4` |
| ASan+UBSan | `605c0c996887ed37a5d667c51baad2c38dd6e5b7c67ad49219cd1f43fb37d682` | `6982e00b59eb3fd392bab817bde50c904b9f9a48b43c1aaea29f2e27e71069b2` |
| TSan | `eff727cbef7fb62a9be0fe7e728099bf85f6d6d481e721e5add762333d80ee6d` | `b3880b97cd856315369ccfd92aa7ef3b5e5f082d4166fe2518efff765b5610f6` |

Result-manifest SHA-256:

- `final-native/result.json`: `001a3ccaac3da923a8c2c356ea70556074938e0757565d4779e2b05c16a04075`.
- `final-asan/result.json`: `9ee45d732dd697e842d5d771ccd43333ef56a5ceb00cddd258e57820ae854c91`.
- `final-tsan/result.json`: `57eb6c413118227c4e0dee0cd23b6fc0f5323ac69e718201b5c74cc0cf8c5659`.

Final private clone materialization PASS (no daemon built or launched):
source token `30c0431695a7fc9b1f209a1183044c773159787f64024b1baf78627a1cdac62c`.
Generated host SHA-256 `2d2090d8e19ba4c632041bd4d4f708dee42e50c0950fb3ae9eb6d3475de94dbe`;
generated core SHA-256 `a0d446c202f77440bfe1fed52b394da9fcbd5a18929b33db6774803f84ff04e7`.
The final 16-test native suite PASS in 0.486 s; elapsed time is control execution,
not a performance result. Shared devel integration remains the parent owner's task.
