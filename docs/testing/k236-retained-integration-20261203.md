# K236 retained-close integration, December 3

**NOT QUALIFIED. K236 remains open.** The private lifecycle candidate is
`63d42f2951a138b3b12ec0a973a2e7691e1193de`, tree `3fc1c87a852e9eb1ab8a780dca055bbccf41a432`, on
`agent/k236-lifecycle-integration-20261203`. Its parent is combined
`24e9f928b835f00e67db1bfbe2f8905cb6826e4f`, tree
`2008934b00a2b10f20344cea08e082d3e0e408eb`. This branch has not been merged
into devel. Focused Linux qualification passed on the docs checkpoint
`aa0f4e243f84db0afef91d9d7fc1091de6a8eda3`, tree
`c0908a940bebdcfb0d322c889f95e6b630615359`. The complete native suite is red;
sanitizer completion and final-source qualification remain pending.

The frozen `aa0f4e243` run (checks134) completed native execution on node9901:
**FAIL**, exit 1, 1042 entries, 20 failures, one host-limited NOTRUN
(`qualify_rdma_live`), 13 overruns, 1104 seconds. These are the worker's reported
original results; the sealed archive and complete manifests are still pending
coordinator audit. The worker reports equal source/ELF manifests and empty
native process/mount retirement. The prebuild/list audit admitted the previous
1041 logical entries plus K240, with no other list changes. Serial ASan/UBSan
and TSan use the same frozen source; their completion is not claimed here.

Seventeen failures concern stale wire/store expectations, extracted-fixture
adapters or registration of the separate lifecycle gates. The other failing
commands are grouped K188 held append, K225's unchanged held histories and
pump logging. Assertion successes also exceed limits in grow-a/grow-b, K131,
K231, K128, blocked stderr, W159 and K157; the original per-entry timings and
all thirteen overruns remain in checks134. None are waived as fixture drift.

Separate fixture follow-up `f85d8adb88a1ae4091650c61ce5c545411e5cff5`, tree
`31ed671c20b5bcf9015ecdf73e74a3a65cf94ae8`, updates positive raw HELLOs and
expected replies to 23. The protocol-zero decoder refusal and all workload,
fault, byte and timing assertions are unchanged. No production source, header
or Makefile changes. The existing declaration scanner also recognizes the
qualification mock's symbolic helper version only with its preceding header
check and matching real helper constant. On macOS, these commands pass:

```sh
python3 tests/test_live_protocol_version.py
python3 tests/test_declaration_gate_handler.py
git diff --check
```

The scanner reports 33 sites. Isolated checks of a missing header guard, stale
mock declaration, stale mock reply and stale helper constant each fail as
intended; all changed Python files parse. Linux raw-socket execution and final
complete-source qualification remain pending. The frozen aa0 failures are not
reclassified by this source-only fixture correction.

Follow-up `9b9ae3d867587a884c0abdff0905ef406706ae08`, tree
`168aebfcfdbfccd43b2d9e166eb38a986a3f494f`, also repairs extraction boundaries
and uses the actual current REPORT structures in two adapters. It updates two
membership diagnostic expectations to store 14 while keeping unsupported-store
refusals intact. The existing separate retained-lifecycle targets are now
registered in the recipe audit, which additionally requires all four mounted
histories plus actual-free and deliberate-cleanup commands. No native logical
command is removed, and these standalone gates remain required. Production
sources, headers and Makefile are identical to aa0. Local macOS checks pass:

```sh
python3 tests/test_open_retry_fairness.py
python3 tests/test_stop_dirty_drain.py
python3 tests/test_k122_report_loop.py
python3 tests/test_report_resolved_retry.py
python3 tests/test_make_test_recipe.py
git diff --check
```

Original assertions and compiler flags are retained. The starvation control
still fails its intended assertion. Linux membership and all seventeen focused
fixture reruns are pending after checks134 retirement; active sanitizer sources
are unchanged. The follow-up bundle SHA-256 is
`d5380d40449a1f3837426cc1a4cd7db145ebca541e494be3ab143c11f9a08812`.

## Scope and identities

