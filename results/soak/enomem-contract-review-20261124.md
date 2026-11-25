# ENOMEM launcher selective contract review — 2026-11-24

Purpose: integrate independently testable diagnostic preparation while keeping
unqualified executable lifecycle code out of devel. K170 remains OPEN; this is
not its product fix or a reproduction of the earlier soak failure.

Reviewed private head: `452e8426a0df708f27ab70c4ab887356eaef7f3b`, including
its excluded backend dependencies through `f291b444f611c231ba6b60afa5a45453fbdffd2b`.
Integration base: `d8c094684bf01f542f43590184a6bd84ac55c241`.
No whole private commit or backend dependency is merged.

Selected scope:
- `readiness.py`: local observation/identity validation and explicit NOT_READY.
- `namespace_proof.py`: pure mount-table alias projection; no procfs collection.
- `campaign_contract.py`: extracted deterministic plan, argv, build identity and
  runtime receipt validation from `campaign.py`, with local digest implementation.
  No campaign state machine or execution adapters are imported.
- `retirement.py`: supplied-record validation and finalization; imported runtime
  contract redirected to the nonexecuting module. It collects no observations
  and confers no deletion authority.
- `workload_result.py`: extracted read-only semantic validation, with review
  corrections described below; no workload execution entry point.
- Local controls and reproduction target `make test-enomem-contracts-local`.

Excluded: executable Campaign, supervisor entry, Linux driver/backend, cgroup
writes, process spawning/signalling, source staging, outer retirement collector,
privileged sealing/cleanup, plan deployment and private generated artifacts.
These remain in the open launcher chat. Local mocked tests do not establish
actual Linux behavior or a resource grant.

Review findings: original workload summary accepted string worker IDs, duplicate
JSON keys and a two-field coverage PASS row; malformed result shapes could raise;
regular-file opens could block on a FIFO. Fix `2c7552a7d934ab9304346ffe83310175c2750f7c` was reviewed and transplanted
into the read-only module, including its eight regression tests. The private
pre-fix run recorded eight failures and eleven errors, including both three-second
FIFO timeouts. Runtime nonce syntax is also checked in the extracted contract.

Reproduction (macOS, local Python, temporary small native files only; no cluster,
transport or mounted workload):

```sh
make test-enomem-contracts-local
python3 -O scripts/evidence/enomem-admission/test_campaign_contract.py
python3 -O scripts/evidence/enomem-admission/test_namespace_proof.py
python3 -O scripts/evidence/enomem-admission/test_retirement.py
python3 -O scripts/evidence/enomem-admission/test_workload_result.py
python3 docs/gen-architecture-full.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

`test_readiness.py` uses legacy assertions and is run normally, never counted as
optimized coverage. Temporary fixtures clean themselves; no soak data is touched.
Actual Linux build/full-client, systemd delegation, kernel limits, normal unmount,
global namespace/reference collection and privileged cleanup remain NOTRUN.
No activation, push, prune or soak restart. Stopped run retains
`INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES`.

Final results are recorded after verification below.

Test-wiring check initially failed: two previously integrated tests lacked
budget rows (`test_soak_roundtrip_phase_only.py`, `test_truncate_capture.py`).
Added the existing 30-second local-harness ceiling with Linux budget validation
explicitly owed; no deadline was increased. Both passed during the preceding
ready-diagnostics integration. `tests/test_tests_for.py` passed.

Selected implementation tested at `f68f55de5e3d2ee211bd49132bcca3b5e8e5015e`;
budget correction at `38324e5a7a72ba784ca56094a04dada00012e813`.
Local contract target PASS: 19 unittest methods normal and optimized, plus
normal-only readiness controls. Documentation checks PASS. Test recipe and
test-selection checks PASS after the recorded budget correction.
Canonical graph rebuild PASS (23767 nodes, 98167 edges); all 13 graph
regressions PASS. Graph limitations remain: partial protocol.h extraction,
90 files without symbols and 3087 unresolved calls. These are navigation
coverage gaps, not runtime qualification.
