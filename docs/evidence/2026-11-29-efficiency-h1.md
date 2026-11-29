# H1 whole-image snapshot collector growth

PASS for the local boundary regression in [H1](2026-11-29-efficiency-followup.md).
`col_grow_a` refuses a doubling above `UINT32_MAX / 2` with `EFS_ERR_NOMEM`
before integer wrap or allocation. Existing caller error propagation is preserved;
no limits, timeouts, API formats or streaming fallbacks change.

Tested source: base `08e7fd97ef0e098b537223c1547d1f96cd27dc26` plus this change.
The tested `src/kv/kv_snap.c` SHA-256 is
`7e1b7e4afdfe80b0b2cccae72e445bb031c096ca91e5118c901176dc06a223d1`;
the regression SHA-256 is
`60eb8c8af93c32f50208e9812cb7baf9a84b01001da2f2f2a88a6586b9838420`.
Binary identity: temporary C11 `-O0 -g -Wall -Wextra -Werror` fixtures compiled
from the actual collector struct and helper, using Apple clang 21.0.0
(clang-2100.4.1.1), macOS Darwin 27.2.0 arm64 and Python 3.15.2.
One sequential process, no EFS cluster, daemons, transport, I/O mode or stores.
The allocator stub owns only 16 KiB and rejects larger requests. Synthetic
`alen == acap == 0x80000000`, add one, must return explicit failure without
calling the allocator; another case reaches this boundary from capacity 4096.
Controls verify initial allocation, normal doubling, no growth and allocation
failure retaining the pointer/capacity. The existing 0.5-second diagnostic
boundary deadline is unchanged; subprocess cleanup kills and waits on timeout.

Reproduce from the checkout with Python 3 and a C11 compiler:

```sh
python3 tests/test_kv_snap_growth.py
EFS_TEST_SANITIZE=1 python3 tests/test_kv_snap_growth.py
EFS_TEST_TSAN=1 python3 tests/test_kv_snap_growth.py
python3 -m py_compile tests/test_kv_snap_growth.py
git diff --check
```

`sanitize_env.cflags()` instruments the compiled C and `wrap()` supports the
existing memcheck runner. Temporary executables and C files are automatically
removed. Python source uses Python 3.9-compatible syntax; host 3.9 execution
remains a coordinator gate.

| Check | Result / exit |
| --- | --- |
| Fixed normal/failure/boundary controls | PASS / 0 |
| Baseline helper from base commit, same test | Expected FAIL / 1, boundary child exceeds 0.5 seconds |
| Mutant reversing guard `>` to `<`, same test | Killed / 1, normal doubling assertion aborts |
| ASan + UBSan fixture | PASS / 0 |
| TSan fixture | PASS / 0 |
| Python compilation, diff whitespace | PASS / 0 |
| Linux group import, streaming import, full suite/integration | NOTRUN locally; coordinator gates |

For the negative controls, save the fixed product file, replace it with
`git show 08e7fd97ef0e098b537223c1547d1f96cd27dc26:src/kv/kv_snap.c`
for baseline or replace the new guard's `>` with `<` for the mutant, run the
same regression, and restore the saved fixed file in a `finally` block.
No timeout increases or large allocations are necessary.

Raw text logs: `/tmp/efs-h1-20261129/{fixed,baseline,mutant,asan,tsan}.log`.
Baseline log SHA-256:
`f0639113da6fd3f57c82d4972412617c3c99ca877a03f69cd4ed4796000139a3`.
The optional whole-image API currently has only test callers according to the
review's source search; this synthetic arithmetic reproduction does not claim
a live production hang or measured performance benefit. Full EFS builds need
Linux (`fopencookie` is unavailable on this Mac). The coordinator owns test
registration/budget and graph updates.

## Parent integration follow-up

The [combined qualification](2026-11-29-efficiency-fixes2.md) records the later
Linux native/sanitizer results, exact source identities, corrected rerun and
remaining scope limits. The local NOTRUN statements above describe this original
handback, not the final combined result. Raw authoring text formerly in temporary
paths is retained under the coordinator workspace
`outputs/efficiency-fixes2-20261129/agent-evidence/h1/`; see the combined
page for its absolute root and cleanup status.