The change combines the reviewed retained-close and shared-write error witnesses
from `8e831e3c55ab25367d5ba8535c65e5a17f2412e7` with the complete fixture cleanup
range `e6f5a53ad..f98587f3a22a8cc4d03ec9d04332daa9ef390c74`. The existing
publication-pin guards remain. Two merge conflicts were resolved by adding
reclaim notification after the existing successful pin check, and by preserving
the additive REAP_DONE/callback assertions after the original pin assertions.
The query-retry helper is byte-identical to the tested parent. The experimental
owner-resume protocol and K225 held-history replacements remain excluded.

This fresh-format candidate uses wire **23**, store **14**, and delegation row
version **3**, distinct from the private sources. Older peers/stores fail closed;
there is no compatibility or migration requirement. The inherited supported
Linux qualification uses the private libfuse 3.17.4 library, SHA-256
`715e80ee28ec9edbe6bd4c05f1e97998ed09516e485b3b72b30ccaf7153c8ffa`.

A final description may retain an exact unknown synchronous REPORT instead of
starting an extra voluntary surrender drain. It still returns EIO, preserves
dirty data and publication ownership, and performs the ordinary guarded lease
close. Real recall, later operations and stop retain their normal drainage.
Physical inode deletion adds an exact-generation durable recall witness in the
same batch. Local release requires that witness, zero descriptions, and a live,
exact **REJECTED** ticket; a generic STALE or RETIRED floor is insufficient.

For the narrow shared whole-chunk write history, the first implicit FLUSH may
return the previous EIO once, only after fresh identity, authority, ticket,
unchanged inode revision/content epoch and exact cached-image proofs. It does
not discard data, settle a ticket, release rights or report success. Later dup
closes, explicit fsync and other operations retain ordinary behavior. FUSE does
not expose the kernel dup-reference count; this is one use per description,
not a claim to identify its last kernel descriptor.

## Reproduction and required gates

On a freshly built candidate, with the repository's ordinary node9901 test
environment and the same system Python/private libfuse prerequisites:

```sh
make test-bins
make k122-retained-check
make k122-retained-cleanup-check
python3 tests/test_put_ticket_owner.py
python3 tests/test_client_memory.py
python3 tests/test_write_budget.py
python3 tests/test_k170_open_flush.py
python3 tests/test_flock_description_release.py
python3 tests/test_write_privileges.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

`k122-retained-check` includes real KV session/ticket tests, W155, K171, both
unlink orders and live/dead delayed REPORT histories. Each mounted case starts
a fresh three-member TCP cluster, with ordinary 128 KiB chunks and its original
fault/deadline checks. The cleanup target preserves a deliberate primary failure
and verifies actual local free after retention while the mount remains live.
Fixtures perform ordinary shutdown; verify all task-owned script argv/cwd,
executables, process groups and FUSE mounts have retired before the next stage.
Never touch protected `/data1/efs` services.

Also required: the protected one-copy shared T1 history and its historical
stamp-omission control; unchanged K102/K176/K90/K204; all 3/6-member TCP/RDMA
matrices and recovery/cancellation cases; full native/ASan/UBSan/TSan;
matched performance; clean D48. Preserve every command and original numerical
limit, including the audited floors of 1041/124/109 plus subsequent additions.
The original silent two-copy 74.605/70-second overrun remains recorded; dup and
explicit-sync supplemental durations are not substituted as passing 70-second
acceptance results. No test limit was raised.

## Evidence and remaining questions

The eight local extracted fixtures passed on macOS after the K171 adapter stopped
extracting an unrelated unused OPEN-unlink helper. Its original clang compile
failure is retained. The attempted native session/ticket build failed before
execution because macOS lacks glibc `fopencookie`; Linux execution remains owed.
The subsequent Linux session and ticket execution passed. Local logs and the
exact command/outcome manifest are outside Git under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/k236-integration-20261202/lifecycle-local`.

Isolated worker evidence is retained under
`~/efs-artifacts/k236-delegation-20261202/node9901`, with matching workspace
archives in `/Users/mike/Documents/Codex/2026-12-02/efs-k236-delegation-20261202/outputs`:

