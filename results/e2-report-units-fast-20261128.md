# E2 REPORT unit-shaping fast path

Purpose: efficiency finding E2, `report_units_shape` in client/write. PASS for
local extracted-C regression and negative controls; full Linux/client/SAN and
shared-host workload qualification NOTRUN here (parent integration gate).

Tested source: f02a7ccc5e3eaf865816905e155bf0cf9d1c8ddc, based on devel
199f48cd0b28ff02355fcb9e4519aca3c6ee5676. Binary identity: temporary C harness
compiled directly from that source plus production progress.c using `cc
-std=gnu11 -D_GNU_SOURCE -Wall -Wextra -Werror -Wno-unused-function -pthread`;
the sanitizer run adds address,undefined and frame pointers. Darwin arm64,
Apple command-line compiler, Python 3.15. No cluster, transport, I/O mode,
quota or persistent fixture; mocked landed/cache state (128 entries), four
report records, and one concurrent writer thread.

Reproduce from the repository root with cc and Python 3 available:

```
python3 tests/test_report_units_fast.py
EFS_TEST_SANITIZE=1 python3 tests/test_report_units_fast.py
python3 scripts/evidence/e2/report_units_mutants.py
python3 tests/test_pub_units.py
python3 tests/test_k171_unit_gate.py
python3 tests/test_k188_written_end.py
python3 tests/test_refit_test_budgets.py
git diff --check
```

All commands PASS locally. Test binaries/sources and mutant files use temporary
directories removed on exit; no remote jobs or runtime stores are created.
The new test is registered in Makefile and tests/budgets.tsv with a 30-second
ceiling. Its binary deadline is 10 seconds (50 under sanitizers).

The unchanged baseline is rejected: no-unit shaping makes four allocations,
one qsort call and two memcpy calls. The fixed source makes zero of each,
including with a prepared empty inode row and an unrelated live unit; injected
allocation failure cannot fail this path. Record bytes except UNIT_NEXT and
all sequence values/order survive. The applicable-unit path still reports
NOMEM without replacing caller arrays/count, retains gates while a unit is
held, and drops them when whole. Existing unit tests cover framing, merge,
retirement and sequence association.

The deterministic writer test registers a real multi-chunk writer on another
thread immediately before the shaping mutex acquisition, joins it, then lets
shaping take the mutex. Both records must be held. A mutant moving the inode
row read before mutex acquisition is rejected at that exact assertion. No
sleeps or production hooks/toggles are added.

Race argument: the no-unit decision, UNIT_NEXT clearing and gate removal share
g_unit_mu with unit creation. Writers registering first are observed; writers
registering afterward belong to the later REPORT, just as writers acquiring
the mutex after the original shaping pass. Any report inode with spans takes
the old path (including idle-span retirement), which reacquires g_unit_mu
and re-reads state. No cache/put lock is acquired by the precheck, preserving
g_unit_mu before those locks. Empty reports retain the original immediate
return. Allocation/realloc policy on the full path is unchanged.

Limitations: the full path adds an inode-row precheck and mutex acquisition;
no throughput/latency claim is made. Graphify explain client/write selected
the component; combined graph regeneration/test_code_graph is deferred to
the parent after integration. No generated graph output is committed.

Combined-source qualification and reproduction at
`f01db61654a60542b88ac21a830b2907fb656647` are recorded in the
[four-finding integration review](../docs/evidence/2026-11-28-efficiency-review.md). The historical local verdict
and source identity above remain unchanged.
