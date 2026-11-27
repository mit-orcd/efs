# ENOMEM private adapter reuse — 2026-11-25

Purpose: continue the excluded launcher adapters using integrated contracts;
local compatibility and failure-path controls PASS. Linux execution, kernel
limits, normal unmount, global closure and privileged cleanup remain NOTRUN.
K170 remains separately OPEN/alpha-blocking with its natural IOR reproducer;
no launcher natural reproduction or old-soak cause attribution is claimed.
The soak remains `INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES`.

Tested implementation: `171096df2`, based on private `2c7552a7d`, with exact
integrated contract snapshot `e1a95378e` from shared `1f6578d58`. Parent confirmed
contracts unchanged on devel `49b09516ce45575356cf28db3bbf96a13fd2f4de`. The snapshot
is already-integrated dependency context, not a candidate for reimport. The adapter
increment alone removes duplicated plan/runtime/workload validators and routes all
consumers to the integrated modules. No shared branch modification or push.

New controls reproduced four failures before correction: expiry during preflight,
revocation/expired lease before claim, revocation before hierarchy writes, and
boolean-only closure acceptance. Admission is now rechecked before ownership and
hierarchy effects. The inner result can only be pending, never final PASS from a
boolean receipt. A real controller result feeds the integrated retirement validator;
a different invocation is refused, and partial startup or shutdown failure remains
FAIL after a valid outer closure. Incomplete inventory prevents staging/spawn.

Environment: local macOS arm64, Python 3, deterministic fixture driver and temporary
files; no Linux unit, mount, transport, server quota or privileged resource touched.
No product source, fixture quota or workload deadline changed. Original native
controls remain 32 MiB and eight capture threads; natural execution NOTRUN.

Reproduce from repository root (Python 3 and native compiler):

```sh
make test-enomem-diagnostic-local
python3 -O scripts/evidence/enomem-admission/test_campaign.py
python3 docs/gen-architecture-full.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

All 16 campaign tests PASS normally and optimized. The full local suite and
canonical documentation/graph receipts are retained in the external handoff after
final checks. Earlier failure receipt: this chat's `work/adapter-before-20261125.txt`;
final suite: `work/contracts-reuse-final-20261125.txt`. Fixtures remove only their
own temporary files. Generated graph/architecture output is verified then excluded;
parent regenerates against an accepted integration head. No remote activation,
new resource grant, soak restart or preserved-evidence pruning occurred.

Remaining qualification belongs to the parent: actual Linux full-client lifecycle,
complete tool/runtime identity, kernel resource enforcement, normal unmount,
independent host-global reference/namespace proof, matching outer retirement and
privilege-separated cleanup. Mock PASS does not satisfy those gates. Future work
must continue to reuse integrated contracts and leave shared integration to parent.
