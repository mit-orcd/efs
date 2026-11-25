# Coverage phase readiness — 2026-11-23

Purpose: recurring coverage-timeout attribution, original latency gate.
LOCAL_DIAGNOSTIC_READY; EFS reproduction NOTRUN; product cause OPEN.
This is diagnostic preparation, not a product fix or remote-launch qualification.
The stopped soak outcome is INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES.
Its final 11 rounds / 52 FAIL are not replacements for the separately retained
round-5 snapshot in [initial triage](coverage-timeouts-triage-20261123.md).

## Exact change and scope

Code commit `757d15c6f` on deployed-source baseline
`08f70f62955a95ab5f14741da3462d860d71c45a`, following evidence-only `975f74bbd`.
No native binary built or executed. Tests use macOS 27.2.1 arm64 / Python 3.15.2,
ordinary local temporary filesystem, buffered I/O, no EFS transport or cluster.
Roundtrip fixture: 30 four-byte files, serial jobs=1, original 15-second gate.

`tests/posix/posix_suite.py` now emits opt-in indexed markers for
`names_crazy_roundtrip`. The existing `_deep_phase` nonblocking transport and
worker/spawn identity are reused. Original loops, calls, assertions, payloads,
ordering, filename list and deadline remain; stripping marker expressions gives
an AST identical to the pinned original function. The marker index comes from
that existing filename list and does not transmit names or contents.

`scripts/soak/roundtrip_phase_only.py` reuses the shared bounded collector:
97 expected worker events plus one spawn event; maximum 128 retained records,
512 bytes/datagram, shared 4096-datagram receive cap. Output distinguishes
write-close, read-check, listdir, listdir-check, unlink and empty-list-check.
The read region includes its content assertion; the final empty-list region
includes BOTH original listdir calls and the assertion. No syscall boundary is
claimed. Missing events, counters, collector errors and order remain visible;
only adjacent identity-joined markers yield durations. The socket collector
owns no workload, process group, mount, lease or cleanup authority.

Navigate with `graphify explain harness`. A trial fifth harness question route
exceeded the repository's four-routes-per-component constraint and was removed;
the existing routes remain unchanged. Graph edges are navigation, not runtime evidence.

## Mtime/listing/roundtrip wiring contract for the future owner

This section is a design handoff, not executable launch authorization. No new
generic launcher or continuous-run mode was added. The ENOMEM owner's launcher
remains independently owned. `prepare_continuous.py` and the existing names
full-round mode must not be treated as ready single-case mtime/listing wiring.

| Exact selected case | Collector module | Suite deadline | Normal record expectation |
| --- | --- | --- | --- |
| mtime_monotonic_many_writes | scripts/soak/mtime_phase_only.py | 15s | 406 worker events + spawn |
| dir_readdir_listing | scripts/soak/listing_phase_only.py | 15s | 58 worker events + spawn |
| names_crazy_roundtrip | scripts/soak/roundtrip_phase_only.py | 15s | 97 worker events + spawn |

The parent must grant a fresh coverage allocation before any remote action.
Pin product source/binary hashes independently from diagnostic suite/collector
hashes, topology, mount, fixture quota and memory limits. Use one exact selected
case, jobs=1 and no timeout override; require a one-case result denominator.
Keep the uninstrumented baseline and diagnostic as separate uniquely named
attempts. Both retain original case failures. No retry-until-green policy.

Before spawn, the future launcher must verify its exact owned service/cgroup,
memory/runtime/stop limits, current-process membership and fresh lease. During
the run it must monitor lease/stop requests and its bounded lifetime. It must
contain suite workers, including workers that start their own sessions; killing
the suite process group alone is insufficient. Existing `run_suite` supports
`allow_continue`, but its process-group cleanup is not a substitute for cgroup
containment. Existing `diagnostic_containment.verify_current` is specialized to
one full-round unit naming scheme and 1500s runtime; do not copy that duration
as a single-case budget or relax its checks to make a new launcher fit.
`DiagnosticLease` likewise binds a specific manifest/root/90s guard contract;
reusing it requires matching ownership semantics, not merely a similar JSON file.

Only after authorization/containment checks should the owner enter the selected
Collector context and pass its `env` to the owned suite. The normal arm must have
no inherited diagnostic socket/profiler/PYTHONPATH. The diagnostic collector
already refuses conflicting inherited observers. Launch failure must close the
collector; timeout/revocation must preserve an incomplete attempt receipt and
start owned cancellation. Collect the summary in a finally path if initialization
succeeded. Never turn collector exit, a case-complete marker, or service exit0
into a PASS: independently parse the single-case suite result and record the
original 15s watchdog outcome. Runtime ceilings must allow bounded cleanup but
must not enlarge that acceptance deadline.

