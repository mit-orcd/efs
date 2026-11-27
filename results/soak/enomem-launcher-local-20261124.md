# ENOMEM launcher local follow-up — 2026-11-24

## Verdict

Local refusal/ownership controls PASS. Complete admitted launcher, Linux lifecycle,
full-client mounted capture and natural ENOMEM reproduction remain NOTRUN/OPEN.
Execution remains disabled. This is preparation for the ENOMEM soak diagnostic
gate, not a product fix. The run remains
`INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES`; no restart or pruning is authorized.

Reviewed integration scope: [ready integration](ready-integration-20261124.md).
Private base `9bbf68382b410d2f4f3b074b210df737efcf0a9a`. Previously excluded launcher
code was replayed only in the private clone as `3bfc0f272` and `100bdabcd`, with
additive Makefile resolution retaining the integrated unlock target. None of this
is a request to merge the old unqualified launcher branch wholesale.

Tested correction `56ed4bb09`:

- A missing/replaced child cgroup now closes its temporary duplicated descriptor.
- Missing user-process exe/cwd is incomplete inventory; only an identified Linux
  kernel task gets the missing-link exception.
- Process, descriptor, namespace, mountinfo and elapsed-time limits bound inventory;
  exhaustion is refused, not classified as absence. Blocking syscall latency still
  requires an independently enforced supervisor deadline.
- Exit between poll and pidfd signal is handled only after observing child exit;
  failure to signal a still-live child remains an error.
- Lease and aggregate deadline are checked before starting build and workload,
  preventing a revoked lease from authorizing the next phase.

## Local validation

Environment: macOS 27.2.1 arm64; Python 3, Apple clang 21.0.0 for inherited native
capture controls. No Linux kernel, cluster, mount, transport, direct I/O, quota or
real cgroup exercised. Backend tests use descriptor-relative local temporary
folders and syscall mocks. Inventory tests use small synthetic procfs records;
no raw payloads or remote captures are needed. Per-test wrapper bound: 15 seconds.

```sh
make test-enomem-diagnostic-local
python3 -O scripts/evidence/enomem-admission/test_linux_backend.py
python3 -O scripts/evidence/enomem-admission/test_inventory.py
python3 -O scripts/evidence/enomem-admission/test_containment.py
python3 docs/gen-architecture-full.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

PASS: 6 backend error-path/order, 7 inventory, 7 containment tests, both normal and
optimized Python; inherited 28 actual-owner cases, BUSY/overflow controls, two
native producer-binding tests, readiness and workload controls. The three new
test suites were also run against pre-correction `100bdabcd`: all failed as
expected; before/after output is retained outside Git in this chat's `work/`
(`launcher-before-*.txt`, `launcher-after-optimized-*.txt`,
`launcher-negative-controls.json`, `launcher-controls-20261124.txt`). Temporary
fixtures were removed by their own contexts. Two additional mocked spawn controls verify stopped-child attachment and identity
handshake precede resume, and refused attachment kills only the simulated owned
child without resuming it. No real fork/kill/pidfd call occurs in these controls.
No Linux build or binary exists for
this candidate; native capture fixture hashes are printed in the retained local
target log. Initial docs-check refused the expanded README as orphaned; a direct guide link
was added. Graph/docs final results are recorded in the external receipt.

## Scope and remaining gates

[Implementation guide](../../scripts/evidence/enomem-admission/README.md).
The scanner always reports `closure_proved=false`. Complete admitted supervisor
assembly, immutable input/toolchain/runtime identity, kernel runtime enforcement,
three-node/two-client orchestration, continuous build/input/storage accounting,
lease interruption, bounded normal unmount, alias-complete all-user/all-namespace
retirement, and safe pinned synthetic cleanup remain incomplete or unqualified.
No evidence is pruned. Local mocks cannot close these gates.

Parent chat owns coordination and deployment; former integration chat is unavailable.
Qualified pieces must be selected against the parent's current integration head.
Remote resource admission, activation, push and VM soak restart are prohibited.