| Archive | Exact scope | SHA-256 |
| --- | --- | --- |
| checks123 | Earlier ee5 one-copy positive 44.858/70; stamp mutant fails OLD bytes; original missing fullwait prerequisite retained | `deafd00015b5776b9a05af20258f7cbad8ed2a3584a6c0cc1e847e0f18917753` |
| checks124 | 8cf one-copy 44.310/70 and intended stamp kill; supplemental sequential/concurrent dup and explicit-sync behavior, original setup failures retained | `9abab0e1849190f630840362bbb7411b7ac78b8fa04bfb366b5e68f9840f96df` |
| checks126 | 1d935 real cache/ticket/witness positives and three intended omission failures; corrected K102; f985 free after log offset and deliberate cleanup; original W155 Python count failure retained | `2ff7e6ff3323f81e3589843c6bf4d3de84324ab5c957a370284b64aba231be86` |
| checks128 | 8e831 corrected W155 count adapter PASS 0.595 s; original counts and separate close/shared counts all retained | `b248cea581b94970ef04cfbf71f12bc5d6d34f2a534d15abad50904ef60ffb12` |
| checks133 | Exact combined aa0 focused lifecycle, original K122 selectors, TCP/RDMA split/recovery and intended omission controls PASS | `24f9fbb1c805ea1731e25c96f308024e36309362ae7eb1b478817d9e3d3a02f2` |

### Combined Linux checkpoint

Checks133 ran serially on node9901, system Python 3.9.25 and the private
libfuse 3.17.4 above. The main clean source/tree and eight binary/library hashes
matched before and after; the manifest SHA-256 is
`27c12b81a7787c61db360a48d403d2f7df51347c8cf231952c2d794949c9c09e`.
The instrumented positive and historical stamp-omission arms each retained
their exact patches and separate equal before/after source/diff/ELF manifests.
All 45 stage retirement checks found no task-owned processes or mounts. The
41 zero exits and four intended assertion failures are distinct from the outer
driver's completion status.

| Command or group | Result / elapsed seconds |
| --- | --- |
| `make k122-retained-check` / `make k122-retained-cleanup-check` | PASS 141.602 / 37.600; both unlink orders, delayed dispatch after REAP_DONE with live/dead owner, deliberate primary error and actual local free before stop |
| `python3 tests/test_k122_late_report.py` with default, `two`, `delta`, `two-delta`, `control` | PASS 43.869 / 44.255 / 43.849 / 43.958 / 44.671, each below the unchanged 70-second limit |
| Original K102 / K90 / K176 full-store | PASS 4.667 / 6.133 / 59.724 |
| K204 pin / getattr / own-marks | PASS 4.545 / 0.616 / 9.849; own-marks below 15 seconds |
| K171 native / ASan / TSan extracted fixture | PASS 5.810 / 6.431 / 7.146; not the complete sanitizer suites |
| Split leaders, TCP 3/6 and mlx5_0 RDMA 3/6 | PASS 6.431 / 10.587 / 7.045 / 10.693 |
| Recovery, TCP 3/6 and mlx5_0 RDMA 3/6 | PASS 93.334 / 96.853 / 93.380 / 97.889 |
| Revision / content-epoch / one-use omissions | Each compiled, then failed its intended shared-error consumption assertion |
| Instrumented shared one-copy history | PASS 44.883/70; exact T1 remained ADMITTED before and after fresh-mounted X2, full 40-second extra-copy observation retained |
| Historical stamp omission on the same history | Intended failure 43.979: late REPORT restored OLD A bytes after verified B bytes |

Session, ticket, ticket-owner, client-memory and K176 extracted checks also
passed. The committed targets above reproduce lifecycle coverage; original
K122 selectors and the mounted matrix selectors are unchanged. The external
archive contains every invocation, exit, elapsed time, patch and retirement
receipt. The earlier silent two-copy overrun and supplemental dup/fsync
histories remain recorded independently.

**Open safety obligations:** whether a still-referenced delta ticket can become
locally DONE and then settle before exact rejected cleanup; and bounded
reclamation of durable home/mirror delegation rows. Existing whole/span probes
both had DONE=0, so they cannot establish the first exclusion. The durable
zero-grant rows still retain anti-replay revisions and must not be deleted
without a proven replacement. Performance gates remain red on earlier K236
sources while canonical d926 passes its matched control. D48 still lacks an
owner-managed quiet window. K225 held-history replacements await the separate
human coverage decision. These are not waived by focused successes.