Closure is a separate verdict: verify the owned cgroup is empty and owned worker
processes are absent before pruning only that attempt's files. Collector context
exit proves socket/thread cleanup only. If a worker remains blocked in FUSE,
retain incomplete closure and notify the owner; no automatic shared mount reset,
kill of unrelated processes, or active/stopped soak mutation. Retain compact
phase summaries, source/build identities, bounds, result denominator and cleanup
receipt; remove generated payloads only with proven ownership.

Required future launcher regressions: refused launch on stale/mismatched lease,
manifest or cgroup; revocation before and during spawn; worker session escaping
the leader process group; TERM-ignoring child; missing/duplicate/wrong-case result;
collector/socket failure; observer loss/overflow; deadline timeout and explicit
post-exit emptiness. These launcher gates remain NOTRUN here, by design.
The local phase tests below qualify marker/collector behavior only.

## Local verification and reproduction

From the private clone, with Python 3 and temporary Unix sockets allowed:

```sh
python3 tests/test_soak_roundtrip_phase_only.py
python3 tests/test_soak_deep_phase_only.py
python3 tests/test_soak_mtime_phase_only.py
python3 tests/test_soak_listing_phase_only.py
python3 tests/test_soak_names_phase_only.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
make docs-check
```

Roundtrip: 7 PASS, including exact original-operation AST/default budget,
all native operations with and without observation, injected slow write/read/list/
unlink regions, write/unlink errors and incorrect read/list assertion failures,
identity/order/bounds/privacy controls, real socket transport and cleanup.
Real runner received 98 events with zero missing/invalid/overflow records.
Injected 30s write stall failed at original 15s (15.134s including cleanup),
last marker write-close-00 with no fabricated interval. Native payload and socket
removed. This is an intentional watchdog negative control, not EFS reproduction.

Raw local test logs stay ignored under `artifacts/coverage-owner/`; no payloads
retained. Additional regression, graph and documentation results are recorded
below. No remote transfer/test/allocation activation, shared
merge, push, deployment or soak restart occurred.

## External evidence reviewed

Read-only root `/Users/mike/Documents/Codex/artifacts/four-timeouts-20261122`:
`listing-timeout-round1-triage.json`, `truncate-round5-context.json`,
`truncate-round5-receipt.json`, `truncate-round5-attribution.json`.
The listing failure remains whole-case, not READDIR-attributed. The round5
truncate evidence identifies fixture-write ENOMEM before O_TRUNC; its cumulative
older EIO example must not be substituted for that occurrence. ENOMEM/EBUSY
remain with their assigned owners. Older synthetic mtime evidence cannot
attribute the VM incident. No current remote-ready coverage launcher exists.

## Final local validation

Shared collector regressions PASS: deep 12, mtime 6, listing 7, names-directory 6.
The 7 new roundtrip tests pass separately as recorded above. No inherited EFS
fixture was used. Test source is code commit `757d15c6f`; the route rollback and
containment documentation are `d48d71780` and do not change tested Python code.
Suite SHA256: `5d9fa56e87a5184ec1d151926d0abaa3c675c1dff6e9b423c864f6438cb29e1b`.
Roundtrip collector SHA256: `4d11c81ed9139f5de7306d7428d53de24b0b655bb2d88fc11d91b9be4cb11a69`.

Documentation check PASS after correcting two retained failed attempts: native
control script lacked a docs reference; the first reference was added to a
generated index and was moved to the hand-written testing guide. The initial
graph regression failed the new route paraphrase lookup, and a concurrent route
rollback made the loaded graph/source route counts differ. Final route set is
unchanged from baseline and the corrected rebuild/test is reported below.
Canonical rebuild PASS: 23043 nodes, 95735 edges, eight known-bug checks.
Known graph limitations remain: protocol.h partial parse at line391,89 code files
without extracted symbols,2871 unresolved calls. Generated graph snapshots are
not part of the handoff; integration must rebuild its own graph.

Corrected graph regressions: Ran 13 tests in 80.913s; PASS (OK).
Paraphrase coverage remains limited: 4/24 owners within ten nodes (reported, not asserted).

Retained local log SHA256:

- `roundtrip-readiness.log`: `b18bc6eab4fdb199118d573055da05fdb9d1417cc206de2189dcb398dc942707`.
- `readiness-regression.json`: `ac09461686a0bab98827f98dd8301968046676880daab9a174be69254c7ee41c`.
- `readiness-graph-tests.log`: `cafdb11a7526869eaee788a184efa85081f28337ac069322dec82e9f3f802406`.
- `readiness-graph-tests-corrected.log`: `2698826bac9335edb2e7d17ebd02e2b613d519465dfe2dbff64fc9056ec089dc`.
- `readiness-docs-final-verified.log`: `47fbb180956ac2dd45e1a3e122662f370b50cc23df60bca628d63d52d6077f20`.

All useful local marker/collector work is complete. Archive-ready handoff;
EFS reproduction and remote-launch qualification remain NOTRUN, causes OPEN.

## Selective integration qualification on current devel

