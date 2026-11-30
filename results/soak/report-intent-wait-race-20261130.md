# REPORT intent-wait race, 2026-11-30

Purpose: remove a demonstrated avoidable wait from K165 REPORT retry after an exclusive intent clears. PASS for the deterministic regression and affected local gates. The historical Windows 500-file timeout and observed REPORT98ms remain unattributed; no host deployment or live latency claim.

Source: base d44db8c72d15dc319ec78604a2112523b72839e1 plus this commit's REPORT/test changes. Tested raft_host.c SHA256 `27115f71f632b534b44d2531e080b99f1e6dc8f7ed0917a84d4e140d08c4814f`. The harness extracts and compiles the real host_report_blocked/server_raft_host_report functions; it stubs metadata state, published view, wait primitive and clock. No daemon binary, storage, transport, FUSE mount, payload or quota is exercised. Local environment: macOS arm64, system cc/Apple clang; serial deterministic schedules, no sleeps or wall-time assumptions.

Trigger: initial REPORT returns BUSY at phase wait; predicate sees an exclusive intent at applied N; its RESOLVE applies N+1 and clears it before host_view_get samples N+1. Old code waits for N+2, although no intent remains. With no later apply the harness returns BUSY (status 5), one REPORT invocation and one unnecessary wait. The fix captures the view before a final same-group predicate check, remembers the observed block so clearance reruns once, and resamples when the blocked authority changes. Deadline, failed wait, no-initial-block BUSY and normal publication/read authority rules are unchanged.

Reproduce from repository root (Python3 and C compiler required):

```
git show d44db8c72d15dc319ec78604a2112523b72839e1:src/server/raft_host.c > /tmp/report-wait-before.c
EFS_RAFT_HOST_SOURCE=/tmp/report-wait-before.c python3 tests/test_k165_report_wait.py
python3 tests/test_k165_report_wait.py
EFS_TEST_SANITIZE=1 python3 tests/test_k165_report_wait.py
EFS_TEST_TSAN=1 python3 tests/test_k165_report_wait.py
rm /tmp/report-wait-before.c
```

Old source: expected FAIL, `race schedule 1: status=5 once=1 waits=1 (no later apply)`. Fixed source: PASS for resolve before view sample, after view sample, at wait entry, and changed blocked group; no unrelated later apply supplied. Existing bounded/no-block/wait-failure controls pass; eight mutants killed. The test now honors sanitizer/memcheck flags and is registered in both sanitizer gate lists. Mutants fail assertions; sanitizer diagnostics are rejected even for mutants.

Affected selectors PASS: test_k194_report_resolve.py (10 mutants), test_atomic_append_host.py, test_report_log_coverage.py, test_report_partial_verdict.py; native test_read_proof and test_apply_wait. ASan+UBSan and TSan PASS for the REPORT harness and the full read_proof interface. The group_view interface passes 14 selectable cases under each sanitizer; its blocked-sleeper case is NOTRUN because macOS sem_init is unsupported. An attempted full native group_view run reaches that same unsupported fixture. Default Makefile link requires unavailable local ibverbs; standalone owner-interface builds use -lpthread and the real owner source. These are local affected gates, not a full Linux sanitizer suite or deployment acceptance.

Raw receipts are outside Git at workspace `outputs/windows-500file-fix-20261130/report-latency-audit/`: fix-gates.json, old-fail.log, new-pass.log, new-asan.log, new-tsan.log, read-proof-native.log, apply-wait-native.log, read_proof-asan.log, read_proof-tsan.log, group_view-asan.log and group_view-tsan.log. The reproducer does not depend on them. Temporary harnesses self-clean. Integration owns final graph rebuild and final combined build identity/gates.
