# Stage 3 G/H private server capture — November 26, 2026

Historical verdict at this step: **PARTIAL tooling**. The
[November 27 continuation](stage3-h-correlation-20261127.md) adds the missing
client/file and writer-wait instrumentation; live gates remain NOTRUN. Local native controls PASS; live G/H, per-file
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

## Final local source-bound evidence

Tested implementation commit `66c1e33deb4f815e66df27c266b2e9db0dbb87ea`,
`source_dirty=false` in each final capture. All eight cases PASS in native,
ASan+UBSan and Python 3.9 lanes (0.370/0.413/0.441 s; test duration only).
Apple clang 21.0.0; macOS 27.2.1 arm64. Exact argv, complete compiler version,
generated C hash and per-file source SHA-256 are in each `metadata.json`.

| Evidence directory | Native fixture binary SHA-256 | Metadata SHA-256 |
| --- | --- | --- |
| `final-native` | `ced35b046890abc881efcd1c8d21177c2f5c20e02070b354279423df32dfd582` | `d4906fa942b63541af849df6a0d1aeb9db2a342f5b705d017061d1304687d486` |
| `final-sanitizer` | `ec6ef11583dc9e22c6a3de133df3d8c3e069c84a60dc004144c5f1cba10cbb67` | `b971bb22366cb1665d38efd0f18c1c0347a5d6c67865b3eb1f2c6c73bbf38799` |
| `final-python39` | `98cce4bfa1657ad19dc937a3a5b8efcda8700007ebdb66590c05f79818226f9b` | `096793c31445241af48a63ff4fbf06a89acf001582b63b53a985b25d4e397660` |

Archive preparation PASS with no build or execution: `prepare-final.json`,
source binding `1ffab68fc6fb7ad0fefce03e50975397cebb0676fe2829806eb4599f49629264`,
instrumented host SHA-256
`3d9f2c48b22f14e7f75a1f742790bac1aaaeb1df0ff34f07d26394c77e992a76`.
An earlier preparation attempt correctly refused dirty tracked source: concurrent
graph tests changed their query-cache stamp (`prepare-stderr.txt`). Earlier
`clean-*` metadata honestly records `source_dirty=true`; those are not the final
clean captures. After graph completion the incidental cache stamp was restored,
and final captures/preparation succeeded. No failure logs were replaced.

Existing Stage3 fixture nine cases PASS. Full `make docs-check`, catalogue
selector/tests and TMPDIR hygiene PASS. Initial docs-check failed on generated
architecture copies after the status index changed; the repository generator
updated them and the full gate passed. Canonical graph rebuild PASS: 24,541
nodes, 100,782 edges, eight known-bug navigation checks; graph tests 13 PASS,
community labels four PASS. Coverage gaps remain: protocol-header parse warning,
90 symbol-free files, 3,263 unresolved calls; graph links are not runtime proof.

The generated private archive was used only to verify preparation, then pruned
as reproducible bulk; `validation/PRUNED.txt` records the removal. Exact manifest
and concise logs remain. Full-file H and production execution remain NOTRUN.