Candidate source `1144ed54eb48505995e2053c4852ab52d78aadc0` is selectively
rebuilt on `23cdb52a6e5134e94881805c01a9fd1460c5a139`; the earlier sections
record historical handoff evidence, not tests of this candidate. Tests below
ran the identical candidate source bytes before its commit. No product binary
was built. macOS 27.2.1 arm64, Python 3.15.2, native temporary filesystem,
buffered I/O, serial jobs=1, no cluster/transport/mount service. Fixtures are
bounded by the original selected case; roundtrip uses 30 four-byte files.

The native roundtrip regression now fails explicitly on missing, invalid,
overflow, foreign-case or incomplete event capture. Native controls and both
roundtrip runner tests require exactly one selected/result case and the suite
completion marker. Original workload FAIL remains independent of observer
success; no assertion, deadline, denominator or error was relaxed. The shared
collector itself is reused unchanged. `tools/graphify/routes.json` is unchanged.

PASS: 7 roundtrip tests (15.790s), 12 deep, 6 mtime, 7 listing, 6 names tests.
Roundtrip native capture: 98 events, zero missing/invalid/overflow, complete
adjacent intervals. Deliberate 30s write stall: original 15s watchdog FAIL as
expected, 15.134s including cleanup, last marker `write-close-00`, no fabricated
interval. PASS: six native controls, each exactly 1/1 PASS and empty fixture
cleanup, with original 15s/75s deadlines. These are local diagnostic controls;
current-source EFS reproduction remains NOTRUN and natural causes remain OPEN.

Retained failed attempts: initial 7-test run had two socket-bind EPERM errors
from execution restrictions; permitted retry had two failures in the newly
added denominator assertion because it counted six TSV metadata lines as
case rows. Corrected checks exclude metadata and independently verify selected
case and completion; final run PASS. Neither failure is an EFS product defect.

Reproduce from this candidate using the commands above plus
`python3 scripts/evidence/coverage-timeouts/native-controls.py`. Temporary Unix
socket binding must be allowed. Every test deletes its native payload/socket;
no raw payload is retained. Logs remain ignored at
`artifacts/coverage-integration/` in the private clone
`/Users/mike/Documents/Codex/2026-11-23/efs-coverage-integration/outputs/efs-coverage`.
Log hashes (including unsuccessful attempts):

- `roundtrip.log`: `2b020d28f2122465f0ed6720e986bb372263b963682dab1b6017dd6042acd5dc`.
- `roundtrip-permitted.log`: `7536d19347f46da6945baff944e9496bd460a803e641375bba0f8d5875dc03ee`.
- `roundtrip-corrected.log`: `a5dd987e60a5398f486f18844cf1ed0d52d0892624a19d64251ac3079465c787`.
- `shared-results.json`: `0c2e5699be10c44a0a8768d129425a1769fbcc77705510b31b47a59ce32c8993`.
- `native-controls.json`: `702e88fe59f34bd4cfd9dea49293159f52061ecb8dbe9d96cfc86677d8248936`.
- `graph-build.log`: `d158c01c8237e81aa3b1d8d17fee8c2a52ced31a0c67314cee7bcc45d0d6f3a5`.

Canonical graph rebuild PASS: 23498 nodes, 97281 edges, eight known-bug
navigation checks. Graph regressions PASS: 13 tests in 82.010s. Preserved limits:
protocol.h partial parse at line 391, 89 files without symbols, 3022 unresolved
calls; paraphrase ownership 4/24 within ten nodes is reported, not asserted.
Initial docs-check FAIL required regenerated architecture pages after the
hand-written testing-guide addition; `python3 docs/gen-architecture-full.py`
then `make docs-check` PASS. Generated outputs were rebuilt locally against
this integration base, never copied from the old branch. Integration must
regenerate these snapshots again if its final source head differs.

Dependencies: existing deep collector and suite worker transport already on
base devel; no ENOMEM code dependency for local marker tests. ENOMEM owner
`01a20b64-0ea6-7a10-aaa7-553d145410c8` owns shared containment implementation.
The wiring contract above is unchanged: Collector is a context manager exposing
`env` and `result()` and owns only its socket/thread. It is not a launcher.
Interface coordination was sent to that owner and integration; an executable
coverage adapter and owner-only Linux qualification remain NOTRUN. No duplicate
generic launcher was introduced. Lease/cgroup/process closure and error/result
accounting remain independent fail-closed gates before any remote allocation.

No shared merge, push, remote diagnostics, disk/snapshot action, evidence pruning
or soak restart occurred. The parent retains allocation/deployment authority;
the integration chat alone owns shared devel merges.

- `graph-tests.log`: `7ea8f3b08a2f1110cdfdb047fc9b31aaee8c0e55f268a224e5fe19dc1a16c1ff`.
- `docs-check.log`: `ad24429e87f08669459f307439122aaebc46a5758f847a1631d5e44e785cc699`.
- `docs-check-regenerated.log`: `e78e86c92b1961a5d16a17e8282beb6a5a2e592b95a2a4a57696f4ded66a34b3`.
