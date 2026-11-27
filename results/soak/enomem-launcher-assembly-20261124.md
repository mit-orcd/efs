# ENOMEM launcher assembly — local implementation, 2026-11-24

## Verdict

Local assembly/control tests PASS. Actual Linux/full-client lifecycle, kernel
enforcement, normal unmount, host-global closure and root cleanup remain NOTRUN.
Natural ENOMEM/EBUSY causes OPEN; no product behavior changed. Execution is not
ready or authorized. Soak remains `INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES`.
No remote command, activation, resource deployment, push, restart or preserved
soak pruning occurred. No new resource grant exists.

Base integrated devel `9bbf68382b410d2f4f3b074b210df737efcf0a9a`; private prior
launcher dependency `f291b444f611c231ba6b60afa5a45453fbdffd2b`. New implementation:
`e3495655c` campaign/build/namespace/outer-retirement assembly; `b48c4a7d8` separate
sealed-store cleanup and test target; `f38700949` inherited cleanup deadline;
`bc44e2a77` preserves owned-descendant cleanup after direct-child stop failure.
The new patch depends on the private, previously excluded launcher primitives;
this is not a request for a wholesale backend merge. Already integrated capture
changes are not reimported. No generated graph/architecture overwrites are proposed.

## Implemented locally

[Implementation guide](../../scripts/evidence/enomem-admission/README.md) describes
interfaces, fixed commands, exact guard placement and limitations. The campaign
now connects source staging, diagnostic generation, source/build/binary identity,
3-node/2-client hierarchy, workload semantics, client capture, normal shutdown,
namespace aliases and outer-unit retirement. Pre-start and staging lease checks
cover build/input work. Inner success is only `PENDING_OUTER_RETIREMENT`; a matching
independent outer receipt is required for final acceptance. A clean shutdown never
erases an earlier failure. No lazy/forced-unmount fallback exists.

Cleanup is separately privilege-separated and remains unactivated. A new nonce
owner root and exact owner record are required. Root-only sealing plus a second
global proof prevents the fixture UID from replacing entries after proof; pinned
openat2 traversal rejects mount crossings, symlinks and hardlinks. It touches only
new synthetic stores, retains all evidence, and inherits the original campaign
deadline. An unprivileged caller, privileged fixture or missing proof refuses it.
Tests simulate ownership transitions; they do not execute real chown or Linux
cleanup. A failed check retains data, potentially sealed for parent review.

## Exact local reproduction

Environment: macOS 27.2.1 arm64, Python 3, Apple clang 21.0.0 for native capture
fixtures. No cluster/mounts/transport/direct I/O/server quota/real cgroup/root
collector exercised. Native pool fixture still uses 32 MiB and eight concurrent
capture threads; phase tests use deterministic in-memory drivers, procfs-shaped
files and private temporary artifacts. No generated raw payload is retained.

```sh
make test-enomem-diagnostic-local
for suite in capture campaign artifacts workload_result linux_campaign namespace_proof retirement outer_retirement supervisor pinned_cleanup inventory containment linux_backend; do
  python3 -O scripts/evidence/enomem-admission/test_${suite}.py || exit 1
done
python3 docs/gen-architecture-full.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

The tested optimized procedure runs each unittest file separately under a
30-second subprocess bound, excluding the three legacy script-style files
`test_discriminator.py`, `test_readiness.py`, `test_workload.py`; those run normally
through the Makefile target. Do not treat optimized execution of Python assertions
in legacy scripts as validation. Exact invocation receipts are retained in this
chat's external `work/assembly-final-optimized.json` and `assembly-final-optimized-*.txt` logs.

Local result: all 68 unittest controls pass normally/optimized (13 suites), plus
28 current-owner native cases, BUSY starvation/overflow controls, legacy readiness
and workload controls. The cleanup deadline follow-up passed its five controls
normally/optimized. The final current-source target and graph/docs receipts are
recorded in the external handoff. Temporary fixtures clean only their own local
files; real root ownership and Linux operations are NOTRUN.

Key refusal controls include partial starts, revoked leases, wrong runtime limits,
source mode/content drift, missing helpers, replaced capture inodes, workload exit
zero with failed JSON, missing/duplicate coverage rows, unknown/replaced mounts,
forced shutdown failures, false closure flags, cross-campaign receipts, namespace
aliases/detached references, missing host proof, changed sealed entries and failed
second closure. Metadata-only test logs remain outside Git under this chat's
`work/`; no private capture is required to reproduce the tests.

## Remaining qualification and authority

The code is locally implemented; Linux behavior has not been established by these
controls. Complete external toolchain/runtime identity and actual privileged
host visibility must be proven on the admitted target. Normal unmount, descendant
retirement, openat2 behavior, seal/ref-scan races and inherited kernel/resource
bounds need real Linux qualification before readiness. Root cleanup requires its
own explicit parent admission within remaining campaign bounds; it does not follow
from the held reservation or this patch. Parent owns allocation/deployment and
shared integration review. Rebuild graph/docs against the accepted integration head.
